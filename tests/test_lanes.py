"""Layer 4: lane changing (Rickert et al. 1996) and the end of the climbing lane."""

import numpy as np
import pytest

from i43sim.ca.lanes import (
    LEFT,
    RIGHT,
    LaneChangeParams,
    MergeParams,
    MergeStrategy,
    lane_change_step,
    other_lane_gaps,
)
from i43sim.ca.nasch import FREE_GAP
from i43sim.config import (
    SimulationConfig,
    deep_merge,
    load_default_config,
    load_default_config_dict,
    load_inputs,
    load_road_data,
)
from i43sim.engine import N_LANES, SimulationEngine
from i43sim.export import TrajectoryRecorder
from i43sim.road.loader import build_road
from i43sim.vehicles.fleet import TRAIT_LEFT_HEAVY, Fleet
from i43sim.vehicles.types import VehicleKind, build_vehicle_types


def a(*vals: int) -> np.ndarray:
    return np.array(vals, dtype=np.int64)


TYPES = build_vehicle_types(load_inputs(), load_default_config().vehicles, 7.5)
PARAMS = LaneChangeParams("asymmetric", 1, 1.0, trucks_keep_right=True)


def fleet_of(*vehicles: tuple[VehicleKind, int, int, int]) -> Fleet:
    """(kind, lane, head_cell, speed) tuples → Fleet."""
    f = Fleet()
    for vid, (kind, lane, head, speed) in enumerate(vehicles):
        f.spawn(TYPES[kind], lane, head, speed, 0.0, vid)
    return f


def step(f: Fleet, merge: MergeParams, params: LaneChangeParams = PARAMS) -> None:
    lookback = np.full(400, 3, dtype=np.int64)
    heavy = np.array([TYPES[VehicleKind(k)].is_heavy for k in f.kind])
    lane_change_step(f, lookback, heavy, params, merge, np.random.default_rng(0))


MERGE = MergeParams.build(MergeStrategy.ZIP, 100, 200, zip_zone_cells=20, early_merge_cells=50)


def test_other_lane_gaps() -> None:
    # vehicle at 10 (len 1); other lane: rear at 14 (truck 14..16) and front at 5
    g = other_lane_gaps(a(10), a(1), a(5, 16), a(1, 3), a(2, 1))
    assert g.ahead.tolist() == [3] and g.back.tolist() == [4] and g.v_back.tolist() == [2]
    # vehicle beside (overlap) → −1
    g = other_lane_gaps(a(10), a(1), a(11), a(2), a(0))
    assert g.ahead.tolist() == [-1] and g.back.tolist() == [-1]
    # empty other lane, obstacle at 15
    g = other_lane_gaps(a(10), a(1), a(), a(), a(), obstacle_cell=15)
    assert g.ahead.tolist() == [4] and g.back.tolist() == [FREE_GAP]


def test_merge_geometry() -> None:
    assert (MERGE.mandatory_from_cell, MERGE.no_entry_from_cell) == (180, 180)
    early = MergeParams.build(MergeStrategy.EARLY, 100, 200, 20, 50)
    assert early.mandatory_from_cell == 150
    with pytest.raises(ValueError):
        MergeParams.build(MergeStrategy.EARLY, 100, 200, 20, None)


def test_overtake_slower_leader() -> None:
    # car at 120 (v=3) behind a stopped car at 122 → goes left (T1: gap 1 < 4)
    f = fleet_of((VehicleKind.AUTO, RIGHT, 120, 3), (VehicleKind.AUTO, RIGHT, 122, 0))
    step(f, MERGE)
    assert f.lane.tolist() == [LEFT, RIGHT]


def test_no_overtake_when_free_or_unsafe() -> None:
    # free road ahead → no incentive
    f = fleet_of((VehicleKind.AUTO, RIGHT, 120, 3))
    step(f, MERGE)
    assert f.lane.tolist() == [RIGHT]
    # follower in the left lane too close behind (gap_o,back = 1 ≤ vmax = 3) → unsafe
    f = fleet_of(
        (VehicleKind.AUTO, LEFT, 118, 3), (VehicleKind.AUTO, RIGHT, 120, 3),
        (VehicleKind.AUTO, RIGHT, 122, 0),
    )  # fmt: skip
    step(f, MERGE)
    assert f.lane[f.head_cell == 120].tolist() == [RIGHT]


def test_trucks_keep_right_and_lane_must_exist() -> None:
    f = fleet_of((VehicleKind.SOUPRAVA, RIGHT, 120, 2), (VehicleKind.AUTO, RIGHT, 122, 0))
    step(f, MERGE)
    assert f.lane.tolist() == [RIGHT, RIGHT]
    # before the climbing lane starts nobody can change
    f = fleet_of((VehicleKind.AUTO, RIGHT, 50, 3), (VehicleKind.AUTO, RIGHT, 52, 0))
    step(f, MERGE)
    assert f.lane.tolist() == [RIGHT, RIGHT]


