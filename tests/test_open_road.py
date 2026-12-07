"""Layer 3: open road – cell maps, open-lane NaSch, demand, engine, export."""

from pathlib import Path

import numpy as np
import pytest

from i43sim import units
from i43sim.ca.nasch import FREE_GAP, gaps_open, step_open
from i43sim.config import (
    SimulationConfig,
    deep_merge,
    load_default_config,
    load_default_config_dict,
    load_inputs,
    load_road_data,
)
from i43sim.engine import N_LANES, RandomStreams, SimulationEngine
from i43sim.events.arrivals import DemandProfile, arrival_times, build_demand
from i43sim.export import (
    TrajectoryRecorder,
    read_events,
    read_meta,
    read_occupancy,
    read_trajectories,
)
from i43sim.road.loader import build_road
from i43sim.vehicles.fleet import Fleet, VehicleMix
from i43sim.vehicles.types import VehicleKind, build_vehicle_types, vmax_map_for


def a(*vals: int) -> np.ndarray:
    return np.array(vals, dtype=np.int64)


# ------------------------------------------------------------------------------- road


@pytest.mark.parametrize("cell", [7.5, 2.5])
def test_cell_maps_match_reference(cell: float) -> None:
    data = load_road_data()
    road = build_road(data, cell)
    ref = data.cell_maps[f"{cell:g}"]  # type: ignore[index]
    lane_range = road.cell_range(road.points_s_m["P2"], road.points_s_m["P4"])
    maps = road.build_cell_maps(lane_range)
    vmax = [units.vmax_cells(v, cell, 1.0) for v in maps.speed_limit_kmh]
    assert vmax == ref.vmax_car_cells_per_s
    assert maps.lanes.tolist() == ref.lanes
    assert maps.grade_pct.tolist() == ref.grade_pct
    assert road.n_cells == ref.n_cells


def test_limit_override_s6() -> None:
    road = build_road(load_road_data(), 7.5)
    maps = road.build_cell_maps(None, {s: 70 for s in ("U2", "U3", "U4", "U5")})
    a_, b_ = road.cell_range(1223.1, 1978.2)
    assert set(maps.speed_limit_kmh[a_:b_]) == {70}
    assert maps.speed_limit_kmh[0] == 50 and maps.speed_limit_kmh[-1] == 50
    with pytest.raises(KeyError):
        road.build_cell_maps(None, {"U9": 70})


def test_cell_of_point() -> None:
    road = build_road(load_road_data(), 7.5)
    assert road.cell_of_point("P6") == 331
    assert road.cell_of_point("P8") == road.n_cells
    with pytest.raises(ValueError):
        road.cell_of(3000.0)


def test_vehicle_types_and_caps() -> None:
    cfg = load_default_config()
    types = build_vehicle_types(load_inputs(), cfg.vehicles, 7.5)
    assert types[VehicleKind.SOUPRAVA].length_cells == 3
    assert types[VehicleKind.SOUPRAVA].is_heavy
    assert not types[VehicleKind.AUTO].is_heavy
    limits = np.array([50.0, 90.0])
    assert vmax_map_for(types[VehicleKind.AUTO], limits, 2.5, 1.0).tolist() == [6, 10]
    assert vmax_map_for(types[VehicleKind.SOUPRAVA], limits, 2.5, 1.0).tolist() == [6, 9]


# -------------------------------------------------------------------------- open lane


def test_gaps_open() -> None:
    # heads 2 (len 1), 6 (len 3 → occupies 4..6), 10 (len 1)
    x, lens = a(2, 6, 10), a(1, 3, 1)
    assert gaps_open(x, lens, a()).tolist() == [1, 3, FREE_GAP]
    # blocked cell 8 limits the second vehicle and the third is past it
    assert gaps_open(x, lens, a(8)).tolist() == [1, 1, FREE_GAP]
    with pytest.raises(RuntimeError):
        gaps_open(a(2, 3), a(1, 2), a())  # overlap


def test_step_open_stops_before_blocked_cell() -> None:
    rng = np.random.default_rng(0)
    x, v, lens = a(0), a(0), a(1)
    for _ in range(20):
        x, v = step_open(x, v, lens, a(3), np.zeros(1), a(10), rng)
    assert x.tolist() == [9] and v.tolist() == [0]


def test_step_open_no_collisions_and_exit() -> None:
    rng = np.random.default_rng(1)
    x, lens = a(0, 3, 7, 12, 20), a(1, 3, 1, 2, 1)
    v = np.zeros(5, dtype=np.int64)
    p = np.full(5, 0.3)
    for _ in range(60):
        x_new, v_new = step_open(x, v, lens, np.full(x.size, 3), p, a(), rng)
        rears = x_new - lens + 1
        assert np.all(rears[1:] > x_new[:-1])  # no overlap, order kept
        x, v = x_new, v_new
    assert x.min() > 60  # everybody moved on (open road, nothing ahead)


# ------------------------------------------------------------------------------ fleet


