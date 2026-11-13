"""Run metrics: travel time, queue length, throughput, number of stops.

Responsibility (zadání, Experimenty): collect per-vehicle and per-tick observations during
the measured period (after warm-up) and aggregate them into :class:`RunMetrics`:

* mean travel time over the whole section [s] (incl. waiting at the entry),
* maximum queue length [m] and where its downstream end is (merge P4 vs. signal P6 –
  research question 1),
* throughput at the end of the section [veh/h],
* number of stops per vehicle [-],
* mean speed on the climb of vehicles slowed by the grade and of the others [km/h]
  (check of layer 5 against the climb speeds in ``config/default.yaml``).

A queue is a chain of vehicles at or below ``max_speed_cells`` whose bumper-to-bumper gaps
are at most ``max_gap_cells`` (:class:`QueueDefinition`, set in ``config/default.yaml``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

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

    def to_dict(self) -> dict[str, float]:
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
    queued = np.flatnonzero(speed <= definition.max_speed_cells)
    out: list[tuple[float, float]] = []
    if queued.size == 0:
        return out
    start = queued[0]
    prev = queued[0]
    for i in queued[1:]:
        gap = int(head_cell[i] - length_cells[i] - head_cell[prev])
        if i != prev + 1 or gap > definition.max_gap_cells:
            out.append(_queue_extent(start, prev, head_cell, length_cells, cell_length_m))
            start = i
        prev = i
    out.append(_queue_extent(start, prev, head_cell, length_cells, cell_length_m))
    return out


def _queue_extent(
    first: int, last: int, head: IntArray, length: IntArray, cell_m: float
) -> tuple[float, float]:
    rear_cell = int(head[first] - length[first] + 1)
    front_cell = int(head[last])
    return (front_cell + 1) * cell_m, (front_cell - rear_cell + 1) * cell_m


class MetricsCollector:
    """Accumulates observations during a run."""

    def __init__(
        self,
        warmup_s: float,
        queue_definition: QueueDefinition,
        cell_length_m: float,
        time_step_s: float = 1.0,
    ):
        """Create a collector ignoring everything before ``warmup_s`` [s]."""
        self.warmup_s = warmup_s
        self.queue_definition = queue_definition
        self.cell_length_m = cell_length_m
        self.time_step_s = time_step_s
        # rows slowed / other: [sum of speeds in cells/step, vehicle-ticks]
        self._climb = np.zeros((2, 2), dtype=np.float64)
        self._travel: list[float] = []
        self._travel_road: list[float] = []
        self._stops: list[int] = []
        self._arrivals = 0
        self._max_queue = (0.0, float("nan"))  # (length_m, head_s_m)
        self._max_entry = 0
        self._lane_changes = 0
        self._mandatory = 0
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
        for lane in np.unique(fleet.lane):
            m = fleet.lane == lane
            for head_s, length in queue_lengths_m(
                fleet.head_cell[m],
                fleet.speed[m],
                fleet.length_cells[m],
                self.queue_definition,
                self.cell_length_m,
            ):
                if length > best[0]:
                    best = (length, head_s)
        self.series_t_s.append(t_s)
        self.series_on_road.append(fleet.size)
        self.series_entry_queue.append(entry_queue)
        self.series_queue_m.append(best[0])
        self.series_queue_head_s_m.append(best[1])
        if t_s < self.warmup_s:
            return
        if best[0] > self._max_queue[0]:
            self._max_queue = best
        self._max_entry = max(self._max_entry, entry_queue)

    def on_lane_changes(self, t_s: float, n_changes: int, n_mandatory: int) -> None:
        """Observe the lane changes of one tick."""
        if t_s >= self.warmup_s:
            self._lane_changes += n_changes
            self._mandatory += n_mandatory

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

    def on_exit(self, t_s: float, t_arrival_s: float, t_enter_s: float, n_stops: int) -> None:
        """Observe a vehicle leaving the section."""
        if t_s < self.warmup_s:
            return
        self._travel.append(t_s - t_arrival_s)
        self._travel_road.append(t_s - t_enter_s)
        self._stops.append(n_stops)

    def result(self, measured_duration_s: float) -> RunMetrics:
        """Aggregate into :class:`RunMetrics`."""
        n = len(self._travel)
        nan = float("nan")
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
        )

    def timeseries(self) -> dict[str, NDArray[np.float64]]:
        """Per-tick series (whole run incl. warm-up)."""
        return {
            "t_s": np.asarray(self.series_t_s, dtype=np.float64),
            "on_road": np.asarray(self.series_on_road, dtype=np.float64),
            "entry_queue": np.asarray(self.series_entry_queue, dtype=np.float64),
            "queue_m": np.asarray(self.series_queue_m, dtype=np.float64),
            "queue_head_s_m": np.asarray(self.series_queue_head_s_m, dtype=np.float64),
        }
