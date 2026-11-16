"""Run metrics: travel time, queue length, throughput, number of stops.

Responsibility (zadání, Experimenty): collect per-vehicle and per-tick observations during
the measured period (after warm-up) and aggregate them into :class:`RunMetrics`:

* mean travel time over the whole section [s] (incl. waiting at the entry),
* maximum queue length [m] and where its downstream end is (merge P4 vs. signal P6 –
  research question 1),
* throughput at the end of the section [veh/h],
* number of stops per vehicle [-],
* mean speed on the climb of vehicles slowed by the grade and of the others [km/h]
  (check of layer 5 against the climb speeds in ``config/default.yaml``),
* queue length per bottleneck zone (research question 1): a queue belongs to the zone
  where it *formed* (its downstream end when it first appeared, ``metrics.queue_zones``)
  and keeps that cause while it lives – queues are tracked tick to tick through their
  vehicles. Otherwise a discharging queue, whose front recedes upstream, would be
  attributed to the zone upstream of its real cause (e.g. a bus at the stop behind the
  signal). Maximum and time mean of the longest queue per zone over the measured period,
* signal: button presses, red phases and red time; buses: travel time and time lost
  standing outside stops (buses are excluded from the per-vehicle metrics above).

A queue is a chain of vehicles at or below ``max_speed_cells`` whose bumper-to-bumper gaps
are at most ``max_gap_cells`` (:class:`QueueDefinition`, set in ``config/default.yaml``).
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass, field
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.vehicles.fleet import Fleet

IntArray = NDArray[np.int64]


@dataclass(frozen=True, slots=True)
class RunMetrics:
    """Aggregated metrics of one run (measured period only).

    Attributes:
        mean_travel_time_s: Mean travel time entry → exit incl. entry waiting [s].
        mean_travel_time_road_s: Mean travel time on the road only [s].
        max_queue_length_m: Maximum queue length on the road [m].
        queue_head_s_m: Stationing of the downstream end of the longest queue [m].
        throughput_vph: Vehicles leaving the section per hour [veh/h].
        stops_per_vehicle: Mean number of stops per exited vehicle [-].
        max_entry_queue_veh: Max. vehicles waiting upstream of s = 0 [-].
        lane_changes_per_vehicle: Lane changes in the measured period per exited vehicle [-].
        mandatory_merges: Forced merges at the end of the left lane (measured period) [-].
        climb_speed_slowed_kmh: Mean speed on the climb of vehicles with a climb cap [km/h].
        climb_speed_other_kmh: Mean speed on the climb of the other vehicles [km/h].
        n_vehicles: Vehicles that left the section during the measured period [-].
        n_arrivals: Vehicles that arrived at the entry during the measured period [-].
        queue_zone_max_m: Max. queue length per bottleneck zone [m].
        queue_zone_mean_m: Time-mean queue length per bottleneck zone [m].
        queue_zone_reach_s_m: Most upstream rear of a queue caused in each zone [m]
            (``nan`` = no queue); 0 with ``max_entry_queue_veh > 0`` = beyond the model start.
        n_button_presses: Button presses in the measured period [-].
        n_red_phases: Red phases for cars starting in the measured period [-].
        red_time_share: Share of the measured period with red for cars [-].
        n_buses: Buses that left the section in the measured period [-].
        bus_travel_time_s: Mean bus travel time entry → exit incl. dwells [s].
        bus_lost_time_s: Mean time a bus stood still outside its stops [s].
        n_cut_ins: Forced merges before the merge zone (cut-in drivers) [-].
        n_side_vehicles: Vehicles that joined from the side road (II/379) [-].
        side_wait_mean_s: Mean wait of side-road vehicles at the STOP sign [s].
        side_wait_max_s: Longest wait of a side-road vehicle [s].
        n_courtesy: Side-road vehicles let in by a main-road driver who stopped [-].
        n_bus_presses: Button presses by passengers alighting from buses [-].
        free_flow_time_s: Travel time of a car alone on the road (speed limits only) [s].
        mean_delay_s: Mean travel time minus the free-flow time [s].
        access_turn_offs: Vehicles that turned into each access (parking, street) [-].
        left_turn_wait_mean_s: Mean wait of turning vehicles at the turn cell [s].
        ped_groups: Pedestrian groups that crossed, per crossing (point code) [-].
        ped_people: People that crossed, per crossing [-].
        ped_wait_mean_s: Mean wait of a group before stepping on the road, per crossing [s].
        travel_time_p50_s: Median travel time incl. entry waiting [s].
        travel_time_p85_s: 85th percentile of the travel time (reliability) [s].
        travel_time_p95_s: 95th percentile of the travel time (slowest 5 % of trips) [s].
        bus_trip_travel_s: Travel time entry → exit of each bus trip, key ``"HH:MM line"``
            (scheduled entry clock and line) [s].
        bus_trip_lost_s: Time each bus trip stood still outside its stops (lost in queues),
            same keys [s].
        zip_merges: Vehicles that came from the climbing lane (merged inside the zip zone)
            and passed the end of the lane [-].
        zip_left_share: Their share of all vehicles passing the end of the lane [-].
        zip_switch_share: In dense flow (headway ≤ ``ZIP_DENSE_HEADWAY_S``), share of
            consecutive pairs with a left-lane vehicle in which the lane of origin changes
            (1 = never two left-lane vehicles in a row) [-].
        zip_left_run_mean: Mean number of left-lane vehicles in a row in dense flow (1 = zip) [-].
        zip_right_run_mean: Mean number of right-lane vehicles between two left-lane vehicles
            in dense flow (1 = strict alternation 1:1) [-].
    """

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
        """Plain dict (for JSON)."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class QueueDefinition:
    """When a vehicle counts as queued.

    Attributes:
        max_speed_cells: Vehicles at or below this speed are queued [cells/step].
        max_gap_cells: Max. gap between queued vehicles of one queue [cells].
    """

    max_speed_cells: int
    max_gap_cells: int


