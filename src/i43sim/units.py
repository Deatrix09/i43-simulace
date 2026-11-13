"""Unit conversions – the *only* place where physical units are converted.

Responsibility: metres ↔ cells, km/h ↔ m/s ↔ cells per time step, clock time ↔ seconds,
veh/h ↔ veh/s. Every other module works either in SI units (m, s, m/s) or in model units
(cells, time steps, cells/step) and calls these helpers to cross the boundary.

Conventions (podklady_I43.pdf §9 "Převod na buňky"):
    * cell index of position s:  ``floor(s / cell_length_m)``
    * v_max in cells/step:        ``round_half_up(v / (cell_length_m / time_step_s))``
      (50 km/h @ 7.5 m → 1.85 → 2; 90 km/h @ 7.5 m → 3.33 → 3; 80 km/h @ 2.5 m → 8.9 → 9)

These are pure, side-effect-free helpers; they contain no simulation logic.
"""

from __future__ import annotations

import math

#: Seconds in one hour [s].
SECONDS_PER_HOUR = 3600.0
#: Metres per second in one km/h [(m/s)/(km/h)].
MS_PER_KMH = 1000.0 / SECONDS_PER_HOUR


def kmh_to_ms(v_kmh: float) -> float:
    """Convert speed from km/h to m/s."""
    return v_kmh * MS_PER_KMH


def ms_to_kmh(v_ms: float) -> float:
    """Convert speed from m/s to km/h."""
    return v_ms / MS_PER_KMH


def m_to_cell_index(s_m: float, cell_length_m: float) -> int:
    """Index of the cell containing position ``s_m`` [m] (``floor(s / cell)``)."""
    _check_positive(cell_length_m, "cell_length_m")
    # small epsilon: s exactly on a boundary given with 0.1 m precision
    return math.floor(s_m / cell_length_m + 1e-9)


def cell_index_to_m(cell: int, cell_length_m: float) -> float:
    """Position [m] of the upstream edge of cell ``cell``."""
    _check_positive(cell_length_m, "cell_length_m")
    return cell * cell_length_m


def length_m_to_n_cells(length_m: float, cell_length_m: float) -> int:
    """Number of whole cells covering ``length_m`` [m] (rounded up)."""
    _check_positive(cell_length_m, "cell_length_m")
    return math.ceil(length_m / cell_length_m - 1e-9)


def kmh_to_cells_per_step(v_kmh: float, cell_length_m: float, time_step_s: float) -> float:
    """Exact (non-integer) speed in cells per time step for a speed in km/h."""
    _check_positive(cell_length_m, "cell_length_m")
    _check_positive(time_step_s, "time_step_s")
    return kmh_to_ms(v_kmh) * time_step_s / cell_length_m


def vmax_cells(v_kmh: float, cell_length_m: float, time_step_s: float) -> int:
    """Integer v_max [cells/step] for a speed limit [km/h], rounded half up (min. 1)."""
    exact = kmh_to_cells_per_step(v_kmh, cell_length_m, time_step_s)
    return max(1, math.floor(exact + 0.5))


def cells_per_step_to_kmh(v_cells: float, cell_length_m: float, time_step_s: float) -> float:
    """Convert a speed in cells per time step back to km/h."""
    _check_positive(cell_length_m, "cell_length_m")
    _check_positive(time_step_s, "time_step_s")
    return ms_to_kmh(v_cells * cell_length_m / time_step_s)


def cells_per_step_to_ms(v_cells: float, cell_length_m: float, time_step_s: float) -> float:
    """Convert a speed in cells per time step to m/s."""
    _check_positive(cell_length_m, "cell_length_m")
    _check_positive(time_step_s, "time_step_s")
    return v_cells * cell_length_m / time_step_s


def vph_to_rate_per_s(q_vph: float) -> float:
    """Convert an intensity in vehicles/hour to a Poisson rate in vehicles/second."""
    return q_vph / SECONDS_PER_HOUR


def flow_per_step_to_vph(q_per_step: float, time_step_s: float) -> float:
    """Convert a flow in vehicles per time step to vehicles per hour."""
    _check_positive(time_step_s, "time_step_s")
    return q_per_step * SECONDS_PER_HOUR / time_step_s


def density_per_cell_to_veh_per_km(rho_per_cell: float, cell_length_m: float) -> float:
    """Convert a density in vehicles per cell to vehicles per km."""
    _check_positive(cell_length_m, "cell_length_m")
    return rho_per_cell * 1000.0 / cell_length_m


def density_to_veh_per_km(occupied_cells: int, n_cells: int, cell_length_m: float) -> float:
    """Convert occupancy (occupied/total cells) to density [veh/km] (1 vehicle = 1 cell)."""
    _check_positive(cell_length_m, "cell_length_m")
    if n_cells <= 0:
        raise ValueError("n_cells must be positive")
    return occupied_cells / (n_cells * cell_length_m / 1000.0)


def clock_to_s(clock: str) -> int:
    """Convert ``"HH:MM"`` or ``"H:MM:SS"`` to seconds after midnight."""
    parts = [int(p) for p in clock.split(":")]
    if len(parts) == 2:
        h, m = parts
        sec = 0
    elif len(parts) == 3:
        h, m, sec = parts
    else:
        raise ValueError(f"invalid clock time {clock!r}")
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= sec < 60):
        raise ValueError(f"invalid clock time {clock!r}")
    return h * 3600 + m * 60 + sec


def s_to_clock(t_s: float) -> str:
    """Convert seconds after midnight to ``"HH:MM:SS"``."""
    total = round(t_s)
    h, rem = divmod(total, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"


def _check_positive(value: float, name: str) -> None:
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
