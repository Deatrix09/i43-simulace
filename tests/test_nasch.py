"""Basic Nagel–Schreckenberg cellular automaton rules."""

import numpy as np
import pytest

from i43sim.ca import FREE_GAP, accelerate, brake_to_gap, gaps_open, move, randomize


def a(*vals: int) -> np.ndarray:
    return np.array(vals, dtype=np.int64)


def test_accelerate_caps_at_vmax() -> None:
    assert accelerate(a(0, 1, 2, 3), 3).tolist() == [1, 2, 3, 3]
    assert accelerate(a(0, 2), a(1, 5)).tolist() == [1, 3]


def test_brake_to_gap() -> None:
    assert brake_to_gap(a(3, 3, 0), a(5, 1, 0)).tolist() == [3, 1, 0]


def test_randomize_extremes() -> None:
    rng = np.random.default_rng(0)
    assert randomize(a(0, 1, 3), 0.0, rng).tolist() == [0, 1, 3]
    assert randomize(a(0, 1, 3), 1.0, rng).tolist() == [0, 0, 2]


def test_randomize_probability() -> None:
    rng = np.random.default_rng(1)
    v = np.full(200_000, 2, dtype=np.int64)
    share = float(np.mean(randomize(v, 0.2, rng) == 1))
    assert share == pytest.approx(0.2, abs=0.005)


def test_move() -> None:
    assert move(a(0, 5), a(2, 0)).tolist() == [2, 5]


def test_gaps_open_with_lengths_and_obstacles() -> None:
    # vehicles at head cells 0 (len 1), 4 (len 2 → occupies 3..4), 8 (len 1); obstacle at cell 6
    assert gaps_open(a(0, 4, 8), a(1, 2, 1), a(6)).tolist() == [2, 1, FREE_GAP]
    assert gaps_open(a(), a(), a(3)).size == 0
    with pytest.raises(RuntimeError, match="overlap"):
        gaps_open(a(3, 4), a(1, 2), a())
