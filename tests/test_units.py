"""Unit conversions match the table 'Převod na buňky' in podklady_I43.pdf (str. 9)."""

import math

import pytest

from i43sim import units


@pytest.mark.parametrize(
    ("v_kmh", "cell_m", "expected"),
    [(50, 7.5, 2), (90, 7.5, 3), (80, 7.5, 3), (50, 2.5, 6), (90, 2.5, 10), (80, 2.5, 9)],
)
def test_vmax_cells(v_kmh: float, cell_m: float, expected: int) -> None:
    assert units.vmax_cells(v_kmh, cell_m, 1.0) == expected


@pytest.mark.parametrize(
    ("s_m", "cell_m", "expected"),
    [
        (2489.9, 7.5, 331),
        (2530.0, 7.5, 337),
        (894.4, 7.5, 119),
        (1939.5, 7.5, 258),
        (2489.9, 2.5, 995),
        (2530.0, 2.5, 1012),
        (894.4, 2.5, 357),
        (1939.5, 2.5, 775),
    ],
)
def test_cell_index(s_m: float, cell_m: float, expected: int) -> None:
    assert units.m_to_cell_index(s_m, cell_m) == expected


def test_round_trips() -> None:
    assert math.isclose(units.ms_to_kmh(units.kmh_to_ms(50.0)), 50.0)
    assert math.isclose(units.cells_per_step_to_kmh(1, 7.5, 1.0), 27.0)
    assert units.length_m_to_n_cells(2737.5, 7.5) == 365
    assert units.length_m_to_n_cells(2737.5, 2.5) == 1095
    assert units.clock_to_s("07:30") == 27000
    assert units.clock_to_s("4:40:51") == 4 * 3600 + 40 * 60 + 51
    assert units.s_to_clock(27000) == "07:30:00"
    assert math.isclose(units.vph_to_rate_per_s(3600), 1.0)


def test_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        units.m_to_cell_index(10, 0)
    with pytest.raises(ValueError):
        units.clock_to_s("25:00")
