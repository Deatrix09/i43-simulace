"""Pedestrian push-button signal: pedestrians, button, delay, red, minimum green gap.

Responsibility (zadání, Semafor pro chodce): pedestrians arrive randomly (more in the
morning – school); after a button press there is a short delay, then the crossing cell is
blocked for ~10 s and vehicles stop in front of it. A minimum gap between two red phases
for cars (S4: 60 / 90 / 120 s) may apply. Delay, red duration, gap and pedestrian rate are
config parameters – currently TODO doplnit (measurement on site).

The CA reads :attr:`PedestrianSignal.is_red` every step; SimPy processes change it.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np


class SignalPhase(StrEnum):
    """Phase of the signal as seen by cars."""

    GREEN = "green"
    REQUESTED = "requested"  # button pressed, waiting for delay / min. green gap
    RED = "red"


@dataclass(frozen=True, slots=True)
class SignalParams:
    """Signal timing.

    Attributes:
        red_duration_s: Red for cars [s].
        request_delay_s: Delay between button press and red [s].
        min_green_gap_s: Minimum time between the end of one red and the next red [s].
        pedestrian_rate_per_h: Rate of pedestrians pressing the button [1/h].
    """

    red_duration_s: float
    request_delay_s: float
    min_green_gap_s: float
    pedestrian_rate_per_h: float


@dataclass
class PedestrianSignal:
    """Mutable signal state shared between SimPy processes and the CA.

    Attributes:
        cell: Index of the blocked cell (crossing) [cells].
        params: Timing parameters.
        phase: Current phase.
        presses: Times of button presses [s].
        red_intervals: ``(start, end)`` of red phases [s].
    """

    cell: int
    params: SignalParams
    phase: SignalPhase = SignalPhase.GREEN
    presses: list[float] = field(default_factory=list)
    red_intervals: list[tuple[float, float]] = field(default_factory=list)

    @property
    def is_red(self) -> bool:
        """True while the crossing cell is blocked for cars."""
        return self.phase is SignalPhase.RED

    def press(self, t_s: float) -> None:
        """Register a button press at time ``t_s`` [s]."""
        raise NotImplementedError


def pedestrian_process(
    env: Any, signal: PedestrianSignal, rng: np.random.Generator
) -> Generator[Any, Any, None]:
    """SimPy process: Poisson pedestrian arrivals pressing the button."""
    raise NotImplementedError


def signal_controller(env: Any, signal: PedestrianSignal) -> Generator[Any, Any, None]:
    """SimPy process: request → delay → red → green, respecting the min. green gap."""
    raise NotImplementedError