def queue_ranges(
    head_cell: IntArray,
    speed: IntArray,
    length_cells: IntArray,
    definition: QueueDefinition,
) -> list[tuple[int, int]]:
    """Queues in one lane at one tick as ``(first, last)`` vehicle index ranges.

    Vehicles must be sorted by ``head_cell`` ascending; ``last`` is the queue front.
    """
    queued = np.flatnonzero(speed <= definition.max_speed_cells)
    out: list[tuple[int, int]] = []
    if queued.size == 0:
        return out
    start = int(queued[0])
    prev = int(queued[0])
    for i in (int(q) for q in queued[1:]):
        gap = int(head_cell[i] - length_cells[i] - head_cell[prev])
        if i != prev + 1 or gap > definition.max_gap_cells:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def queue_lengths_m(
    head_cell: IntArray,
    speed: IntArray,
    length_cells: IntArray,
    definition: QueueDefinition,
    cell_length_m: float,
) -> list[tuple[float, float]]:
    """Queues in one lane at one tick as ``(downstream_end_s_m, length_m)`` pairs.

    Vehicles must be sorted by ``head_cell`` ascending.
    """
    return [
        _queue_extent(a, b, head_cell, length_cells, cell_length_m)
        for a, b in queue_ranges(head_cell, speed, length_cells, definition)
    ]


def _queue_extent(
    first: int, last: int, head: IntArray, length: IntArray, cell_m: float
) -> tuple[float, float]:
    rear_cell = int(head[first] - length[first] + 1)
    front_cell = int(head[last])
    return (front_cell + 1) * cell_m, (front_cell - rear_cell + 1) * cell_m


#: consecutive vehicles at the end of the climbing lane closer than this count as dense flow
ZIP_DENSE_HEADWAY_S: Final = 6.0


@dataclass(frozen=True, slots=True)
class ZipOrder:
    """Order at the end of the climbing lane (see :class:`RunMetrics`, ``zip_*``)."""

    merges: int
    left_share: float
    switch_share: float
    left_run_mean: float
    right_run_mean: float


