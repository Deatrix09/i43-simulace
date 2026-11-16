"""Two lanes: lane changing, end of the climbing lane, zip vs. early merge.

Responsibility (zadání, Rozšíření modelu):
    * a vehicle changes lane when a slower vehicle is ahead in its lane and there is room
      ahead and behind in the other lane; trucks keep right,
    * the left (climbing) lane ends at a fixed cell (P4, or P6 in S2),
    * ``zip`` – vehicles use both lanes and merge at the end of the lane (inside the
      marked merge zone P3–P4),
      ``early`` – drivers merge already ``early_merge_distance_m`` before the end and do not
      enter the left lane there.

Lane-change rules follow Rickert, Nagel, Schreckenberg & Latour (1996), *Two lane traffic
simulations using cellular automata*, Physica A 231, 534–550: vehicle *i* changes lane if

    T1  gap(i)          < l           (incentive: own lane blocked; dropped for L→R
                                        in the asymmetric 'keep right' rule set)
    T2  gap_o(i)        > l_o         (room ahead in the other lane)
    T3  gap_o,back(i)   > l_o,back    (room behind in the other lane)
    T4  rand()          < p_change

with ``l = l_o = v + 1`` and ``l_o,back = v_max``. Mandatory merges at the lane end skip T1
and T4 and relax T2/T3 to "the target cells are free and the follower in the target lane
can brake" (``gap_o ≥ 0``, ``gap_o,back ≥ v_back``) – in NaSch the follower then brakes to
its new gap in the same tick, so no collision is possible.

Driver heterogeneity (own observation on I/43, 11/2026; shares are assumptions):

* **cut-in drivers** (``cut_in``) already force their way right ``cut_in_from_cell`` before
  the mandatory zone, with the relaxed "mandatory" gaps (the follower brakes),
* **heavy vehicles using the left lane** (``left_heavy``) ignore ``trucks_keep_right`` and
  do not return right voluntarily – they stay left until the mandatory merge.
* **strict zip 1:1** (``admits``): a forced merge (mandatory or cut-in) may only squeeze in
  front of a right-lane follower who admits it. A zip-compliant driver admits one vehicle
  and then closes up (he does not admit when the vehicle directly ahead of him came from
  the left); without ``admits`` every follower admits (merging into any gap).

The sub-step runs before the NaSch update, in two sequential passes (left → right incl.
mandatory merges, then right → left) so opposite moves never conflict. Lateral moves keep
the speed. Units: cells, cells/step.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from i43sim.ca.nasch import FREE_GAP
from i43sim.vehicles.fleet import Fleet

IntArray = NDArray[np.int64]
BoolArray = NDArray[np.bool_]

RIGHT, LEFT = 0, 1


class MergeStrategy(StrEnum):
    """Driver behaviour at the end of the climbing lane."""

    ZIP = "zip"
    EARLY = "early"


@dataclass(frozen=True, slots=True)
class LaneChangeParams:
    """Lane-change rule parameters (Rickert et al. 1996).

    Attributes:
        rule_set: ``asymmetric`` (keep right: return right whenever safe) or ``symmetric``.
        lookahead_extra_cells: ``l = l_o = v + lookahead_extra_cells`` [cells].
        p_change: Probability of an allowed (non-mandatory) change [-].
        trucks_keep_right: Heavy vehicles never move to the left lane.
    """

    rule_set: Literal["asymmetric", "symmetric"]
    lookahead_extra_cells: int
    p_change: float
    trucks_keep_right: bool


@dataclass(frozen=True, slots=True)
class MergeParams:
    """Geometry of the left lane and of the merge, in cells.

    Attributes:
        strategy: Zip or early merge.
        lane_start_cell: First cell of the left lane [cells].
        lane_end_cell: First cell where the left lane no longer exists (obstacle) [cells].
        mandatory_from_cell: From this cell on, left-lane vehicles must merge right [cells].
        no_entry_from_cell: From this cell on, nobody may enter the left lane [cells].
        cut_in_from_cell: From this cell on, cut-in drivers force their way right [cells].
    """

    strategy: MergeStrategy
    lane_start_cell: int
    lane_end_cell: int
    mandatory_from_cell: int
    no_entry_from_cell: int
    cut_in_from_cell: int = -1  # -1 = same as mandatory_from_cell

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
    ) -> MergeParams:
        """Derive the mandatory / no-entry / cut-in cells from the strategy."""
        if strategy is MergeStrategy.EARLY:
            if early_merge_cells is None:
                raise ValueError("early merge needs merge.early_merge_distance_m")
            start = max(lane_start_cell, lane_end_cell - early_merge_cells)
        else:
            start = max(lane_start_cell, lane_end_cell - zip_zone_cells)
        cut = max(lane_start_cell, start - max(0, cut_in_cells))
        return cls(strategy, lane_start_cell, lane_end_cell, start, start, cut)

    @property
    def cut_in_start(self) -> int:
        """First cell where cut-in drivers force their way right."""
        return self.mandatory_from_cell if self.cut_in_from_cell < 0 else self.cut_in_from_cell


@dataclass(frozen=True, slots=True)
class OtherLaneGaps:
    """Gaps of vehicles towards the other lane (−1 = target cells occupied).

    Attributes:
        ahead: Free cells from the vehicle front to the next rear in the other lane.
        back: Free cells from the vehicle rear back to the next front in the other lane.
        v_back: Speed of that follower (0 if none) [cells/step].
        back_idx: Index of that follower in the other-lane arrays (−1 if none).
    """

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
    """Gaps of vehicles ``(x, length)`` towards the other lane ``(x_o, length_o, v_o)``.

    Both lanes are sorted by head cell. ``obstacle_cell`` (e.g. the lane end) limits the gap
    ahead like a standing vehicle.
    """
    rear = x - length + 1
    if x_o.size == 0:
        ahead = np.full(x.size, FREE_GAP, dtype=np.int64)
        if obstacle_cell is not None:
            ahead = np.minimum(ahead, obstacle_cell - x - 1)
        free = np.full(x.size, FREE_GAP, dtype=np.int64)
        none = np.full(x.size, -1, dtype=np.int64)
        return OtherLaneGaps(ahead.astype(np.int64), free, np.zeros(x.size, dtype=np.int64), none)
    rear_o = x_o - length_o + 1
    lead = np.searchsorted(rear_o, x, side="right")  # first j with rear_j > x
    foll = np.searchsorted(x_o, rear, side="left") - 1  # last j with head_j < rear
    n_o = x_o.size
    ahead = np.where(lead < n_o, rear_o[np.minimum(lead, n_o - 1)] - x - 1, FREE_GAP)
    if obstacle_cell is not None:
        ahead = np.minimum(ahead, obstacle_cell - x - 1)
    back = np.where(foll >= 0, rear - x_o[np.maximum(foll, 0)] - 1, FREE_GAP)
    v_back = np.where(foll >= 0, v_o[np.maximum(foll, 0)], 0)
    overlap = lead != foll + 1  # some vehicle of the other lane sits beside us
    ahead = np.where(overlap, -1, ahead)
    back = np.where(overlap, -1, back)
    return OtherLaneGaps(
        ahead.astype(np.int64),
        back.astype(np.int64),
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
) -> LaneChangeStats:
    """Apply one lane-change sub-step to ``fleet`` in place.

    Args:
        fleet: Vehicles sorted by head cell; ``fleet.lane`` is modified.
        vmax_lookback: ``l_o,back`` per cell – the v_max of the fastest type there [cells/step].
        heavy: Per-vehicle flag of heavy vehicles (kept right if ``trucks_keep_right``).
        params: Rule parameters.
        merge: Left-lane geometry and merge strategy.
        rng: Random generator (one uniform per vehicle and pass is always drawn).
        cut_in: Per-vehicle flag of drivers who cut in before the merge zone.
        left_heavy: Per-vehicle flag of heavy vehicles that use the left lane.
        admits: Per-vehicle flag: as a right-lane follower, lets a forced merge in front of
            him (strict zip); ``None`` = everybody does.

    Returns:
        Changes to the left / right, how many were mandatory and how many were cut-ins.
    """
    n = fleet.size
    u_right = rng.random(n)
    u_left = rng.random(n)
    if n == 0:
        return LaneChangeStats(0, 0, 0)
    end = merge.lane_end_cell
    x, length, v = fleet.head_cell, fleet.length_cells, fleet.speed
    lane = fleet.lane
    vmax_back = vmax_lookback[np.clip(x - length + 1, 0, vmax_lookback.size - 1)]
    extra = params.lookahead_extra_cells
    no = np.zeros(n, dtype=bool)
    cut = no if cut_in is None else cut_in
    stay_left = no if left_heavy is None else left_heavy

    # ---- pass 1: left → right (keep right / mandatory merge)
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
        incentive = (
            np.ones(left.size, dtype=bool)
            if params.rule_set == "asymmetric"
            else own < v[left] + extra
        )
        voluntary = incentive & safe & (u_right[left] < params.p_change) & ~stay_left[left]
        squeeze = (g.ahead >= 0) & (g.back >= g.v_back)  # target free, follower can brake
        if admits is not None:
            foll = g.back_idx
            ok = np.ones(left.size, dtype=bool)
            has = foll >= 0
            ok[has] = admits[right[foll[has]]]
            squeeze &= ok
        forced = (must | early_cut) & squeeze
        to_right[left] = voluntary | forced
        mandatory[left] = forced & ~voluntary & must
        cut_ins[left] = forced & ~voluntary & early_cut
    lane = np.where(to_right, RIGHT, lane)

    # ---- pass 2: right → left (overtaking) on the updated state
    left = np.flatnonzero(lane == LEFT)
    right = np.flatnonzero(lane == RIGHT)
    to_left = np.zeros(n, dtype=bool)
    if right.size:
        xr, lr, vr = x[right], length[right], v[right]
        g = other_lane_gaps(xr, lr, x[left], length[left], v[left], obstacle_cell=end)
        own = _own_gaps(xr, lr, None)
        inside = (xr - lr + 1 >= merge.lane_start_cell) & (xr < merge.no_entry_from_cell)
        allowed = inside & ~to_right[right]  # no immediate ping-pong within one tick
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
