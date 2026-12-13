"""Prostředí SimPy krokované společně s buňkovým automatem v každém časovém kroku."""

from __future__ import annotations

import dataclasses
import functools
import math
from collections import deque
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd
import simpy
from numpy.typing import NDArray

import i43sim
from i43sim import units
from i43sim.ca import (
    FREE_GAP,
    LEFT,
    RIGHT,
    GradeParams,
    LaneChangeParams,
    MergeParams,
    MergeStrategy,
    apply_climb_cap,
    climb_cap_cells,
    draw_climb_speed_kmh,
    entry_lane,
    lane_change_step,
    step_open,
)
from i43sim.config import SimulationConfig
from i43sim.events import (
    Access,
    Arrival,
    BusState,
    BusTrip,
    Crossing,
    OncomingStream,
    PedestrianSignal,
    SignalParams,
    SignalPhase,
    arrival_process,
    build_demand,
    bus_dispatcher,
    draw_dwell_time_s,
    draw_group,
    opposite_share,
    pedestrian_process,
    scaled_profile,
    side_entry_ok,
    signal_controller,
    trips_from_data,
    zebra_safe,
)
from i43sim.export import (
    EVENT_COLUMNS,
    FILES,
    PEDESTRIAN_COLUMNS,
    AccessMeta,
    CrossingMeta,
    ExportMeta,
    PolylinePoint,
    SegmentMeta,
    TrajectoryRecorder,
    VehicleTypeMeta,
    run_dir,
    write_run,
)
from i43sim.metrics import MetricsCollector, QueueDefinition, RunMetrics
from i43sim.road import build_road
from i43sim.schemas import InputsData, RoadData
from i43sim.vehicles import (
    TRAIT_COURTEOUS,
    TRAIT_CUT_IN,
    TRAIT_LEFT_HEAVY,
    TRAIT_SIDE_ROAD,
    TRAIT_ZIP_LEFT,
    Fleet,
    VehicleKind,
    build_vehicle_types,
    vmax_map_for,
)

TURNING_KINDS: frozenset[VehicleKind] = frozenset({VehicleKind.AUTO, VehicleKind.DODAVKA})
N_LANES = 2


@dataclass(frozen=True, slots=True)
class _BayBus:
    vid: int
    cell: int
    t_arrival_s: float
    climb_cap: float


@dataclass(frozen=True, slots=True)
class RandomStreams:
    """Nezávislé generátory náhodných čísel NumPy odvozené z jednoho seedu běhu."""

    arrivals: np.random.Generator
    ca: np.random.Generator
    pedestrians: np.random.Generator
    buses: np.random.Generator
    heavy: np.random.Generator
    behavior: np.random.Generator
    side: np.random.Generator
    oncoming: np.random.Generator
    zipper: np.random.Generator

    @classmethod
    def from_seed(cls, seed: int) -> RandomStreams:
        """Vytvoří deterministické podřízené proudy ze seedu ``seed``."""
        return cls(*(np.random.default_rng(c) for c in np.random.SeedSequence(seed).spawn(9)))


class StateRecorder(Protocol):
    """Přijímá stav vozového parku po každém zaznamenaném kroku."""

    def record(self, step: int, t_s: float, state: Fleet) -> None:
        """Uloží krok ``step`` v simulačním čase ``t_s`` [s]."""
        ...


@dataclass(frozen=True, slots=True)
class RunResult:
    """Výsledek jednoho simulačního běhu."""

    label: str
    seed: int
    metrics: RunMetrics
    output_dir: str | None