def test_keep_right_return() -> None:
    f = fleet_of((VehicleKind.AUTO, LEFT, 130, 3))
    step(f, MERGE)
    assert f.lane.tolist() == [RIGHT]


def test_mandatory_merge_relaxed_and_no_entry_in_zone() -> None:
    # left car in the zip zone next to a slow follower with a 1-cell gap: forced merge
    f = fleet_of((VehicleKind.AUTO, RIGHT, 188, 0), (VehicleKind.AUTO, LEFT, 190, 2))
    params = LaneChangeParams("asymmetric", 1, 0.0, True)  # voluntary changes disabled
    step(f, MERGE, params)
    assert f.lane.tolist() == [RIGHT, RIGHT]
    # inside the zone nobody enters the left lane even with an incentive
    f = fleet_of((VehicleKind.AUTO, RIGHT, 185, 3), (VehicleKind.AUTO, RIGHT, 187, 0))
    step(f, MERGE)
    assert f.lane.tolist() == [RIGHT, RIGHT]


def test_early_merge_zone_blocks_entry() -> None:
    early = MergeParams.build(MergeStrategy.EARLY, 100, 200, 20, 50)
    f = fleet_of((VehicleKind.AUTO, RIGHT, 160, 3), (VehicleKind.AUTO, RIGHT, 162, 0))
    step(f, early)
    assert f.lane.tolist() == [RIGHT, RIGHT]
    f = fleet_of((VehicleKind.AUTO, RIGHT, 140, 3), (VehicleKind.AUTO, RIGHT, 142, 0))
    step(f, early)
    assert f.lane.tolist() == [LEFT, RIGHT]


# ------------------------------------------------------------------- engine invariants


def config(**overrides: object) -> SimulationConfig:
    base = deep_merge(
        load_default_config_dict(),
        {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 1500},
         "demand": {"profile": "constant", "constant_vph": 1400}},
    )  # fmt: skip
    return SimulationConfig.model_validate(deep_merge(base, overrides))


@pytest.mark.parametrize("strategy", ["zip", "early"])
def test_two_lane_invariants(strategy: str) -> None:
    """Dense two-lane traffic: no overlaps, left lane only where it exists, no trucks there."""
    cfg = config(merge={"strategy": strategy})
    road = load_road_data()
    n_cells = build_road(road, 7.5).n_cells
    rec = TrajectoryRecorder(n_cells, N_LANES, 7.5, 1.0)
    engine = SimulationEngine(cfg, road, load_inputs(), seed=11, recorder=rec)
    result = engine.run()
    traj = rec.trajectories()
    merge = engine.merge
    assert merge is not None
    left = traj[traj["lane"] == 1]
    assert len(left) > 0
    assert left["head_cell"].max() < merge.lane_end_cell
    rears = left["head_cell"] - np.array([TYPES[VehicleKind(k)].length_cells for k in left["kind"]])
    assert (rears + 1 >= merge.lane_start_cell).all()
    # trucks keep right, except those drawn as "uses the left lane" (TRAIT_LEFT_HEAVY)
    trait = rec.vehicles().set_index("vehicle_id")["trait"]
    heavy_left = left[
        left["kind"].isin([int(VehicleKind.SOUPRAVA), int(VehicleKind.NAKLADNI_SOLO)])
    ]
    assert ((trait.loc[heavy_left["vehicle_id"]].to_numpy() & TRAIT_LEFT_HEAVY) > 0).all()
    # no two vehicles overlap in a lane at any tick
    length_of = {int(k): t.length_cells for k, t in TYPES.items()}
    t2 = traj.assign(rear=traj["head_cell"] - traj["kind"].map(length_of) + 1)
    t2 = t2.sort_values(["step", "lane", "head_cell"])
    same = (t2["step"].shift(-1) == t2["step"]) & (t2["lane"].shift(-1) == t2["lane"])
    assert (t2["rear"].shift(-1)[same] > t2["head_cell"][same]).all()
    # nobody enters the left lane inside the no-entry zone (change happens before the move)
    t3 = traj.sort_values(["vehicle_id", "step"])
    prev_lane = t3.groupby("vehicle_id")["lane"].shift(1)
    entered = t3[(t3["lane"] == 1) & (prev_lane == 0)]
    assert len(entered) > 0
    assert (entered["head_cell"] - entered["speed_cells"] < merge.no_entry_from_cell).all()
    assert result.metrics.mandatory_merges > 0


def test_engine_reports_lanes_as_modelled() -> None:
    engine = SimulationEngine(config(), load_road_data(), load_inputs(), seed=1)
    assert not any("pruh" in f for f in engine.features_not_modelled)
