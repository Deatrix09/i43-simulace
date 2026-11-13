"""Nagel–Schreckenberg update rules, vectorised with NumPy.

Responsibility: one synchronous CA update of a single lane (zadání, Model):

    1. acceleration      v = min(v + 1, v_max)
    2. safe distance     v = min(v, gap to the vehicle ahead)
    3. random slowdown   with probability p: v = max(v - 1, 0)
    4. movement          x = x + v

Units: positions in cells, speeds in cells/step. Each rule is a separate pure function so it
can be unit-tested on its own; :func:`step_ring` is the closed-ring variant for layer 2
(fundamental diagram, jams "from nothing"), :func:`step_open` the open-road variant with
per-cell v_max and blocked cells (signal) for layers 3+.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class NaSchParams:
    """Parameters of the basic (homogeneous) NaSch automaton.

    Attributes:
        vmax: Maximum speed [cells/step].
        p_slowdown: Random slowdown probability [-].
    """

    vmax: int
    p_slowdown: float


def accelerate(v: IntArray, vmax: IntArray | int) -> IntArray:
    """Rule 1: ``v = min(v + 1, vmax)`` [cells/step]."""
    raise NotImplementedError


def gaps_ring(x: IntArray, length_cells: IntArray, road_cells: int) -> IntArray:
    """Free cells in front of each vehicle on a ring of ``road_cells`` cells.

    Args:
        x: Head cell of each vehicle, sorted ascending [cells].
        length_cells: Occupied cells of each vehicle [cells].
        road_cells: Ring circumference [cells].
    """
    raise NotImplementedError


def brake_to_gap(v: IntArray, gap: IntArray) -> IntArray:
    """Rule 2: ``v = min(v, gap)`` [cells/step]."""
    raise NotImplementedError


def randomize(v: IntArray, p: FloatArray | float, rng: np.random.Generator) -> IntArray:
    """Rule 3: with probability ``p`` reduce speed by one (not below 0)."""
    raise NotImplementedError


def move(x: IntArray, v: IntArray) -> IntArray:
    """Rule 4: ``x = x + v`` [cells]."""
    raise NotImplementedError


def step_ring(
    x: IntArray, v: IntArray, road_cells: int, params: NaSchParams, rng: np.random.Generator
) -> tuple[IntArray, IntArray]:
    """One NaSch update on a closed single-lane ring (all vehicles length 1 cell).

    Returns:
        New positions (mod ``road_cells``, sorted) and speeds.
    """
    raise NotImplementedError


def step_open(
    x: IntArray,
    v: IntArray,
    length_cells: IntArray,
    vmax_per_cell: IntArray,
    vmax_per_vehicle: IntArray,
    p: FloatArray,
    blocked: NDArray[np.bool_],
    rng: np.random.Generator,
) -> tuple[IntArray, IntArray]:
    """One NaSch update of a single open lane.

    Args:
        x: Head cell of each vehicle, sorted ascending [cells].
        v: Speeds [cells/step].
        length_cells: Occupied cells per vehicle [cells].
        vmax_per_cell: Speed limit map of the lane [cells/step].
        vmax_per_vehicle: Vehicle cap (legal limit, grade) [cells/step].
        p: Slowdown probability per vehicle [-].
        blocked: Cells that act as an obstacle (red signal, lane end) [bool per cell].
        rng: Random generator of this run.

    Returns:
        New positions (may exceed the road end – the caller removes exited vehicles)
        and speeds.
    """
    raise NotImplementedError
