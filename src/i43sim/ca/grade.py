"""Effect of the grade on heavy vehicles (layer 5).

Responsibility: a per-vehicle speed cap of heavy vehicles on the climb.

Model (podklady §7, ``vstupy.json`` → ``heavy_vehicles_on_grade.model_recommendation``):

* every vehicle of a *climb type* (rigid truck, semitrailer, bus) draws one sustainable
  climb speed when it enters the road:

  - a semitrailer is fully loaded with probability ``loaded_share`` (0.5, unverified) and
    then climbs at ``U(37, 45)`` km/h,
  - every other climb-type vehicle climbs at ``U(50, 60)`` km/h,

  which matches the power-model profiles (40 t / 330 kW semitrailer: min. 38.9 km/h, mean
  in the climbing lane 43.1 km/h; 25 t semitrailer, 18 t rigid truck, 15 t bus: 51.6–52
  km/h min., 57–59 km/h mean) and the AASHTO 120 kg/kW design truck (5–6 % grade →
  43–37 km/h steady speed),
* the cap applies while the vehicle front is inside the climb cell range (default the
  climbing lane P2 → P4, mean grade 5.5 %); elsewhere only the road limit and the legal
  cap apply. The deceleration/acceleration phases of the computed profiles are not
  modelled – NaSch changes speed by whole cells per step anyway.

Discretisation: 37–45 km/h is 1.37–1.67 cells/s with 7.5 m cells. Rounding to an integer
v_max would give 27 or 54 km/h, so by default the fractional cap ``f`` is rounded
*stochastically* in every tick: ``v_max = ⌊f⌋ + 1`` with probability ``f − ⌊f⌋``, else
``⌊f⌋``. The mean cap is then exactly ``f``. ``rounding="nearest"`` gives the deterministic
rule of :func:`i43sim.units.vmax_cells` (as for speed limits).

The NaSch random slowdown still applies on top of the cap, so the mean free speed of a
truck on the climb is about ``f − p`` cells/step (≈ 8 km/h less with 7.5 m cells and
p = 0.3, ≈ 2.7 km/h less with 2.5 m cells). Calibration is step 7.

Conversion km/h → cells/step only via :mod:`i43sim.units`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.vehicles.types import VehicleKind

#: Climb cap of vehicles that are not slowed by the grade [cells/step].
NO_CAP = math.inf

Rounding = Literal["stochastic", "nearest"]


@dataclass(frozen=True, slots=True)
class GradeParams:
    """Climb speed parameters of heavy vehicles.

    Attributes:
        climb_cells: ``[start, end)`` cell range where the climb cap applies [cells].
        climb_kinds: Vehicle types slowed by the grade.
        loaded_kinds: Types that can be fully loaded (subset of ``climb_kinds``).
        loaded_share: Probability that a ``loaded_kinds`` vehicle is fully loaded [-].
        loaded_climb_kmh: Climb speed range of fully loaded vehicles [km/h].
        other_climb_kmh: Climb speed range of the other climb-type vehicles [km/h].
        rounding: How the fractional cap becomes an integer v_max each tick.
    """

    climb_cells: tuple[int, int]
    climb_kinds: frozenset[VehicleKind]
    loaded_kinds: frozenset[VehicleKind]
    loaded_share: float
    loaded_climb_kmh: tuple[float, float]
    other_climb_kmh: tuple[float, float]
    rounding: Rounding = "stochastic"

    def __post_init__(self) -> None:
        """Validate ranges."""
        if not self.loaded_kinds <= self.climb_kinds:
            raise ValueError("loaded_kinds must be a subset of climb_kinds")
        if not 0.0 <= self.loaded_share <= 1.0:
            raise ValueError("loaded_share must be in [0, 1]")
        for lo, hi in (self.loaded_climb_kmh, self.other_climb_kmh):
            if not 0 < lo <= hi:
                raise ValueError("climb speed range must satisfy 0 < low <= high")
        if not 0 <= self.climb_cells[0] < self.climb_cells[1]:
            raise ValueError("climb_cells must be a non-empty range")


def draw_climb_speed_kmh(kind: VehicleKind, params: GradeParams, rng: np.random.Generator) -> float:
    """Draw a vehicle's sustainable climb speed [km/h]; ``inf`` for types not slowed.

    Exactly two uniform numbers are drawn for *every* vehicle (also for cars), so the
    stream position does not depend on the vehicle mix.
    """
    u_loaded, u_speed = rng.random(2)
    if kind not in params.climb_kinds:
        return NO_CAP
    loaded = kind in params.loaded_kinds and u_loaded < params.loaded_share
    lo, hi = params.loaded_climb_kmh if loaded else params.other_climb_kmh
    return float(lo + (hi - lo) * u_speed)


def climb_cap_cells(climb_speed_kmh: float, cell_length_m: float, time_step_s: float) -> float:
    """Fractional climb cap [cells/step] of a climb speed [km/h] (``inf`` stays ``inf``)."""
    if math.isinf(climb_speed_kmh):
        return NO_CAP
    return units.kmh_to_cells_per_step(climb_speed_kmh, cell_length_m, time_step_s)


def round_cap(
    cap_cells: NDArray[np.float64], rounding: Rounding, u: NDArray[np.float64]
) -> NDArray[np.int64]:
    """Integer v_max [cells/step] of finite fractional caps for this tick (min. 1).

    Args:
        cap_cells: Fractional caps [cells/step], all finite.
        rounding: ``"stochastic"`` (mean preserved) or ``"nearest"`` (half up).
        u: Uniform numbers in ``[0, 1)``, one per cap (ignored for ``"nearest"``).
    """
    if rounding == "nearest":
        out = np.floor(cap_cells + 0.5)
    else:
        base = np.floor(cap_cells)
        out = base + (u < cap_cells - base)
    return np.maximum(out, 1).astype(np.int64)


def apply_climb_cap(
    vmax: NDArray[np.int64],
    head_cell: NDArray[np.int64],
    cap_cells: NDArray[np.float64],
    params: GradeParams,
    rng: np.random.Generator,
) -> NDArray[np.bool_]:
    """Lower ``vmax`` in place for capped vehicles on the climb; return who was capped.

    One uniform number is drawn per vehicle in every call (stream position independent
    of who is on the climb).
    """
    u = rng.random(vmax.size)
    a, b = params.climb_cells
    on = (head_cell >= a) & (head_cell < b) & np.isfinite(cap_cells)
    if on.any():
        vmax[on] = np.minimum(vmax[on], round_cap(cap_cells[on], params.rounding, u[on]))
    return on