class SimulationEngine:
    """Spouští jednu variantu scénáře s jedním seedem (události SimPy + kroky CA)."""

    def __init__(
        self,
        config: SimulationConfig,
        road_data: RoadData,
        inputs: InputsData,
        seed: int,
        label: str = "run",
        recorder: StateRecorder | None = None,
        scenario_id: str = "S0",
    ) -> None:
        self.config = config
        self.road_data = road_data
        self.inputs = inputs
        self.seed = seed
        self.label = label
        self.recorder = recorder
        self.scenario_id = scenario_id
        self._ready = False

    # ------------------------------------------------------------------------ setup

    def setup(self) -> None:
        """Sestaví silnici, tabulky vozidel, semafor, autobusy, vjezdy, přechody a procesy."""
        self.dt = self.config.grid.time_step_s
        self.cell_m = self.config.grid.cell_length_m
        self.streams = RandomStreams.from_seed(self.seed)
        self.t_end_s = self.config.window.warmup_s + self.config.window.duration_s
        self._setup_road()
        self._setup_signal_and_buses()
        self._setup_accesses()
        self._setup_crossings()
        self._setup_processes()
        self._ready = True

    def _setup_road(self) -> None:
        cfg = self.config
        self.road = build_road(self.road_data, self.cell_m)
        overrides = (
            {s: cfg.speed_limits.climb_limit_kmh for s in cfg.speed_limits.climb_segments}
            if cfg.speed_limits.climb_limit_kmh is not None
            else {}
        )
        lane_range = (
            self.road.cell_range(
                self.road.points_s_m[cfg.lanes.second_lane_start_point],
                self.road.points_s_m[cfg.lanes.second_lane_end_point],
            )
            if cfg.lanes.two_lanes_enabled
            else None
        )
        self.maps = self.road.build_cell_maps(lane_range, overrides)
        self.merge: MergeParams | None = None
        self._zip_decision: dict[int, bool] = {}
        if lane_range is not None:
            pts = self.road.points_s_m
            zone_a, zone_b = cfg.merge.zip_zone_points
            zip_cells = round(abs(pts[zone_b] - pts[zone_a]) / self.cell_m)
            early = cfg.merge.early_merge_distance_m
            self.merge = MergeParams.build(
                MergeStrategy(cfg.merge.strategy),
                lane_start_cell=lane_range[0],
                lane_end_cell=lane_range[1],
                zip_zone_cells=zip_cells,
                early_merge_cells=None if early is None else round(early / self.cell_m),
                cut_in_cells=round(cfg.merge.cut_in_distance_m / self.cell_m),
                zip_merge_cells=None
                if cfg.merge.zip_merge_m is None
                else max(1, round(cfg.merge.zip_merge_m / self.cell_m)),
            )
            self.lane_params = LaneChangeParams(
                rule_set=cfg.lanes.rule_set,
                lookahead_extra_cells=cfg.lanes.lookahead_extra_cells,
                p_change=cfg.lanes.p_change,
                trucks_keep_right=cfg.lanes.trucks_keep_right,
            )
        self.n_cells = self.road.n_cells
        self.types = build_vehicle_types(self.inputs, cfg.vehicles, self.cell_m)
        n_kinds = max(int(k) for k in VehicleKind) + 1
        self.vmax_table = np.zeros((n_kinds, self.n_cells), dtype=np.int64)
        for kind, vt in self.types.items():
            self.vmax_table[int(kind)] = vmax_map_for(
                vt, self.maps.speed_limit_kmh, self.cell_m, self.dt
            )
        car_vmax = self.vmax_table[int(VehicleKind.AUTO)]
        self.free_flow_s = float(np.sum(self.dt / np.maximum(car_vmax, 1)))
        self.vmax_lookback = self.vmax_table.max(axis=0)
        self.heavy_by_kind = np.zeros(n_kinds, dtype=bool)
        for kind, vt in self.types.items():
            self.heavy_by_kind[int(kind)] = vt.is_heavy
        self.slow_by_kind = self.heavy_by_kind.copy()
        self.slow_by_kind[int(VehicleKind.AUTOBUS)] = True
        self.grade: GradeParams | None = None
        if cfg.grade.enabled:
            g = cfg.grade
            self.grade = GradeParams(
                climb_cells=self.road.cell_range(
                    self.road.points_s_m[g.climb_start_point],
                    self.road.points_s_m[g.climb_end_point],
                ),
                climb_kinds=frozenset(VehicleKind.from_data_name(t) for t in g.climb_types),
                loaded_kinds=frozenset(VehicleKind.from_data_name(t) for t in g.loaded_types),
                loaded_share=g.loaded_share,
                loaded_climb_kmh=g.loaded_climb_kmh,
                other_climb_kmh=g.other_climb_kmh,
                rounding=g.vmax_rounding,
            )
        self.profile, self.mix = build_demand(
            self.inputs, cfg.demand, cfg.vehicles, cfg.window.start_clock
        )

    def _setup_signal_and_buses(self) -> None:
        cfg = self.config
        self.signal: PedestrianSignal | None = None
        if cfg.signal.enabled:
            sc = cfg.signal
            timing = (
                sc.red_duration_s,
                sc.request_delay_s,
                sc.min_green_gap_s,
                sc.pedestrian_rate_per_h,
            )
            if any(v is None for v in timing):
                raise ValueError("signal: chybějící parametry v konfiguraci")
            red, delay, gap, rate = (float(v) for v in timing if v is not None)
            peak_window = None
            if sc.pedestrian_peak_window is not None:
                t0 = units.clock_to_s(cfg.window.start_clock)
                a, b = (units.clock_to_s(c) - t0 for c in sc.pedestrian_peak_window)
                peak_window = (float(a), float(b))
            self.signal = PedestrianSignal(
                cell=self.road.cell_of_point(sc.point),
                params=SignalParams(
                    red, delay, gap, rate, sc.pedestrian_peak_rate_per_h, peak_window
                ),
            )
        self.bus_states: dict[int, BusState] = {}
        self.pending_buses: list[BusTrip] = []
        self.bus_trips: list[BusTrip] = []
        self.events: list[tuple[float, str, float, str]] = []
        stop_s = {s.name: s.s_m for s in self.inputs.buses.stops}
        unknown = set(cfg.buses.bay_capacity) - set(stop_s)
        if unknown:
            raise ValueError(f"buses.bay_capacity: neznámé zastávky {sorted(unknown)}")
        self.bay_capacity = {
            self.road.cell_of(stop_s[n]): c for n, c in cfg.buses.bay_capacity.items() if c > 0
        }
        self.bay_used = dict.fromkeys(self.bay_capacity, 0)
        self.in_bay: list[_BayBus] = []
        self.bus_vid: dict[str, int] = {}
        if cfg.buses.enabled:
            if cfg.buses.dwell_time_s is None:
                raise ValueError("buses: chybějící doba stání v konfiguraci")
            self.bus_trips = trips_from_data(
                self.inputs.buses.arrivals, cfg.window.start_clock, self.t_end_s
            )
        self.bus_press_stop_s = {stop_s[n] for n in cfg.signal.bus_press_stops if n in stop_s}
        unknown_press = set(cfg.signal.bus_press_stops) - set(stop_s)
        if unknown_press:
            raise ValueError(f"signal.bus_press_stops: neznámé zastávky {sorted(unknown_press)}")

    def _setup_accesses(self) -> None:
        cfg = self.config
        sr = cfg.side_road
        n_kinds = max(int(k) for k in VehicleKind) + 1
        self.courtesy_p = np.full(n_kinds, sr.courtesy_probability_other)
        for name in sr.courtesy_kinds:
            self.courtesy_p[int(VehicleKind.from_data_name(name))] = sr.courtesy_probability_listed
        self.courtesy_lookahead = max(1, round(sr.courtesy_lookahead_m / self.cell_m))
        self.accesses: list[Access] = []
        self.side_share = 0.0
        if sr.enabled:
            self.side_share = self._side_share()
            s_m = self.road.points_s_m[sr.point]
            self.accesses.append(
                Access(
                    name="II/379",
                    label="II/379 od Tišnova",
                    side="right",
                    cell=self.road.cell_of(s_m),
                    s_m=s_m,
                    turn_out_share=0.0,
                    parking=False,
                    inflow=scaled_profile(self.profile, self.side_share)
                    if self.side_share > 0
                    else None,
                )
            )
        opp = cfg.turns.opposite_share_of_main
        if opp is None:
            opp = opposite_share(self.inputs.demand.direction_share_to_brno["osobni"])
        for ac in cfg.accesses:
            s_m = self.road.points_s_m[ac.point] + ac.offset_m
            acc = Access(
                name=ac.name,
                label=ac.label,
                side=ac.side,
                cell=self.road.cell_of(s_m),
                s_m=s_m,
                turn_out_share=ac.turn_out_share,
                parking=ac.parking,
                inflow=scaled_profile(self.profile, ac.inflow_share_of_main)
                if ac.inflow_share_of_main > 0
                else None,
            )
            if acc.is_left:
                seed = int(self.streams.oncoming.integers(2**62))
                acc.oncoming = OncomingStream(
                    scaled_profile(self.profile, opp), np.random.default_rng(seed)
                )
            self.accesses.append(acc)
        self.n_parked = 0

    def _setup_crossings(self) -> None:
        cfg = self.config
        pc = cfg.pedestrians
        self.crossings: list[Crossing] = []
        self.signal_crossing = -1
        if pc.enabled:
            if pc.underpass_point is not None:
                self.signal_crossing = len(self.crossings)
                self.crossings.append(
                    Crossing(
                        pc.underpass_point,
                        "underpass",
                        self.road.cell_of_point(pc.underpass_point),
                        self.road.points_s_m[pc.underpass_point],
                        pc.crossing_width_m + pc.underpass_extra_m,
                    )
                )
            elif self.signal is not None:
                self.signal_crossing = len(self.crossings)
                self.crossings.append(
                    Crossing(
                        cfg.signal.point,
                        "signal",
                        self.signal.cell,
                        self.road.points_s_m[cfg.signal.point],
                        pc.crossing_width_m,
                    )
                )
            for z in pc.zebras:
                self.crossings.append(
                    Crossing(
                        z.point,
                        "zebra",
                        self.road.cell_of_point(z.point),
                        self.road.points_s_m[z.point],
                        pc.crossing_width_m,
                    )
                )
        pts = self.road.points_s_m
        self.metrics = MetricsCollector(
            cfg.window.warmup_s,
            QueueDefinition(
                max_speed_cells=math.floor(
                    units.kmh_to_cells_per_step(
                        cfg.metrics.queue_max_speed_kmh, self.cell_m, self.dt
                    )
                    + 1e-9
                ),
                max_gap_cells=math.floor(cfg.metrics.queue_max_gap_m / self.cell_m + 1e-9),
            ),
            self.cell_m,
            self.dt,
            {z: (pts[a], pts[b]) for z, (a, b) in cfg.metrics.queue_zones.items()},
        )

    def _setup_processes(self) -> None:
        self.fleet = Fleet()
        self.entry_queue: deque[Arrival] = deque()
        self.next_vid = 0
        self.n_arrived = 0
        self.n_exited = 0
        self.n_ticks = round(self.t_end_s / self.dt)
        self.env = simpy.Environment()
        self.env.process(
            arrival_process(
                self.env, self.profile, self.mix.sample, self._on_arrival, self.streams.arrivals
            )
        )
        for idx, acc in enumerate(self.accesses):
            if acc.inflow is not None:
                self.env.process(
                    arrival_process(
                        self.env,
                        acc.inflow,
                        self.mix.sample,
                        functools.partial(self._on_access_arrival, idx),
                        self.streams.side,
                    )
                )
        if self.signal is not None:
            self.env.process(signal_controller(self.env, self.signal))
            if self.signal_crossing < 0:
                self.env.process(
                    pedestrian_process(self.env, self.signal, self.streams.pedestrians)
                )
        for idx in range(len(self.crossings)):
            self.env.process(self._pedestrian_arrivals(self.env, idx))
        if self.bus_trips:
            self.env.process(bus_dispatcher(self.env, self.bus_trips, self._on_bus))
        self.env.process(self.ca_process(self.env))

    def _on_arrival(self, arrival: Arrival) -> None:
        self.entry_queue.append(arrival)
        self.n_arrived += 1
        self.metrics.on_arrival(arrival.t_s)

    def _on_access_arrival(self, idx: int, arrival: Arrival) -> None:
        self.accesses[idx].queue.append(arrival)
        self.n_arrived += 1

    # ---------------------------------------------------------------- compatibility

    def _ii379(self) -> Access | None:
        return next((a for a in self.accesses if a.name == "II/379"), None)

    @property
    def side_cell(self) -> int:
        """Index buňky křižovatky II/379 (−1, pokud je vypnutá)."""
        acc = self._ii379()
        return acc.cell if acc is not None else -1

    # ---------------------------------------------------------------- pedestrians & buses

    def _pedestrian_arrivals(self, env: Any, idx: int) -> Generator[Any, Any]:
        c = self.crossings[idx]
        cfg = self.config
        t0 = units.clock_to_s(cfg.window.start_clock)
        if c.kind in ("signal", "underpass"):
            sc = cfg.signal
            base = float(sc.pedestrian_rate_per_h or 0.0)
            peak = float(sc.pedestrian_peak_rate_per_h or base)
            window = sc.pedestrian_peak_window or cfg.pedestrians.peak_window
        else:
            z = next(z for z in cfg.pedestrians.zebras if z.point == c.code)
            base, peak = z.rate_per_h, z.peak_rate_per_h
            window = cfg.pedestrians.peak_window
        a, b = (units.clock_to_s(x) - t0 for x in window)
        lam = max(base, peak)
        if lam <= 0:
            return
        rng = self.streams.pedestrians
        while True:
            yield env.timeout(float(rng.exponential(3600.0 / lam)))
            t = float(env.now)
            rate = peak if a <= t < b else base
            if rng.random() * lam < rate:
                self._ped_arrive(idx, t, "walk")

    def _ped_green_window(self, sig: PedestrianSignal) -> tuple[float, float]:
        sc = self.config.signal
        start = sig.red_since_s + sc.all_red_before_ped_s
        end_cap = sig.red_since_s + max(
            sc.all_red_before_ped_s + 1.0, sig.params.red_duration_s - sc.red_yellow_s
        )
        return start, min(start + self.config.pedestrians.signal_green_s, end_cap)

    def _ped_arrive(self, idx: int, t_s: float, source: str) -> None:
        pc = self.config.pedestrians
        c = self.crossings[idx]
        direction = {"bus": 1, "parking": -1}.get(source)
        g = draw_group(
            c.code, t_s, self.streams.pedestrians, pc.group_size, pc.walk_speed_ms,
            source, direction,
        )  # fmt: skip
        if c.kind == "signal" and self.signal is not None:
            sig = self.signal
            pg_start, pg_end = self._ped_green_window(sig)
            if sig.is_red and pg_start <= t_s < pg_end:
                c.start(g, t_s)
                return
            c.waiting.append(g)
            if sig.phase is SignalPhase.GREEN:
                sig.press(t_s)
            return
        if c.kind == "underpass":
            c.start(g, t_s)
            return
        c.waiting.append(g)

    def _walk_to_signal(self, env: Any, delay_s: float, source: str) -> Generator[Any, Any]:
        yield env.timeout(delay_s)
        if self.signal_crossing >= 0:
            self._ped_arrive(self.signal_crossing, float(env.now), source)
        elif self.signal is not None:
            self.signal.press(float(env.now))

    def _update_crossings(self, t_s: float, f: Fleet) -> list[int]:
        blocked: list[int] = []
        r = f.lane == 0
        for c in self.crossings:
            c.finish(t_s)
            if c.kind == "underpass":
                continue
            if c.kind == "signal" and self.signal is not None:
                sig = self.signal
                pg_start, pg_end = self._ped_green_window(sig)
                if sig.is_red and pg_start <= t_s < pg_end:
                    c.start_all_waiting(t_s)
                elif c.waiting and sig.phase is SignalPhase.GREEN:
                    sig.press(t_s)
                continue
            if c.waiting and (
                c.occupied(t_s)
                or zebra_safe(c.cell, f.head_cell[r], f.length_cells[r], f.speed[r])
            ):
                c.start_all_waiting(t_s)
            if c.occupied(t_s):
                blocked.append(c.cell)
        return blocked

    def _trip_key(self, trip: BusTrip) -> str:
        start = units.clock_to_s(self.config.window.start_clock)
        return f"{units.s_to_clock(start + trip.entry_t_s)[:5]} {trip.line}"

    def _side_share(self) -> float:
        sr = self.config.side_road
        if sr.demand_share_of_main is not None:
            return sr.demand_share_of_main
        csd = self.inputs.traffic_counts.csd_2025
        after = float(csd[sr.count_section_after]["SV"])
        before = float(csd[sr.count_section_before]["SV"])
        return max(0.0, (after - before) / before)

    def _bus_press(self, env: Any, delay_s: float, trip_id: str) -> Generator[Any, Any]:
        yield env.timeout(delay_s)
        t = float(env.now)
        if self.signal_crossing >= 0:
            self._ped_arrive(self.signal_crossing, t, "bus")
        elif self.signal is not None:
            self.signal.press(t)
        else:
            return
        if self.signal is not None:
            self.metrics.on_bus_press(t)
            s_sig = self.road.points_s_m[self.config.signal.point]
            self.events.append((t, "bus_press", s_sig, trip_id))

    def _on_bus(self, trip: BusTrip) -> None:
        self.n_arrived += 1
        if self.road.cell_of(trip.entry_s_m) == 0:
            self.entry_queue.append(
                Arrival(t_s=trip.entry_t_s, kind=VehicleKind.AUTOBUS, trip=trip)
            )
        else:
            self.pending_buses.append(trip)

    # ------------------------------------------------------------------------- ticks

    def ca_process(self, env: Any) -> Generator[Any, Any]:
        """Proces SimPy provádějící krok CA v půlkrocích ``(k + 0.5)·Δt``."""
        yield env.timeout(0.5 * self.dt)
        for k in range(self.n_ticks):
            self.tick(k)
            yield env.timeout(self.dt)

    def tick(self, k: int) -> None:
        """Posune CA o jeden krok ``k`` (zaznamenaný čas ``(k + 1)·Δt``)."""
        t_s = (k + 1) * self.dt
        self._insert(t_s)
        f = self.fleet
        if f.size:
            self._step_lanes(t_s, f)
            x_new, v_new, on_climb = self._step_movement(t_s, f)
            self._handle_post_move(t_s, f, x_new, v_new, on_climb)
        else:
            self._update_crossings(float(self.env.now), f)
        self._record_tick(k, t_s)

    def _step_lanes(self, t_s: float, f: Fleet) -> None:
        if self.merge is None:
            return
        lane_before = f.lane.copy()
        stats = lane_change_step(
            f,
            self.vmax_lookback,
            self.heavy_by_kind[f.kind],
            self.lane_params,
            self.merge,
            self.streams.ca,
            cut_in=(f.trait & TRAIT_CUT_IN) > 0,
            left_heavy=(f.trait & TRAIT_LEFT_HEAVY) > 0,
            admits=self._zip_admits(f),
            keep_right=None
            if self.config.lanes.light_keep_right
            else self.slow_by_kind[f.kind] & ((f.trait & TRAIT_LEFT_HEAVY) == 0),
        )
        self.metrics.on_lane_changes(
            t_s, stats.to_left + stats.to_right, stats.mandatory, stats.cut_ins
        )
        merged = (
            (lane_before == 1) & (f.lane == 0) & (f.head_cell >= self.merge.no_entry_from_cell)
        )
        if merged.any():
            f.trait = np.where(merged, f.trait | TRAIT_ZIP_LEFT, f.trait)

    def _step_movement(
        self, t_s: float, f: Fleet
    ) -> tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.bool_] | None]:
        heads = np.clip(f.head_cell, 0, self.n_cells - 1)
        vmax = self.vmax_table[f.kind, heads]
        on_climb = None
        if self.grade is not None:
            apply_climb_cap(vmax, f.head_cell, f.climb_cap, self.grade, self.streams.heavy)
            c0, c1 = self.grade.climb_cells
            on_climb = (f.head_cell >= c0) & (f.head_cell < c1)
        for i in self._bus_indices(f):
            cap = self.bus_states[int(f.vid[i])].speed_cap(int(f.head_cell[i]), t_s)
            if cap is not None:
                vmax[i] = min(int(vmax[i]), cap)
        for q in np.flatnonzero(f.exit_idx >= 0).tolist():
            acc = self.accesses[int(f.exit_idx[q])]
            vmax[q] = min(int(vmax[q]), max(0, acc.cell - int(f.head_cell[q])))
        red = self.signal is not None and self.signal.is_red
        lane0_blocks = (
            self._courtesy_blocks(f)
            + self._zip_blocks(f)
            + self._update_crossings(float(self.env.now), f)
        )
        x_new = f.head_cell.copy()
        v_new = f.speed.copy()
        single, entry = self._single_lane(f)
        for g, m in enumerate(((f.lane == 0) & ~single, f.lane == 1, single)):
            if not m.any():
                continue
            cells = [self.signal.cell] if red and self.signal is not None else []
            if g == 1 and self.merge is not None:
                cells.append(self.merge.lane_end_cell)
            if g != 1:
                cells.extend(lane0_blocks)
            if g == 2 and entry is not None and entry[1] is not None:
                cells.append(entry[1])
            blocked = np.unique(np.array(cells, dtype=np.int64))
            x_new[m], v_new[m] = step_open(
                f.head_cell[m], f.speed[m], f.length_cells[m], vmax[m], f.p_slowdown[m],
                blocked, self.streams.ca,
            )  # fmt: skip
        if entry is not None and self.merge is not None:
            crossed = single & (x_new >= self.merge.lane_start_cell)
            f.lane = np.where(crossed, entry[0], f.lane).astype(np.int64)
        return x_new, v_new, on_climb

    def _handle_post_move(
        self,
        t_s: float,
        f: Fleet,
        x_new: NDArray[np.int64],
        v_new: NDArray[np.int64],
        on_climb: NDArray[np.bool_] | None,
    ) -> None:
        if self.merge is not None:
            self._record_merge_passes(t_s, f, x_new)
        f.n_stops = f.n_stops + ((f.speed > 0) & (v_new == 0))
        if on_climb is not None:
            self.metrics.on_climb(t_s, v_new, on_climb, np.isfinite(f.climb_cap))
        f.head_cell, f.speed = x_new, v_new
        order = np.argsort(f.head_cell, kind="stable")
        if np.any(order != np.arange(f.size)):
            f = self.fleet = f.select(order)
        to_bay = np.zeros(f.size, dtype=bool)
        for i in self._bus_indices(f):
            st = self.bus_states[int(f.vid[i])]
            stop = st.next_stop
            if st.after_move(
                int(f.head_cell[i]), int(f.speed[i]), t_s, self.dt, self._draw_dwell
            ):
                s_stop = st.trip.stop_s_m[stop]
                self.events.append((t_s, "bus_stop_start", s_stop, st.trip.trip_id))
                self._maybe_bus_press(s_stop, st.trip.trip_id)
                cell = int(f.head_cell[i])
                if self.bay_used.get(cell, 0) < self.bay_capacity.get(cell, 0):
                    self.bay_used[cell] += 1
                    to_bay[i] = True
                    self.in_bay.append(
                        _BayBus(
                            vid=int(f.vid[i]),
                            cell=cell,
                            t_arrival_s=float(f.t_arrival_s[i]),
                            climb_cap=float(f.climb_cap[i]),
                        )
                    )
                    self.events.append((t_s, "bus_bay_in", s_stop, st.trip.trip_id))
        if to_bay.any():
            f = self.fleet = f.remove(to_bay)
        f = self.fleet = self._turn_off(t_s, f)
        exited = f.head_cell >= self.n_cells
        if exited.any():
            for j in np.flatnonzero(exited):
                st_exit = self.bus_states.pop(int(f.vid[j]), None)
                if st_exit is not None:
                    self.metrics.on_bus_exit(
                        t_s, st_exit.t_enter_s, st_exit.stopped_s, self._trip_key(st_exit.trip)
                    )
                    self.events.append(
                        (t_s, "bus_exit", self.road.length_m, st_exit.trip.trip_id)
                    )
                    continue
                if int(f.trait[j]) & TRAIT_SIDE_ROAD:
                    continue
                self.metrics.on_exit(
                    t_s, float(f.t_arrival_s[j]), float(f.t_enter_s[j]), int(f.n_stops[j])
                )
            self.n_exited += int(exited.sum())
            self.fleet = f.remove(exited)

    def _record_tick(self, k: int, t_s: float) -> None:
        self.metrics.on_tick(t_s, self.fleet, len(self.entry_queue))
        for acc in self.accesses:
            key = "side_queue" if acc.name == "II/379" else f"access_queue_{acc.name}"
            self.metrics.on_series(key, len(acc.queue))  # fronta na vedlejší II/379 / vjezdech
        if any(a.parking for a in self.accesses):
            self.metrics.on_series("parked", self.n_parked)  # zaparkovaná auta u Lipůvky (HUD)
        if self.crossings:
            self.metrics.on_series(  # chodci právě přecházející na vozovce (HUD)
                "pedestrians_on_road", sum(g.size for c in self.crossings for g in c.active)
            )
            self.metrics.on_series(  # chodci čekající před přechodem (HUD)
                "pedestrians_waiting", sum(g.size for c in self.crossings for g in c.waiting)
            )
        if self.recorder is not None:
            self.recorder.record(k, t_s, self.fleet)

    def _single_lane(self, f: Fleet) -> tuple[NDArray[np.bool_], tuple[int, int | None] | None]:
        none = np.zeros(f.size, dtype=bool)
        if self.merge is None or not self.config.lanes.entry_by_type:
            return none, None
        single = (f.lane == RIGHT) & (f.head_cell < self.merge.lane_start_cell)
        if not single.any():
            return single, None
        i = int(np.flatnonzero(single)[-1])
        slow = bool(self.slow_by_kind[int(f.kind[i])]) and not int(f.trait[i]) & TRAIT_LEFT_HEAVY
        lane, block = entry_lane(f, i, self.merge.lane_start_cell, prefer_right=slow)
        return single, (LEFT if lane == LEFT else RIGHT, block)

    def _bus_indices(self, f: Fleet) -> list[int]:
        if not self.bus_states:
            return []
        return [
            int(i)
            for i in np.flatnonzero(f.kind == int(VehicleKind.AUTOBUS))
            if int(f.vid[i]) in self.bus_states
        ]

    def _draw_dwell(self) -> float:
        dwell = self.config.buses.dwell_time_s
        assert dwell is not None
        return draw_dwell_time_s(dwell, self.streams.buses)

    def _spawn(
        self,
        kind: VehicleKind,
        head: int,
        speed: int,
        t_s: float,
        t_arrival_s: float,
        trip: BusTrip | None,
        extra_trait: int = 0,
        origin: int = -1,
    ) -> None:
        vt = self.types[kind]
        cap = math.inf
        if self.grade is not None:
            climb_kmh = draw_climb_speed_kmh(kind, self.grade, self.streams.heavy)
            cap = climb_cap_cells(climb_kmh, self.cell_m, self.dt)
        trait = extra_trait | self._draw_traits(kind)
        exit_idx = self._draw_exit(kind, head, trip is not None)
        self.fleet.spawn(
            vt,
            lane=0,
            head_cell=head,
            speed=speed,
            t_s=t_s,
            vid=self.next_vid,
            t_arrival_s=t_arrival_s,
            climb_cap=cap,
            trait=trait,
            origin=origin,
            exit_idx=exit_idx,
        )
        if trip is not None:
            self.bus_states[self.next_vid] = BusState(
                trip=trip,
                stop_cells=tuple(self.road.cell_of(s) for s in trip.stop_s_m),
                t_enter_s=t_s,
            )
            self.bus_vid[trip.trip_id] = self.next_vid
            self.events.append((t_s, "bus_enter", trip.entry_s_m, trip.trip_id))
        self.next_vid += 1

    def _draw_traits(self, kind: VehicleKind) -> int:
        u_cut, u_left, u_court = self.streams.behavior.random(3)
        cfg = self.config
        trait = 0
        if u_cut < cfg.merge.cut_in_share:
            trait |= TRAIT_CUT_IN
        if (self.heavy_by_kind[int(kind)] or kind is VehicleKind.AUTOBUS) and (
            u_left < cfg.lanes.heavy_left_share
        ):
            trait |= TRAIT_LEFT_HEAVY
        if any(a.inflow is not None for a in self.accesses) and (
            u_court < self.courtesy_p[int(kind)]
        ):
            trait |= TRAIT_COURTEOUS
        return trait

    def _draw_exit(self, kind: VehicleKind, head: int, is_bus: bool) -> int:
        u = float(self.streams.behavior.random())
        if is_bus or kind not in TURNING_KINDS:
            return -1
        acc_sum = 0.0
        for idx, acc in enumerate(self.accesses):
            if acc.turn_out_share <= 0 or acc.cell <= head:
                continue
            acc_sum += acc.turn_out_share
            if u < acc_sum:
                return idx
        return -1

    def _turn_off(self, t_s: float, f: Fleet) -> Fleet:
        idx = np.flatnonzero((f.exit_idx >= 0) & (f.lane == 0))
        if idx.size == 0:
            return f
        gone = np.zeros(f.size, dtype=bool)
        crit = self.config.turns.critical_gap_left_from_major_s
        for i in idx.tolist():
            acc = self.accesses[int(f.exit_idx[i])]
            if int(f.head_cell[i]) < acc.cell:
                continue
            vid = int(f.vid[i])
            since = acc.turn_wait_since.setdefault(vid, t_s)
            if acc.oncoming is not None and not acc.oncoming.gap_ok(t_s, crit):
                continue
            gone[i] = True
            acc.turn_wait_since.pop(vid, None)
            acc.n_out += 1
            self.events.append((t_s, "turn_off", acc.s_m, f"{acc.name}:{vid}"))
            self.metrics.on_turn_off(t_s, acc.name, t_s - since)
            if acc.parking:
                self.n_parked += 1
                tcfg = self.config.turns
                u, w = self.streams.behavior.random(2)
                if u < tcfg.park_and_ride_cross_probability:
                    a, b = tcfg.park_walk_s
                    self.env.process(
                        self._walk_to_signal(self.env, a + (b - a) * float(w), "parking")
                    )
        if not gone.any():
            return f
        self.n_exited += int(gone.sum())
        return f.remove(gone)

    def _maybe_bus_press(self, s_stop: float, trip_id: str) -> None:
        if (self.signal is None and self.signal_crossing < 0) or (
            s_stop not in self.bus_press_stop_s
        ):
            return
        u, w = self.streams.behavior.random(2)
        sc = self.config.signal
        if u < sc.bus_press_probability:
            a, b = sc.bus_press_delay_s
            self.env.process(self._bus_press(self.env, a + (b - a) * float(w), trip_id))

    def _entry_rear(self, acc: Access) -> int:
        return acc.cell - self.types[acc.queue[0].kind].length_cells + 1

    def _zip_complies(self, f: Fleet, i: int) -> bool:
        vid = int(f.vid[i])
        decided = self._zip_decision.get(vid)
        if decided is None:
            decided = bool(self.streams.zipper.random() < self.config.merge.zip_compliance)
            self._zip_decision[vid] = decided
        return decided

    def _zip_admits(self, f: Fleet) -> NDArray[np.bool_] | None:
        m = self.merge
        if (
            m is None
            or self.config.merge.zip_compliance <= 0
            or m.strategy is not MergeStrategy.ZIP
        ):
            return None
        admits = np.ones(f.size, dtype=bool)
        right = np.flatnonzero(f.lane == 0)
        lo = m.cut_in_start - int(self.vmax_lookback.max()) - 1
        for k, i in enumerate(right.tolist()):
            if not (lo <= int(f.head_cell[i]) < m.lane_end_cell):
                continue
            came_left = bool(int(f.trait[i]) & TRAIT_ZIP_LEFT)
            leader_left = k + 1 < right.size and bool(
                int(f.trait[int(right[k + 1])]) & TRAIT_ZIP_LEFT
            )
            if came_left or leader_left or not self._zip_complies(f, i):
                admits[i] = False
        return admits

    def _zip_blocks(self, f: Fleet) -> list[int]:
        m = self.merge
        if (
            m is None
            or self.config.merge.zip_compliance <= 0
            or m.strategy is not MergeStrategy.ZIP
        ):
            return []
        waiting = np.flatnonzero((f.lane == 1) & (f.head_cell >= m.mandatory_from_cell))
        if waiting.size == 0:
            return []
        w = int(waiting[-1])
        rear = int(f.head_cell[w] - f.length_cells[w] + 1)
        right = np.flatnonzero(f.lane == 0)
        behind = right[f.head_cell[right] < rear]
        if behind.size == 0:
            return []
        i = int(behind[-1])
        ahead = right[f.head_cell[right] > f.head_cell[i]]
        if int(f.trait[i]) & TRAIT_ZIP_LEFT or (
            ahead.size and int(f.trait[int(ahead[0])]) & TRAIT_ZIP_LEFT
        ):
            return []
        gap = rear - int(f.head_cell[i]) - 1
        if gap < int(f.speed[i]):
            return []
        return [rear] if self._zip_complies(f, i) else []

    def _record_merge_passes(self, t_s: float, f: Fleet, x_new: NDArray[np.int64]) -> None:
        assert self.merge is not None
        end = self.merge.lane_end_cell
        passed = np.flatnonzero((f.lane == 0) & (f.head_cell < end) & (x_new >= end))
        for j in passed[np.argsort(-x_new[passed], kind="stable")]:
            from_left = bool(int(f.trait[int(j)]) & TRAIT_ZIP_LEFT)
            self.metrics.on_merge_pass(t_s, from_left)
            self._zip_decision.pop(int(f.vid[int(j)]), None)

    def _courtesy_blocks(self, f: Fleet) -> list[int]:
        cells: list[int] = []
        for acc in self.accesses:
            if not acc.queue:
                acc.yielding_vid = -1
                continue
            rear = self._entry_rear(acc)
            r = np.flatnonzero((f.lane == 0) & (f.head_cell < rear))
            if r.size == 0:
                acc.yielding_vid = -1
                continue
            i = int(r[-1])
            vid = int(f.vid[i])
            gap = rear - int(f.head_cell[i]) - 1
            if vid == acc.yielding_vid:
                cells.append(rear)
            elif (
                (int(f.trait[i]) & TRAIT_COURTEOUS)
                and int(f.exit_idx[i]) < 0
                and gap <= self.courtesy_lookahead
                and gap >= int(f.speed[i])
            ):
                acc.yielding_vid = vid
                cells.append(rear)
            else:
                acc.yielding_vid = -1
        return cells

    def _insert_accesses(self, t_s: float) -> None:
        crit = self.config.turns.critical_gap_left_from_minor_s
        for idx, acc in enumerate(self.accesses):
            if not acc.queue:
                continue
            arrival = acc.queue[0]
            length = self.types[arrival.kind].length_cells
            f = self.fleet
            r = f.lane == 0
            speeds = f.speed[r]
            courtesy = False
            if acc.yielding_vid >= 0:
                j = np.flatnonzero(f.vid == acc.yielding_vid)
                if j.size and int(f.speed[j[0]]) == 0:
                    speeds = np.zeros_like(speeds)
                    courtesy = True
            if not side_entry_ok(acc.cell, length, f.head_cell[r], f.length_cells[r], speeds):
                continue
            if acc.oncoming is not None and not acc.oncoming.gap_ok(t_s, crit):
                continue
            acc.queue.popleft()
            acc.n_in += 1
            if courtesy:
                j = np.flatnonzero(f.vid == acc.yielding_vid)
                f.trait[j] = f.trait[j] & ~TRAIT_COURTEOUS
                self.events.append((t_s, "courtesy", acc.s_m, f"{acc.name}:{acc.yielding_vid}"))
                acc.yielding_vid = -1
            self.metrics.on_side_entry(t_s, arrival.t_s, courtesy)
            self._spawn(arrival.kind, acc.cell, 0, t_s, arrival.t_s, None, TRAIT_SIDE_ROAD, idx)

    def _leave_bays(self, t_s: float) -> None:
        length = self.types[VehicleKind.AUTOBUS].length_cells
        for bb in list(self.in_bay):
            st = self.bus_states[bb.vid]
            if st.dwell_until_s is None or t_s < st.dwell_until_s:
                continue
            f = self.fleet
            r = f.lane == 0
            speeds = (
                np.zeros_like(f.speed[r]) if self.config.buses.bay_exit_priority else f.speed[r]
            )
            if not side_entry_ok(bb.cell, length, f.head_cell[r], f.length_cells[r], speeds):
                continue
            st.dwell_until_s = None
            st.next_stop += 1
            f.spawn(
                self.types[VehicleKind.AUTOBUS],
                lane=0,
                head_cell=bb.cell,
                speed=0,
                t_s=t_s,
                vid=bb.vid,
                t_arrival_s=bb.t_arrival_s,
                climb_cap=bb.climb_cap,
            )
            self.bay_used[bb.cell] -= 1
            self.in_bay.remove(bb)
            self.events.append((t_s, "bus_bay_out", (bb.cell + 1) * self.cell_m, st.trip.trip_id))

    def _insert(self, t_s: float) -> None:
        self._leave_bays(t_s)
        self._insert_accesses(t_s)
        for trip in list(self.pending_buses):
            f = self.fleet
            head = self.road.cell_of(trip.entry_s_m)
            r = f.lane == 0
            length = self.types[VehicleKind.AUTOBUS].length_cells
            if side_entry_ok(head, length, f.head_cell[r], f.length_cells[r], f.speed[r]):
                self._spawn(VehicleKind.AUTOBUS, head, 0, t_s, trip.entry_t_s, trip)
                self.pending_buses.remove(trip)
        if not self.entry_queue:
            return
        arrival = self.entry_queue[0]
        length = self.types[arrival.kind].length_cells
        f = self.fleet
        right = np.flatnonzero(f.lane == 0)
        rear_first = (
            int(f.head_cell[right[0]] - f.length_cells[right[0]] + 1) if right.size else FREE_GAP
        )
        if rear_first < length:
            return
        head = length - 1
        speed = int(min(self.vmax_table[int(arrival.kind), head], rear_first - head - 1))
        self._spawn(arrival.kind, head, speed, t_s, arrival.t_s, arrival.trip)
        self.entry_queue.popleft()

    # --------------------------------------------------------------------------- run & exports

    def run(self, output_root: Path | None = None) -> RunResult:
        """Provede rozběh i měřené okno a volitelně zapíše exportované soubory."""
        if not self._ready:
            self.setup()
        self.env.run(until=self.t_end_s + self.dt)
        t0, t1 = self.config.window.warmup_s, self.t_end_s
        if self.signal is not None:
            sig = self.signal
            self.metrics.set_signal(
                presses=sum(t0 <= t < t1 for t in sig.presses),
                red_phases=sum(t0 <= a < t1 for a, _ in sig.red_intervals),
                red_s=sig.red_seconds_between(t0, t1),
            )
        per: dict[str, tuple[int, int, float]] = {}
        for c in self.crossings:
            gs = [g for g in c.all_groups() if g.t_arrive_s >= t0 and g.t_start_s == g.t_start_s]
            waits = [g.t_start_s - g.t_arrive_s for g in gs]
            per[c.code] = (
                len(gs),
                sum(g.size for g in gs),
                float(np.mean(waits)) if waits else float("nan"),
            )
        self.metrics.set_pedestrians(per)
        metrics = self.metrics.result(self.config.window.duration_s)
        metrics = dataclasses.replace(
            metrics,
            free_flow_time_s=self.free_flow_s,
            mean_delay_s=metrics.mean_travel_time_s - self.free_flow_s,
        )
        out_dir = None
        if output_root is not None and isinstance(self.recorder, TrajectoryRecorder):
            directory = run_dir(output_root, self.label, self.seed)
            write_run(
                directory,
                self._meta(),
                self.recorder.trajectories(),
                self.events_table(),
                self.recorder.occupancy(),
                self.metrics.timeseries(),
                metrics.to_dict(),
                vehicles=self.recorder.vehicles(self.bus_vid),
                pedestrians=self.pedestrians_table(),
            )
            out_dir = str(directory)
        return RunResult(
            label=self.label,
            seed=self.seed,
            metrics=metrics,
            output_dir=out_dir,
        )

    def time_profile(self, bin_s: float = 600.0) -> pd.DataFrame:
        """Průběh běhu v časových oknech zarovnaných na hodiny (celé okno)."""
        start = units.clock_to_s(self.config.window.start_clock)
        first = math.floor(start / bin_s) * bin_s - start
        n_bins = math.ceil((self.t_end_s - first) / bin_s)
        edges = first + np.arange(n_bins + 1) * bin_s
        ex = np.array(self.metrics.exits, dtype=np.float64).reshape(-1, 2)
        idx = np.digitize(ex[:, 0], edges) - 1 if ex.size else np.empty(0, dtype=np.int64)
        ts = self.metrics.timeseries()
        tidx = np.digitize(ts["t_s"], edges) - 1
        reds = self.signal.red_intervals if self.signal is not None else []
        rows = []
        nan = float("nan")
        for b in range(n_bins):
            a0, a1 = edges[b], edges[b + 1]
            sel = ex[idx == b, 1] if ex.size else np.empty(0)
            m = tidx == b
            q, eq = ts["queue_m"][m], ts["entry_queue"][m]
            red = sum(max(0.0, min(e, a1) - max(s, a0)) for s, e in reds)
