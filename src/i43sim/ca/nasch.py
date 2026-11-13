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

Conventions:
    * ``x`` is the cell of the vehicle *front* (head cell); a vehicle of length ``L`` cells
      occupies ``x - L + 1 … x``.
    * Arrays of vehicles are sorted by ``x`` ascending (upstream → downstream), so the
      leader of vehicle ``i`` is ``i + 1`` (on a ring the last vehicle follows the first).
    * All updates are parallel: every vehicle sees the state of the previous step.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from numpy.typing import NDArray

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]

InitMode = Literal["random", "uniform", "jam"]


@dataclass(frozen=True, slots=True)
class NaSchParams:
    """Parameters of the basic (homogeneous) NaSch automaton.

    Attributes:
        vmax: Maximum speed [cells/step].
        p_slowdown: Random slowdown probability [-].
    """

    vmax: int
    p_slowdown: float

    def __post_init__(self) -> None:
        if self.vmax < 1:
            raise ValueError("vmax must be >= 1 cell/step")
        if not 0.0 <= self.p_slowdown <= 1.0:
            raise ValueError("p_slowdown must be in [0, 1]")


# ------------------------------------------------------------------------------- rules


def accelerate(v: IntArray, vmax: IntArray | int) -> IntArray:
    """Rule 1: ``v = min(v + 1, vmax)`` [cells/step]."""
    return np.minimum(v + 1, vmax)


def gaps_ring(x: IntArray, length_cells: IntArray, road_cells: int) -> IntArray:
    """Free cells in front of each vehicle on a ring of ``road_cells`` cells.

    The gap of vehicle ``i`` is the number of empty cells between its front and the rear
    of its leader: ``(x[i+1] - L[i+1] - x[i]) mod road_cells``. A single vehicle on the
    ring sees its own rear: gap = ``road_cells - L``.

    Args:
        x: Head cell of each vehicle, sorted ascending [cells].
        length_cells: Occupied cells of each vehicle [cells].
        road_cells: Ring circumference [cells].
    """
    if x.size == 0:
        return np.empty(0, dtype=np.int64)
    leader_x = np.roll(x, -1)
    leader_len = np.roll(length_cells, -1)
    # for a single vehicle np.roll returns itself → (−L) mod R = R − L, as required
    gap: IntArray = np.mod(leader_x - leader_len - x, road_cells).astype(np.int64)
    return gap


def brake_to_gap(v: IntArray, gap: IntArray) -> IntArray:
    """Rule 2: ``v = min(v, gap)`` [cells/step]."""
    return np.minimum(v, gap)


def randomize(v: IntArray, p: FloatArray | float, rng: np.random.Generator) -> IntArray:
    """Rule 3: with probability ``p`` reduce speed by one (not below 0).

    Exactly ``v.size`` uniform numbers are drawn per call, so the random stream advances
    identically regardless of the current speeds (reproducibility).
    """
    slow = rng.random(v.size) < p
    return np.where(slow, np.maximum(v - 1, 0), v)


def move(x: IntArray, v: IntArray) -> IntArray:
    """Rule 4: ``x = x + v`` [cells]."""
    return x + v


# --------------------------------------------------------------------------------- ring


def init_ring(
    n_vehicles: int,
    road_cells: int,
    rng: np.random.Generator,
    mode: InitMode = "random",
    v0: int = 0,
) -> tuple[IntArray, IntArray]:
    """Initial positions and speeds of ``n_vehicles`` one-cell vehicles on a ring.

    Args:
        n_vehicles: Number of vehicles (≤ ``road_cells``).
        road_cells: Ring circumference [cells].
        rng: Random generator (used by ``mode="random"``).
        mode: ``random`` – distinct cells drawn uniformly; ``uniform`` – evenly spaced;
            ``jam`` – one compact megajam starting at cell 0.
        v0: Initial speed of all vehicles [cells/step].

    Returns:
        Sorted head cells and speeds.
    """
    if not 0 <= n_vehicles <= road_cells:
        raise ValueError("need 0 <= n_vehicles <= road_cells")
    if mode == "random":
        x = np.sort(rng.choice(road_cells, size=n_vehicles, replace=False))
    elif mode == "uniform":
        x = np.floor(np.arange(n_vehicles) * road_cells / max(n_vehicles, 1))
    elif mode == "jam":
        x = np.arange(n_vehicles)
    else:  # pragma: no cover - guarded by the Literal type
        raise ValueError(f"unknown init mode {mode!r}")
    return x.astype(np.int64), np.full(n_vehicles, v0, dtype=np.int64)


