"""Převody fyzikálních ↔ modelových jednotek (metry, km/h, s ↔ buňky, buňky/krok)."""

from __future__ import annotations

import math

SECONDS_PER_HOUR = 3600.0
MS_PER_KMH = 1000.0 / SECONDS_PER_HOUR


def _check_positive(value: float, name: str) -> None:
    """Ověří, že fyzikální parametr ``name`` je kladný."""
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")


def kmh_to_ms(v_kmh: float) -> float:
    """Převede rychlost z km/h na m/s."""
    return v_kmh * MS_PER_KMH


def ms_to_kmh(v_ms: float) -> float:
    """Převede rychlost z m/s na km/h."""
    return v_ms / MS_PER_KMH


def m_to_cell_index(s_m: float, cell_length_m: float) -> int:
    """Index buňky obsahující staničení ``s_m`` [m] (``floor(s / cell)``)."""
    _check_positive(cell_length_m, "cell_length_m")
    return math.floor(s_m / cell_length_m + 1e-9)


def length_m_to_n_cells(length_m: float, cell_length_m: float) -> int:
    """Počet celých buněk pokrývajících ``length_m`` [m] (zaokrouhleno nahoru)."""
    _check_positive(cell_length_m, "cell_length_m")
    return math.ceil(length_m / cell_length_m - 1e-9)


def kmh_to_cells_per_step(v_kmh: float, cell_length_m: float, time_step_s: float) -> float:
    """Přesná (neceločíselná) rychlost v buňkách za krok pro ``v_kmh`` [km/h]."""
    _check_positive(cell_length_m, "cell_length_m")
    _check_positive(time_step_s, "time_step_s")
    return kmh_to_ms(v_kmh) * time_step_s / cell_length_m


def vmax_cells(v_kmh: float, cell_length_m: float, time_step_s: float) -> int:
    """Celočíselné v_max [buňky/krok] pro limit [km/h], zaokrouhleno od půl nahoru (min. 1)."""
    return max(1, math.floor(kmh_to_cells_per_step(v_kmh, cell_length_m, time_step_s) + 0.5))


def cells_per_step_to_kmh(v_cells: float, cell_length_m: float, time_step_s: float) -> float:
    """Převede rychlost v buňkách za časový krok na km/h."""
    _check_positive(cell_length_m, "cell_length_m")
    _check_positive(time_step_s, "time_step_s")
    return ms_to_kmh(v_cells * cell_length_m / time_step_s)


def vph_to_rate_per_s(q_vph: float) -> float:
    """Převede intenzitu v voz/h na Poissonovu intenzitu v voz/s."""
    return q_vph / SECONDS_PER_HOUR


def flow_per_step_to_vph(q_per_step: float, time_step_s: float) -> float:
    """Převede intenzitu v voz/krok na voz/h."""
    _check_positive(time_step_s, "time_step_s")
    return q_per_step * SECONDS_PER_HOUR / time_step_s


def clock_to_s(clock: str) -> int:
    """Převede čas ``"HH:MM"`` nebo ``"H:MM:SS"`` na sekundy od půlnoci."""
    parts = [int(p) for p in clock.split(":")]
    if len(parts) == 2:
        h, m, sec = parts[0], parts[1], 0
    elif len(parts) == 3:
        h, m, sec = parts
    else:
        raise ValueError(f"invalid clock time {clock!r}")
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= sec < 60):
        raise ValueError(f"invalid clock time {clock!r}")
    return h * 3600 + m * 60 + sec


def s_to_clock(t_s: float) -> str:
    """Převede sekundy od půlnoci na řetězec ``"HH:MM:SS"``."""
    total = round(t_s)
    h, rem = divmod(total, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"
