"""Prostředí SimPy krokované společně s buňkovým automatem v každém časovém kroku."""

from __future__ import annotations

import dataclasses
import functools
import math
from collections import deque
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd
import simpy
from numpy.typing import NDArray

from i43sim import units
from i43sim.ca import (
    FREE_GAP,
    LEFT,
    RIGHT,
    GradeParams,
    LaneChangeParams,
    MergeParams,
    MergeStrategy,
    ZipController,
    apply_climb_cap,
    climb_cap_cells,
    draw_climb_speed_kmh,
    entry_lane,
    lane_change_step,
    step_open,
)
from i43sim.events import (
    Access,
    Arrival,
    BusState,
    BusTrip,
    Crossing,
    PedestrianSignal,
    SignalParams,
    arrival_process,
    build_demand,
    bus_dispatcher,
    side_entry_ok,
    signal_controller,
)
from i43sim.metrics import MetricsCollector, QueueDefinition, RunMetrics
from i43sim.road import build_road
from i43sim.subsystems import (
    TURNING_KINDS,
    AccessController,
    BusController,
    PedestrianController,
    _BayBus,
)
from i43sim.support.config import SimulationConfig
from i43sim.support.export import (
    TrajectoryRecorder,
    build_events_table,
    build_export_meta,
    build_pedestrians_table,
    build_time_profile,
    run_dir,
    write_run,
)
from i43sim.support.schemas import InputsData, RoadData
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

__all__ = [
    "N_LANES",
    "TURNING_KINDS",
    "RandomStreams",
    "RunResult",
    "SimulationEngine",
    "StateRecorder",
]

