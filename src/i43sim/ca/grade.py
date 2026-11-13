"""Effect of the grade on heavy vehicles.

Responsibility: per-vehicle, per-cell speed cap of heavy vehicles on the climb
(podklady §7): fully loaded semitrailers 37–45 km/h, other heavy vehicles 50–60 km/h,
share of fully loaded semitrailers 0.5 (unverified). With 7.5 m cells this gives v_max
1–2 cells/s; the fine 2.5 m grid gives 4–5 cells/s.

The computed speed profiles in ``vstupy.json`` (``heavy_vehicles_on_grade``) serve as
reference for tests and calibration. Conversion km/h → cells/step only via
:mod:`i43sim.units`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from i43sim.vehicles.types import VehicleKind


@dataclass(frozen=True, slots=True)
class GradeParams:
    """Climb speed parameters of heavy vehicles.

    Attributes:
        loaded_semitrailer_climb_kmh: Speed range of loaded semitrailers on the climb [km/h].
        other_heavy_climb_kmh: Speed range of other heavy vehicles on the climb [km/h].
        loaded_semitrailer_share: Share of fully loaded semitrailers [-].
        climb_cells: ``(start, end)`` cell range where the climb cap applies [cells].
    """

    loaded_semitrailer_climb_kmh: tuple[float, float]
    other_heavy_climb_kmh: tuple[float, float]
    loaded_semitrailer_share: float
    climb_cells: tuple[int, int]


def draw_climb_speed_kmh(
    kind: VehicleKind, params: GradeParams, rng: np.random.Generator
) -> float | None:
    """Draw a vehicle's sustainable climb speed [km/h]; ``None`` for non-heavy types."""
    raise NotImplementedError


def climb_vmax_map(
    climb_speed_kmh: float,
    grade_pct: NDArray[np.float64],
    params: GradeParams,
    cell_length_m: float,
    time_step_s: float,
) -> NDArray[np.int64]:
    """Per-cell speed cap [cells/step] for a vehicle with the given climb speed."""
    raise NotImplementedError