# Sloupce časové řady po 10min oknech (ukládá se do experimentu -> graf „Průběh ranní špičky“)
            rows.append(
                {
                    "t_s": float(a0),  # začátek časového okna [s od startu simulace]
                    "clock": units.s_to_clock(start + a0)[:5],  # reálný čas okna (HH:MM)
                    "n": int(sel.size),  # počet vozidel projetých v tomto okně
                    "travel_s": float(sel.mean()) if sel.size else nan,  # průměrný průjezd [s]
                    "delay_s": float(sel.mean() - self.free_flow_s) if sel.size else nan,  # zdržení
                    "travel_p95_s": float(np.percentile(sel, 95)) if sel.size else nan,  # P95 [s]
                    "queue_m": float(q.mean()) if q.size else nan,  # průměrná kolona v úseku [m]
                    "queue_max_m": float(q.max()) if q.size else nan,  # max. kolona v okně [m]
                    "entry_queue": float(eq.mean()) if eq.size else nan,  # fronta před Lažany
                    "congested_m": float((q + eq * self.cell_m).mean()) if q.size else nan,  # celk.
                    "red_share": red / bin_s,  # podíl červené na semaforu v okně [0..1]
                }
            )
        return pd.DataFrame(rows)

    def pedestrians_table(self) -> pd.DataFrame:
        """Všechny skupiny chodců z daného běhu."""
        rows = [
            (g.crossing, c.s_m, g.t_arrive_s, g.t_start_s, g.t_end_s, g.size, g.direction, g.source)
            for c in self.crossings
            for g in c.all_groups()
        ]
        df = pd.DataFrame(rows, columns=list(PEDESTRIAN_COLUMNS))
        return (
            df.sort_values("t_arrive_s", kind="stable")
            .reset_index(drop=True)
            .astype(PEDESTRIAN_COLUMNS)
        )

    def events_table(self) -> pd.DataFrame:
        """Události semaforu, autobusů a odbočování z daného běhu."""
        rows = list(self.events)
        if self.signal is not None:
            s_sig = self.road.points_s_m[self.config.signal.point]
            rows += [(t, "button_press", s_sig, "") for t in self.signal.presses]
            for a, b in self.signal.red_intervals:
                rows += [(a, "red_start", s_sig, ""), (b, "red_end", s_sig, "")]
        df = pd.DataFrame(rows, columns=list(EVENT_COLUMNS))
        return df.sort_values("t_s", kind="stable").reset_index(drop=True).astype(EVENT_COLUMNS)

    def _meta(self) -> ExportMeta:
        cfg = self.config
        rd = self.road_data
        assert isinstance(self.recorder, TrajectoryRecorder)
        return ExportMeta(
            created_utc=datetime.now(UTC),
            i43sim_version=i43sim.__version__,
            scenario_id=self.scenario_id,
            label=self.label,
            seed=self.seed,
            cell_length_m=self.cell_m,
            time_step_s=self.dt,
            start_clock=cfg.window.start_clock,
            warmup_s=cfg.window.warmup_s,
            duration_s=cfg.window.duration_s,
            n_steps=self.recorder.n_records,
            n_cells=self.n_cells,
            n_lanes=N_LANES,
            road_length_m=self.road.length_m,
            polyline=[
                PolylinePoint(code=p.code, s_m=p.s_m, lat=p.lat, lon=p.lon, z_m=p.z_m, kind=p.kind)
                for p in sorted(rd.points, key=lambda p: p.s_m)
                if p.in_model
            ],
            segments=[
                SegmentMeta(
                    code=s.code,
                    s_start_m=s.s_start_m,
                    s_end_m=s.s_end_m,
                    lanes=s.lanes,
                    speed_limit_kmh=float(s.speed_limit_kmh),
                )
                for s in rd.segments
            ],
            signal_s_m=rd.point(cfg.signal.point).s_m if cfg.signal.enabled else None,
            bus_stops_s_m=[s.s_m for s in self.inputs.buses.stops],
            vehicle_types=[
                VehicleTypeMeta(
                    code=int(k), name=k.data_name, length_m=t.length_m, length_cells=t.length_cells
                )
                for k, t in sorted(self.types.items())
            ],
            accesses=[
                AccessMeta(name=a.name, label=a.label, side=a.side, s_m=a.s_m, parking=a.parking)
                for a in self.accesses
            ],
            crossings=[
                CrossingMeta(code=c.code, kind=c.kind, s_m=c.s_m, width_m=c.width_m)
                for c in self.crossings
            ],
            files=dict(FILES),
            config=cfg.model_dump(mode="json"),
        )
