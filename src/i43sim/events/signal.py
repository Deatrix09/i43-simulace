"""Pedestrian push-button signal: pedestrians, button, delay, red, minimum green gap.

Responsibility (zadání, Semafor pro chodce): pedestrians arrive randomly and press the
button; after a short delay the crossing cell is blocked (17 s measured by Londin 2022)
and vehicles stop in front of it. A minimum gap between two red phases for cars
(S4: 60 / 90 / 120 s) may apply.

Controller logic (isolated push-button crossing as designed by TP 81, e.g. SSZ Psáry
PS.02, DIP Marek 2017: "pedestrian phase only on request, otherwise permanent green for
vehicles; a request coming later than the minimum main phase after the previous one is
served at once"):

* a press during green turns the signal to ``REQUESTED``; presses during ``REQUESTED`` or
  ``RED`` are served by that phase and only recorded,
* red for cars starts at ``max(t_press + request_delay_s, end_of_last_red + min_green_gap_s)``
  (``request_delay_s`` = the 3 s yellow; the cars keep driving during it),
* red lasts ``red_duration_s``; then green again.

Pedestrians press as a non-homogeneous Poisson process (thinning): ``pedestrian_rate_per_h``
outside and ``peak_rate_per_h`` inside the morning peak window (local observation: most
presses 7:00–8:30 – people walking to the bus stop and children to school). One press
stands for a group – pedestrians gather while waiting (Londin 2022, s. 80).

The CA reads :attr:`PedestrianSignal.is_red` every step; SimPy processes change it. Times
are seconds of simulation time.
"""

from __future__ import annotations

import math
from collections.abc import Generator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np

from i43sim import units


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
        pedestrian_rate_per_h: Rate of button presses outside the peak window [1/h].
        peak_rate_per_h: Rate of button presses inside the peak window [1/h].
        peak_window_s: ``[start, end)`` of the peak window in simulation time [s].
    """

    red_duration_s: float
    request_delay_s: float
    min_green_gap_s: float
    pedestrian_rate_per_h: float
    peak_rate_per_h: float | None = None
    peak_window_s: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        """Validate non-negative timing."""
        if self.red_duration_s <= 0:
            raise ValueError("red_duration_s must be positive")
        if min(self.request_delay_s, self.min_green_gap_s, self.pedestrian_rate_per_h) < 0:
            raise ValueError("delay, gap and pedestrian rate must be non-negative")
        if (self.peak_rate_per_h is None) != (self.peak_window_s is None):
            raise ValueError("peak_rate_per_h and peak_window_s go together")
        if self.peak_rate_per_h is not None and self.peak_rate_per_h < 0:
            raise ValueError("peak_rate_per_h must be non-negative")

    def rate_per_h_at(self, t_s: float) -> float:
        """Press rate [1/h] at simulation time ``t_s`` [s]."""
        if self.peak_window_s is not None and self.peak_rate_per_h is not None:
            a, b = self.peak_window_s
            if a <= t_s < b:
                return self.peak_rate_per_h
        return self.pedestrian_rate_per_h

    @property
    def max_rate_per_h(self) -> float:
        """Upper bound of the press rate [1/h] (for thinning)."""
        return max(self.pedestrian_rate_per_h, self.peak_rate_per_h or 0.0)


@dataclass
class PedestrianSignal:
    """Mutable signal state shared between SimPy processes and the CA.

    Attributes:
        cell: Index of the blocked cell (crossing) [cells].
        params: Timing parameters.
        phase: Current phase.
        presses: Times of button presses [s].
        red_intervals: ``(start, end)`` of red phases [s].
        last_red_end_s: End of the last red [s] (``-inf`` before the first one).
        request_t_s: Time of the press that started the pending request [s].
    """

    cell: int
    params: SignalParams
    phase: SignalPhase = SignalPhase.GREEN
    presses: list[float] = field(default_factory=list)
    red_intervals: list[tuple[float, float]] = field(default_factory=list)
    last_red_end_s: float = -math.inf
    red_since_s: float = math.nan  # start of the current / last red [s]
    request_t_s: float = math.nan
    _wakeup: Any = None  # simpy.Event the controller waits on

    @property
    def is_red(self) -> bool:
        """True while the crossing cell is blocked for cars."""
        return self.phase is SignalPhase.RED

    def press(self, t_s: float) -> None:
        """Register a button press at time ``t_s`` [s]."""
        self.presses.append(t_s)
        if self.phase is SignalPhase.GREEN:
            self.phase = SignalPhase.REQUESTED
            self.request_t_s = t_s
            if self._wakeup is not None and not self._wakeup.triggered:
                self._wakeup.succeed(t_s)

    def red_start_s(self, t_press_s: float) -> float:
        """Start of the red served for a request at ``t_press_s`` [s]."""
        p = self.params
        return max(t_press_s + p.request_delay_s, self.last_red_end_s + p.min_green_gap_s)

    def red_seconds_between(self, t0_s: float, t1_s: float) -> float:
        """Total red time inside ``[t0_s, t1_s)`` [s] (for metrics)."""
        return float(sum(max(0.0, min(b, t1_s) - max(a, t0_s)) for a, b in self.red_intervals))


def pedestrian_process(
    env: Any, signal: PedestrianSignal, rng: np.random.Generator
) -> Generator[Any, Any]:
    """SimPy process: Poisson button presses, peak window by thinning (Lewis–Shedler)."""
    p = signal.params
    lam_max = units.vph_to_rate_per_s(p.max_rate_per_h)
    if lam_max <= 0:
        return
    while True:
        yield env.timeout(float(rng.exponential(1.0 / lam_max)))
        if rng.random() * p.max_rate_per_h < p.rate_per_h_at(float(env.now)):
            signal.press(float(env.now))


def signal_controller(env: Any, signal: PedestrianSignal) -> Generator[Any, Any]:
    """SimPy process: request → delay → red → green, respecting the min. green gap."""
    while True:
        if signal.phase is not SignalPhase.REQUESTED:
            signal._wakeup = env.event()
            t_press = yield signal._wakeup
        else:  # pressed before the controller started waiting
            t_press = signal.request_t_s
        start = signal.red_start_s(float(t_press))
        if start > env.now:
            yield env.timeout(start - env.now)
        signal.phase = SignalPhase.RED
        signal.red_since_s = float(env.now)
        yield env.timeout(signal.params.red_duration_s)
        signal.phase = SignalPhase.GREEN
        signal.last_red_end_s = float(env.now)
        signal.red_intervals.append((start, signal.last_red_end_s))
