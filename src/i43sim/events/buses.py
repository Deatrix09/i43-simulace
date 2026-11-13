"""Buses according to the timetable (GTFS IDS JMK) and stopping at bus stops.

Responsibility: deterministic insertion of bus trips (lines 301, 313, 152) at their entry
stationing and time (``vstupy.json`` → ``buses.arrivals``), and the dwell at stops on the
carriageway (no bay – the bus blocks the lane for the dwell time drawn from
``buses.dwell_time_s``).
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import numpy as np

from i43sim.schemas import BusArrival


@dataclass(frozen=True, slots=True)
class BusTrip:
    """A bus trip in simulation units.

    Attributes:
        trip_id: GTFS trip id.
        line: Line number.
        entry_t_s: Simulation time of entering the model [s].
        entry_s_m: Entry stationing [m].
        stop_s_m: Stationing of the stops it serves inside the model [m].
    """

    trip_id: str
    line: str
    entry_t_s: float
    entry_s_m: float
    stop_s_m: tuple[float, ...]


def trips_from_data(arrivals: list[BusArrival], start_clock: str) -> list[BusTrip]:
    """Convert timetable records to :class:`BusTrip` relative to ``start_clock``."""
    raise NotImplementedError


def draw_dwell_time_s(dwell_range_s: tuple[float, float], rng: np.random.Generator) -> float:
    """Draw a dwell time [s] at a stop."""
    raise NotImplementedError


def bus_dispatcher(
    env: Any, trips: list[BusTrip], on_spawn: Callable[[BusTrip], None]
) -> Generator[Any, Any, None]:
    """SimPy process that inserts each bus at its entry time."""
    raise NotImplementedError
