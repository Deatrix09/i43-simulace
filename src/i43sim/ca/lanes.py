"""Two lanes: lane changing, end of the climbing lane, zip vs. early merge.

Responsibility (zadání, Rozšíření modelu):
    * a vehicle changes lane when a slower vehicle is ahead in its lane and there is room
      ahead and behind in the other lane; trucks keep right,
    * the left (climbing) lane ends at a fixed cell (P4, or P6 in S2),
    * ``zip`` – vehicles alternate at the very end of the lane,
      ``early`` – drivers merge already ``early_merge_distance_m`` before the end.

Lane change is a separate sub-step executed before the NaSch update (two-stage update à la
Rickert et al. 1996). Units: cells, cells/step.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from i43sim.vehicles.fleet import Fleet


class MergeStrategy(StrEnum):
    """Driver behaviour at the end of the climbing lane."""

    ZIP = "zip"
    EARLY = "early"


@dataclass(frozen=True, slots=True)
class LaneChangeParams:
    """Lane-change rule parameters (values: config ``lanes`` – currently TODO doplnit).

    Attributes:
        gap_ahead_cells: Required free cells ahead in the target lane [cells].
        gap_behind_cells: Required free cells behind in the target lane [cells].
        p_change: Probability of changing when allowed [-].
        trucks_keep_right: Heavy vehicles stay in the right lane (do not overtake).
    """

    gap_ahead_cells: int
    gap_behind_cells: int
    p_change: float
    trucks_keep_right: bool


@dataclass(frozen=True, slots=True)
class MergeParams:
    """Merge configuration in cells.

    Attributes:
        strategy: Zip or early merge.
        lane_end_cell: First cell where the left lane no longer exists [cells].
        early_merge_cells: Distance before the lane end where early mergers move [cells].
    """

    strategy: MergeStrategy
    lane_end_cell: int
    early_merge_cells: int | None


def lane_change_step(
    fleet: Fleet,
    lanes_per_cell: NDArray[np.int8],
    params: LaneChangeParams,
    rng: np.random.Generator,
) -> Fleet:
    """Apply one synchronous lane-change sub-step and return the updated fleet."""
    raise NotImplementedError


def merge_step(
    fleet: Fleet, merge: MergeParams, rng: np.random.Generator
) -> tuple[Fleet, NDArray[np.bool_]]:
    """Move vehicles from the ending lane according to the merge strategy.

    Returns:
        Updated fleet and the per-cell ``blocked`` mask of the left lane (its end acts as
        an obstacle for vehicles that could not merge yet).
    """
    raise NotImplementedError