def test_fleet_spawn_remove_occupancy() -> None:
    types = build_vehicle_types(load_inputs(), load_default_config().vehicles, 7.5)
    f = Fleet()
    f.spawn(types[VehicleKind.AUTO], 0, head_cell=10, speed=2, t_s=1.0, vid=0)
    f.spawn(types[VehicleKind.SOUPRAVA], 0, head_cell=2, speed=1, t_s=2.0, vid=1, t_arrival_s=0.5)
    assert f.head_cell.tolist() == [2, 10] and f.vid.tolist() == [1, 0]
    assert f.t_arrival_s.tolist() == [0.5, 1.0]
    occ = f.occupancy(12, 2)
    assert occ[0, 0:3].tolist() == [1, 1, 1] and occ[0, 10] == 0 and occ[1].max() == -1
    g = f.remove(f.vid == 1)
    assert g.vid.tolist() == [0] and f.size == 2


# ----------------------------------------------------------------------------- demand


def test_vehicle_mix_sampling_and_heavy_share() -> None:
    mix = VehicleMix([{VehicleKind.AUTO: 3.0, VehicleKind.SOUPRAVA: 1.0}], 900.0)
    rng = np.random.default_rng(2)
    draws = [mix.sample(0.0, rng) for _ in range(20_000)]
    assert np.mean([d == VehicleKind.SOUPRAVA for d in draws]) == pytest.approx(0.25, abs=0.01)
    heavy = mix.with_heavy_share(0.05, {VehicleKind.SOUPRAVA})
    assert heavy.shares_at(0.0)[VehicleKind.SOUPRAVA] == pytest.approx(0.05)


def test_build_demand_alignment_and_units() -> None:
    base = load_default_config()
    cfg = base.model_copy(
        update={"demand": base.demand.model_copy(update={"heavy_share": None, "scale_profile": []})}
    )
    inputs = load_inputs()
    profile, mix = build_demand(inputs, cfg.demand, cfg.vehicles, "06:15")
    q = {x.start: x for x in inputs.demand.quarter_hourly}
    assert profile.rate_vph(0.0) == pytest.approx(q["06:15"].total_vph)
    assert profile.rate_vph(4.5 * 900) == pytest.approx(q["07:15"].total_vph)
    # hourly intensity 7–8 h = 619.5 veh/h (podklady) → mean rate of its four quarters
    assert np.mean([q[s].total_vph for s in ("07:00", "07:15", "07:30", "07:45")]) == (
        pytest.approx(619.5, abs=0.2)
    )
    share = mix.shares_at(4.5 * 900)[VehicleKind.SOUPRAVA]
    assert share == pytest.approx(q["07:15"].by_type_vph["souprava"] / q["07:15"].total_vph)


def test_demand_time_factors_and_extension_to_10() -> None:
    cfg = load_default_config()
    inputs = load_inputs()
    profile, _ = build_demand(inputs, cfg.demand, cfg.vehicles, "05:45")
    q = {x.start: x.total_vph for x in inputs.demand.quarter_hourly}
    h9 = next(h.total_vph for h in inputs.demand.hourly if h.start == "09:00")
    at = lambda clock: profile.rate_vph(units.clock_to_s(clock) - units.clock_to_s("05:45"))  # noqa: E731
    assert at("05:45") == pytest.approx(q["05:45"] * 1.4)
    assert at("06:15") == pytest.approx(q["06:15"] * 1.7)
    assert at("06:30") == pytest.approx(q["06:30"] * 2.05)
    assert at("06:30") >= 1100  # zadavatel 11/2026: od 6:30 aspoň 1 100 voz/h
    assert at("07:30") == pytest.approx(q["07:30"] * 2.05)
    assert at("08:30") == pytest.approx(q["08:30"] * 1.45)
    assert at("09:30") == pytest.approx(h9)  # beyond the quarter-hourly data: hourly TP 189
    peak = [at(c) for c in ("06:45", "07:00", "07:30", "08:00")]
    rest = [at(c) for c in ("06:00", "08:15", "08:45", "09:00", "09:45")]
    assert min(peak) > max(rest)
    assert min(at(c) for c in ("06:00", "08:30", "09:00", "09:30")) == at("09:30")


def test_poisson_counts_match_profile() -> None:
    profile = DemandProfile(900.0, (400.0, 800.0))
    counts = []
    for seed in range(40):
        t = np.array(arrival_times(profile, 1800.0, np.random.default_rng(seed)))
        counts.append(((t < 900).sum(), (t >= 900).sum()))
    c = np.array(counts, dtype=float)
    # expected 100 and 200 per quarter; mean of 40 samples within ±4 standard errors
    for col, lam in ((0, 100.0), (1, 200.0)):
        assert abs(c[:, col].mean() - lam) < 4 * np.sqrt(lam / 40)
    assert profile.expected_count(0, 1800) == pytest.approx(300.0)


# ----------------------------------------------------------------------------- engine


def short_config(**overrides: object) -> SimulationConfig:
    base = load_default_config_dict()
    merged = deep_merge(
        base, {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 1200}}
    )
    return SimulationConfig.model_validate(deep_merge(merged, overrides))


