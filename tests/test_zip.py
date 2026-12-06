"""Order at the end of the climbing lane and the strict zip 1:1 (``merge.zip_compliance``)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from i43sim.ca.lanes import (
    LaneChangeParams,
    MergeParams,
    MergeStrategy,
    lane_change_step,
)
from i43sim.config import (
    load_default_config,
    load_inputs,
    load_road_data,
    load_scenario,
    scenario_variants,
)
from i43sim.engine import SimulationEngine
from i43sim.metrics import zip_order
from i43sim.vehicles.fleet import Fleet
from i43sim.vehicles.types import VehicleKind, build_vehicle_types


def _seq(pattern: str, dt: float = 2.0) -> list[tuple[float, bool]]:
    return [(i * dt, c == "L") for i, c in enumerate(pattern)]


def test_zip_order_statistics() -> None:
    strict = zip_order(_seq("RLRLRLRL"))
    assert strict.merges == 4 and strict.left_share == 0.5
    assert strict.switch_share == 1.0
    assert strict.left_run_mean == 1.0 and strict.right_run_mean == 1.0
    bunched = zip_order(_seq("RLLLRRLLLR"))
    assert bunched.left_run_mean == 3.0
    assert bunched.right_run_mean == 2.0  # only right runs between two left runs
    assert bunched.switch_share == 0.5  # 4 switches in 8 pairs with an L (RR not counted)
    # a long headway splits the sequence: runs do not continue over it
    split = zip_order([(0.0, True), (1.0, True), (60.0, True), (61.0, False)])
    assert split.left_run_mean == pytest.approx(1.5)
    empty = zip_order([])
    assert empty.merges == 0 and math.isnan(empty.switch_share)


TYPES = build_vehicle_types(load_inputs(), load_default_config().vehicles, 7.5)


def _fleet(cars: list[tuple[int, int, int]]) -> Fleet:
    """(lane, head cell, speed) passenger cars, sorted by head cell."""
    f = Fleet()
    for vid, (lane, head, v) in enumerate(sorted(cars, key=lambda c: c[1])):
        f.spawn(TYPES[VehicleKind.AUTO], lane, head, v, 0.0, vid)
    return f


def test_admits_blocks_a_forced_merge() -> None:
    params = LaneChangeParams("asymmetric", 1, 1.0, True)
    merge = MergeParams(MergeStrategy.ZIP, 0, 20, 10, 10)
    # left-lane car at 15 must merge; right lane: follower behind, leader ahead (gap beside)
    n = TYPES[VehicleKind.AUTO].length_cells
    cars = [(0, 15 - 2 * n, 0), (1, 15, 0), (0, 15 + 2 * n, 0)]
    lookback = np.full(30, 4, dtype=np.int64)
    rng = np.random.default_rng(1)
    f = _fleet(cars)
    lane_change_step(f, lookback, np.zeros(3, bool), params, merge, rng)
    assert f.lane.tolist() == [0, 0, 0]  # everybody admits: it squeezes in
    f = _fleet(cars)
    admits = np.array([False, True, True])  # the follower at 13 closes up
    lane_change_step(f, lookback, np.zeros(3, bool), params, merge, rng, admits=admits)
    assert f.lane.tolist() == [0, 1, 0]


def _run(sid: str, compliance: float | None = None, seed: int = 7):
    (v,) = scenario_variants(load_scenario(sid))
    cfg = v.config.model_copy(deep=True)
    cfg.window.warmup_s = 600
    cfg.window.duration_s = 3600 * 2
    if compliance is not None:
        cfg.merge.zip_compliance = compliance
    return SimulationEngine(cfg, load_road_data(), load_inputs(), seed=seed).run().metrics


def test_strict_zip_alternates_and_gap_merging_does_not() -> None:
    gaps = _run("S0", compliance=0.0)  # nobody lets anyone in: merging into gaps
    usual = _run("S0")  # 85 % let one in (own observation 11/2026)
    strict = _run("S10")  # everybody
    assert gaps.zip_merges > 100 and strict.zip_merges > 100
    # practically 1:1; since cars go straight on into the left lane at P2 (lanes.entry_by_type)
    # more of them arrive from the left, and with nobody waiting on the right two left cars
    # may follow each other – runs stay far below the gap-merging model
    assert strict.zip_left_run_mean < 1.8
    assert strict.zip_switch_share > 0.65
    assert gaps.zip_left_run_mean > 2 * strict.zip_left_run_mean
    assert gaps.zip_switch_share < usual.zip_switch_share <= strict.zip_switch_share + 0.05
    # the other random streams stay paired: same arrivals at the entry
    assert gaps.n_arrivals == strict.n_arrivals == usual.n_arrivals


def test_zip_merge_point_at_the_end_of_the_lane() -> None:
    """Zip: no entry in the whole marked zone, but merging only at the merge point."""
    m = MergeParams.build(MergeStrategy.ZIP, 100, 200, zip_zone_cells=21, early_merge_cells=54,
                          cut_in_cells=20, zip_merge_cells=4)  # fmt: skip
    assert (m.no_entry_from_cell, m.mandatory_from_cell, m.cut_in_start) == (179, 196, 159)
    # without a merge point the whole zone is mandatory (model before 11/2026)
    old = MergeParams.build(MergeStrategy.ZIP, 100, 200, 21, 54)
    assert old.mandatory_from_cell == old.no_entry_from_cell == 179
    # a waiting left-lane car before the merge point stays in its lane
    params = LaneChangeParams("symmetric", 1, 0.0, True)  # no voluntary changes
    f = _fleet([(1, 185, 0), (0, 190, 0)])
    lane_change_step(f, np.full(300, 4, dtype=np.int64), np.zeros(2, bool), params, m,
                     np.random.default_rng(0))  # fmt: skip
    assert f.lane.tolist() == [1, 0]
    f = _fleet([(1, 197, 0), (0, 202, 0)])  # at the merge point: it merges
    lane_change_step(f, np.full(300, 4, dtype=np.int64), np.zeros(2, bool), params, m,
                     np.random.default_rng(0))  # fmt: skip
    assert f.lane.tolist() == [0, 0]


def test_non_compliant_drivers_admit_nobody() -> None:
    """Without consent a forced merge needs a free gap (the follower need not brake)."""
    params = LaneChangeParams("asymmetric", 1, 0.0, True)
    merge = MergeParams(MergeStrategy.ZIP, 0, 30, 20, 20)
    lookback = np.full(40, 4, dtype=np.int64)
    # follower right behind, moving at 2: squeezing in would make him brake
    f = _fleet([(0, 22, 2), (1, 25, 0)])
    lane_change_step(f, lookback, np.zeros(2, bool), params, merge,
                     np.random.default_rng(0), admits=np.array([False, True]))  # fmt: skip
    assert f.lane.tolist() == [0, 1]
    # the same follower far back (free gap): the car merges even without consent
    f = _fleet([(0, 12, 2), (1, 25, 0)])
    lane_change_step(f, lookback, np.zeros(2, bool), params, merge,
                     np.random.default_rng(0), admits=np.array([False, True]))  # fmt: skip
    assert f.lane.tolist() == [0, 0]
