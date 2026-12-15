"""Pravidla celulárního automatu: Nagel–Schreckenberg, dva pruhy/zip a omezení ve stoupání."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.vehicles import TRAIT_ZIP_LEFT, Fleet, VehicleKind

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]

FREE_GAP = 1_000_000
RIGHT, LEFT = 0, 1
NO_CAP = math.inf
Rounding = Literal["stochastic", "nearest"]


# ========================================================================= Nagel–Schreckenberg


def accelerate(v: IntArray, vmax: IntArray | int) -> IntArray:
    """Pravidlo 1: ``v = min(v + 1, vmax)`` [buňky/krok]."""
    return np.minimum(v + 1, vmax)


def brake_to_gap(v: IntArray, gap: IntArray) -> IntArray:
    """Pravidlo 2: ``v = min(v, gap)`` [buňky/krok]."""
    return np.minimum(v, gap)


def randomize(v: IntArray, p: FloatArray | float, rng: np.random.Generator) -> IntArray:
    """Pravidlo 3: sníží rychlost o 1 s pstí ``p`` (vždy losuje ``v.size`` čísel)."""
    slow = rng.random(v.size) < p
    return np.where(slow, np.maximum(v - 1, 0), v)


def move(x: IntArray, v: IntArray) -> IntArray:
    """Pravidlo 4: ``x = x + v`` [buňky]."""
    return x + v


def gaps_open(x: IntArray, length_cells: IntArray, blocked_cells: IntArray) -> IntArray:
    """Volné buňky před každým vozidlem v otevřeném pruhu omezené vozidly a překážkami."""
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
    """Jeden synchronní krok modelu NaSch pro jeden otevřený pruh."""
    v = accelerate(v, vmax)
    v = brake_to_gap(v, gaps_open(x, length_cells, blocked_cells))
    v = randomize(v, p, rng)
    return move(x, v), v


# ===================================================================== dva pruhy a řazení


class MergeStrategy(StrEnum):
    """Chování řidičů na konci stoupacího pruhu."""

    ZIP = "zip"
    EARLY = "early"


@dataclass(frozen=True, slots=True)
class LaneChangeParams:
    """Parametry pravidel změny pruhu (Rickert et al. 1996)."""

    rule_set: Literal["asymmetric", "symmetric"]
    lookahead_extra_cells: int
    p_change: float
    trucks_keep_right: bool


@dataclass(frozen=True, slots=True)
class MergeParams:
    """Geometrie stoupacího pruhu a zóny řazení v buňkách."""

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
        """Spočítá prahy buněk pro povinné řazení, zákaz vjezdu a předbíhání."""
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
        """První buňka, odkud si předbíhající řidiči vynucují zařazení vpravo."""
        return self.mandatory_from_cell if self.cut_in_from_cell < 0 else self.cut_in_from_cell


@dataclass(frozen=True, slots=True)
class OtherLaneGaps:
    """Mezery vůči druhému pruhu (−1 = boční překryv)."""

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
    """Mezery vozidel ``(x, length)`` vůči seřazeným vozidlům ``(x_o, length_o)`` vedle."""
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
    rear_other = x_o - length_o + 1
    leader = np.searchsorted(rear_other, x, side="right")
    follower = np.searchsorted(x_o, rear, side="left") - 1
    n_other = x_o.size
    ahead = np.where(
        leader < n_other, rear_other[np.minimum(leader, n_other - 1)] - x - 1, FREE_GAP
    )
    if obstacle_cell is not None:
        ahead = np.minimum(ahead, obstacle_cell - x - 1)
    back = np.where(follower >= 0, rear - x_o[np.maximum(follower, 0)] - 1, FREE_GAP)
    v_back = np.where(follower >= 0, v_o[np.maximum(follower, 0)], 0)
    overlap = leader != follower + 1
    return OtherLaneGaps(
        np.where(overlap, -1, ahead).astype(np.int64),
        np.where(overlap, -1, back).astype(np.int64),
        v_back.astype(np.int64),
        np.where(follower >= 0, follower, -1).astype(np.int64),
    )


def _own_gaps(x: IntArray, length: IntArray, obstacle_cell: int | None) -> IntArray:
    """Volné buňky před každým vozidlem ve vlastním pruhu včetně případné překážky."""
    gap = np.full(x.size, FREE_GAP, dtype=np.int64)
    if x.size > 1:
        gap[:-1] = x[1:] - length[1:] - x[:-1]
    if obstacle_cell is not None:
        gap = np.minimum(gap, obstacle_cell - x - 1)
    return gap


@dataclass(frozen=True, slots=True)
class LaneChangeStats:
    """Změny jízdního pruhu provedené v jednom podkroku."""

    to_left: int
    to_right: int
    mandatory: int
    cut_ins: int = 0


def entry_lane(
    fleet: Fleet, i: int, lane_start_cell: int, prefer_right: bool
) -> tuple[int, int | None]:
    """Zvolí pruh u P2 pro vozidlo ``i`` z jednopruhu a vrátí ``(lane, blocking_cell)``."""
    x, length, lane = fleet.head_cell, fleet.length_cells, fleet.lane
    rear = x - length + 1
    ahead = x > x[i]
    straddle = ahead & (rear < lane_start_cell)

    def leader_rear(target: int) -> int | None:
        """Zadní buňka nejbližšího vozidla vpředu v cílovém pruhu (nebo překážejícího v P2)."""
        r = rear[ahead & ((lane == target) | straddle)]
        return int(r.min()) if r.size else None

    def fits(block: int | None) -> bool:
        """Vrátí True, pokud se celé vozidlo ``i`` vejde za začátek pruhu P2 před ``block``."""
        return block is None or block - lane_start_cell >= int(length[i])

    preferred, alternate = (RIGHT, LEFT) if prefer_right else (LEFT, RIGHT)
    block_pref, block_alt = leader_rear(preferred), leader_rear(alternate)
    if fits(block_pref):
        return preferred, block_pref
    if fits(block_alt):
        return alternate, block_alt
    return preferred, lane_start_cell if block_pref is None else min(block_pref, lane_start_cell)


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
    """Provede dvoufázový podkrok změny pruhu (L→P, pak P→L) nad ``fleet`` na místě."""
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
        gaps = other_lane_gaps(x[left], length[left], x[right], length[right], v[right])
        own_gap = _own_gaps(x[left], length[left], end)
        must_merge = x[left] >= merge.mandatory_from_cell
        early_cut = cut[left] & ~must_merge & (x[left] >= merge.cut_in_start)
        safe = (gaps.ahead > v[left] + extra) & (gaps.back > vmax_back[left])
        blocked_own = own_gap < v[left] + extra
        incentive = (
            np.ones(left.size, dtype=bool) if params.rule_set == "asymmetric" else blocked_own
        )
        if keep_right is not None:
            incentive &= keep_right[left] | blocked_own
        fully_past_start = x[left] - length[left] + 1 >= merge.lane_start_cell
        has_follower = gaps.back_idx >= 0
        right_follower = right[gaps.back_idx[has_follower]]
        follower_entering = np.zeros(left.size, dtype=bool)
        follower_entering[has_follower] = (
            x[right_follower] - length[right_follower] + 1 < merge.lane_start_cell
        )
        voluntary = (
            incentive
            & safe
            & fully_past_start
            & ~follower_entering
            & (u_right[left] < params.p_change)
            & ~stay_left[left]
        )
        can_squeeze = (gaps.ahead >= 0) & (gaps.back >= gaps.v_back)
        if admits is not None:
            admitted = np.ones(left.size, dtype=bool)
            admitted[has_follower] = admits[right_follower]
            free_gap = (gaps.ahead >= 0) & (gaps.back > gaps.v_back + extra)
            can_squeeze = free_gap | (can_squeeze & admitted)
        forced = (must_merge | early_cut) & can_squeeze
        to_right[left] = voluntary | forced
        mandatory[left] = forced & ~voluntary & must_merge
        cut_ins[left] = forced & ~voluntary & early_cut
    lane = np.where(to_right, RIGHT, lane)

    # Pass 2: right → left (overtaking)
    left = np.flatnonzero(lane == LEFT)
    right = np.flatnonzero(lane == RIGHT)
    to_left = np.zeros(n, dtype=bool)
    if right.size:
        xr, lr, vr = x[right], length[right], v[right]
        gaps = other_lane_gaps(xr, lr, x[left], length[left], v[left], obstacle_cell=end)
        own_gap = _own_gaps(xr, lr, None)
        inside = (xr - lr + 1 >= merge.lane_start_cell) & (xr < merge.no_entry_from_cell)
        allowed = inside & ~to_right[right]
        if params.trucks_keep_right:
            allowed &= ~heavy[right] | stay_left[right]
        incentive = own_gap < vr + extra
        safe = (gaps.ahead > vr + extra) & (gaps.back > vmax_back[right])
        to_left[right] = allowed & incentive & safe & (u_left[right] < params.p_change)
    fleet.lane = np.where(to_left, LEFT, lane).astype(np.int64)
    return LaneChangeStats(
        to_left=int(to_left.sum()),
        to_right=int(to_right.sum()),
        mandatory=int(mandatory.sum()),
        cut_ins=int(cut_ins.sum()),
    )


class ZipController:
    """Řízení zipového řazení 1:1 (``merge.zip_compliance``) a evidence průjezdů zúžením."""

    def __init__(
        self,
        merge: MergeParams | None,
        compliance: float,
        vmax_lookback_max: int,
        rng: np.random.Generator,
    ) -> None:
        self.merge = merge
        self.compliance = compliance
        self._lookback_max = vmax_lookback_max
        self._rng = rng
        self._decision: dict[int, bool] = {}

    @property
    def active(self) -> bool:
        """True, pokud je zapnuto zipové řazení 1:1."""
        return (
            self.merge is not None
            and self.compliance > 0
            and self.merge.strategy is MergeStrategy.ZIP
        )

    def _complies(self, fleet: Fleet, i: int) -> bool:
        """Vrátí (a pro vozidlo zapamatuje), zda řidič ``i`` dodržuje pravidlo zipu 1:1."""
        vid = int(fleet.vid[i])
        decided = self._decision.get(vid)
        if decided is None:
            decided = bool(self._rng.random() < self.compliance)
            self._decision[vid] = decided
        return decided

    def admits(self, fleet: Fleet) -> BoolArray | None:
        """Booleovská maska vozidel v pravém pruhu ochotných pustit vozidlo zleva."""
        if not self.active:
            return None
        assert self.merge is not None
        m = self.merge
        admits = np.ones(fleet.size, dtype=bool)
        right = np.flatnonzero(fleet.lane == RIGHT)
        lo = m.cut_in_start - self._lookback_max - 1
        for k, i in enumerate(right.tolist()):
            if not (lo <= int(fleet.head_cell[i]) < m.lane_end_cell):
                continue
            came_left = bool(int(fleet.trait[i]) & TRAIT_ZIP_LEFT)
            leader_left = k + 1 < right.size and bool(
                int(fleet.trait[int(right[k + 1])]) & TRAIT_ZIP_LEFT
            )
            if came_left or leader_left or not self._complies(fleet, i):
                admits[i] = False
        return admits

    def blocks(self, fleet: Fleet) -> list[int]:
        """Buňka v pravém pruhu blokovaná pro vytvoření mezery před čekajícím zipem."""
        if not self.active:
            return []
        assert self.merge is not None
        m = self.merge
        waiting = np.flatnonzero((fleet.lane == LEFT) & (fleet.head_cell >= m.mandatory_from_cell))
        if waiting.size == 0:
            return []
        w = int(waiting[-1])
        rear = int(fleet.head_cell[w] - fleet.length_cells[w] + 1)
        right = np.flatnonzero(fleet.lane == RIGHT)
        behind = right[fleet.head_cell[right] < rear]
        if behind.size == 0:
            return []
        i = int(behind[-1])
        ahead = right[fleet.head_cell[right] > fleet.head_cell[i]]
        if int(fleet.trait[i]) & TRAIT_ZIP_LEFT or (
            ahead.size and int(fleet.trait[int(ahead[0])]) & TRAIT_ZIP_LEFT
        ):
            return []
        gap = rear - int(fleet.head_cell[i]) - 1
        if gap < int(fleet.speed[i]):
            return []
        return [rear] if self._complies(fleet, i) else []

    def record_passes(
        self, t_s: float, fleet: Fleet, x_new: IntArray, on_pass: Callable[[float, bool], None]
    ) -> None:
        """Zaznamená průjezdy koncem stoupacího pruhu a vyčistí stav rozhodnutí."""
        if self.merge is None:
            return
        end = self.merge.lane_end_cell
        passed = np.flatnonzero((fleet.lane == RIGHT) & (fleet.head_cell < end) & (x_new >= end))
        for j in passed[np.argsort(-x_new[passed], kind="stable")]:
            from_left = bool(int(fleet.trait[int(j)]) & TRAIT_ZIP_LEFT)
            on_pass(t_s, from_left)
            self._decision.pop(int(fleet.vid[int(j)]), None)


# =================================================================== omezení ve stoupání


@dataclass(frozen=True, slots=True)
class GradeParams:
    """Parametry rychlosti těžkých vozidel ve stoupání."""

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
    """Vylosuje udržitelnou rychlost ve stoupání [km/h] (vždy 2 rovnoměrné tahy)."""
    u_loaded, u_speed = rng.random(2)
    if kind not in params.climb_kinds:
        return NO_CAP
    loaded = kind in params.loaded_kinds and u_loaded < params.loaded_share
    lo, hi = params.loaded_climb_kmh if loaded else params.other_climb_kmh
    return float(lo + (hi - lo) * u_speed)


def climb_cap_cells(climb_speed_kmh: float, cell_length_m: float, time_step_s: float) -> float:
    """Desetinné omezení ve stoupání [buňky/krok] (``inf`` zůstává ``inf``)."""
    if math.isinf(climb_speed_kmh):
        return NO_CAP
    return units.kmh_to_cells_per_step(climb_speed_kmh, cell_length_m, time_step_s)


def round_cap(
    cap_cells: NDArray[np.float64], rounding: Rounding, u: NDArray[np.float64]
) -> NDArray[np.int64]:
    """Převede desetinná omezení na celočíselné v_max [buňky/krok] (min. 1)."""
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
    """Sníží ``vmax`` na místě pro omezená vozidla ve stoupání; vrátí jejich masku."""
    u = rng.random(vmax.size)
    a, b = params.climb_cells
    on = (head_cell >= a) & (head_cell < b) & np.isfinite(cap_cells)
    if on.any():
        vmax[on] = np.minimum(vmax[on], round_cap(cap_cells[on], params.rounding, u[on]))
    return on