def test_random_streams_independent() -> None:
    s1, s2 = RandomStreams.from_seed(1), RandomStreams.from_seed(1)
    assert s1.arrivals.random() == s2.arrivals.random()
    assert RandomStreams.from_seed(1).ca.random() != RandomStreams.from_seed(1).arrivals.random()


def test_engine_conservation_and_reproducibility() -> None:
    cfg = short_config()
    road, inputs = load_road_data(), load_inputs()
    e1 = SimulationEngine(cfg, road, inputs, seed=7)
    r1 = e1.run()
    # every arrival is either still waiting, on the road, or has left: nothing is lost
    assert e1.n_arrived == (
        len(e1.entry_queue)
        + sum(len(a.queue) for a in e1.accesses)
        + len(e1.pending_buses)
        + len(e1.in_bay)
        + e1.fleet.size
        + e1.n_exited
    )
    assert e1.next_vid == e1.fleet.size + e1.n_exited
    assert e1.n_exited > 0
    r2 = SimulationEngine(cfg, road, inputs, seed=7).run()
    assert r1.metrics == r2.metrics
    r3 = SimulationEngine(cfg, road, inputs, seed=8).run()
    assert r1.metrics != r3.metrics
    assert r1.features_not_modelled == ()


def test_engine_free_flow_travel_time() -> None:
    """p = 0, tiny demand: cars do not interact → deterministic travel times."""
    cfg = short_config(
        demand={"profile": "constant", "constant_vph": 30, "mix": "daily"},
        grade={"enabled": False},  # climb cap tested in test_grade.py
        signal={"enabled": False},  # signal and buses tested in test_signal_buses.py
        buses={"enabled": False},
        side_road={"enabled": False},  # accesses / pedestrians tested in test_accesses.py
        accesses=[],
        pedestrians={"enabled": False},
        vehicles={"p_slowdown": dict.fromkeys(
            ("auto", "dodavka", "lehke_nakladni", "nakladni_solo", "souprava", "autobus"), 0.0
        )},
    )  # fmt: skip
    road, inputs = load_road_data(), load_inputs()
    engine = SimulationEngine(cfg, road, inputs, seed=3)
    result = engine.run()

    def road_time_s(kind: VehicleKind) -> int:
        """Independent re-implementation of a lone vehicle's trip with p = 0.

        The vehicle is inserted with its rear in cell 0 and moves already in the insertion
        tick; road time = exit tick − insertion tick.
        """
        vmax = engine.vmax_table[int(kind)]
        x = engine.types[kind].length_cells - 1
        v = int(vmax[x])
        ticks = 0
        while x < vmax.size:
            v = min(v + 1, int(vmax[x]))
            x += v
            ticks += 1
        return ticks - 1

    times = [road_time_s(k) for k in engine.types if k != VehicleKind.AUTOBUS]
    t_auto = road_time_s(VehicleKind.AUTO)
    assert result.metrics.n_vehicles > 0
    assert min(times) <= result.metrics.mean_travel_time_road_s <= max(times)
    assert result.metrics.max_queue_length_m == 0.0
    # free-flow time ≈ length / speed, sanity check of units (between 54 and 81 km/h)
    assert 2737.5 / units.kmh_to_ms(81) < t_auto < 2737.5 / units.kmh_to_ms(54)


def test_engine_throughput_matches_demand() -> None:
    cfg = short_config(demand={"profile": "constant", "constant_vph": 600})
    result = SimulationEngine(cfg, load_road_data(), load_inputs(), seed=4).run()
    assert result.metrics.throughput_vph == pytest.approx(600, rel=0.15)
    assert result.metrics.n_arrivals == pytest.approx(200, rel=0.25)


def test_export_roundtrip(tmp_path: Path) -> None:
    cfg = short_config()
    road, inputs = load_road_data(), load_inputs()
    n_cells = build_road(road, 7.5).n_cells
    rec = TrajectoryRecorder(n_cells, N_LANES, 7.5, 1.0)
    result = SimulationEngine(cfg, road, inputs, seed=5, label="T[x=1]", recorder=rec).run(tmp_path)
    assert result.output_dir is not None
    d = Path(result.output_dir)
    assert d.name == "run_5" and d.parent.name == "T_x=1"
    meta = read_meta(d)
    assert meta.n_steps == 1500 and meta.n_cells == 365 and meta.seed == 5
    assert meta.features_not_modelled == []
    events = read_events(d)
    assert set(events["event"]) >= {"button_press", "red_start", "red_end"}
    traj = read_trajectories(d)
    assert list(traj.columns)[:3] == ["step", "t_s", "vehicle_id"]
    assert (traj["s_m"] == (traj["head_cell"] + 1) * 7.5).all()
    occ = read_occupancy(d)
    assert occ["speed"].shape == (1500, N_LANES, 365)
    # occupancy and trajectories agree on the number of vehicle heads per tick
    k = 1000
    heads = traj[traj["step"] == k]
    assert (occ["speed"][k, heads["lane"].to_numpy(), heads["head_cell"].to_numpy()] >= 0).all()
