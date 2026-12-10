"""Run metrics: travel time, queues, throughput, stops and merge alternation."""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass, field
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.vehicles import Fleet

IntArray = NDArray[np.int64]
ZIP_DENSE_HEADWAY_S: Final = 6.0


@dataclass(frozen=True, slots=True)
class RunMetrics:
    """Aggregated metrics of one simulation run (measured period after warm-up)."""

    mean_travel_time_s: float
    mean_travel_time_road_s: float
    max_queue_length_m: float
    queue_head_s_m: float
    throughput_vph: float
    stops_per_vehicle: float
    max_entry_queue_veh: int
    lane_changes_per_vehicle: float
    mandatory_merges: int
    climb_speed_slowed_kmh: float
    climb_speed_other_kmh: float
    n_vehicles: int
    n_arrivals: int
    queue_zone_max_m: dict[str, float] = field(default_factory=dict)
    queue_zone_mean_m: dict[str, float] = field(default_factory=dict)
    queue_zone_reach_s_m: dict[str, float] = field(default_factory=dict)
    n_button_presses: int = 0
    n_red_phases: int = 0
    red_time_share: float = 0.0
    n_buses: int = 0
    bus_travel_time_s: float = float("nan")
    bus_lost_time_s: float = float("nan")
    n_cut_ins: int = 0
    n_side_vehicles: int = 0
    side_wait_mean_s: float = float("nan")
    side_wait_max_s: float = float("nan")
    n_courtesy: int = 0
    n_bus_presses: int = 0
    free_flow_time_s: float = float("nan")
    mean_delay_s: float = float("nan")
    access_turn_offs: dict[str, int] = field(default_factory=dict)
    left_turn_wait_mean_s: float = float("nan")
    ped_groups: dict[str, int] = field(default_factory=dict)
    ped_people: dict[str, int] = field(default_factory=dict)
    ped_wait_mean_s: dict[str, float] = field(default_factory=dict)
    travel_time_p50_s: float = float("nan")
    travel_time_p85_s: float = float("nan")
    travel_time_p95_s: float = float("nan")
    bus_trip_travel_s: dict[str, float] = field(default_factory=dict)
    bus_trip_lost_s: dict[str, float] = field(default_factory=dict)
    zip_merges: int = 0
    zip_left_share: float = float("nan")
    zip_switch_share: float = float("nan")
    zip_left_run_mean: float = float("nan")
    zip_right_run_mean: float = float("nan")

    def to_dict(self) -> dict[str, Any]:
        """Plain dict representation (for JSON export)."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class QueueDefinition:
    """Queue detection thresholds in model units."""

    max_speed_cells: int
    max_gap_cells: int


def queue_ranges(
    head_cell: IntArray,
    speed: IntArray,
    length_cells: IntArray,
    definition: QueueDefinition,
) -> list[tuple[int, int]]:
    """Detect queues in one sorted lane as ``(first, last)`` index ranges."""
    queued = np.flatnonzero(speed <= definition.max_speed_cells)
    if queued.size == 0:
        return []
    out: list[tuple[int, int]] = []
    start = prev = int(queued[0])
    for i in (int(q) for q in queued[1:]):
        gap = int(head_cell[i] - length_cells[i] - head_cell[prev])
        if i != prev + 1 or gap > definition.max_gap_cells:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def _queue_extent(
    first: int, last: int, head: IntArray, length: IntArray, cell_m: float
) -> tuple[float, float]:
    rear_cell = int(head[first] - length[first] + 1)
    front_cell = int(head[last])
    return (front_cell + 1) * cell_m, (front_cell - rear_cell + 1) * cell_m


def queue_lengths_m(
    head_cell: IntArray,
    speed: IntArray,
    length_cells: IntArray,
    definition: QueueDefinition,
    cell_length_m: float,
) -> list[tuple[float, float]]:
    """Queues in one sorted lane as ``(downstream_end_s_m, length_m)`` pairs."""
    return [
        _queue_extent(a, b, head_cell, length_cells, cell_length_m)
        for a, b in queue_ranges(head_cell, speed, length_cells, definition)
    ]


@dataclass(frozen=True, slots=True)
class ZipOrder:
    """Merge alternation statistics at the end of the climbing lane."""

    merges: int
    left_share: float
    switch_share: float
    left_run_mean: float
    right_run_mean: float


def zip_order(passes: list[tuple[float, bool]], dense_s: float = ZIP_DENSE_HEADWAY_S) -> ZipOrder:
    """Compute alternation metrics from ``(pass_time_s, came_from_left)`` pairs."""
    nan = float("nan")
    n = len(passes)
    if n == 0:
        return ZipOrder(0, nan, nan, nan, nan)
    lefts = sum(1 for _, left in passes if left)
    segments: list[list[bool]] = [[passes[0][1]]]
    for (t0, _), (t1, left) in itertools.pairwise(passes):
        if t1 - t0 <= dense_s:
            segments[-1].append(left)
        else:
            segments.append([left])
    pairs = switches = 0
    left_runs: list[int] = []
    right_runs: list[int] = []
    for seg in segments:
        for a, b in itertools.pairwise(seg):
            if a or b:
                pairs += 1
                switches += int(a != b)
        runs: list[tuple[bool, int]] = []
        for left in seg:
            if runs and runs[-1][0] == left:
                runs[-1] = (left, runs[-1][1] + 1)
            else:
                runs.append((left, 1))
        left_runs += [k for left, k in runs if left]
        right_runs += [k for i, (left, k) in enumerate(runs) if not left and 0 < i < len(runs) - 1]
    return ZipOrder(
        merges=lefts,
        left_share=lefts / n,
        switch_share=switches / pairs if pairs else nan,
        left_run_mean=float(np.mean(left_runs)) if left_runs else nan,
        right_run_mean=float(np.mean(right_runs)) if right_runs else nan,
    )


class MetricsCollector:
    """Accumulates per-tick and per-vehicle observations during one run."""

    def __init__(
        self,
        warmup_s: float,
        queue_definition: QueueDefinition,
        cell_length_m: float,
        time_step_s: float = 1.0,
        queue_zones_m: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self.queue_zones_m = dict(queue_zones_m or {})
        self._zone_max = dict.fromkeys(self.queue_zones_m, 0.0)
        self._zone_reach = dict.fromkeys(self.queue_zones_m, float("nan"))
        self._zone_sum = dict.fromkeys(self.queue_zones_m, 0.0)
        self._zone_ticks = 0
        self._zone_of_vid: dict[int, str] = {}
        self.series_zone_m: dict[str, list[float]] = {z: [] for z in self.queue_zones_m}
        self._bus_travel: list[float] = []
        self._bus_lost: list[float] = []
        self._bus_trip_travel: dict[str, float] = {}
        self._bus_trip_lost: dict[str, float] = {}
        self._merge_passes: list[tuple[float, bool]] = []
        self._signal = (0, 0, 0.0)
        self.warmup_s = warmup_s
        self.queue_definition = queue_definition
        self.cell_length_m = cell_length_m
        self.time_step_s = time_step_s
        self._climb = np.zeros((2, 2), dtype=np.float64)
        self._travel: list[float] = []
        self._travel_road: list[float] = []
        self.exits: list[tuple[float, float]] = []
        self._stops: list[int] = []
        self._arrivals = 0
        self._max_queue = (0.0, float("nan"))
        self._max_entry = 0
        self._lane_changes = 0
        self._mandatory = 0
        self._cut_ins = 0
        self._side_wait: list[float] = []
        self._courtesy = 0
        self._bus_presses = 0
        self.series_extra: dict[str, list[float]] = {}
        self._turn_offs: dict[str, int] = {}
        self._turn_wait: list[float] = []
        self._ped: dict[str, tuple[int, int, float]] = {}
        self.series_t_s: list[float] = []
        self.series_on_road: list[int] = []
        self.series_entry_queue: list[int] = []
        self.series_queue_m: list[float] = []
        self.series_queue_head_s_m: list[float] = []

    def on_arrival(self, t_s: float) -> None:
        """Record a vehicle arrival at the entry."""
        if t_s >= self.warmup_s:
            self._arrivals += 1

    def on_tick(self, t_s: float, fleet: Fleet, entry_queue: int) -> None:
        """Record queue lengths and occupancy after one tick."""
        best = (0.0, float("nan"))
        zone_now = dict.fromkeys(self.queue_zones_m, 0.0)
        zone_of_vid: dict[int, str] = {}
        reach_now: dict[str, float] = {}
        for lane in np.unique(fleet.lane):
            m = fleet.lane == lane
            head, length_c, vid = fleet.head_cell[m], fleet.length_cells[m], fleet.vid[m]
            for first, last in queue_ranges(head, fleet.speed[m], length_c, self.queue_definition):
                head_s, length = _queue_extent(first, last, head, length_c, self.cell_length_m)
                if length > best[0]:
                    best = (length, head_s)
                members = [int(v) for v in vid[first : last + 1]]
                zone = self._queue_cause(members, head_s)
                for v in members:
                    zone_of_vid[v] = zone
                if zone in zone_now:
                    zone_now[zone] = max(zone_now[zone], length)
                    tail = max(head_s - length, 0.0)
                    reach_now[zone] = min(reach_now.get(zone, tail), tail)
        self._zone_of_vid = zone_of_vid
        self.series_t_s.append(t_s)
        self.series_on_road.append(fleet.size)
        self.series_entry_queue.append(entry_queue)
        self.series_queue_m.append(best[0])
        self.series_queue_head_s_m.append(best[1])
        for z, length in zone_now.items():
            self.series_zone_m[z].append(length)
        if t_s < self.warmup_s:
            return
        self._zone_ticks += 1
        for z, length in zone_now.items():
            self._zone_max[z] = max(self._zone_max[z], length)
        for z, tail in reach_now.items():
            old = self._zone_reach[z]
            self._zone_reach[z] = tail if old != old else min(old, tail)
            self._zone_sum[z] += length
        if best[0] > self._max_queue[0]:
            self._max_queue = best
        self._max_entry = max(self._max_entry, entry_queue)

    def _queue_cause(self, members: list[int], head_s: float) -> str:
        for v in reversed(members):
            zone = self._zone_of_vid.get(v)
            if zone is not None:
                return zone
        for z, (a, b) in self.queue_zones_m.items():
            if a < head_s <= b:
                return z
        return ""

    def on_lane_changes(
        self, t_s: float, n_changes: int, n_mandatory: int, n_cut_ins: int = 0
    ) -> None:
        """Record lane changes of one tick."""
        if t_s >= self.warmup_s:
            self._lane_changes += n_changes
            self._mandatory += n_mandatory
            self._cut_ins += n_cut_ins

    def on_side_entry(self, t_s: float, t_arrival_s: float, courtesy: bool) -> None:
        """Record a side-road vehicle entering the main road."""
        if t_s >= self.warmup_s:
            self._side_wait.append(t_s - t_arrival_s)
            self._courtesy += int(courtesy)

    def on_bus_press(self, t_s: float) -> None:
        """Record a signal button press from alighting bus passengers."""
        if t_s >= self.warmup_s:
            self._bus_presses += 1

    def on_series(self, name: str, value: float) -> None:
        """Record an auxiliary per-tick time series."""
        self.series_extra.setdefault(name, []).append(float(value))

    def on_turn_off(self, t_s: float, access: str, wait_s: float) -> None:
        """Record a vehicle turning off into an access."""
        if t_s >= self.warmup_s:
            self._turn_offs[access] = self._turn_offs.get(access, 0) + 1
            self._turn_wait.append(wait_s)

    def set_pedestrians(self, per_crossing: dict[str, tuple[int, int, float]]) -> None:
        """Store ``(groups, people, mean_wait_s)`` per pedestrian crossing."""
        self._ped = dict(per_crossing)

    def on_climb(
        self, t_s: float, speed: IntArray, on_climb: NDArray[np.bool_], slowed: NDArray[np.bool_]
    ) -> None:
        """Accumulate speeds on the climb for capped vs. uncapped vehicles."""
        if t_s < self.warmup_s:
            return
        for row, m in enumerate((on_climb & slowed, on_climb & ~slowed)):
            self._climb[row] += (float(speed[m].sum()), float(m.sum()))

    def _climb_kmh(self, row: int) -> float:
        total, n = self._climb[row]
        if n == 0:
            return float("nan")
        return units.cells_per_step_to_kmh(total / n, self.cell_length_m, self.time_step_s)

    def on_bus_exit(self, t_s: float, t_enter_s: float, lost_s: float, trip: str = "") -> None:
        """Record a bus leaving the modelled section."""
        if t_s < self.warmup_s:
            return
        self._bus_travel.append(t_s - t_enter_s)
        self._bus_lost.append(lost_s)
        if trip:
            self._bus_trip_travel[trip] = t_s - t_enter_s
            self._bus_trip_lost[trip] = lost_s

    def on_merge_pass(self, t_s: float, from_left: bool) -> None:
        """Record a vehicle passing the end of the climbing lane."""
        if t_s >= self.warmup_s:
            self._merge_passes.append((t_s, from_left))

    def set_signal(self, presses: int, red_phases: int, red_s: float) -> None:
        """Store pedestrian signal totals for the measured period."""
        self._signal = (presses, red_phases, red_s)

    def on_exit(self, t_s: float, t_arrival_s: float, t_enter_s: float, n_stops: int) -> None:
        """Record a corridor vehicle exiting the section."""
        self.exits.append((t_arrival_s, t_s - t_arrival_s))
        if t_s < self.warmup_s:
            return
        self._travel.append(t_s - t_arrival_s)
        self._travel_road.append(t_s - t_enter_s)
        self._stops.append(n_stops)

    def result(self, measured_duration_s: float) -> RunMetrics:
        """Aggregate collected observations into :class:`RunMetrics`."""
        n = len(self._travel)
        nan = float("nan")
        zo = zip_order(self._merge_passes)
        p50, p85, p95 = (
            (float(x) for x in np.percentile(self._travel, [50, 85, 95])) if n else (nan,) * 3
        )
        return RunMetrics(
            mean_travel_time_s=float(np.mean(self._travel)) if n else nan,
            mean_travel_time_road_s=float(np.mean(self._travel_road)) if n else nan,
            max_queue_length_m=self._max_queue[0],
            queue_head_s_m=self._max_queue[1],
            throughput_vph=n * 3600.0 / measured_duration_s,
            stops_per_vehicle=float(np.mean(self._stops)) if n else nan,
            max_entry_queue_veh=self._max_entry,
            lane_changes_per_vehicle=self._lane_changes / n if n else nan,
            mandatory_merges=self._mandatory,
            climb_speed_slowed_kmh=self._climb_kmh(0),
            climb_speed_other_kmh=self._climb_kmh(1),
            n_vehicles=n,
            n_arrivals=self._arrivals,
            queue_zone_max_m=dict(self._zone_max),
            queue_zone_reach_s_m=dict(self._zone_reach),
            queue_zone_mean_m={
                z: (s / self._zone_ticks if self._zone_ticks else nan)
                for z, s in self._zone_sum.items()
            },
            n_button_presses=self._signal[0],
            n_red_phases=self._signal[1],
            red_time_share=self._signal[2] / measured_duration_s,
            n_buses=len(self._bus_travel),
            bus_travel_time_s=float(np.mean(self._bus_travel)) if self._bus_travel else nan,
            bus_lost_time_s=float(np.mean(self._bus_lost)) if self._bus_lost else nan,
            n_cut_ins=self._cut_ins,
            n_side_vehicles=len(self._side_wait),
            side_wait_mean_s=float(np.mean(self._side_wait)) if self._side_wait else nan,
            side_wait_max_s=float(np.max(self._side_wait)) if self._side_wait else nan,
            n_courtesy=self._courtesy,
            n_bus_presses=self._bus_presses,
            access_turn_offs=dict(self._turn_offs),
            left_turn_wait_mean_s=float(np.mean(self._turn_wait)) if self._turn_wait else nan,
            ped_groups={k: v[0] for k, v in self._ped.items()},
            ped_people={k: v[1] for k, v in self._ped.items()},
            ped_wait_mean_s={k: v[2] for k, v in self._ped.items()},
            travel_time_p50_s=p50,
            travel_time_p85_s=p85,
            travel_time_p95_s=p95,
            bus_trip_travel_s=dict(sorted(self._bus_trip_travel.items())),
            bus_trip_lost_s=dict(sorted(self._bus_trip_lost.items())),
            zip_merges=zo.merges,
            zip_left_share=zo.left_share,
            zip_switch_share=zo.switch_share,
            zip_left_run_mean=zo.left_run_mean,
            zip_right_run_mean=zo.right_run_mean,
        )

    def timeseries(self) -> dict[str, NDArray[np.float64]]:
        """Per-tick time series across the whole run."""
        return {
            "t_s": np.asarray(self.series_t_s, dtype=np.float64),
            "on_road": np.asarray(self.series_on_road, dtype=np.float64),
            "entry_queue": np.asarray(self.series_entry_queue, dtype=np.float64),
            "queue_m": np.asarray(self.series_queue_m, dtype=np.float64),
            "queue_head_s_m": np.asarray(self.series_queue_head_s_m, dtype=np.float64),
            **{f"queue_{z}_m": np.asarray(v, dtype=np.float64) for z, v in self.series_zone_m.items()},
            **{
                k: np.asarray(v, dtype=np.float64)
                for k, v in self.series_extra.items()
                if len(v) == len(self.series_t_s)
            },
        }
