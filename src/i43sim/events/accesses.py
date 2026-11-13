"""Minor accesses: side roads, a parking lot and a local street joining the modelled road.

Responsibility:
    * :class:`Access` – runtime state of one access (cell, side, queue of joining vehicles,
      driver letting one vehicle in, vehicles waiting to turn left),
    * :class:`OncomingStream` – the opposite direction is not simulated cell by cell; a left
      turn needs a gap in it, so each left access has a virtual non-homogeneous Poisson
      stream of oncoming vehicles passing the access (rate = opposite share × main demand).

Gap acceptance (HCM 6th ed., 2016, Exhibit 20-11, base critical headways, two-lane major
road): left turn from the major road 4.1 s, left turn from the minor road 7.1 s. Right
entries (II/379) use the CA gap of the right lane only (``side_entry_ok``).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from i43sim import units
from i43sim.events.arrivals import Arrival, DemandProfile


@dataclass
class OncomingStream:
    """Virtual opposite-direction vehicles passing one access point (Poisson, thinning)."""

    profile: DemandProfile
    rng: np.random.Generator
    next_t_s: float = -math.inf

    def _advance_from(self, t0: float) -> float:
        lam_max = self.profile.max_rate_vph
        if lam_max <= 0:
            return math.inf
        t = t0
        while True:
            t += float(self.rng.exponential(3600.0 / lam_max))
            if self.rng.random() * lam_max < self.profile.rate_vph(t):
                return t

    def gap_ok(self, t_s: float, critical_s: float) -> bool:
        """True if no oncoming vehicle passes within ``critical_s`` after ``t_s``."""
        if self.next_t_s == -math.inf:
            self.next_t_s = self._advance_from(t_s)
        while self.next_t_s < t_s:
            self.next_t_s = self._advance_from(self.next_t_s)
        return self.next_t_s - t_s >= critical_s


@dataclass
class Access:
    """Runtime state of one access (index = position in ``SimulationEngine.accesses``)."""

    name: str
    label: str
    side: Literal["left", "right"]
    cell: int
    s_m: float
    turn_out_share: float
    parking: bool
    inflow: DemandProfile | None = None
    oncoming: OncomingStream | None = None
    queue: deque[Arrival] = field(default_factory=deque)
    yielding_vid: int = -1
    #: vehicle id → time it arrived at the turn cell (left turns waiting for a gap)
    turn_wait_since: dict[int, float] = field(default_factory=dict)
    n_in: int = 0
    n_out: int = 0

    @property
    def is_left(self) -> bool:
        """Left accesses need a gap in the opposite stream."""
        return self.side == "left"


def scaled_profile(profile: DemandProfile, factor: float) -> DemandProfile:
    """Same time course, rates × ``factor``."""
    return DemandProfile(
        profile.interval_s, tuple(r * factor for r in profile.rates_vph), profile.t0_s
    )


def opposite_share(direction_share_to_brno: float) -> float:
    """Opposite / modelled flow from the share of the modelled direction ``p``: (1 − p) / p."""
    if not 0 < direction_share_to_brno <= 1:
        raise ValueError("direction share must be in (0, 1]")
    return (1.0 - direction_share_to_brno) / direction_share_to_brno


def access_cell(s_m: float, cell_m: float) -> int:
    """Cell of an access position [m]."""
    return units.m_to_cell_index(s_m, cell_m)
