"""Run metrics: travel time, queue length, throughput, number of stops.

Responsibility (zadání, Experimenty): collect per-vehicle and per-tick observations during
the measured period (after warm-up) and aggregate them into :class:`RunMetrics`:

* mean travel time over the whole section [s] (incl. waiting at the entry),
* maximum queue length [m] and where its downstream end is (merge P4 vs. signal P6 –
  research question 1),
* throughput at the end of the section [veh/h],
* number of stops per vehicle [-].
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class RunMetrics:
    """Aggregated metrics of one run (measured period only).

    Attributes:
        mean_travel_time_s: Mean travel time entry → exit [s].
        max_queue_length_m: Maximum queue length [m].
        throughput_vph: Vehicles leaving the section per hour [veh/h].
        stops_per_vehicle: Mean number of stops per vehicle [-].
        queue_head_s_m: Stationing of the downstream end of the longest queue [m].
        n_vehicles: Vehicles that completed the section [-].
    """

    mean_travel_time_s: float
    max_queue_length_m: float
    throughput_vph: float
    stops_per_vehicle: float
    queue_head_s_m: float
    n_vehicles: int


@dataclass(frozen=True, slots=True)
class QueueDefinition:
    """When a vehicle counts as queued (to be fixed with calibration – TODO doplnit).

    Attributes:
        max_speed_cells: Vehicles at or below this speed are queued [cells/step].
        max_gap_cells: Max. gap between queued vehicles of one queue [cells].
    """

    max_speed_cells: int
    max_gap_cells: int


def queue_lengths_m(
    head_cell: NDArray[np.int64],
    speed: NDArray[np.int64],
    length_cells: NDArray[np.int64],
    definition: QueueDefinition,
    cell_length_m: float,
) -> list[tuple[float, float]]:
    """Queues in one lane at one tick as ``(downstream_end_s_m, length_m)`` pairs."""
    raise NotImplementedError


class MetricsCollector:
    """Accumulates observations during a run."""

    def __init__(self, warmup_s: float, queue_definition: QueueDefinition, cell_length_m: float):
        """Create a collector ignoring everything before ``warmup_s`` [s]."""
        self.warmup_s = warmup_s
        self.queue_definition = queue_definition
        self.cell_length_m = cell_length_m

    def on_tick(self, t_s: float, state: object) -> None:
        """Observe the CA state after a tick (queues)."""
        raise NotImplementedError

    def on_exit(self, t_s: float, t_enter_s: float, n_stops: int) -> None:
        """Observe a vehicle leaving the section."""
        raise NotImplementedError

    def result(self, measured_duration_s: float) -> RunMetrics:
        """Aggregate into :class:`RunMetrics`."""
        raise NotImplementedError