def step_ring(
    x: IntArray, v: IntArray, road_cells: int, params: NaSchParams, rng: np.random.Generator
) -> tuple[IntArray, IntArray, IntArray]:
    """One NaSch update on a closed single-lane ring (all vehicles 1 cell long).

    Args:
        x: Head cells, sorted ascending, in ``0 … road_cells-1`` [cells].
        v: Speeds [cells/step].
        road_cells: Ring circumference [cells].
        params: v_max and slowdown probability.
        rng: Random generator of this run.

    Returns:
        ``(x_new, v_new, order)``: positions wrapped to the ring and sorted ascending,
        matching speeds, and the permutation ``order`` such that vehicle ``order[j]`` of
        the input is vehicle ``j`` of the output (apply it to ids to track vehicles).
    """
    ones = np.ones_like(x)
    v = accelerate(v, params.vmax)
    v = brake_to_gap(v, gaps_ring(x, ones, road_cells))
    v = randomize(v, params.p_slowdown, rng)
    x_new = np.mod(move(x, v), road_cells)
    # No overtaking ⇒ the cyclic order is kept; sorting is only a rotation.
    order = np.argsort(x_new, kind="stable")
    return x_new[order], v[order], order


@dataclass
class RingHistory:
    """Recorded evolution of a ring simulation (constant number of vehicles).

    Attributes:
        road_cells: Ring circumference [cells].
        x: Head cells, shape ``(steps, n)``, rows sorted by vehicle id [cells].
        v: Speeds, shape ``(steps, n)`` [cells/step].
    """

    road_cells: int
    x: IntArray = field(repr=False)
    v: IntArray = field(repr=False)

    @property
    def n_steps(self) -> int:
        """Number of recorded steps."""
        return int(self.x.shape[0])

    @property
    def n_vehicles(self) -> int:
        """Number of vehicles on the ring."""
        return int(self.x.shape[1])

    @property
    def density(self) -> float:
        """Density [vehicles per cell]."""
        return self.n_vehicles / self.road_cells

    def flow_per_step(self) -> FloatArray:
        """Global flow in each step: ``Σ v / road_cells`` [vehicles per step]."""
        return self.v.sum(axis=1) / self.road_cells

    def speed_grid(self) -> NDArray[np.int8]:
        """Space-time speed grid ``(steps, cells)``: speed in occupied cells, -1 empty."""
        grid = np.full((self.n_steps, self.road_cells), -1, dtype=np.int8)
        rows = np.repeat(np.arange(self.n_steps), self.n_vehicles)
        grid[rows, self.x.ravel()] = self.v.ravel().astype(np.int8)
        return grid


def simulate_ring(
    x0: IntArray,
    v0: IntArray,
    road_cells: int,
    params: NaSchParams,
    steps: int,
    rng: np.random.Generator,
    record_from: int = 0,
) -> RingHistory:
    """Run ``steps`` updates on a ring and record the state after each one.

    Args:
        x0: Initial head cells (sorted) [cells].
        v0: Initial speeds [cells/step].
        road_cells: Ring circumference [cells].
        params: NaSch parameters.
        steps: Number of updates.
        rng: Random generator.
        record_from: First step to record (earlier steps are a warm-up) [-].

    Returns:
        History with vehicles in a fixed (id) order.
    """
    if not 0 <= record_from <= steps:
        raise ValueError("need 0 <= record_from <= steps")
    n = x0.size
    ids = np.arange(n)
    x, v = x0.astype(np.int64), v0.astype(np.int64)
    n_rec = steps - record_from
    xs = np.empty((n_rec, n), dtype=np.int64)
    vs = np.empty((n_rec, n), dtype=np.int64)
    for k in range(steps):
        x, v, order = step_ring(x, v, road_cells, params, rng)
        ids = ids[order]
        if k >= record_from:
            r = k - record_from
            xs[r, ids] = x
            vs[r, ids] = v
    return RingHistory(road_cells=road_cells, x=xs, v=vs)