N_LANES = 2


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
        """Sestaví silnici, tabulky vozidel, semafor, subsystémy a procesy SimPy."""
        self.dt = self.config.grid.time_step_s
        self.cell_m = self.config.grid.cell_length_m
        self.streams = RandomStreams.from_seed(self.seed)
        self.t_end_s = self.config.window.warmup_s + self.config.window.duration_s
        self._setup_road()
        self._setup_signal()
        self._setup_subsystems()
        self._setup_processes()
        self._ready = True

    def _setup_road(self) -> None:
        """Sestaví silnici, mapy buněk, geometrii dvoupruhu, tabulky v_max, stoupání a poptávku."""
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
                zip_merge_cells=(
                    None
                    if cfg.merge.zip_merge_m is None
                    else max(1, round(cfg.merge.zip_merge_m / self.cell_m))
                ),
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
        self.heavy_by_kind = np.zeros(n_kinds, dtype=bool)
        for kind, vt in self.types.items():
            self.vmax_table[int(kind)] = vmax_map_for(
                vt, self.maps.speed_limit_kmh, self.cell_m, self.dt
            )
            self.heavy_by_kind[int(kind)] = vt.is_heavy
        car_vmax = self.vmax_table[int(VehicleKind.AUTO)]
        self.free_flow_s = float(np.sum(self.dt / np.maximum(car_vmax, 1)))
        self.vmax_lookback = self.vmax_table.max(axis=0)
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

    def _setup_signal(self) -> None:
        """Inicializuje chodecký semafor na tlačítko (P6), pokud je v konfiguraci zapnutý."""
        cfg = self.config
        self.signal: PedestrianSignal | None = None
        if not cfg.signal.enabled:
            return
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
            params=SignalParams(red, delay, gap, rate, sc.pedestrian_peak_rate_per_h, peak_window),
        )

    def _setup_subsystems(self) -> None:
        """Vytvoří sběrač metrik a řídicí subsystémy (zip, autobusy, napojení, chodci)."""
        cfg = self.config
        pts = self.road.points_s_m
        self.events: list[tuple[float, str, float, str]] = []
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
        self.zipper = ZipController(
            self.merge,
            cfg.merge.zip_compliance,
            int(self.vmax_lookback.max()),
            self.streams.zipper,
        )
        self.buses = BusController(
            cfg,
            self.inputs,
            self.road,
            self.t_end_s,
            self.types[VehicleKind.AUTOBUS],
            self.streams.buses,
            self.streams.behavior,
            self.metrics,
            self.events,
        )
        self.access_ctrl = AccessController(
            cfg,
            self.inputs,
            self.road,
            self.profile,
            self.types,
            self.streams.oncoming,
            self.streams.behavior,
            self.metrics,
            self.events,
        )
        self.pedestrians = PedestrianController(
            cfg, self.road, self.signal, self.streams.pedestrians, self.metrics, self.events
        )

    def _setup_processes(self) -> None:
        """Připraví prázdnou flotilu, fronty a spustí všechny procesy v prostředí SimPy."""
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
        self.pedestrians.start_processes(self.env)
        if self.bus_trips:
            self.env.process(bus_dispatcher(self.env, self.bus_trips, self._on_bus))
        self.env.process(self.ca_process(self.env))

    def _on_arrival(self, arrival: Arrival) -> None:
        """Zařadí nově přijíždějící vozidlo hlavní trasy do vstupní fronty před Lažany."""
        self.entry_queue.append(arrival)
        self.n_arrived += 1
        self.metrics.on_arrival(arrival.t_s)

    def _on_access_arrival(self, idx: int, arrival: Arrival) -> None:
        """Zařadí přijíždějící vozidlo do fronty vedlejšího napojení ``idx``."""
        self.accesses[idx].queue.append(arrival)
        self.n_arrived += 1

    def _on_bus(self, trip: BusTrip) -> None:
        """Zaregistruje vypravený autobusový spoj dle jízdního řádu."""
        self.n_arrived += 1
        self.buses.on_bus(trip, self.entry_queue)

    # ------------------------------------------------------------- přístup k subsystémům

    @property
    def accesses(self) -> list[Access]:
        """Všechna vedlejší napojení (II/379, parkoviště, místní ulice)."""
        return self.access_ctrl.accesses

    @property
    def side_share(self) -> float:
        """Poměr přítoku z II/379 vůči hlavní trase."""
        return self.access_ctrl.side_share

    @property
    def side_cell(self) -> int:
        """Index buňky křižovatky II/379 (−1, pokud je vypnutá)."""
        return self.access_ctrl.side_cell

    @property
    def n_parked(self) -> int:
        """Počet vozidel odbočených na P+R parkoviště."""
        return self.access_ctrl.n_parked

    @property
    def crossings(self) -> list[Crossing]:
        """Všechny přechody pro chodce (semafor/podchod a zebry)."""
        return self.pedestrians.crossings

    @property
    def bus_trips(self) -> list[BusTrip]:
        """Vypravované autobusové spoje v modelovaném okně."""
        return self.buses.bus_trips

    @property
    def bus_vid(self) -> dict[str, int]:
        """Mapování ``trip_id → vehicle_id`` autobusů."""
        return self.buses.bus_vid

    @property
    def bus_states(self) -> dict[int, BusState]:
        """Stavy autobusů právě jedoucích nebo stojících v zálivu."""
        return self.buses.bus_states

    @property
    def pending_buses(self) -> list[BusTrip]:
        """Autobusy čekající na boční vjezd uvnitř úseku."""
        return self.buses.pending_buses

    @property
    def in_bay(self) -> list[_BayBus]:
        """Autobusy právě stanicující mimo jízdní pruh v zálivu."""
        return self.buses.in_bay

    # --------------------------------------------------------------------------- run & tick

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
        self.metrics.set_pedestrians(self.pedestrians.metrics_summary(t0))
        metrics = self.metrics.result(self.config.window.duration_s)
        metrics = dataclasses.replace(
            metrics,
            free_flow_time_s=self.free_flow_s,
            mean_delay_s=metrics.mean_travel_time_s - self.free_flow_s,
        )
        out_dir = None
        if output_root is not None and isinstance(self.recorder, TrajectoryRecorder):
            directory = run_dir(output_root, self.label, self.seed)
            meta = build_export_meta(
                self.config,
                self.road_data,
                self.inputs,
                scenario_id=self.scenario_id,
                label=self.label,
                seed=self.seed,
                cell_m=self.cell_m,
                dt=self.dt,
                n_steps=self.recorder.n_records,
                n_cells=self.n_cells,
                n_lanes=N_LANES,
                road_length_m=self.road.length_m,
                types=self.types,
                accesses=self.accesses,
                crossings=self.crossings,
            )
            write_run(
                directory,
                meta,
                self.recorder.trajectories(),
                self.events_table(),
                self.recorder.occupancy(),
                self.metrics.timeseries(),
                metrics.to_dict(),
                vehicles=self.recorder.vehicles(self.bus_vid),
                pedestrians=self.pedestrians_table(),
            )
            out_dir = str(directory)
        return RunResult(label=self.label, seed=self.seed, metrics=metrics, output_dir=out_dir)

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
            self.pedestrians.update(float(self.env.now), f)
        self._record_tick(k, t_s)

    # ------------------------------------------------------------ 1. vjezdy na komunikaci

    def _insert(self, t_s: float) -> None:
        """Vloží čekající vozidla na vozovku (zálivy, vedlejší vjezdy, busy i hlavní fronta)."""
        self.buses.leave_bays(t_s, self.fleet, self._can_enter_right)
        self.access_ctrl.insert(
            t_s,
            self.fleet,
            self._can_enter_right,
            lambda kind, cell, t_arr, trait, origin: self._spawn(
                kind, cell, 0, t_s, t_arr, None, trait, origin
            ),
        )
        self.buses.insert_pending(
            t_s,
            self._can_enter_right,
            lambda head, t_arr, trip: self._spawn(VehicleKind.AUTOBUS, head, 0, t_s, t_arr, trip),
        )
        if not self.entry_queue:
            return
        arrival = self.entry_queue[0]
        length = self.types[arrival.kind].length_cells
        f = self.fleet
        right = np.flatnonzero(f.lane == RIGHT)
        rear_first = (
            int(f.head_cell[right[0]] - f.length_cells[right[0]] + 1) if right.size else FREE_GAP
        )
        if rear_first < length:
            return
        head = length - 1
        speed = int(min(self.vmax_table[int(arrival.kind), head], rear_first - head - 1))
        self._spawn(arrival.kind, head, speed, t_s, arrival.t_s, arrival.trip)
        self.entry_queue.popleft()

    def _can_enter_right(self, cell: int, length: int, ignore_speed: bool = False) -> bool:
        """Vrátí True, pokud je v pravém pruhu bezpečné místo pro vjezd do buňky ``cell``."""
        f = self.fleet
        r = f.lane == RIGHT
        speeds = np.zeros_like(f.speed[r]) if ignore_speed else f.speed[r]
        return side_entry_ok(cell, length, f.head_cell[r], f.length_cells[r], speeds)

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
        """Vylosuje vlastnosti vozidla (stoupání, chování, odbočení) a vloží ho do flotily."""
        vt = self.types[kind]
        cap = math.inf
        if self.grade is not None:
            climb_kmh = draw_climb_speed_kmh(kind, self.grade, self.streams.heavy)
            cap = climb_cap_cells(climb_kmh, self.cell_m, self.dt)
        trait = extra_trait | self._draw_traits(kind)
        exit_idx = self.access_ctrl.draw_exit(kind, head, trip is not None)
        self.fleet.spawn(
            vt,
            lane=RIGHT,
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
            self.buses.register_bus(self.next_vid, trip, t_s)
        self.next_vid += 1

    def _draw_traits(self, kind: VehicleKind) -> int:
        """Vylosuje bitovou masku vlastností řidiče (vřezávač, kamion vlevo, ohleduplnost)."""
        u_cut, u_left, u_court = self.streams.behavior.random(3)
        cfg = self.config
        trait = 0
        if u_cut < cfg.merge.cut_in_share:
            trait |= TRAIT_CUT_IN
        if (self.heavy_by_kind[int(kind)] or kind is VehicleKind.AUTOBUS) and (
            u_left < cfg.lanes.heavy_left_share
        ):
            trait |= TRAIT_LEFT_HEAVY
        if self.access_ctrl.has_inflow and (u_court < self.access_ctrl.courtesy_p[int(kind)]):
            trait |= TRAIT_COURTEOUS
        return trait

    # --------------------------------------------------------------- 2. změny jízdních pruhů

    def _step_lanes(self, t_s: float, f: Fleet) -> None:
        """Provede podkrok změny pruhů ve dvoupruhu a označí vozidla zařazená zleva v zóně zipu."""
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
            admits=self.zipper.admits(f),
            keep_right=(
                None
                if self.config.lanes.light_keep_right
                else self.slow_by_kind[f.kind] & ((f.trait & TRAIT_LEFT_HEAVY) == 0)
            ),
        )
        self.metrics.on_lane_changes(
            t_s, stats.to_left + stats.to_right, stats.mandatory, stats.cut_ins
        )
        merged = (
            (lane_before == LEFT)
            & (f.lane == RIGHT)
            & (f.head_cell >= self.merge.no_entry_from_cell)
        )
        if merged.any():
            f.trait = np.where(merged, f.trait | TRAIT_ZIP_LEFT, f.trait)

    # --------------------------------------------------------------- 3. pohyb vozidel (CA)

    def _step_movement(
        self, t_s: float, f: Fleet
    ) -> tuple[NDArray[np.int64], NDArray[np.int64], NDArray[np.bool_] | None]:
        """Spočítá efektivní v_max, posbírá blokované buňky a posune vozidla krokem NaSch."""
        heads = np.clip(f.head_cell, 0, self.n_cells - 1)
        vmax = self.vmax_table[f.kind, heads]
        on_climb = None
        if self.grade is not None:
            apply_climb_cap(vmax, f.head_cell, f.climb_cap, self.grade, self.streams.heavy)
            c0, c1 = self.grade.climb_cells
            on_climb = (f.head_cell >= c0) & (f.head_cell < c1)
        self.buses.apply_speed_caps(t_s, f, vmax)
        self.access_ctrl.apply_speed_caps(f, vmax)
        sig_cells = [self.signal.cell] if self.signal is not None and self.signal.is_red else []
        lane0_blocks = (
            self.access_ctrl.courtesy_blocks(f)
            + self.zipper.blocks(f)
            + self.pedestrians.update(float(self.env.now), f)
        )
        single, entry = self._single_lane(f)
        right_cells = [*sig_cells, *lane0_blocks]
        left_cells = [*sig_cells, *([self.merge.lane_end_cell] if self.merge is not None else [])]
        single_cells = [
            *right_cells,
            *([entry[1]] if entry is not None and entry[1] is not None else []),
        ]
        x_new = f.head_cell.copy()
        v_new = f.speed.copy()
        for m, cells in (
            ((f.lane == RIGHT) & ~single, right_cells),
            (f.lane == LEFT, left_cells),
            (single, single_cells),
        ):
            if not m.any():
                continue
            blocked = np.unique(np.array(cells, dtype=np.int64))
            x_new[m], v_new[m] = step_open(
                f.head_cell[m], f.speed[m], f.length_cells[m], vmax[m], f.p_slowdown[m],
                blocked, self.streams.ca,
            )  # fmt: skip
        if entry is not None and self.merge is not None:
            crossed = single & (x_new >= self.merge.lane_start_cell)
            f.lane = np.where(crossed, entry[0], f.lane).astype(np.int64)
        return x_new, v_new, on_climb

    def _single_lane(self, f: Fleet) -> tuple[NDArray[np.bool_], tuple[int, int | None] | None]:
        """Určí vozidla v jednopruhu před P2 a cílový pruh prvního vozidla při vjezdu do P2."""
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

    # ------------------------------------------------------------ 4. zpracování po pohybu

    def _handle_post_move(
        self,
        t_s: float,
        f: Fleet,
        x_new: NDArray[np.int64],
        v_new: NDArray[np.int64],
        on_climb: NDArray[np.bool_] | None,
    ) -> None:
        """Zpracuje průjezdy zipem, zastavení, zastávky autobusů, odbočení a výjezdy z úseku."""
        self.zipper.record_passes(t_s, f, x_new, self.metrics.on_merge_pass)
        f.n_stops = f.n_stops + ((f.speed > 0) & (v_new == 0))
        if on_climb is not None:
            self.metrics.on_climb(t_s, v_new, on_climb, np.isfinite(f.climb_cap))
        f.head_cell, f.speed = x_new, v_new
        order = np.argsort(f.head_cell, kind="stable")
        if np.any(order != np.arange(f.size)):
            f = self.fleet = f.select(order)
        has_signal_target = self.signal is not None or self.pedestrians.signal_crossing >= 0
        f = self.fleet = self.buses.after_move(
            t_s, self.dt, f, self.env, has_signal_target, self.pedestrians.walk_to_signal
        )
        f, n_turned = self.access_ctrl.turn_off(t_s, f, self.env, self.pedestrians.walk_to_signal)
        self.fleet = f
        self.n_exited += n_turned
        exited = f.head_cell >= self.n_cells
        if exited.any():
            for j in np.flatnonzero(exited):
                if self.buses.handle_exit(t_s, int(f.vid[j])):
                    continue
                if int(f.trait[j]) & TRAIT_SIDE_ROAD:
                    continue
                self.metrics.on_exit(
                    t_s, float(f.t_arrival_s[j]), float(f.t_enter_s[j]), int(f.n_stops[j])
                )
            self.n_exited += int(exited.sum())
            self.fleet = f.remove(exited)

    # ------------------------------------------------------------------ 5. záznam kroku

    def _record_tick(self, k: int, t_s: float) -> None:
        """Zaznamená metriky, doplňkové časové řady a případný snímek trajektorií za krok ``k``."""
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

    # -------------------------------------------------------------------- výstupní tabulky

    def time_profile(self, bin_s: float = 600.0) -> pd.DataFrame:
        """Průběh běhu v časových oknech zarovnaných na hodiny (celé okno)."""
        reds = self.signal.red_intervals if self.signal is not None else []
        return build_time_profile(
            self.config.window.start_clock,
            self.t_end_s,
            self.free_flow_s,
            self.cell_m,
            self.metrics.exits,
            self.metrics.timeseries(),
            reds,
            bin_s,
        )

    def pedestrians_table(self) -> pd.DataFrame:
        """Všechny skupiny chodců z daného běhu."""
        return build_pedestrians_table(self.crossings)

    def events_table(self) -> pd.DataFrame:
        """Události semaforu, autobusů a odbočování z daného běhu."""
        s_sig = self.road.points_s_m[self.config.signal.point] if self.signal is not None else None
        return build_events_table(self.events, self.signal, s_sig)
