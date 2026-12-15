"""Doménové subsystémy simulace: chodci a přechody, autobusy a zálivy, vedlejší napojení."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.ca import RIGHT
from i43sim.events import (
    Access,
    Arrival,
    BusState,
    BusTrip,
    Crossing,
    DemandProfile,
    OncomingStream,
    PedestrianSignal,
    SignalPhase,
    draw_dwell_time_s,
    draw_group,
    opposite_share,
    pedestrian_process,
    scaled_profile,
    trips_from_data,
    zebra_safe,
)
from i43sim.metrics import MetricsCollector
from i43sim.road import Road
from i43sim.support.config import SimulationConfig
from i43sim.support.schemas import InputsData
from i43sim.vehicles import TRAIT_COURTEOUS, TRAIT_SIDE_ROAD, Fleet, VehicleKind, VehicleType

TURNING_KINDS: frozenset[VehicleKind] = frozenset({VehicleKind.AUTO, VehicleKind.DODAVKA})
EventLog = list[tuple[float, str, float, str]]
CanEnterRight = Callable[[int, int, bool], bool]
WalkCallback = Callable[[Any, float, str, str | None], Generator[Any, Any]]


@dataclass(frozen=True, slots=True)
class _BayBus:
    """Záznam autobusu dočasně odstaveného mimo jízdní pruh v autobusovém zálivu."""

    vid: int
    cell: int
    t_arrival_s: float
    climb_cap: float


# ========================================================================= chodci a přechody


class PedestrianController:
    """Řídí příchody chodců, chodeckou zelenou na semaforu P6, zebry a podchod."""

    def __init__(
        self,
        config: SimulationConfig,
        road: Road,
        signal: PedestrianSignal | None,
        rng: np.random.Generator,
        metrics: MetricsCollector,
        events: EventLog,
    ) -> None:
        self._cfg = config
        self._road = road
        self._signal = signal
        self._rng = rng
        self._metrics = metrics
        self._events = events
        self.crossings: list[Crossing] = []
        self.signal_crossing = -1

        pc = config.pedestrians
        pts = road.points_s_m
        if not pc.enabled:
            return

        def _add(
            code: str, kind: Literal["signal", "zebra", "underpass"], extra_w: float = 0.0
        ) -> None:
            """Přidá přechod nebo podchod do seznamu sledovaných míst."""
            self.crossings.append(
                Crossing(
                    code, kind, road.cell_of_point(code), pts[code], pc.crossing_width_m + extra_w
                )
            )

        if pc.underpass_point is not None:
            self.signal_crossing = len(self.crossings)
            _add(pc.underpass_point, "underpass", pc.underpass_extra_m)
        elif signal is not None:
            self.signal_crossing = len(self.crossings)
            _add(config.signal.point, "signal")
        for z in pc.zebras:
            _add(z.point, "zebra")

    def start_processes(self, env: Any) -> None:
        """Zaregistruje procesy SimPy pro příchody chodců a záložní stisky tlačítka."""
        if self._signal is not None and self.signal_crossing < 0:
            env.process(pedestrian_process(env, self._signal, self._rng))
        for idx in range(len(self.crossings)):
            env.process(self._arrivals_process(env, idx))

    def _arrivals_process(self, env: Any, idx: int) -> Generator[Any, Any]:
        """Proces SimPy generující nehomogenní Poissonovy příchody chodců k přechodu ``idx``."""
        c = self.crossings[idx]
        cfg = self._cfg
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
        while True:
            yield env.timeout(float(self._rng.exponential(3600.0 / lam)))
            t = float(env.now)
            rate = peak if a <= t < b else base
            if self._rng.random() * lam < rate:
                self.arrive(idx, t, "walk")

    def _is_ped_green(self, sig: PedestrianSignal, t_s: float) -> bool:
        """Vrátí True, pokud je v čase ``t_s`` rozsvícena zelená pro chodce na semaforu ``sig``."""
        if not sig.is_red:
            return False
        sc = self._cfg.signal
        start = sig.red_since_s + sc.all_red_before_ped_s
        end_cap = sig.red_since_s + max(
            sc.all_red_before_ped_s + 1.0, sig.params.red_duration_s - sc.red_yellow_s
        )
        return start <= t_s < min(start + self._cfg.pedestrians.signal_green_s, end_cap)

    def arrive(self, idx: int, t_s: float, source: str) -> None:
        """Zaregistruje příchod skupiny chodců na přechod ``idx``."""
        pc = self._cfg.pedestrians
        c = self.crossings[idx]
        direction = {"bus": 1, "parking": -1}.get(source)
        g = draw_group(c.code, t_s, self._rng, pc.group_size, pc.walk_speed_ms, source, direction)
        if c.kind == "signal" and self._signal is not None:
            if self._is_ped_green(self._signal, t_s):
                c.start(g, t_s)
                return
            c.waiting.append(g)
            if self._signal.phase is SignalPhase.GREEN:
                self._signal.press(t_s)
            return
        if c.kind == "underpass":
            c.start(g, t_s)
            return
        c.waiting.append(g)

    def walk_to_signal(
        self, env: Any, delay_s: float, source: str, trip_id: str | None = None
    ) -> Generator[Any, Any]:
        """Proces SimPy pro příchod cestujícího z autobusu nebo parkoviště k P6."""
        yield env.timeout(delay_s)
        t = float(env.now)
        if self.signal_crossing >= 0:
            self.arrive(self.signal_crossing, t, source)
        elif self._signal is not None:
            self._signal.press(t)
        else:
            return
        if trip_id is not None and self._signal is not None:
            self._metrics.on_bus_press(t)
            s_sig = self._road.points_s_m[self._cfg.signal.point]
            self._events.append((t, "bus_press", s_sig, trip_id))

    def update(self, t_s: float, fleet: Fleet) -> list[int]:
        """Aktualizuje přecházení na všech přechodech; vrátí obsazené buňky zeber."""
        blocked: list[int] = []
        r = fleet.lane == RIGHT
        for c in self.crossings:
            c.finish(t_s)
            if c.kind == "underpass":
                continue
            if c.kind == "signal" and self._signal is not None:
                if self._is_ped_green(self._signal, t_s):
                    c.start_all_waiting(t_s)
                elif c.waiting and self._signal.phase is SignalPhase.GREEN:
                    self._signal.press(t_s)
                continue
            if c.waiting and (
                c.occupied(t_s)
                or zebra_safe(c.cell, fleet.head_cell[r], fleet.length_cells[r], fleet.speed[r])
            ):
                c.start_all_waiting(t_s)
            if c.occupied(t_s):
                blocked.append(c.cell)
        return blocked

    def metrics_summary(self, t0_s: float) -> dict[str, tuple[int, int, float]]:
        """Souhrn ``(skupin, osob, průměrné čekání [s])`` pro každý přechod po rozběhu."""
        per: dict[str, tuple[int, int, float]] = {}
        for c in self.crossings:
            gs = [g for g in c.all_groups() if g.t_arrive_s >= t0_s and not math.isnan(g.t_start_s)]
            waits = [g.t_start_s - g.t_arrive_s for g in gs]
            per[c.code] = (
                len(gs),
                sum(g.size for g in gs),
                float(np.mean(waits)) if waits else float("nan"),
            )
        return per


# ========================================================================= autobusy a zálivy


class BusController:
    """Řídí autobusové spoje dle jízdního řádu, stanicování v zastávkách a autobusové zálivy."""

    def __init__(
        self,
        config: SimulationConfig,
        inputs: InputsData,
        road: Road,
        t_end_s: float,
        bus_type: VehicleType,
        rng_buses: np.random.Generator,
        rng_behavior: np.random.Generator,
        metrics: MetricsCollector,
        events: EventLog,
    ) -> None:
        self._cfg = config
        self._road = road
        self._bus_type = bus_type
        self._rng_buses = rng_buses
        self._rng_behavior = rng_behavior
        self._metrics = metrics
        self._events = events

        self.bus_states: dict[int, BusState] = {}
        self.pending_buses: list[BusTrip] = []
        self.bus_trips: list[BusTrip] = []
        self.in_bay: list[_BayBus] = []
        self.bus_vid: dict[str, int] = {}

        stop_s = {s.name: s.s_m for s in inputs.buses.stops}
        unknown = set(config.buses.bay_capacity) - set(stop_s)
        if unknown:
            raise ValueError(f"buses.bay_capacity: neznámé zastávky {sorted(unknown)}")
        self.bay_capacity = {
            road.cell_of(stop_s[n]): c for n, c in config.buses.bay_capacity.items() if c > 0
        }
        self.bay_used = dict.fromkeys(self.bay_capacity, 0)
        if config.buses.enabled:
            if config.buses.dwell_time_s is None:
                raise ValueError("buses: chybějící doba stání v konfiguraci")
            self.bus_trips = trips_from_data(
                inputs.buses.arrivals, config.window.start_clock, t_end_s
            )
        unknown_press = set(config.signal.bus_press_stops) - set(stop_s)
        if unknown_press:
            raise ValueError(f"signal.bus_press_stops: neznámé zastávky {sorted(unknown_press)}")
        self.bus_press_stop_s = {stop_s[n] for n in config.signal.bus_press_stops}

    def _indices(self, fleet: Fleet) -> list[int]:
        """Vrátí indexy všech evidovaných autobusů v aktuální flotile ``fleet``."""
        if not self.bus_states:
            return []
        return [
            int(i)
            for i in np.flatnonzero(fleet.kind == int(VehicleKind.AUTOBUS))
            if int(fleet.vid[i]) in self.bus_states
        ]

    def _draw_dwell(self) -> float:
        """Vylosuje dobu stanicování autobusu na zastávce [s]."""
        dwell = self._cfg.buses.dwell_time_s
        assert dwell is not None
        return draw_dwell_time_s(dwell, self._rng_buses)

    def _trip_key(self, trip: BusTrip) -> str:
        """Vytvoří čitelný klíč spoje ve tvaru ``"HH:MM linka"`` pro metriky."""
        start = units.clock_to_s(self._cfg.window.start_clock)
        return f"{units.s_to_clock(start + trip.entry_t_s)[:5]} {trip.line}"

    def on_bus(self, trip: BusTrip, entry_queue: deque[Arrival]) -> None:
        """Zařadí vypravený spoj do hlavní vstupní fronty nebo mezi čekající boční autobusy."""
        if self._road.cell_of(trip.entry_s_m) == 0:
            entry_queue.append(Arrival(t_s=trip.entry_t_s, kind=VehicleKind.AUTOBUS, trip=trip))
        else:
            self.pending_buses.append(trip)

    def register_bus(self, vid: int, trip: BusTrip, t_s: float) -> None:
        """Zaregistruje nově vložený autobus do evidence stavů a událostí."""
        self.bus_states[vid] = BusState(
            trip=trip,
            stop_cells=tuple(self._road.cell_of(s) for s in trip.stop_s_m),
            t_enter_s=t_s,
        )
        self.bus_vid[trip.trip_id] = vid
        self._events.append((t_s, "bus_enter", trip.entry_s_m, trip.trip_id))

    def apply_speed_caps(self, t_s: float, fleet: Fleet, vmax: NDArray[np.int64]) -> None:
        """Omezí ``vmax`` autobusů blížících se zastávce nebo stanicujících v pruhu."""
        for i in self._indices(fleet):
            cap = self.bus_states[int(fleet.vid[i])].speed_cap(int(fleet.head_cell[i]), t_s)
            if cap is not None:
                vmax[i] = min(int(vmax[i]), cap)

    def after_move(
        self,
        t_s: float,
        dt_s: float,
        fleet: Fleet,
        env: Any,
        has_signal_target: bool,
        walk_to_signal: WalkCallback,
    ) -> Fleet:
        """Zpracuje zastavení na zastávce, stisk semaforu a přesun autobusu do zálivu."""
        to_bay = np.zeros(fleet.size, dtype=bool)
        for i in self._indices(fleet):
            st = self.bus_states[int(fleet.vid[i])]
            stop = st.next_stop
            if not st.after_move(
                int(fleet.head_cell[i]), int(fleet.speed[i]), t_s, dt_s, self._draw_dwell
            ):
                continue
            s_stop = st.trip.stop_s_m[stop]
            self._events.append((t_s, "bus_stop_start", s_stop, st.trip.trip_id))
            if has_signal_target and s_stop in self.bus_press_stop_s:
                u, w = self._rng_behavior.random(2)
                sc = self._cfg.signal
                if u < sc.bus_press_probability:
                    a, b = sc.bus_press_delay_s
                    env.process(walk_to_signal(env, a + (b - a) * float(w), "bus", st.trip.trip_id))
            cell = int(fleet.head_cell[i])
            if self.bay_used.get(cell, 0) < self.bay_capacity.get(cell, 0):
                self.bay_used[cell] += 1
                to_bay[i] = True
                self.in_bay.append(
                    _BayBus(
                        vid=int(fleet.vid[i]),
                        cell=cell,
                        t_arrival_s=float(fleet.t_arrival_s[i]),
                        climb_cap=float(fleet.climb_cap[i]),
                    )
                )
                self._events.append((t_s, "bus_bay_in", s_stop, st.trip.trip_id))
        return fleet.remove(to_bay) if to_bay.any() else fleet

    def leave_bays(self, t_s: float, fleet: Fleet, can_enter_right: CanEnterRight) -> None:
        """Vrátí autobusy, které dokončily stanicování v zálivu, zpět do pravého pruhu."""
        length = self._bus_type.length_cells
        for bb in list(self.in_bay):
            st = self.bus_states[bb.vid]
            if st.dwell_until_s is None or t_s < st.dwell_until_s:
                continue
            if not can_enter_right(bb.cell, length, self._cfg.buses.bay_exit_priority):
                continue
            st.dwell_until_s = None
            st.next_stop += 1
            fleet.spawn(
                self._bus_type,
                lane=RIGHT,
                head_cell=bb.cell,
                speed=0,
                t_s=t_s,
                vid=bb.vid,
                t_arrival_s=bb.t_arrival_s,
                climb_cap=bb.climb_cap,
            )
            self.bay_used[bb.cell] -= 1
            self.in_bay.remove(bb)
            self._events.append(
                (t_s, "bus_bay_out", (bb.cell + 1) * self._road.cell_length_m, st.trip.trip_id)
            )

    def insert_pending(
        self,
        t_s: float,
        can_enter_right: CanEnterRight,
        spawn_bus: Callable[[int, float, BusTrip], None],
    ) -> None:
        """Vloží čekající autobusy najíždějící uvnitř úseku (mimo buňku 0)."""
        length = self._bus_type.length_cells
        for trip in list(self.pending_buses):
            head = self._road.cell_of(trip.entry_s_m)
            if can_enter_right(head, length, False):
                spawn_bus(head, trip.entry_t_s, trip)
                self.pending_buses.remove(trip)

    def handle_exit(self, t_s: float, vid: int) -> bool:
        """Zpracuje výjezd vozidla ``vid``, pokud jde o evidovaný autobus; vrátí True."""
        st = self.bus_states.pop(vid, None)
        if st is None:
            return False
        self._metrics.on_bus_exit(t_s, st.t_enter_s, st.stopped_s, self._trip_key(st.trip))
        self._events.append((t_s, "bus_exit", self._road.length_m, st.trip.trip_id))
        return True


# ============================================================== vedlejší napojení a odbočování


class AccessController:
    """Řídí vedlejší silnici II/379, místní vjezdy, parkoviště, odbočování a ohleduplnost."""

    def __init__(
        self,
        config: SimulationConfig,
        inputs: InputsData,
        road: Road,
        profile: DemandProfile,
        types: dict[VehicleKind, VehicleType],
        rng_oncoming: np.random.Generator,
        rng_behavior: np.random.Generator,
        metrics: MetricsCollector,
        events: EventLog,
    ) -> None:
        self._cfg = config
        self._types = types
        self._rng_behavior = rng_behavior
        self._metrics = metrics
        self._events = events

        sr = config.side_road
        n_kinds = max(int(k) for k in VehicleKind) + 1
        self.courtesy_p = np.full(n_kinds, sr.courtesy_probability_other)
        for name in sr.courtesy_kinds:
            self.courtesy_p[int(VehicleKind.from_data_name(name))] = sr.courtesy_probability_listed
        self.courtesy_lookahead = max(1, round(sr.courtesy_lookahead_m / road.cell_length_m))
        self.accesses: list[Access] = []
        self.side_share = 0.0
        self.n_parked = 0

        if sr.enabled:
            self.side_share = self._compute_side_share(inputs)
            s_m = road.points_s_m[sr.point]
            self.accesses.append(
                Access(
                    name="II/379",
                    label="II/379 od Tišnova",
                    side="right",
                    cell=road.cell_of(s_m),
                    s_m=s_m,
                    turn_out_share=0.0,
                    parking=False,
                    inflow=scaled_profile(profile, self.side_share)
                    if self.side_share > 0
                    else None,
                )
            )
        opp = config.turns.opposite_share_of_main
        if opp is None:
            opp = opposite_share(inputs.demand.direction_share_to_brno["osobni"])
        for ac in config.accesses:
            s_m = road.points_s_m[ac.point] + ac.offset_m
            acc = Access(
                name=ac.name,
                label=ac.label,
                side=ac.side,
                cell=road.cell_of(s_m),
                s_m=s_m,
                turn_out_share=ac.turn_out_share,
                parking=ac.parking,
                inflow=(
                    scaled_profile(profile, ac.inflow_share_of_main)
                    if ac.inflow_share_of_main > 0
                    else None
                ),
            )
            if acc.is_left:
                seed = int(rng_oncoming.integers(2**62))
                acc.oncoming = OncomingStream(
                    scaled_profile(profile, opp), np.random.default_rng(seed)
                )
            self.accesses.append(acc)

    def _compute_side_share(self, inputs: InputsData) -> float:
        """Určí podíl přítoku z II/379 z konfigurace nebo rozdílem sčítacích úseků CSD."""
        sr = self._cfg.side_road
        if sr.demand_share_of_main is not None:
            return sr.demand_share_of_main
        csd = inputs.traffic_counts.csd_2025
        after = float(csd[sr.count_section_after]["SV"])
        before = float(csd[sr.count_section_before]["SV"])
        return max(0.0, (after - before) / before)

    @property
    def side_cell(self) -> int:
        """Index buňky křižovatky II/379 (−1, pokud je vypnutá)."""
        acc = next((a for a in self.accesses if a.name == "II/379"), None)
        return acc.cell if acc is not None else -1

    @property
    def has_inflow(self) -> bool:
        """True, pokud alespoň jedno napojení generuje přítok na hlavní trasu."""
        return any(a.inflow is not None for a in self.accesses)

    def draw_exit(self, kind: VehicleKind, head: int, is_bus: bool) -> int:
        """Vylosuje index vjezdu pro odbočení vozidla (−1 = jede rovně)."""
        u = float(self._rng_behavior.random())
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

    def apply_speed_caps(self, fleet: Fleet, vmax: NDArray[np.int64]) -> None:
        """Omezí ``vmax`` odbočujících vozidel tak, aby zastavila v buňce vjezdu."""
        for q in np.flatnonzero(fleet.exit_idx >= 0).tolist():
            acc = self.accesses[int(fleet.exit_idx[q])]
            vmax[q] = min(int(vmax[q]), max(0, acc.cell - int(fleet.head_cell[q])))

    def courtesy_blocks(self, fleet: Fleet) -> list[int]:
        """Buňky v pravém pruhu blokované zdvořilým řidičem pouštějícím vozidlo z vedlejší."""
        cells: list[int] = []
        for acc in self.accesses:
            if not acc.queue:
                acc.yielding_vid = -1
                continue
            rear = acc.cell - self._types[acc.queue[0].kind].length_cells + 1
            r = np.flatnonzero((fleet.lane == RIGHT) & (fleet.head_cell < rear))
            if r.size == 0:
                acc.yielding_vid = -1
                continue
            i = int(r[-1])
            vid = int(fleet.vid[i])
            gap = rear - int(fleet.head_cell[i]) - 1
            if vid == acc.yielding_vid:
                cells.append(rear)
            elif (
                (int(fleet.trait[i]) & TRAIT_COURTEOUS)
                and int(fleet.exit_idx[i]) < 0
                and gap <= self.courtesy_lookahead
                and gap >= int(fleet.speed[i])
            ):
                acc.yielding_vid = vid
                cells.append(rear)
            else:
                acc.yielding_vid = -1
        return cells

    def insert(
        self,
        t_s: float,
        fleet: Fleet,
        can_enter_right: CanEnterRight,
        spawn_side: Callable[[VehicleKind, int, float, int, int], None],
    ) -> None:
        """Vloží čekající vozidla z vedlejších napojení na hlavní silnici."""
        crit = self._cfg.turns.critical_gap_left_from_minor_s
        for idx, acc in enumerate(self.accesses):
            if not acc.queue:
                continue
            arrival = acc.queue[0]
            length = self._types[arrival.kind].length_cells
            courtesy = False
            if acc.yielding_vid >= 0:
                j = np.flatnonzero(fleet.vid == acc.yielding_vid)
                courtesy = bool(j.size and int(fleet.speed[j[0]]) == 0)
            if not can_enter_right(acc.cell, length, courtesy):
                continue
            if acc.oncoming is not None and not acc.oncoming.gap_ok(t_s, crit):
                continue
            acc.queue.popleft()
            acc.n_in += 1
            if courtesy:
                j = np.flatnonzero(fleet.vid == acc.yielding_vid)
                fleet.trait[j] = fleet.trait[j] & ~TRAIT_COURTEOUS
                self._events.append((t_s, "courtesy", acc.s_m, f"{acc.name}:{acc.yielding_vid}"))
                acc.yielding_vid = -1
            self._metrics.on_side_entry(t_s, arrival.t_s, courtesy)
            spawn_side(arrival.kind, acc.cell, arrival.t_s, TRAIT_SIDE_ROAD, idx)

    def turn_off(
        self, t_s: float, fleet: Fleet, env: Any, walk_to_signal: WalkCallback
    ) -> tuple[Fleet, int]:
        """Odstraní vozidla odbočující do vjezdů (s kontrolou protisměru a P+R přechodem)."""
        idx = np.flatnonzero((fleet.exit_idx >= 0) & (fleet.lane == RIGHT))
        if idx.size == 0:
            return fleet, 0
        gone = np.zeros(fleet.size, dtype=bool)
        crit = self._cfg.turns.critical_gap_left_from_major_s
        for i in idx.tolist():
            acc = self.accesses[int(fleet.exit_idx[i])]
            if int(fleet.head_cell[i]) < acc.cell:
                continue
            vid = int(fleet.vid[i])
            since = acc.turn_wait_since.setdefault(vid, t_s)
            if acc.oncoming is not None and not acc.oncoming.gap_ok(t_s, crit):
                continue
            gone[i] = True
            acc.turn_wait_since.pop(vid, None)
            acc.n_out += 1
            self._events.append((t_s, "turn_off", acc.s_m, f"{acc.name}:{vid}"))
            self._metrics.on_turn_off(t_s, acc.name, t_s - since)
            if acc.parking:
                self.n_parked += 1
                tcfg = self._cfg.turns
                u, w = self._rng_behavior.random(2)
                if u < tcfg.park_and_ride_cross_probability:
                    a, b = tcfg.park_walk_s
                    env.process(walk_to_signal(env, a + (b - a) * float(w), "parking", None))
        if not gone.any():
            return fleet, 0
        return fleet.remove(gone), int(gone.sum())
