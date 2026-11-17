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
    gaps = _run("S0")
    strict = _run("S10")
    assert gaps.zip_merges > 100 and strict.zip_merges > 100
    # practically 1:1; since cars go straight on into the left lane at P2 (lanes.entry_by_type)
    # more of them arrive from the left, and with nobody waiting on the right two left cars
    # may follow each other – runs stay far below the gap-merging model
    assert strict.zip_left_run_mean < 1.8
    assert strict.zip_switch_share > 0.65
    assert gaps.zip_left_run_mean > 2 * strict.zip_left_run_mean
    # the other random streams stay paired: same arrivals at the entry
    assert gaps.n_arrivals == strict.n_arrivals


def test_zero_compliance_is_the_old_model() -> None:
    a = _run("S0")
    b = _run("S0", compliance=0.0)
    assert a.to_dict() == b.to_dict()
