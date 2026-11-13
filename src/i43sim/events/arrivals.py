"""Poisson arrivals at the model entry with a rate changing every 15 minutes (SimPy).

Responsibility: a non-homogeneous Poisson process with piecewise-constant rate taken from
``vstupy.json`` → ``demand.quarter_hourly`` (or a constant rate in S7), scaled by
``demand.scale``. Arrivals are pushed into an entry queue; the engine inserts them into
the first cells when they are free (vehicles that cannot enter wait upstream – their
waiting time counts into the travel time).

Time in seconds of simulation time; ``t = 0`` corresponds to ``window.start_clock``.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from i43sim import units
from i43sim.config import DemandConfig, VehicleConfig
from i43sim.schemas import InputsData
from i43sim.vehicles.fleet import VehicleMix
from i43sim.vehicles.types import VehicleKind

if TYPE_CHECKING:
    from i43sim.events.buses import BusTrip

#: Length of one demand interval of the quarter-hourly profile [s].
QUARTER_S = 900.0


@dataclass(frozen=True, slots=True)
class DemandProfile:
    """Piecewise-constant arrival rate.

    Attributes:
        interval_s: Length of one interval [s] (900 for 15 min).
        rates_vph: Arrival rate in each interval [veh/h]; the last one holds afterwards.
        t0_s: Simulation time at which the first interval starts [s].
    """

    interval_s: float
    rates_vph: tuple[float, ...]
    t0_s: float = 0.0

    def __post_init__(self) -> None:
        if not self.rates_vph or any(r < 0 for r in self.rates_vph):
            raise ValueError("rates_vph must be non-empty and non-negative")

    def index(self, t_s: float) -> int:
        """Index of the interval valid at ``t_s`` [s] (clamped to the profile)."""
        i = int((t_s - self.t0_s) // self.interval_s)
        return min(max(i, 0), len(self.rates_vph) - 1)

    def rate_vph(self, t_s: float) -> float:
        """Arrival rate [veh/h] at simulation time ``t_s`` [s]."""
        return self.rates_vph[self.index(t_s)]

    @property
    def max_rate_vph(self) -> float:
        """Upper bound of the rate (for thinning) [veh/h]."""
        return max(self.rates_vph)

    def expected_count(self, t_from_s: float, t_to_s: float) -> float:
        """Expected number of arrivals in ``[t_from_s, t_to_s)`` (1 s numerical integral)."""
        edges = np.arange(t_from_s, t_to_s, 1.0)
        return float(sum(units.vph_to_rate_per_s(self.rate_vph(t + 0.5)) for t in edges))


@dataclass(frozen=True, slots=True)
class Arrival:
    """A vehicle that reached the entry and waits to be inserted."""

    t_s: float
    kind: VehicleKind
    trip: BusTrip | None = None  # set for timetable buses entering at s = 0


def extended_quarters(inputs: InputsData) -> list[tuple[str, float, dict[str, float]]]:
    """Quarter-hourly demand ``(start, total_vph, by_type_vph)``.

    Hours after the last quarter of ``demand.quarter_hourly`` are filled from
    ``demand.hourly`` (same rate in all four quarters of the hour).
    """
    out = [(q.start, q.total_vph, dict(q.by_type_vph)) for q in inputs.demand.quarter_hourly]
    end = units.clock_to_s(out[-1][0]) + QUARTER_S
    for h in inputs.demand.hourly:
        h0 = units.clock_to_s(h.start)
        for k in range(4):
            t = h0 + k * QUARTER_S
            if t >= end:
                out.append((units.s_to_clock(t)[:5], h.total_vph, dict(h.by_type_vph)))
    return out


def time_factor(clock: str, periods: list[tuple[str, str, float]]) -> float:
    """Multiplier of ``demand.scale_profile`` for the quarter starting at ``clock`` (1 if none)."""
    t = units.clock_to_s(clock)
    for a, b, f in periods:
        if units.clock_to_s(a) <= t < units.clock_to_s(b):
            return f
    return 1.0


def build_demand(
    inputs: InputsData,
    demand: DemandConfig,
    vehicles: VehicleConfig,
    start_clock: str,
) -> tuple[DemandProfile, VehicleMix]:
    """Arrival-rate profile and vehicle mix relative to ``start_clock``.

    * ``profile = quarter_hourly``: rates and type shares of each quarter hour from
      ``vstupy.json`` (``total_vph``, ``by_type_vph``), times ``demand.scale``.
    * ``profile = constant``: ``demand.constant_vph`` all the time.
    * ``mix``: ``profile`` (per quarter), ``morning_7_8`` or ``daily`` shares.
    * ``heavy_share`` (S5) rescales the types in ``vehicles.heavy_types``.
    """
    quarters = extended_quarters(inputs)
    start_s = units.clock_to_s(start_clock)
    # profile aligned to the clock: interval of time t is the quarter containing the clock time
    t0 = float(units.clock_to_s(quarters[0][0]) - start_s)
    if demand.profile == "quarter_hourly":
        if t0 > 0:
            raise ValueError(
                f"window starts at {start_clock}, before the demand profile ({quarters[0][0]})"
            )
        rates = tuple(
            total * demand.scale * time_factor(start, demand.scale_profile)
            for start, total, _ in quarters
        )
        profile = DemandProfile(QUARTER_S, rates, t0)
    else:
        assert demand.constant_vph is not None  # guaranteed by DemandConfig
        profile = DemandProfile(QUARTER_S, (demand.constant_vph * demand.scale,), 0.0)

    def to_kinds(shares: dict[str, float]) -> dict[VehicleKind, float]:
        return {VehicleKind.from_data_name(k): v for k, v in shares.items()}

    if demand.mix == "profile":
        mix = VehicleMix([to_kinds(by_type) for _, _, by_type in quarters], QUARTER_S, t0)
    elif demand.mix == "morning_7_8":
        mix = VehicleMix([to_kinds(inputs.vehicle_mix.morning_7_8_pct)], QUARTER_S)
    else:
        mix = VehicleMix([to_kinds(inputs.vehicle_mix.daily_pct)], QUARTER_S)
    if demand.heavy_share is not None:
        heavy = {VehicleKind.from_data_name(k) for k in vehicles.heavy_types}
        mix = mix.with_heavy_share(demand.heavy_share, heavy)
    return profile, mix


def next_interarrival_s(rate_vph: float, rng: np.random.Generator) -> float:
    """Exponential inter-arrival time [s] for a rate in veh/h (``inf`` for rate 0)."""
    if rate_vph <= 0:
        return float("inf")
    return float(rng.exponential(1.0 / units.vph_to_rate_per_s(rate_vph)))


def arrival_times(profile: DemandProfile, t_end_s: float, rng: np.random.Generator) -> list[float]:
    """All arrival times in ``[0, t_end_s)`` by thinning (Lewis & Shedler 1979).

    Candidates come from a homogeneous process with the maximum rate; each is kept with
    probability ``rate(t) / max_rate``. Exact for a piecewise-constant rate.
    """
    lam = profile.max_rate_vph
    out: list[float] = []
    t = 0.0
    while True:
        t += next_interarrival_s(lam, rng)
        if t >= t_end_s:
            return out
        if rng.random() * lam < profile.rate_vph(t):
            out.append(t)


def arrival_process(
    env: Any,
    profile: DemandProfile,
    sample_kind: Callable[[float, np.random.Generator], VehicleKind],
    on_arrival: Callable[[Arrival], None],
    rng: np.random.Generator,
) -> Generator[Any, Any]:
    """SimPy process generating arrivals until the simulation stops (thinning)."""
    lam = profile.max_rate_vph
    while True:
        dt = next_interarrival_s(lam, rng)
        if dt == float("inf"):
            return
        yield env.timeout(dt)
        if rng.random() * lam < profile.rate_vph(env.now):
            on_arrival(Arrival(t_s=float(env.now), kind=sample_kind(env.now, rng)))
