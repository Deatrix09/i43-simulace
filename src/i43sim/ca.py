"""Cellular automaton rules: Nagel–Schreckenberg, two-lane changes/zip, and grade cap."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.vehicles import Fleet, VehicleKind

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]

InitMode = Literal["random", "uniform", "jam"]
FREE_GAP = 1_000_000
RIGHT, LEFT = 0, 1
NO_CAP = math.inf
Rounding = Literal["stochastic", "nearest"]


# ========================================================================= Nagel–Schreckenberg


@dataclass(frozen=True, slots=True)
class NaSchParams:
    """Parameters of the homogeneous NaSch automaton (ring)."""

    vmax: int
    p_slowdown: float

    def __post_init__(self) -> None:
        if self.vmax < 1:
            raise ValueError("vmax must be >= 1 cell/step")
        if not 0.0 <= self.p_slowdown <= 1.0:
            raise ValueError("p_slowdown must be in [0, 1]")


def accelerate(v: IntArray, vmax: IntArray | int) -> IntArray:
    """Rule 1: ``v = min(v + 1, vmax)`` [cells/step]."""
    return np.minimum(v + 1, vmax)


def gaps_ring(x: IntArray, length_cells: IntArray, road_cells: int) -> IntArray:
    """Free cells in front of each vehicle on a closed ring."""
    if x.size == 0:
        return np.empty(0, dtype=np.int64)
    leader_x = np.roll(x, -1)
    leader_len = np.roll(length_cells, -1)
    gap: IntArray = np.mod(leader_x - leader_len - x, road_cells).astype(np.int64)
    return gap


def brake_to_gap(v: IntArray, gap: IntArray) -> IntArray:
    """Rule 2: ``v = min(v, gap)`` [cells/step]."""
    return np.minimum(v, gap)


def randomize(v: IntArray, p: FloatArray | float, rng: np.random.Generator) -> IntArray:
    """Rule 3: reduce speed by 1 with probability ``p`` (always draws ``v.size`` uniforms)."""
    slow = rng.random(v.size) < p
    return np.where(slow, np.maximum(v - 1, 0), v)


def move(x: IntArray, v: IntArray) -> IntArray:
    """Rule 4: ``x = x + v`` [cells]."""
    return x + v


def init_ring(
    n_vehicles: int,
    road_cells: int,
    rng: np.random.Generator,
    mode: InitMode = "random",
    v0: int = 0,
) -> tuple[IntArray, IntArray]:
    """Initial head cells and speeds of one-cell vehicles on a closed ring."""
    if not 0 <= n_vehicles <= road_cells:
        raise ValueError("need 0 <= n_vehicles <= road_cells")
    if mode == "random":
        x = np.sort(rng.choice(road_cells, size=n_vehicles, replace=False))
    elif mode == "uniform":
        x = np.floor(np.arange(n_vehicles) * road_cells / max(n_vehicles, 1))
    elif mode == "jam":
        x = np.arange(n_vehicles)
    else:  # pragma: no cover
        raise ValueError(f"unknown init mode {mode!r}")
    return x.astype(np.int64), np.full(n_vehicles, v0, dtype=np.int64)


def step_ring(
    x: IntArray, v: IntArray, road_cells: int, params: NaSchParams, rng: np.random.Generator
) -> tuple[IntArray, IntArray, IntArray]:
    """One synchronous NaSch update on a closed single-lane ring."""
    ones = np.ones_like(x)
    v = accelerate(v, params.vmax)
    v = brake_to_gap(v, gaps_ring(x, ones, road_cells))
    v = randomize(v, params.p_slowdown, rng)
    x_new = np.mod(move(x, v), road_cells)
    order = np.argsort(x_new, kind="stable")
    return x_new[order], v[order], order


@dataclass
class RingHistory:
    """Recorded evolution of a closed-ring simulation."""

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
        """Density [veh/cell]."""
        return self.n_vehicles / self.road_cells

    def flow_per_step(self) -> FloatArray:
        """Global flow per step: ``Σ v / road_cells`` [veh/step]."""
        return self.v.sum(axis=1) / self.road_cells

    def speed_grid(self) -> NDArray[np.int8]:
        """Space-time speed grid ``(steps, cells)`` (-1 = empty)."""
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
    """Run ``steps`` ring updates and record states from ``record_from``."""
    if not 0 <= record_from <= steps:
        raise ValueError("need 0 <= record_from <= steps")
    n = x0.size
    ids = np.arange(n)
    x, v = x0.astype(np.int64), v0.astype(np.int64)
    xs = np.empty((steps - record_from, n), dtype=np.int64)
    vs = np.empty((steps - record_from, n), dtype=np.int64)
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
    """Time-averaged flow [veh/step] on a ring after warm-up."""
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
    """Analytic NaSch flow for ``p = 0``: ``min(ρ·vmax, 1 − ρ)`` [veh/step]."""
    return np.minimum(density * vmax, 1.0 - density)


def exact_flow_vmax1(density: FloatArray, p_slowdown: float) -> FloatArray:
    """Exact NaSch flow for ``vmax = 1`` [veh/step]."""
    return 0.5 * (1.0 - np.sqrt(1.0 - 4.0 * (1.0 - p_slowdown) * density * (1.0 - density)))


def gaps_open(x: IntArray, length_cells: IntArray, blocked_cells: IntArray) -> IntArray:
    """Free cells ahead of each vehicle on an open lane, bounded by leaders and obstacles."""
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
    """One synchronous NaSch update of a single open lane."""
    v = accelerate(v, vmax)
    v = brake_to_gap(v, gaps_open(x, length_cells, blocked_cells))
    v = randomize(v, p, rng)
    return move(x, v), v


# ========================================================================= two lanes & merge


class MergeStrategy(StrEnum):
    """Driver behaviour at the end of the climbing lane."""

    ZIP = "zip"
    EARLY = "early"


@dataclass(frozen=True, slots=True)
class LaneChangeParams:
    """Lane-change rule parameters (Rickert et al. 1996)."""

    rule_set: Literal["asymmetric", "symmetric"]
    lookahead_extra_cells: int
    p_change: float
    trucks_keep_right: bool


@dataclass(frozen=True, slots=True)
class MergeParams:
    """Geometry of the climbing lane and merge zone in cells."""

    strategy: MergeStrategy
    lane_start_cell: int
    lane_end_cell: int
    mandatory_from_cell: int
    no_entry_from_cell: int
    cut_in_from_cell: int = -1

    def __post_init__(self) -> None:
        if not (
            0
            <= self.lane_start_cell
            <= min(self.mandatory_from_cell, self.no_entry_from_cell)
            <= self.lane_end_cell
        ):
            raise ValueError(f"inconsistent merge geometry {self}")

    @classmethod
    def build(
        cls,
        strategy: MergeStrategy,
        lane_start_cell: int,
        lane_end_cell: int,
        zip_zone_cells: int,
        early_merge_cells: int | None,
        cut_in_cells: int = 0,
        zip_merge_cells: int | None = None,
    ) -> MergeParams:
        """Compute mandatory / no-entry / cut-in cell thresholds from strategy."""
        if strategy is MergeStrategy.EARLY:
            if early_merge_cells is None:
                raise ValueError("early merge needs merge.early_merge_distance_m")
            start = max(lane_start_cell, lane_end_cell - early_merge_cells)
            no_entry = start
        else:
            no_entry = max(lane_start_cell, lane_end_cell - zip_zone_cells)
            merge_cells = zip_zone_cells if zip_merge_cells is None else zip_merge_cells
            start = max(no_entry, lane_end_cell - merge_cells)
        cut = max(lane_start_cell, no_entry - max(0, cut_in_cells))
        return cls(strategy, lane_start_cell, lane_end_cell, start, no_entry, cut)

    @property
    def cut_in_start(self) -> int:
        """First cell where cut-in drivers force their way right."""
        return self.mandatory_from_cell if self.cut_in_from_cell < 0 else self.cut_in_from_cell


@dataclass(frozen=True, slots=True)
class OtherLaneGaps:
    """Gaps towards the other lane (−1 = side-by-side overlap)."""

    ahead: IntArray
    back: IntArray
    v_back: IntArray
    back_idx: IntArray


def other_lane_gaps(
    x: IntArray,
    length: IntArray,
    x_o: IntArray,
    length_o: IntArray,
    v_o: IntArray,
    obstacle_cell: int | None = None,
) -> OtherLaneGaps:
    """Gaps of vehicles ``(x, length)`` towards sorted other-lane vehicles ``(x_o, length_o)``."""
    rear = x - length + 1
    if x_o.size == 0:
        ahead = np.full(x.size, FREE_GAP, dtype=np.int64)
        if obstacle_cell is not None:
            ahead = np.minimum(ahead, obstacle_cell - x - 1)
        return OtherLaneGaps(
            ahead.astype(np.int64),
            np.full(x.size, FREE_GAP, dtype=np.int64),
            np.zeros(x.size, dtype=np.int64),
            np.full(x.size, -1, dtype=np.int64),
        )
    rear_o = x_o - length_o + 1
    lead = np.searchsorted(rear_o, x, side="right")
    foll = np.searchsorted(x_o, rear, side="left") - 1
    n_o = x_o.size
    ahead = np.where(lead < n_o, rear_o[np.minimum(lead, n_o - 1)] - x - 1, FREE_GAP)
    if obstacle_cell is not None:
        ahead = np.minimum(ahead, obstacle_cell - x - 1)
    back = np.where(foll >= 0, rear - x_o[np.maximum(foll, 0)] - 1, FREE_GAP)
    v_back = np.where(foll >= 0, v_o[np.maximum(foll, 0)], 0)
    overlap = lead != foll + 1
    return OtherLaneGaps(
        np.where(overlap, -1, ahead).astype(np.int64),
        np.where(overlap, -1, back).astype(np.int64),
        v_back.astype(np.int64),
        np.where(foll >= 0, foll, -1).astype(np.int64),
    )


def _own_gaps(x: IntArray, length: IntArray, obstacle_cell: int | None) -> IntArray:
    gap = np.full(x.size, FREE_GAP, dtype=np.int64)
    if x.size > 1:
        gap[:-1] = x[1:] - length[1:] - x[:-1]
    if obstacle_cell is not None:
        gap = np.minimum(gap, obstacle_cell - x - 1)
    return gap


@dataclass(frozen=True, slots=True)
class LaneChangeStats:
    """Lane changes performed in one sub-step."""

    to_left: int
    to_right: int
    mandatory: int
    cut_ins: int = 0


def entry_lane(
    fleet: Fleet, i: int, lane_start_cell: int, prefer_right: bool
) -> tuple[int, int | None]:
    """Choose lane at P2 for single-lane head ``i`` and return ``(lane, blocking_cell)``."""
    x, length, lane = fleet.head_cell, fleet.length_cells, fleet.lane
    rear = x - length + 1
    ahead = x > x[i]
    straddle = ahead & (rear < lane_start_cell)

    def leader_rear(target: int) -> int | None:
        r = rear[ahead & ((lane == target) | straddle)]
        return int(r.min()) if r.size else None

    def fits(block: int | None) -> bool:
        return block is None or block - lane_start_cell >= int(length[i])

    want, other = (RIGHT, LEFT) if prefer_right else (LEFT, RIGHT)
    b_want, b_other = leader_rear(want), leader_rear(other)
    if fits(b_want):
        return want, b_want
    if fits(b_other):
        return other, b_other
    return want, lane_start_cell if b_want is None else min(b_want, lane_start_cell)


def lane_change_step(
    fleet: Fleet,
    vmax_lookback: IntArray,
    heavy: BoolArray,
    params: LaneChangeParams,
    merge: MergeParams,
    rng: np.random.Generator,
    cut_in: BoolArray | None = None,
    left_heavy: BoolArray | None = None,
    admits: BoolArray | None = None,
    keep_right: BoolArray | None = None,
) -> LaneChangeStats:
    """Apply one two-pass lane-change sub-step (L→R then R→L) to ``fleet`` in place."""
    n = fleet.size
    u_right = rng.random(n)
    u_left = rng.random(n)
    if n == 0:
        return LaneChangeStats(0, 0, 0)
    end = merge.lane_end_cell
    x, length, v, lane = fleet.head_cell, fleet.length_cells, fleet.speed, fleet.lane
    vmax_back = vmax_lookback[np.clip(x - length + 1, 0, vmax_lookback.size - 1)]
    extra = params.lookahead_extra_cells
    no = np.zeros(n, dtype=bool)
    cut = no if cut_in is None else cut_in
    stay_left = no if left_heavy is None else left_heavy

    # Pass 1: left → right (voluntary keep-right, cut-ins, mandatory merges)
    left = np.flatnonzero(lane == LEFT)
    right = np.flatnonzero(lane == RIGHT)
    to_right = np.zeros(n, dtype=bool)
    mandatory = np.zeros(n, dtype=bool)
    cut_ins = np.zeros(n, dtype=bool)
    if left.size:
        g = other_lane_gaps(x[left], length[left], x[right], length[right], v[right])
        own = _own_gaps(x[left], length[left], end)
        must = x[left] >= merge.mandatory_from_cell
        early_cut = cut[left] & ~must & (x[left] >= merge.cut_in_start)
        safe = (g.ahead > v[left] + extra) & (g.back > vmax_back[left])
        blocked_own = own < v[left] + extra
        incentive = (
            np.ones(left.size, dtype=bool) if params.rule_set == "asymmetric" else blocked_own
        )
        if keep_right is not None:
            incentive &= keep_right[left] | blocked_own
        whole = x[left] - length[left] + 1 >= merge.lane_start_cell
        foll = g.back_idx
        entering = np.zeros(left.size, dtype=bool)
        has_f = foll >= 0
        r_idx = right[foll[has_f]]
        entering[has_f] = x[r_idx] - length[r_idx] + 1 < merge.lane_start_cell
        voluntary = (
            incentive & safe & whole & ~entering & (u_right[left] < params.p_change)
            & ~stay_left[left]
        )  # fmt: skip
        squeeze = (g.ahead >= 0) & (g.back >= g.v_back)
        if admits is not None:
            ok = np.ones(left.size, dtype=bool)
            ok[has_f] = admits[r_idx]
            free = (g.ahead >= 0) & (g.back > g.v_back + extra)
            squeeze = free | (squeeze & ok)
        forced = (must | early_cut) & squeeze
        to_right[left] = voluntary | forced
        mandatory[left] = forced & ~voluntary & must
        cut_ins[left] = forced & ~voluntary & early_cut
    lane = np.where(to_right, RIGHT, lane)

    # Pass 2: right → left (overtaking)
    left = np.flatnonzero(lane == LEFT)
    right = np.flatnonzero(lane == RIGHT)
    to_left = np.zeros(n, dtype=bool)
    if right.size:
        xr, lr, vr = x[right], length[right], v[right]
        g = other_lane_gaps(xr, lr, x[left], length[left], v[left], obstacle_cell=end)
        own = _own_gaps(xr, lr, None)
        inside = (xr - lr + 1 >= merge.lane_start_cell) & (xr < merge.no_entry_from_cell)
        allowed = inside & ~to_right[right]
        if params.trucks_keep_right:
            allowed &= ~heavy[right] | stay_left[right]
        incentive = own < vr + extra
        safe = (g.ahead > vr + extra) & (g.back > vmax_back[right])
        to_left[right] = allowed & incentive & safe & (u_left[right] < params.p_change)
    fleet.lane = np.where(to_left, LEFT, lane).astype(np.int64)
    return LaneChangeStats(
        to_left=int(to_left.sum()),
        to_right=int(to_right.sum()),
        mandatory=int(mandatory.sum()),
        cut_ins=int(cut_ins.sum()),
    )


# ========================================================================= grade cap


@dataclass(frozen=True, slots=True)
class GradeParams:
    """Climb speed parameters of heavy vehicles."""

    climb_cells: tuple[int, int]
    climb_kinds: frozenset[VehicleKind]
    loaded_kinds: frozenset[VehicleKind]
    loaded_share: float
    loaded_climb_kmh: tuple[float, float]
    other_climb_kmh: tuple[float, float]
    rounding: Rounding = "stochastic"

    def __post_init__(self) -> None:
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
    """Draw sustainable climb speed [km/h] (always draws 2 uniforms for stream stability)."""
    u_loaded, u_speed = rng.random(2)
    if kind not in params.climb_kinds:
        return NO_CAP
    loaded = kind in params.loaded_kinds and u_loaded < params.loaded_share
    lo, hi = params.loaded_climb_kmh if loaded else params.other_climb_kmh
    return float(lo + (hi - lo) * u_speed)


def climb_cap_cells(climb_speed_kmh: float, cell_length_m: float, time_step_s: float) -> float:
    """Fractional climb cap [cells/step] (``inf`` stays ``inf``)."""
    if math.isinf(climb_speed_kmh):
        return NO_CAP
    return units.kmh_to_cells_per_step(climb_speed_kmh, cell_length_m, time_step_s)


def round_cap(
    cap_cells: NDArray[np.float64], rounding: Rounding, u: NDArray[np.float64]
) -> NDArray[np.int64]:
    """Convert fractional caps to integer v_max [cells/step] (min. 1)."""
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
    """Lower ``vmax`` in place for capped vehicles on the climb; return affected mask."""
    u = rng.random(vmax.size)
    a, b = params.climb_cells
    on = (head_cell >= a) & (head_cell < b) & np.isfinite(cap_cells)
    if on.any():
        vmax[on] = np.minimum(vmax[on], round_cap(cap_cells[on], params.rounding, u[on]))
    return on