def mean_flow_ring(
    n_vehicles: int,
    road_cells: int,
    params: NaSchParams,
    steps: int,
    warmup_steps: int,
    rng: np.random.Generator,
    init: InitMode = "random",
) -> float:
    """Time-averaged global flow [vehicles per step] on a ring after a warm-up.

    Memory-light variant of :func:`simulate_ring` for fundamental-diagram sweeps.
    """
    if n_vehicles == 0:
        return 0.0
    x, v = init_ring(n_vehicles, road_cells, rng, mode=init)
    total = 0
    for k in range(warmup_steps + steps):
        x, v, _ = step_ring(x, v, road_cells, params, rng)
        if k >= warmup_steps:
            total += int(v.sum())
    return total / (steps * road_cells)


def deterministic_flow(density: FloatArray, vmax: int) -> FloatArray:
    """Analytic flow of NaSch with ``p = 0``: ``q = min(ρ·vmax, 1 − ρ)`` [veh/step]."""
    return np.minimum(density * vmax, 1.0 - density)


def exact_flow_vmax1(density: FloatArray, p_slowdown: float) -> FloatArray:
    """Exact flow of NaSch with ``vmax = 1`` (parallel update), [veh/step].

    ``q = ½ [1 − sqrt(1 − 4 (1 − p) ρ (1 − ρ))]`` (Schadschneider & Schreckenberg 1993).
    """
    return 0.5 * (1.0 - np.sqrt(1.0 - 4.0 * (1.0 - p_slowdown) * density * (1.0 - density)))


# --------------------------------------------------------------------------------- open


#: Gap of the first vehicle when nothing is ahead (open road end) [cells].
FREE_GAP = 1_000_000


def gaps_open(x: IntArray, length_cells: IntArray, blocked_cells: IntArray) -> IntArray:
    """Free cells in front of each vehicle on an open lane.

    The gap is limited by the rear of the leader (``x[i+1] - L[i+1] - x[i]``) and by the
    next blocked cell downstream (``b - x[i] - 1``); the most downstream vehicle with no
    obstacle ahead gets :data:`FREE_GAP` (it simply leaves the road).

    Args:
        x: Head cells, sorted ascending [cells].
        length_cells: Occupied cells per vehicle [cells].
        blocked_cells: Sorted indices of cells acting as obstacles [cells].
    """
    n = x.size
    gap = np.full(n, FREE_GAP, dtype=np.int64)
    if n == 0:
        return gap
    if n > 1:
        gap[:-1] = x[1:] - length_cells[1:] - x[:-1]
    if blocked_cells.size:
        idx = np.searchsorted(blocked_cells, x, side="right")
        has = idx < blocked_cells.size
        to_block = blocked_cells[np.minimum(idx, blocked_cells.size - 1)] - x - 1
        gap = np.where(has, np.minimum(gap, to_block), gap)
    if np.any(gap < 0):
        raise RuntimeError("overlapping vehicles detected (negative gap)")
    return gap


def step_open(
    x: IntArray,
    v: IntArray,
    length_cells: IntArray,
    vmax: IntArray,
    p: FloatArray,
    blocked_cells: IntArray,
    rng: np.random.Generator,
) -> tuple[IntArray, IntArray]:
    """One NaSch update of a single open lane (layer 3).

    Args:
        x: Head cell of each vehicle, sorted ascending [cells].
        v: Speeds [cells/step].
        length_cells: Occupied cells per vehicle [cells].
        vmax: v_max of each vehicle at its head cell – road limit, legal cap and (later)
            grade combined by the caller [cells/step].
        p: Slowdown probability per vehicle [-].
        blocked_cells: Sorted indices of cells acting as obstacles (red signal, lane end)
            [cells].
        rng: Random generator of this run.

    Returns:
        New positions (may exceed the road end – the caller removes exited vehicles)
        and speeds.
    """
    v = accelerate(v, vmax)
    v = brake_to_gap(v, gaps_open(x, length_cells, blocked_cells))
    v = randomize(v, p, rng)
    return move(x, v), v
