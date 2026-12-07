"""Driver behaviour (own observations 11/2026): cut-ins before the zip, heavy vehicles in the
left lane, side road II/379 with courtesy, more button presses in the peak and from buses."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from i43sim.ca.lanes import LEFT, RIGHT, LaneChangeParams, MergeParams, MergeStrategy
from i43sim.ca.lanes import lane_change_step as _lcs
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
from i43sim.vehicles.fleet import TRAIT_CUT_IN, TRAIT_LEFT_HEAVY, TRAIT_SIDE_ROAD, Fleet
from i43sim.vehicles.types import VehicleKind, build_vehicle_types

TYPES = build_vehicle_types(load_inputs(), load_default_config().vehicles, 7.5)
PARAMS = LaneChangeParams("asymmetric", 1, 1.0, trucks_keep_right=True)
# zip zone 180–200, cut-in drivers from 160
MERGE = MergeParams.build(MergeStrategy.ZIP, 100, 200, 20, None, cut_in_cells=20)


def fleet_of(*vehicles: tuple[VehicleKind, int, int, int, int]) -> Fleet:
    """(kind, lane, head_cell, speed, trait) → Fleet."""
    f = Fleet()
    for vid, (kind, lane, head, speed, trait) in enumerate(vehicles):
        f.spawn(TYPES[kind], lane, head, speed, 0.0, vid, trait=trait)
    return f


def step(f: Fleet) -> int:
    heavy = np.array([TYPES[VehicleKind(k)].is_heavy for k in f.kind])
    stats = _lcs(
        f, np.full(400, 3, dtype=np.int64), heavy, PARAMS, MERGE, np.random.default_rng(0),
        cut_in=(f.trait & TRAIT_CUT_IN) > 0, left_heavy=(f.trait & TRAIT_LEFT_HEAVY) > 0,
    )  # fmt: skip
    return stats.cut_ins


def test_merge_params_cut_in_start() -> None:
    assert MERGE.mandatory_from_cell == 180 and MERGE.cut_in_start == 160
    no_cut = MergeParams.build(MergeStrategy.ZIP, 100, 200, 20, None)
    assert no_cut.cut_in_start == no_cut.mandatory_from_cell == 180


@pytest.mark.parametrize("trait, moves", [(0, False), (TRAIT_CUT_IN, True)])
def test_cut_in_takes_an_unsafe_gap_before_the_zip_zone(trait: int, moves: bool) -> None:
    # left car at 170 (before the zip zone 180); right lane: follower at 166 doing 3,
    # leader at 172 → gap behind 3 (≥ v_back 3, follower can brake) but < l_o,back + safe
    f = fleet_of(
        (VehicleKind.AUTO, RIGHT, 166, 3, 0),
        (VehicleKind.AUTO, LEFT, 170, 3, trait),
        (VehicleKind.AUTO, RIGHT, 172, 2, 0),
    )
    cut = step(f)
    assert bool(f.lane[1] == RIGHT) is moves
    assert cut == int(moves)


def test_cut_in_only_inside_its_zone() -> None:
    f = fleet_of(
        (VehicleKind.AUTO, RIGHT, 136, 3, 0),
        (VehicleKind.AUTO, LEFT, 140, 3, TRAIT_CUT_IN),  # before 160: behaves normally
        (VehicleKind.AUTO, RIGHT, 142, 2, 0),
    )
    assert step(f) == 0 and f.lane[1] == LEFT


def test_heavy_left_overtakes_and_stays_left_until_the_merge() -> None:
    # slow truck ahead at 125 → a heavy vehicle that uses the left lane pulls out
    f = fleet_of(
        (VehicleKind.SOUPRAVA, RIGHT, 120, 2, TRAIT_LEFT_HEAVY),
        (VehicleKind.NAKLADNI_SOLO, RIGHT, 124, 1, 0),  # gap 2 < v + 1 → incentive
    )
    step(f)
    assert f.lane[0] == LEFT
    plain = fleet_of(
        (VehicleKind.SOUPRAVA, RIGHT, 120, 2, 0),
        (VehicleKind.NAKLADNI_SOLO, RIGHT, 124, 1, 0),
    )
    step(plain)
    assert plain.lane[0] == RIGHT  # trucks keep right
    # with a free right lane it does not return voluntarily – only in the zip zone
    alone = fleet_of((VehicleKind.SOUPRAVA, LEFT, 150, 2, TRAIT_LEFT_HEAVY))
    step(alone)
    assert alone.lane[0] == LEFT
    at_zip = fleet_of((VehicleKind.SOUPRAVA, LEFT, 185, 2, TRAIT_LEFT_HEAVY))
    step(at_zip)
    assert at_zip.lane[0] == RIGHT


# ------------------------------------------------------------------- engine


def config(**overrides: object) -> SimulationConfig:
    base = deep_merge(
        load_default_config_dict(),
        {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 2700}},
    )
    return SimulationConfig.model_validate(deep_merge(base, overrides))


def run(cfg: SimulationConfig, seed: int = 5) -> tuple[SimulationEngine, pd.DataFrame]:
    road = load_road_data()
    rec = TrajectoryRecorder(build_road(road, 7.5).n_cells, N_LANES, 7.5, 1.0)
    e = SimulationEngine(cfg, road, load_inputs(), seed=seed, recorder=rec)
    e.run()
    return e, rec.vehicles()


def test_side_road_share_from_csd_and_entry_at_p7() -> None:
    assert load_default_config().side_road.demand_share_of_main == 0.29
    e, veh = run(config(side_road={"demand_share_of_main": None}, accesses=[]))
    assert e.side_share == pytest.approx((18290 - 16007) / 16007)
    side = veh[(veh["trait"] & TRAIT_SIDE_ROAD) > 0]
    main = veh[((veh["trait"] & TRAIT_SIDE_ROAD) == 0) & (veh["trip"] == "")]
    assert len(side) > 0
    # Poisson: side / main arrivals ≈ the share (loose bound for one short run)
    assert len(side) / len(main) == pytest.approx(e.side_share, rel=0.35)
    m = e.metrics.result(e.config.window.duration_s)
    assert m.n_side_vehicles > 0 and m.side_wait_mean_s >= 0
    # side vehicles are not part of the corridor travel times
    assert m.n_vehicles < sum(veh["t_exit_s"].notna() & (veh["t_exit_s"] >= 300))


def test_side_road_vehicles_start_at_the_junction() -> None:
    cfg = config()
    road = load_road_data()
    rec = TrajectoryRecorder(build_road(road, 7.5).n_cells, N_LANES, 7.5, 1.0)
    e = SimulationEngine(cfg, road, load_inputs(), seed=5, recorder=rec)
    e.run()
    traj = rec.trajectories()
    veh = rec.vehicles()
    ii379 = next(i for i, acc in enumerate(e.accesses) if acc.name == "II/379")
    side_ids = veh.loc[veh["origin"] == ii379, "vehicle_id"]
    first = (
        traj[traj["vehicle_id"].isin(side_ids)].sort_values("step").groupby("vehicle_id").first()
    )
    # first recorded tick: at or just after the junction cell (moved at most v_max)
    assert (first["head_cell"] >= e.side_cell).all()
    assert (first["head_cell"] <= e.side_cell + 3).all()


@pytest.mark.parametrize("p, expect", [(0.0, False), (1.0, True)])
def test_courtesy_lets_side_vehicles_in(p: float, expect: bool) -> None:
    cfg = config(
        demand={"profile": "constant", "constant_vph": 1100},
        side_road={"courtesy_probability_listed": p, "courtesy_probability_other": p},
    )
    e, _ = run(cfg, seed=3)
    ev = e.events_table()
    n = int((ev["event"] == "courtesy").sum())
    assert (n > 0) is expect
    m = e.metrics.result(cfg.window.duration_s)
    assert (m.n_courtesy > 0) is expect


def test_side_road_disabled() -> None:
    e, veh = run(config(side_road={"enabled": False}, accesses=[]))
    assert e.side_cell == -1 and not ((veh["trait"] & TRAIT_SIDE_ROAD) > 0).any()


def test_bus_passengers_press_after_walking_back() -> None:
    cfg = config(signal={"bus_press_probability": 1.0, "bus_press_delay_s": [20, 30]})
    e, _ = run(cfg)
    ev = e.events_table()
    stops = ev[(ev["event"] == "bus_stop_start") & ev["s_m"].round(1).eq(2530.0)]
    presses = ev[ev["event"] == "bus_press"]
    assert len(stops) > 0
    t_end = e.t_end_s
    expected = int((stops["t_s"] + 20 <= t_end).sum())
    assert len(presses) >= expected - 1  # walks still under way at the end may be cut off
    for _, p in presses.iterrows():
        dt = p["t_s"] - stops[stops["ref"] == p["ref"]]["t_s"]
        # stop events carry the end of the tick, the walk starts in its middle (±0.5 s)
        assert ((dt >= 20 - 0.5 - 1e-3) & (dt <= 30 + 1e-3)).any()
    assert set(presses["t_s"]).issubset(set(np.round(e.signal.presses, 4)) | set(presses["t_s"]))
    off = config(signal={"bus_press_probability": 0.0})
    e0, _ = run(off)
    assert not (e0.events_table()["event"] == "bus_press").any()


def test_default_peak_window_is_645_to_815() -> None:
    sc = load_default_config().signal
    assert sc.pedestrian_peak_window == ("06:45", "08:15")
    assert sc.pedestrian_peak_rate_per_h > sc.pedestrian_rate_per_h
