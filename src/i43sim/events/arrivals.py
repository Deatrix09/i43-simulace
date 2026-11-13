"""Poisson arrivals at the model entry with a rate changing every 15 minutes (SimPy).

Responsibility: a non-homogeneous Poisson process with piecewise-constant rate taken from
``vstupy.json`` → ``demand.quarter_hourly`` (or a constant rate in S7), scaled by
``demand.scale``. Arrivals are pushed into an entry queue; the engine inserts them into
the first cell when it is free (vehicles that cannot enter wait upstream – their waiting
time counts into the travel time).

Time in seconds of simulation time; ``t = 0`` corresponds to ``window.start_clock``.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import numpy as np

from i43sim.vehicles.types import VehicleKind


@dataclass(frozen=True, slots=True)
class DemandProfile:
    """Piecewise-constant arrival rate.

    Attributes:
        interval_s: Length of one interval [s] (900 for 15 min).
        rates_vph: Arrival rate in each interval [veh/h].
        t0_s: Simulation time at which the first interval starts [s].
    """

    interval_s: float
    rates_vph: tuple[float, ...]
    t0_s: float = 0.0

    def rate_vph(self, t_s: float) -> float:
        """Arrival rate [veh/h] at simulation time ``t_s`` [s]."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class Arrival:
    """A vehicle that reached the entry and waits to be inserted."""

    t_s: float
    kind: VehicleKind


def next_interarrival_s(rate_vph: float, rng: np.random.Generator) -> float:
    """Exponential inter-arrival time [s] for a rate in veh/h (``inf`` for rate 0)."""
    raise NotImplementedError


def arrival_process(
    env: Any,
    profile: DemandProfile,
    sample_kind: Callable[[float, np.random.Generator], VehicleKind],
    on_arrival: Callable[[Arrival], None],
    rng: np.random.Generator,
) -> Generator[Any, Any, None]:
    """SimPy process generating arrivals until the end of the simulation.

    Uses thinning (Lewis–Shedler) or interval-wise exponential draws so that the rate
    changes exactly at interval boundaries.
    """
    raise NotImplementedError
