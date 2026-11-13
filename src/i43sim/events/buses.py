"""Buses according to the timetable (GTFS IDS JMK) and stopping at bus stops.

Responsibility: deterministic insertion of bus trips (lines 301, 313, 152) at their entry
stationing and time (``vstupy.json`` → ``buses.arrivals``), and the dwell at stops on the
carriageway (no bay – the bus blocks the lane for the dwell time drawn from
``buses.dwell_time_s``).

Model:

* a trip enters at ``entry_time`` (GTFS, seconds precision): at s = 0 it joins the entry
  queue like any other vehicle; elsewhere (line 313 from III/37717 at s ≈ 158, line 152
  from the local road at s ≈ 2431) it waits until its cells in the right lane are free
  and the follower would not have to brake (:func:`side_entry_ok`), then starts at v = 0,
* it stops at every GTFS stop downstream of its entry (also the request stop „Lažany,
  rozcestí Újezd“ – boardings are unknown, so the bus always stops there): the stop cell
  caps v_max to the distance to the stop, so the bus halts with its front in the stop
  cell, then dwells ``U(min, max)`` s (``v_max = 0``),
* buses do not wait for the timetable at stops (the timetable has minute precision and
  some GTFS calls in Lipůvka are 3 vs 18 min apart for the same 1.6 km).

Bus metrics: travel time in the model and the time the bus stood still *outside* stops
(= time lost in queues; the delay of bus 301 is a research topic of the zadání).
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.schemas import BusArrival

IntArray = NDArray[np.int64]


@dataclass(frozen=True, slots=True)
class BusTrip:
    """A bus trip in simulation units.

    Attributes:
        trip_id: GTFS trip id.
        line: Line number.
        entry_t_s: Simulation time of entering the model [s].
        entry_s_m: Entry stationing [m].
        stop_s_m: Stationing of the stops it serves inside the model [m] (ascending,
            each stop once, only stops at or after the entry).
    """

    trip_id: str
    line: str
    entry_t_s: float
    entry_s_m: float
    stop_s_m: tuple[float, ...]


def trips_from_data(
    arrivals: list[BusArrival], start_clock: str, horizon_s: float | None = None
) -> list[BusTrip]:
    """Convert timetable records to :class:`BusTrip` relative to ``start_clock``.

    Trips entering before ``start_clock`` or at/after ``horizon_s`` [s] are dropped; the
    result is sorted by entry time.
    """
    t0 = units.clock_to_s(start_clock)
    out = []
    for a in arrivals:
        t = float(units.clock_to_s(a.entry_time) - t0)
        if t < 0 or (horizon_s is not None and t >= horizon_s):
            continue
        stops = tuple(sorted({c.s_m for c in a.stops if c.s_m >= a.entry_s_m}))
        out.append(BusTrip(a.trip_id, a.line, t, a.entry_s_m, stops))
    return sorted(out, key=lambda b: (b.entry_t_s, b.trip_id))


def draw_dwell_time_s(dwell_range_s: tuple[float, float], rng: np.random.Generator) -> float:
    """Draw a dwell time [s] at a stop, ``U(min, max)`` (exactly one number drawn)."""
    lo, hi = dwell_range_s
    if not 0 < lo <= hi:
        raise ValueError("dwell range must satisfy 0 < min <= max")
    return float(lo + (hi - lo) * rng.random())


def bus_dispatcher(
    env: Any, trips: list[BusTrip], on_spawn: Callable[[BusTrip], None]
) -> Generator[Any, Any]:
    """SimPy process that inserts each bus at its entry time."""
    for trip in sorted(trips, key=lambda b: b.entry_t_s):
        if trip.entry_t_s > env.now:
            yield env.timeout(trip.entry_t_s - env.now)
        on_spawn(trip)


@dataclass
class BusState:
    """Progress of one bus on the road.

    Attributes:
        trip: The trip.
        stop_cells: Cell of each stop [cells].
        next_stop: Index of the next stop to serve.
        dwell_until_s: End of the current dwell [s]; ``None`` when driving.
        t_enter_s: Time the bus entered the road [s].
        stopped_s: Time at v = 0 outside dwells [s].
        dwell_s: Total dwell time [s].
    """

    trip: BusTrip
    stop_cells: tuple[int, ...]
    t_enter_s: float
    next_stop: int = 0
    dwell_until_s: float | None = None
    stopped_s: float = 0.0
    dwell_s: float = 0.0

    def speed_cap(self, head_cell: int, t_s: float) -> int | None:
        """v_max cap [cells/step] for this tick: 0 while dwelling, else distance to stop."""
        if self.dwell_until_s is not None:
            if t_s < self.dwell_until_s:
                return 0
            self.dwell_until_s = None
            self.next_stop += 1
        while self.next_stop < len(self.stop_cells) and head_cell > self.stop_cells[self.next_stop]:
            self.next_stop += 1  # passed (e.g. inserted downstream of it) – skip
        if self.next_stop < len(self.stop_cells):
            return self.stop_cells[self.next_stop] - head_cell
        return None

    def after_move(
        self, head_cell: int, speed: int, t_s: float, dt_s: float, draw_dwell: Callable[[], float]
    ) -> bool:
        """Update after the CA move; at a stop start a dwell of ``draw_dwell()`` [s].

        ``draw_dwell`` is called only when a dwell starts (one random draw per stop).

        Returns:
            True if a dwell started in this tick.
        """
        if self.dwell_until_s is not None:
            self.dwell_s += dt_s
            return False
        at_stop = (
            self.next_stop < len(self.stop_cells)
            and head_cell == self.stop_cells[self.next_stop]
            and speed == 0
        )
        if at_stop:
            self.dwell_until_s = t_s + draw_dwell()
            self.dwell_s += dt_s
            return True
        if speed == 0:
            self.stopped_s += dt_s
        return False


def side_entry_ok(
    head_cell: int,
    length_cells: int,
    lane_heads: IntArray,
    lane_lengths: IntArray,
    lane_speeds: IntArray,
) -> bool:
    """Can a vehicle enter a lane from the side with its front at ``head_cell``?

    The cells ``head_cell − length + 1 … head_cell`` must be free and the follower must be
    able to keep its speed (its gap to the new rear ≥ its speed) – a driver at a STOP sign
    waits for such a gap. ``lane_*`` are the vehicles of that lane sorted by head cell.
    """
    rear = head_cell - length_cells + 1
    if rear < 0:
        return False
    i = int(np.searchsorted(lane_heads, rear, side="left"))
    if i < lane_heads.size and lane_heads[i] - lane_lengths[i] + 1 <= head_cell:
        return False  # a vehicle occupies part of the cells
    if i > 0:
        follower_gap = rear - int(lane_heads[i - 1]) - 1
        if follower_gap < int(lane_speeds[i - 1]):
            return False
    return True
