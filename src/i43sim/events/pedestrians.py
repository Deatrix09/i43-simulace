"""Pedestrians crossing the road: the push-button signal (P6) and zebra crossings.

Responsibility:
    * groups of 1–n people arrive at a crossing (Poisson, higher rate in the peak window),
      from the bus (alighting at Lipůvka) or from the parking lot,
    * at the signal a group arriving during green presses the button and waits; groups may
      start while the pedestrian green lasts (first ``signal_green_s`` of the red for cars),
      later arrivals wait for the next phase (and press again when the red ends),
    * in an underpass (scenario S9) groups walk under the road right away and never block it;
  the walk is longer by the stairs / ramps,
* at a zebra drivers give way: a waiting group steps on as soon as no vehicle is on the
      crossing and the nearest approaching vehicle can still stop (gap ≥ speed); while people
      are on the zebra its cell is blocked for the right lane. Others join a crossing in
      progress.

Crossing time = crossing width / walking speed of the group. Times in seconds.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

SOURCES = ("walk", "bus", "parking")


@dataclass
class PedGroup:
    """One group of pedestrians crossing together."""

    crossing: str
    size: int
    t_arrive_s: float
    direction: int  # +1 = from the right edge (bus-stop side) to the left, −1 = opposite
    speed_ms: float
    source: str = "walk"
    t_start_s: float = math.nan
    t_end_s: float = math.nan


@dataclass
class Crossing:
    """State of one crossing."""

    code: str
    kind: Literal["signal", "zebra", "underpass"]
    cell: int
    s_m: float
    width_m: float
    waiting: list[PedGroup] = field(default_factory=list)
    active: list[PedGroup] = field(default_factory=list)
    done: list[PedGroup] = field(default_factory=list)
    busy_until_s: float = -math.inf

    def start(self, g: PedGroup, t_s: float) -> None:
        """Group ``g`` steps on the road at ``t_s``."""
        g.t_start_s = t_s
        g.t_end_s = t_s + self.width_m / g.speed_ms
        self.active.append(g)
        self.busy_until_s = max(self.busy_until_s, g.t_end_s)

    def start_all_waiting(self, t_s: float) -> int:
        """Everybody waiting steps on now; returns the number of groups."""
        n = len(self.waiting)
        for g in self.waiting:
            self.start(g, t_s)
        self.waiting.clear()
        return n

    def finish(self, t_s: float) -> None:
        """Move groups that reached the far side to ``done``."""
        if not self.active:
            return
        still: list[PedGroup] = []
        for g in self.active:
            (self.done if g.t_end_s <= t_s else still).append(g)
        self.active = still

    def occupied(self, t_s: float) -> bool:
        """People are on the road (the right-lane cell is blocked)."""
        return t_s < self.busy_until_s

    def all_groups(self) -> list[PedGroup]:
        """Every group seen so far (for export)."""
        return [*self.done, *self.active, *self.waiting]


def draw_group(
    crossing: str,
    t_s: float,
    rng: np.random.Generator,
    size_range: tuple[int, int],
    speed_range: tuple[float, float],
    source: str = "walk",
    direction: int | None = None,
) -> PedGroup:
    """New group; always draws three numbers (size, direction, speed) for reproducibility."""
    u_size, u_dir, u_speed = rng.random(3)
    lo, hi = size_range
    size = lo + min(int(u_size * (hi - lo + 1)), hi - lo)
    d = direction if direction is not None else (1 if u_dir < 0.5 else -1)
    a, b = speed_range
    return PedGroup(crossing, size, t_s, d, a + (b - a) * float(u_speed), source)


def zebra_safe(cell: int, heads: np.ndarray, lengths: np.ndarray, speeds: np.ndarray) -> bool:
    """No vehicle on the zebra cell and the nearest one before it can stop (gap ≥ speed).

    ``heads`` etc. are the right-lane vehicles sorted by head cell.
    """
    if heads.size == 0:
        return True
    rears = heads - lengths + 1
    if np.any((rears <= cell) & (heads >= cell)):
        return False
    before = np.flatnonzero(heads < cell)
    if before.size == 0:
        return True
    i = int(before[-1])
    return bool(cell - int(heads[i]) - 1 >= int(speeds[i]))
