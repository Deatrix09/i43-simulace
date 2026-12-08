"""Side accesses (parking lot, local street, II/379), left turns across the opposite stream,
pedestrians at the signal and at the zebra; export for the viewer."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from i43sim.config import (
    SimulationConfig,
    deep_merge,
    load_default_config_dict,
    load_inputs,
    load_road_data,
)
from i43sim.engine import N_LANES, SimulationEngine
from i43sim.events.accesses import OncomingStream, opposite_share
from i43sim.events.arrivals import DemandProfile
from i43sim.events.pedestrians import Crossing, PedGroup, draw_group, zebra_safe
from i43sim.export import TrajectoryRecorder, read_pedestrians
from i43sim.export_viewer import export_for_viewer
from i43sim.road.loader import build_road


def test_oncoming_gaps_follow_poisson() -> None:
    lam_vph = 600.0
    s = OncomingStream(DemandProfile(900.0, (lam_vph,)), np.random.default_rng(1))
    times = np.sort(np.random.default_rng(2).uniform(0, 200_000, 4000))
    ok = np.mean([s.gap_ok(float(t), 4.1) for t in times])
    assert ok == pytest.approx(math.exp(-lam_vph / 3600 * 4.1), abs=0.03)
    assert opposite_share(0.6) == pytest.approx(0.4 / 0.6)


def test_zebra_safe_and_crossing_state() -> None:
    a = lambda *v: np.array(v, dtype=np.int64)  # noqa: E731
    assert zebra_safe(50, a(), a(), a())
    assert not zebra_safe(50, a(51), a(3), a(0))  # truck body over the zebra
    assert not zebra_safe(50, a(47), a(1), a(3))  # gap 2 < speed 3: cannot stop
    assert zebra_safe(50, a(46), a(1), a(3))  # gap 3 ≥ 3
    c = Crossing("Z", "zebra", 50, 375.0, 7.0)
    g = PedGroup("Z", 2, 10.0, 1, 1.4)
    c.waiting.append(g)
    assert c.start_all_waiting(12.0) == 1 and g.t_end_s == pytest.approx(17.0)
    assert c.occupied(16.9) and not c.occupied(17.0)
    c.finish(17.0)
    assert c.done == [g]
    grp = draw_group("Z", 0.0, np.random.default_rng(0), (1, 3), (1.0, 1.5))
    assert 1 <= grp.size <= 3 and 1.0 <= grp.speed_ms <= 1.5 and grp.direction in (-1, 1)


def config(**overrides: object) -> SimulationConfig:
    base = deep_merge(
        load_default_config_dict(),
        {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 2400},
         "demand": {"scale_profile": []}},
    )  # fmt: skip
    return SimulationConfig.model_validate(deep_merge(base, overrides))


def run(cfg: SimulationConfig, seed: int = 4) -> tuple[SimulationEngine, TrajectoryRecorder]:
    road = load_road_data()
    rec = TrajectoryRecorder(build_road(road, 7.5).n_cells, N_LANES, 7.5, 1.0)
    e = SimulationEngine(cfg, road, load_inputs(), seed=seed, recorder=rec)
    e.run()
    return e, rec


def accesses(parking_share: float, street_in: float = 0.0) -> list[dict[str, object]]:
    base = load_default_config_dict()["accesses"]
    out = []
    for a in base:
        a = dict(a)
        if a["name"] == "parkoviste":
            a["turn_out_share"] = parking_share
        else:
            a["turn_out_share"] = 0.0
            a["inflow_share_of_main"] = street_in
        out.append(a)
    return out


def test_parking_turn_offs_stop_at_the_access_and_park() -> None:
    e, rec = run(config(accesses=accesses(0.3)))
    park = next(a for a in e.accesses if a.name == "parkoviste")
    assert park.n_out > 10 and e.n_parked == park.n_out
    veh = rec.vehicles()
    turning = veh[veh["exit_idx"] == e.accesses.index(park)]
    traj = rec.trajectories()
    last = traj[traj["vehicle_id"].isin(turning["vehicle_id"])].groupby("vehicle_id")["head_cell"]
    assert (last.max() <= park.cell).all()  # nobody drove past its access
    # only cars and vans turn into the parking lot
    assert set(turning["kind"].unique()) <= {0, 1}
    ev = e.events_table()
    assert int((ev["event"] == "turn_off").sum()) == park.n_out
    # drivers walk to the signalised crossing (park & ride)
    peds = e.pedestrians_table()
    assert (peds["source"] == "parking").sum() > 0


def test_left_turn_waits_for_the_opposite_stream() -> None:
    free, _ = run(config(accesses=accesses(0.3), turns={"opposite_share_of_main": 0.0}))
    busy, _ = run(config(accesses=accesses(0.3), turns={"opposite_share_of_main": 3.0}))
    m0 = free.metrics.result(2400)
    m1 = busy.metrics.result(2400)
    assert m0.left_turn_wait_mean_s < 1.0
    assert m1.left_turn_wait_mean_s > m0.left_turn_wait_mean_s + 2.0
    # a waiting left-turner blocks the single lane: slower corridor
    assert m1.mean_travel_time_s > m0.mean_travel_time_s


def test_local_street_inflow_needs_both_gaps() -> None:
    e, rec = run(config(accesses=accesses(0.0, street_in=0.05)))
    street = next(i for i, a in enumerate(e.accesses) if a.name == "ulice_u_prechodu")
    veh = rec.vehicles()
    joined = veh[veh["origin"] == street]
    assert len(joined) == e.accesses[street].n_in > 0
    first = (
        rec.trajectories()
        .query("vehicle_id in @joined.vehicle_id")
        .sort_values("step")
        .groupby("vehicle_id")["head_cell"]
        .first()
    )
    assert (first >= e.accesses[street].cell).all()
    blocked, _ = run(
        config(accesses=accesses(0.0, street_in=0.05), turns={"opposite_share_of_main": 6.0})
    )
    s2 = next(a for a in blocked.accesses if a.name == "ulice_u_prechodu")
    assert len(s2.queue) + s2.n_in > 0
    assert s2.n_in < e.accesses[street].n_in  # far fewer gaps in a dense opposite stream


def test_signal_pedestrians_cross_only_on_their_green() -> None:
    e, _ = run(config(signal={"pedestrian_rate_per_h": 120, "pedestrian_peak_rate_per_h": 120}))
    assert e.signal is not None
    peds = e.pedestrians_table()
    sig = peds[(peds["crossing"] == "P6") & peds["t_start_s"].notna()]
    assert len(sig) > 20
    green = e.config.pedestrians.signal_green_s
    pause = e.config.signal.all_red_before_ped_s
    reds = np.array([*e.signal.red_intervals, (e.signal.red_since_s, math.inf)])
    for t in sig["t_start_s"].to_numpy(np.float64):
        inside = (reds[:, 0] + pause - 1.0 <= t) & (t <= reds[:, 0] + pause + green + 1.0)
        assert inside.any(), t
    assert (sig["t_start_s"] >= sig["t_arrive_s"] - 1e-3).all()
    assert (sig["t_end_s"] > sig["t_start_s"]).all()


def test_no_vehicle_crosses_the_zebra_while_people_are_on_it() -> None:
    cfg = config(pedestrians={"zebras": [{"point": "ZEBRA_LIP", "rate_per_h": 200,
                                          "peak_rate_per_h": 200}]})  # fmt: skip
    e, rec = run(cfg)
    zebra = next(c for c in e.crossings if c.kind == "zebra")
    groups = [g for g in zebra.all_groups() if g.t_start_s == g.t_start_s]
    assert len(groups) > 30
    traj = rec.trajectories().sort_values(["vehicle_id", "step"])
    prev = traj.groupby("vehicle_id")["head_cell"].shift(1)
    crossed = traj[(prev < zebra.cell) & (traj["head_cell"] >= zebra.cell)]
    for t in crossed["t_s"].to_numpy(np.float64):
        # the move happened in the tick ending at t (tick at t − 0.5); people on the road then?
        on_road = [g for g in groups if g.t_start_s <= t - 1.0 and t - 0.5 < g.t_end_s]
        assert not on_road, t
    waits = [g.t_start_s - g.t_arrive_s for g in groups]
    assert min(waits) >= 0


def test_pedestrians_and_turns_reach_the_viewer(tmp_path: Path) -> None:
    cfg = config(accesses=accesses(0.3))
    road = load_road_data()
    rec = TrajectoryRecorder(build_road(road, 7.5).n_cells, N_LANES, 7.5, 1.0)
    e = SimulationEngine(cfg, road, load_inputs(), seed=4, recorder=rec)
    res = e.run(tmp_path / "out")
    assert res.output_dir is not None
    d = Path(res.output_dir)
    peds = read_pedestrians(d)
    assert len(peds) > 0 and set(peds["crossing"]) <= {"P6", "ZEBRA_LIP"}
    out = tmp_path / "runs" / "x"
    export_for_viewer(d, out)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert {a["name"] for a in m["accesses"]} == {
        "II/379",
        "parkoviste",
        "ulice_u_zs",
        "ulice_u_prechodu",
    }
    assert [c["code"] for c in m["crossings"]] == ["P6", "ZEBRA_LIP"]
    assert len(m["pedestrians"]) > 0 and len(m["pedestrians"][0]) == 7
    assert len(m["turns"]) == next(a.n_out for a in e.accesses if a.name == "parkoviste")
    assert "parked" in m["series"]["layout"] and "pedestrians_on_road" in m["series"]["layout"]
    assert {"origin", "exit"} <= set(m["vehicles"]["layout"])
    assert isinstance(pd.DataFrame(m["pedestrians"]), pd.DataFrame)
