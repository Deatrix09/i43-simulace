"""Layer 6: pedestrian push-button signal and timetable buses."""

import numpy as np
import pandas as pd
import pytest
import simpy

from i43sim.config import (
    SimulationConfig,
    deep_merge,
    load_default_config_dict,
    load_inputs,
    load_road_data,
)
from i43sim.engine import N_LANES, SimulationEngine
from i43sim.events.buses import BusState, BusTrip, side_entry_ok, trips_from_data
from i43sim.events.signal import (
    PedestrianSignal,
    SignalParams,
    SignalPhase,
    pedestrian_process,
    signal_controller,
)
from i43sim.export import TrajectoryRecorder
from i43sim.road.loader import build_road

PARAMS = SignalParams(
    red_duration_s=10, request_delay_s=3, min_green_gap_s=30, pedestrian_rate_per_h=0
)


def a(*vals: int) -> np.ndarray:
    return np.array(vals, dtype=np.int64)


# ----------------------------------------------------------------------------- signal


def run_presses(presses: list[float], until: float = 400.0) -> PedestrianSignal:
    env = simpy.Environment()
    sig = PedestrianSignal(cell=10, params=PARAMS)
    env.process(signal_controller(env, sig))

    def pedestrians():  # type: ignore[no-untyped-def]
        for t in presses:
            yield env.timeout(t - env.now)
            sig.press(env.now)

    env.process(pedestrians())
    env.run(until=until)
    return sig


def test_single_press_delay_then_red() -> None:
    sig = run_presses([100.0])
    assert sig.red_intervals == [(103.0, 113.0)]
    assert sig.phase is SignalPhase.GREEN


def test_min_green_gap_between_reds() -> None:
    sig = run_presses([100.0, 120.0])
    # second press during green: red not before end of last red + 30 s
    assert sig.red_intervals == [(103.0, 113.0), (143.0, 153.0)]


def test_presses_during_request_or_red_are_absorbed() -> None:
    sig = run_presses([100.0, 101.0, 108.0])
    assert sig.red_intervals == [(103.0, 113.0)]
    assert len(sig.presses) == 3


def test_red_seconds_between() -> None:
    sig = run_presses([100.0, 200.0])
    assert sig.red_seconds_between(0, 400) == 20.0
    assert sig.red_seconds_between(108, 205) == 5.0 + 2.0


def test_pedestrian_poisson_rate_and_zero_rate() -> None:
    env = simpy.Environment()
    sig = PedestrianSignal(cell=0, params=SignalParams(10, 3, 30, 60.0))
    env.process(pedestrian_process(env, sig, np.random.default_rng(1)))
    env.run(until=100 * 3600)
    assert len(sig.presses) == pytest.approx(6000, rel=0.05)
    env2 = simpy.Environment()
    sig2 = PedestrianSignal(cell=0, params=PARAMS)
    env2.process(pedestrian_process(env2, sig2, np.random.default_rng(1)))
    env2.run(until=3600)
    assert sig2.presses == []


def test_signal_params_validation() -> None:
    with pytest.raises(ValueError):
        SignalParams(0, 3, 30, 10)
    with pytest.raises(ValueError):
        SignalParams(10, -1, 30, 10)


# ------------------------------------------------------------------------------ buses


def test_trips_from_data_window_and_stops() -> None:
    arrivals = load_inputs().buses.arrivals
    trips = trips_from_data(arrivals, "06:15", 8100)
    assert trips and all(0 <= t.entry_t_s < 8100 for t in trips)
    assert [t.entry_t_s for t in trips] == sorted(t.entry_t_s for t in trips)
    for t in trips:
        assert list(t.stop_s_m) == sorted(set(t.stop_s_m))
        assert all(s >= t.entry_s_m for s in t.stop_s_m)
    # line 313 at 07:24:07 calls Lipůvka twice in GTFS → served once
    t313 = next(
        t for t in trips if t.line == "313" and t.entry_t_s == 7 * 3600 + 24 * 60 + 7 - 22500
    )
    assert t313.stop_s_m == (894.4, 2530.0)


def test_bus_state_stops_and_dwells() -> None:
    trip = BusTrip("x", "301", 0.0, 0.0, (100.0,))
    st = BusState(trip=trip, stop_cells=(13,), t_enter_s=0.0)
    assert st.speed_cap(10, 1.0) == 3
    assert st.after_move(13, 0, 2.0, 1.0, lambda: 20.0)  # arrives → dwell until 22 s
    assert st.speed_cap(13, 10.0) == 0
    assert not st.after_move(13, 0, 10.0, 1.0, lambda: 99.0)
    assert st.speed_cap(13, 22.0) is None  # dwell over, no more stops
    assert st.stopped_s == 0.0
    st2 = BusState(trip=trip, stop_cells=(13,), t_enter_s=0.0)
    st2.after_move(8, 0, 1.0, 1.0, lambda: 20.0)  # standing in a queue, not at the stop
    assert st2.stopped_s == 1.0
    st3 = BusState(trip=trip, stop_cells=(13,), t_enter_s=0.0)
    assert st3.speed_cap(20, 1.0) is None  # inserted past the stop → skipped