def zip_order(passes: list[tuple[float, bool]], dense_s: float = ZIP_DENSE_HEADWAY_S) -> ZipOrder:
    """Statistics of the merge order from ``(time, came from the left)`` in pass order.

    The sequence is cut into dense segments (headway ≤ ``dense_s``); runs and pairs are
    counted only inside a segment, right-lane runs only between two left-lane vehicles.
    """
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
    """Accumulates observations during a run."""

    def __init__(
        self,
        warmup_s: float,
        queue_definition: QueueDefinition,
        cell_length_m: float,
        time_step_s: float = 1.0,
        queue_zones_m: dict[str, tuple[float, float]] | None = None,
    ):
        """Create a collector ignoring everything before ``warmup_s`` [s].

        ``queue_zones_m`` maps a zone name to ``(s_from, s_to]`` [m] of queue heads.
        """
        self.queue_zones_m = dict(queue_zones_m or {})
        self._zone_max = dict.fromkeys(self.queue_zones_m, 0.0)
        self._zone_reach = dict.fromkeys(self.queue_zones_m, float("nan"))
        self._zone_sum = dict.fromkeys(self.queue_zones_m, 0.0)
        self._zone_ticks = 0
        self._zone_of_vid: dict[int, str] = {}  # cause of the queue each queued vehicle is in
        self.series_zone_m: dict[str, list[float]] = {z: [] for z in self.queue_zones_m}
        self._bus_travel: list[float] = []
        self._bus_lost: list[float] = []
        self._bus_trip_travel: dict[str, float] = {}
        self._merge_passes: list[tuple[float, bool]] = []
        self._bus_trip_lost: dict[str, float] = {}
        self._signal = (0, 0, 0.0)  # presses, red phases, red seconds (measured period)
        self.warmup_s = warmup_s
        self.queue_definition = queue_definition
        self.cell_length_m = cell_length_m
        self.time_step_s = time_step_s
        # rows slowed / other: [sum of speeds in cells/step, vehicle-ticks]
        self._climb = np.zeros((2, 2), dtype=np.float64)
        self._travel: list[float] = []
        self._travel_road: list[float] = []
        #: every exit incl. warm-up: (arrival at the entry, travel incl. entry wait) [s]
        self.exits: list[tuple[float, float]] = []
        self._stops: list[int] = []
        self._arrivals = 0
        self._max_queue = (0.0, float("nan"))  # (length_m, head_s_m)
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
        """Observe a vehicle arriving at the entry."""
        if t_s >= self.warmup_s:
            self._arrivals += 1

    def on_tick(self, t_s: float, fleet: Fleet, entry_queue: int) -> None:
        """Observe the CA state after a tick (queues, occupancy)."""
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
                if zone in zone_now and length > zone_now[zone]:
                    zone_now[zone] = length
                if zone in zone_now:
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
            self._zone_reach[z] = tail if old != old else min(old, tail)  # nan-aware
            self._zone_sum[z] += length
        if best[0] > self._max_queue[0]:
            self._max_queue = best
        self._max_entry = max(self._max_entry, entry_queue)

    def _queue_cause(self, members: list[int], head_s: float) -> str:
        """Zone of a queue: inherited from its most downstream member, else where it is."""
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
        """Observe the lane changes of one tick."""
        if t_s >= self.warmup_s:
            self._lane_changes += n_changes
            self._mandatory += n_mandatory
            self._cut_ins += n_cut_ins

    def on_side_entry(self, t_s: float, t_arrival_s: float, courtesy: bool) -> None:
        """Observe a side-road vehicle entering the main road (wait at the STOP sign)."""
        if t_s >= self.warmup_s:
            self._side_wait.append(t_s - t_arrival_s)
            self._courtesy += int(courtesy)

    def on_bus_press(self, t_s: float) -> None:
        """Observe a button press by passengers of a bus."""
        if t_s >= self.warmup_s:
            self._bus_presses += 1

    def on_series(self, name: str, value: float) -> None:
        """Extra per-tick series (side-road queues, parked cars, pedestrians)."""
        self.series_extra.setdefault(name, []).append(float(value))

    def on_turn_off(self, t_s: float, access: str, wait_s: float) -> None:
        """A vehicle turned into an access after waiting ``wait_s`` at the turn cell."""
        if t_s >= self.warmup_s:
            self._turn_offs[access] = self._turn_offs.get(access, 0) + 1
            self._turn_wait.append(wait_s)

    def set_pedestrians(self, per_crossing: dict[str, tuple[int, int, float]]) -> None:
        """Store (groups, people, mean wait [s]) per crossing for the measured period."""
        self._ped = dict(per_crossing)

    def on_climb(
        self, t_s: float, speed: IntArray, on_climb: NDArray[np.bool_], slowed: NDArray[np.bool_]
    ) -> None:
        """Observe speeds [cells/step] of vehicles on the climb (``slowed`` = has a cap)."""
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
        """Observe a bus leaving the section (``lost_s`` = standing outside stops).

        ``trip`` (``"HH:MM line"``) also records the trip on its own.
        """
        if t_s < self.warmup_s:
            return
        self._bus_travel.append(t_s - t_enter_s)
        self._bus_lost.append(lost_s)
        if trip:
            self._bus_trip_travel[trip] = t_s - t_enter_s
            self._bus_trip_lost[trip] = lost_s

    def on_merge_pass(self, t_s: float, from_left: bool) -> None:
        """A vehicle passed the end of the climbing lane (``from_left``: merged in the zone)."""
        if t_s >= self.warmup_s:
            self._merge_passes.append((t_s, from_left))

    def set_signal(self, presses: int, red_phases: int, red_s: float) -> None:
        """Store signal totals of the measured period."""
        self._signal = (presses, red_phases, red_s)

    def on_exit(self, t_s: float, t_arrival_s: float, t_enter_s: float, n_stops: int) -> None:
        """Observe a vehicle leaving the section."""
        self.exits.append((t_arrival_s, t_s - t_arrival_s))
        if t_s < self.warmup_s:
            return
        self._travel.append(t_s - t_arrival_s)
        self._travel_road.append(t_s - t_enter_s)
        self._stops.append(n_stops)

    def result(self, measured_duration_s: float) -> RunMetrics:
        """Aggregate into :class:`RunMetrics`."""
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
        """Per-tick series (whole run incl. warm-up)."""
        return {
            "t_s": np.asarray(self.series_t_s, dtype=np.float64),
            "on_road": np.asarray(self.series_on_road, dtype=np.float64),
            "entry_queue": np.asarray(self.series_entry_queue, dtype=np.float64),
            "queue_m": np.asarray(self.series_queue_m, dtype=np.float64),
            "queue_head_s_m": np.asarray(self.series_queue_head_s_m, dtype=np.float64),
            **{
                f"queue_{z}_m": np.asarray(v, dtype=np.float64)
                for z, v in self.series_zone_m.items()
            },
            **{
                k: np.asarray(v, dtype=np.float64)
                for k, v in self.series_extra.items()
                if len(v) == len(self.series_t_s)
            },
        }