def test_side_entry_needs_free_cells_and_safe_follower() -> None:
    # lane: vehicle A head 5 (len 1, v 2), vehicle B head 30 (len 2)
    heads, lens, speeds = a(5, 30), a(1, 2), a(2, 0)
    assert side_entry_ok(20, 2, heads, lens, speeds)  # cells 19–20 free, A's gap 13 ≥ 2
    assert not side_entry_ok(30, 2, heads, lens, speeds)  # occupied by B
    assert not side_entry_ok(29, 2, heads, lens, speeds)  # overlaps B's rear (cell 29)
    assert not side_entry_ok(7, 2, heads, lens, speeds)  # A would have to brake (gap 0 < 2)
    assert side_entry_ok(3, 1, a(), a(), a())


# ----------------------------------------------------------------------------- engine


def config(**overrides: object) -> SimulationConfig:
    base = deep_merge(
        load_default_config_dict(),
        {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 2700}},
    )
    return SimulationConfig.model_validate(deep_merge(base, overrides))


def run_recorded(cfg: SimulationConfig, seed: int) -> tuple[SimulationEngine, pd.DataFrame]:
    road = load_road_data()
    n_cells = build_road(road, cfg.grid.cell_length_m).n_cells
    rec = TrajectoryRecorder(n_cells, N_LANES, cfg.grid.cell_length_m, 1.0)
    e = SimulationEngine(cfg, road, load_inputs(), seed=seed, recorder=rec)
    e.run()
    return e, rec.trajectories()


def test_nobody_crosses_on_red_and_gap_is_kept() -> None:
    cfg = config(signal={"pedestrian_rate_per_h": 240}, buses={"enabled": False})
    e, traj = run_recorded(cfg, seed=2)
    sig = e.signal
    assert sig is not None and len(sig.red_intervals) > 20
    starts = np.array([s for s, _ in sig.red_intervals])
    ends = np.array([b for _, b in sig.red_intervals])
    assert (starts[1:] - ends[:-1] >= 30 - 1e-9).all()
    assert np.allclose(ends - starts, 10)
    # crossing moves: head before the signal cell in step k-1, at/after it in step k
    t = traj.sort_values(["vehicle_id", "step"])
    prev = t.groupby("vehicle_id")["head_cell"].shift(1)
    crossed = t[(prev < sig.cell) & (t["head_cell"] >= sig.cell)]
    assert len(crossed) > 0
    tick_time = crossed["step"].to_numpy() + 0.5  # tick k is processed at (k + 0.5) s
    on_red = ((tick_time[:, None] >= starts) & (tick_time[:, None] < ends)).any(axis=1)
    assert not on_red.any()


def test_signal_creates_queue_in_signal_zone() -> None:
    on = SimulationEngine(
        config(signal={"pedestrian_rate_per_h": 120}, buses={"enabled": False}),
        load_road_data(), load_inputs(), seed=3,
    ).run().metrics  # fmt: skip
    off = SimulationEngine(
        config(signal={"enabled": False}, buses={"enabled": False}),
        load_road_data(), load_inputs(), seed=3,
    ).run().metrics  # fmt: skip
    assert on.n_red_phases > 0 and 0 < on.red_time_share < 1
    assert on.queue_zone_max_m["semafor"] > 0
    assert off.n_red_phases == 0
    assert on.queue_zone_mean_m["semafor"] > off.queue_zone_mean_m["semafor"]
    assert on.mean_travel_time_s > off.mean_travel_time_s


def test_buses_serve_all_stops_and_leave() -> None:
    e, traj = run_recorded(config(signal={"enabled": False}), seed=4)
    ev = e.events_table()
    exited = set(ev.loc[ev["event"] == "bus_exit", "ref"])
    trips = {t.trip_id: t for t in e.bus_trips}
    assert {"301", "313", "152"} <= {trips[r].line for r in exited}
    for ref in exited:
        n_stops = (ev["event"].eq("bus_stop_start") & ev["ref"].eq(ref)).sum()
        assert n_stops == len(trips[ref].stop_s_m)
    # dwell: a bus stands in its stop cell for at least min dwell − 1 ticks
    stop_cell = e.road.cell_of(2530.0)
    bus_rows = traj[traj["kind"] == 5]
    at_stop = bus_rows[(bus_rows["head_cell"] == stop_cell) & (bus_rows["speed_cells"] == 0)]
    per_bus = at_stop.groupby("vehicle_id").size()
    assert (per_bus >= 15 - 1).all() and len(per_bus) > 0
    m = e.metrics.result(e.config.window.duration_s)
    assert m.n_buses > 0 and m.bus_travel_time_s > 0 and m.bus_lost_time_s >= 0
    # buses are not counted among the demand vehicles
    assert m.n_vehicles + m.n_buses <= e.n_exited


def test_default_run_reproducible_with_signal_and_buses() -> None:
    cfg = config()
    r1 = SimulationEngine(cfg, load_road_data(), load_inputs(), seed=5).run().metrics
    r2 = SimulationEngine(cfg, load_road_data(), load_inputs(), seed=5).run().metrics
    assert r1 == r2
