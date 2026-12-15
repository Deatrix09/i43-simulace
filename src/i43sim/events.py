"""Procesy SimPy a stavové objekty: příjezdy, semafor, autobusy, chodci, napojení."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.support.config import DemandConfig, VehicleConfig
from i43sim.support.schemas import BusArrival, InputsData
from i43sim.vehicles import VehicleKind, VehicleMix

IntArray = NDArray[np.int64]
QUARTER_S = 900.0


# ===================================================================== příjezdy a poptávka


@dataclass(frozen=True, slots=True)
class DemandProfile:
    """Po částech konstantní profil intenzity Poissonových příjezdů."""

    interval_s: float
    rates_vph: tuple[float, ...]
    t0_s: float = 0.0

    def __post_init__(self) -> None:
        if not self.rates_vph or any(r < 0 for r in self.rates_vph):
            raise ValueError("rates_vph must be non-empty and non-negative")

    def index(self, t_s: float) -> int:
        """Index intervalu platný v simulačním čase ``t_s`` [s]."""
        i = int((t_s - self.t0_s) // self.interval_s)
        return min(max(i, 0), len(self.rates_vph) - 1)

    def rate_vph(self, t_s: float) -> float:
        """Intenzita příjezdů [voz/h] v simulačním čase ``t_s`` [s]."""
        return self.rates_vph[self.index(t_s)]

    @property
    def max_rate_vph(self) -> float:
        """Maximální intenzita [voz/h] pro ředění (Lewis–Shedler)."""
        return max(self.rates_vph)

    def expected_count(self, t_from_s: float, t_to_s: float) -> float:
        """Očekávaný počet příjezdů v ``[t_from_s, t_to_s)`` (integrál po 1 s)."""
        edges = np.arange(t_from_s, t_to_s, 1.0)
        return float(sum(units.vph_to_rate_per_s(self.rate_vph(t + 0.5)) for t in edges))


@dataclass(frozen=True, slots=True)
class Arrival:
    """Vozidlo čekající na vjezd na komunikaci."""

    t_s: float
    kind: VehicleKind
    trip: BusTrip | None = None


def extended_quarters(inputs: InputsData) -> list[tuple[str, float, dict[str, float]]]:
    """Patnáctiminutová poptávka rozšířená o hodinové hodnoty v pozdějších hodinách."""
    out = [(q.start, q.total_vph, dict(q.by_type_vph)) for q in inputs.demand.quarter_hourly]
    end = units.clock_to_s(out[-1][0]) + QUARTER_S
    for h in inputs.demand.hourly:
        h0 = units.clock_to_s(h.start)
        for k in range(4):
            t = h0 + k * QUARTER_S
            if t >= end:
                out.append((units.s_to_clock(t)[:5], h.total_vph, dict(h.by_type_vph)))
    return out


def time_factor(clock: str, periods: list[tuple[str, str, float]]) -> float:
    """Násobitel z ``demand.scale_profile`` v čase ``clock`` (1 mimo zadaná období)."""
    t = units.clock_to_s(clock)
    for a, b, f in periods:
        if units.clock_to_s(a) <= t < units.clock_to_s(b):
            return f
    return 1.0


def build_demand(
    inputs: InputsData,
    demand: DemandConfig,
    vehicles: VehicleConfig,
    start_clock: str,
) -> tuple[DemandProfile, VehicleMix]:
    """Sestaví profil intenzity příjezdů a skladbu vozidel vůči ``start_clock``."""
    quarters = extended_quarters(inputs)
    start_s = units.clock_to_s(start_clock)
    t0 = float(units.clock_to_s(quarters[0][0]) - start_s)
    if demand.profile == "quarter_hourly":
        if t0 > 0:
            raise ValueError(
                f"window starts at {start_clock}, before the demand profile ({quarters[0][0]})"
            )
        rates = tuple(
            total * demand.scale * time_factor(start, demand.scale_profile)
            for start, total, _ in quarters
        )
        profile = DemandProfile(QUARTER_S, rates, t0)
    else:
        assert demand.constant_vph is not None
        profile = DemandProfile(QUARTER_S, (demand.constant_vph * demand.scale,), 0.0)

    def to_kinds(shares: dict[str, float]) -> dict[VehicleKind, float]:
        """Převede názvy typů vozidel ze vstupních dat na výčet :class:`VehicleKind`."""
        return {VehicleKind.from_data_name(k): v for k, v in shares.items()}

    if demand.mix == "profile":
        mix = VehicleMix([to_kinds(by_type) for _, _, by_type in quarters], QUARTER_S, t0)
    elif demand.mix == "morning_7_8":
        mix = VehicleMix([to_kinds(inputs.vehicle_mix.morning_7_8_pct)], QUARTER_S)
    else:
        mix = VehicleMix([to_kinds(inputs.vehicle_mix.daily_pct)], QUARTER_S)
    if demand.heavy_share is not None:
        heavy = {VehicleKind.from_data_name(k) for k in vehicles.heavy_types}
        mix = mix.with_heavy_share(demand.heavy_share, heavy)
    return profile, mix


def next_interarrival_s(rate_vph: float, rng: np.random.Generator) -> float:
    """Exponenciální doba mezi příjezdy [s] pro intenzitu ``rate_vph``."""
    if rate_vph <= 0:
        return float("inf")
    return float(rng.exponential(1.0 / units.vph_to_rate_per_s(rate_vph)))


def arrival_times(profile: DemandProfile, t_end_s: float, rng: np.random.Generator) -> list[float]:
    """Navzorkuje všechny časy příjezdů v ``[0, t_end_s)`` metodou ředění."""
    lam = profile.max_rate_vph
    out: list[float] = []
    t = 0.0
    while True:
        t += next_interarrival_s(lam, rng)
        if t >= t_end_s:
            return out
        if rng.random() * lam < profile.rate_vph(t):
            out.append(t)


def arrival_process(
    env: Any,
    profile: DemandProfile,
    sample_kind: Callable[[float, np.random.Generator], VehicleKind],
    on_arrival: Callable[[Arrival], None],
    rng: np.random.Generator,
) -> Generator[Any, Any]:
    """Proces SimPy generující nehomogenní Poissonovy příjezdy."""
    lam = profile.max_rate_vph
    while True:
        dt = next_interarrival_s(lam, rng)
        if dt == float("inf"):
            return
        yield env.timeout(dt)
        if rng.random() * lam < profile.rate_vph(env.now):
            on_arrival(Arrival(t_s=float(env.now), kind=sample_kind(env.now, rng)))


# ======================================================================= chodecký semafor


class SignalPhase(StrEnum):
    """Signál semaforu z pohledu vozidel."""

    GREEN = "green"
    REQUESTED = "requested"
    RED = "red"


@dataclass(frozen=True, slots=True)
class SignalParams:
    """Časové parametry chodeckého semaforu na tlačítko."""

    red_duration_s: float
    request_delay_s: float
    min_green_gap_s: float
    pedestrian_rate_per_h: float
    peak_rate_per_h: float | None = None
    peak_window_s: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if self.red_duration_s <= 0:
            raise ValueError("red_duration_s must be positive")
        if min(self.request_delay_s, self.min_green_gap_s, self.pedestrian_rate_per_h) < 0:
            raise ValueError("delay, gap and pedestrian rate must be non-negative")
        if (self.peak_rate_per_h is None) != (self.peak_window_s is None):
            raise ValueError("peak_rate_per_h and peak_window_s go together")
        if self.peak_rate_per_h is not None and self.peak_rate_per_h < 0:
            raise ValueError("peak_rate_per_h must be non-negative")

    def rate_per_h_at(self, t_s: float) -> float:
        """Intenzita stisků [1/h] v simulačním čase ``t_s`` [s]."""
        if self.peak_window_s is not None and self.peak_rate_per_h is not None:
            a, b = self.peak_window_s
            if a <= t_s < b:
                return self.peak_rate_per_h
        return self.pedestrian_rate_per_h

    @property
    def max_rate_per_h(self) -> float:
        """Horní mez intenzity stisků [1/h]."""
        return max(self.pedestrian_rate_per_h, self.peak_rate_per_h or 0.0)


@dataclass
class PedestrianSignal:
    """Proměnlivý stav semaforu sdílený mezi procesy SimPy a CA."""

    cell: int
    params: SignalParams
    phase: SignalPhase = SignalPhase.GREEN
    presses: list[float] = field(default_factory=list)
    red_intervals: list[tuple[float, float]] = field(default_factory=list)
    last_red_end_s: float = -math.inf
    red_since_s: float = math.nan
    request_t_s: float = math.nan
    _wakeup: Any = None

    @property
    def is_red(self) -> bool:
        """True, dokud je buňka přechodu pro auta zablokovaná."""
        return self.phase is SignalPhase.RED

    def press(self, t_s: float) -> None:
        """Zaregistruje stisk tlačítka v čase ``t_s`` [s]."""
        self.presses.append(t_s)
        if self.phase is SignalPhase.GREEN:
            self.phase = SignalPhase.REQUESTED
            self.request_t_s = t_s
            if self._wakeup is not None and not self._wakeup.triggered:
                self._wakeup.succeed(t_s)

    def red_start_s(self, t_press_s: float) -> float:
        """Čas začátku červené fáze pro požadavek v ``t_press_s`` [s]."""
        p = self.params
        return max(t_press_s + p.request_delay_s, self.last_red_end_s + p.min_green_gap_s)

    def red_seconds_between(self, t0_s: float, t1_s: float) -> float:
        """Celková délka červené uvnitř intervalu ``[t0_s, t1_s)`` [s]."""
        return float(sum(max(0.0, min(b, t1_s) - max(a, t0_s)) for a, b in self.red_intervals))


def pedestrian_process(
    env: Any, signal: PedestrianSignal, rng: np.random.Generator
) -> Generator[Any, Any]:
    """Proces SimPy generující Poissonovy stisky tlačítka (ředěním)."""
    p = signal.params
    lam_max = units.vph_to_rate_per_s(p.max_rate_per_h)
    if lam_max <= 0:
        return
    while True:
        yield env.timeout(float(rng.exponential(1.0 / lam_max)))
        if rng.random() * p.max_rate_per_h < p.rate_per_h_at(float(env.now)):
            signal.press(float(env.now))


def signal_controller(env: Any, signal: PedestrianSignal) -> Generator[Any, Any]:
    """Proces SimPy: požadavek → prodleva → červená → zelená s min. mezerou zelené."""
    while True:
        if signal.phase is not SignalPhase.REQUESTED:
            signal._wakeup = env.event()
            t_press = yield signal._wakeup
        else:
            t_press = signal.request_t_s
        start = signal.red_start_s(float(t_press))
        if start > env.now:
            yield env.timeout(start - env.now)
        signal.phase = SignalPhase.RED
        signal.red_since_s = float(env.now)
        yield env.timeout(signal.params.red_duration_s)
        signal.phase = SignalPhase.GREEN
        signal.last_red_end_s = float(env.now)
        signal.red_intervals.append((start, signal.last_red_end_s))


# =============================================================================== autobusy


@dataclass(frozen=True, slots=True)
class BusTrip:
    """Jízdní spoj autobusu v simulačních souřadnicích."""

    trip_id: str
    line: str
    entry_t_s: float
    entry_s_m: float
    stop_s_m: tuple[float, ...]


def trips_from_data(
    arrivals: list[BusArrival], start_clock: str, horizon_s: float | None = None
) -> list[BusTrip]:
    """Převede záznamy jízdního řádu GTFS na objekty :class:`BusTrip`."""
    t0 = units.clock_to_s(start_clock)
    out = []
    for a in arrivals:
        t = float(units.clock_to_s(a.entry_time) - t0)
        if t < 0 or (horizon_s is not None and t >= horizon_s):
            continue
        stops = tuple(sorted({c.s_m for c in a.stops if c.s_m >= a.entry_s_m}))
        out.append(BusTrip(a.trip_id, a.line, t, a.entry_s_m, stops))
    return sorted(out, key=lambda b: (b.entry_t_s, b.trip_id))


def draw_dwell_time_s(dwell_range_s: tuple[float, float], rng: np.random.Generator) -> float:
    """Vylosuje rovnoměrnou dobu stanicování [s] na autobusové zastávce."""
    lo, hi = dwell_range_s
    if not 0 < lo <= hi:
        raise ValueError("dwell range must satisfy 0 < min <= max")
    return float(lo + (hi - lo) * rng.random())


def bus_dispatcher(
    env: Any, trips: list[BusTrip], on_spawn: Callable[[BusTrip], None]
) -> Generator[Any, Any]:
    """Proces SimPy vypravující každý autobus v jeho plánovaném čase vjezdu."""
    for trip in sorted(trips, key=lambda b: b.entry_t_s):
        if trip.entry_t_s > env.now:
            yield env.timeout(trip.entry_t_s - env.now)
        on_spawn(trip)


@dataclass
class BusState:
    """Průběžný stav jednoho autobusu na komunikaci."""

    trip: BusTrip
    stop_cells: tuple[int, ...]
    t_enter_s: float
    next_stop: int = 0
    dwell_until_s: float | None = None
    stopped_s: float = 0.0
    dwell_s: float = 0.0

    def speed_cap(self, head_cell: int, t_s: float) -> int | None:
        """Vrátí limit v_max [buňky/krok]: 0 při stanicování, jinak vzdálenost k zastávce."""
        if self.dwell_until_s is not None:
            if t_s < self.dwell_until_s:
                return 0
            self.dwell_until_s = None
            self.next_stop += 1
        while self.next_stop < len(self.stop_cells) and head_cell > self.stop_cells[self.next_stop]:
            self.next_stop += 1
        if self.next_stop < len(self.stop_cells):
            return self.stop_cells[self.next_stop] - head_cell
        return None

    def after_move(
        self, head_cell: int, speed: int, t_s: float, dt_s: float, draw_dwell: Callable[[], float]
    ) -> bool:
        """Aktualizuje dobu stanicování a stání po kroku CA; True při zahájení stanicování."""
        if self.dwell_until_s is not None:
            self.dwell_s += dt_s
            return False
        at_stop = (
            self.next_stop < len(self.stop_cells)
            and head_cell == self.stop_cells[self.next_stop]
            and speed == 0
        )
        if at_stop:
            self.dwell_until_s = t_s + draw_dwell()
            self.dwell_s += dt_s
            return True
        if speed == 0:
            self.stopped_s += dt_s
        return False


def side_entry_ok(
    head_cell: int,
    length_cells: int,
    lane_heads: IntArray,
    lane_lengths: IntArray,
    lane_speeds: IntArray,
) -> bool:
    """True, pokud jsou cílové buňky volné a následovník vpravo nemusí brzdit."""
    rear = head_cell - length_cells + 1
    if rear < 0:
        return False
    leader = int(np.searchsorted(lane_heads, rear, side="left"))
    if leader < lane_heads.size and lane_heads[leader] - lane_lengths[leader] + 1 <= head_cell:
        return False
    return leader == 0 or rear - int(lane_heads[leader - 1]) - 1 >= int(lane_speeds[leader - 1])


# ================================================================================= chodci


@dataclass
class PedGroup:
    """Jedna skupina chodců přecházející komunikaci."""

    crossing: str
    size: int
    t_arrive_s: float
    direction: int
    speed_ms: float
    source: str = "walk"
    t_start_s: float = math.nan
    t_end_s: float = math.nan


@dataclass
class Crossing:
    """Průběžný stav jednoho přechodu pro chodce."""

    code: str
    kind: Literal["signal", "zebra", "underpass"]
    cell: int
    s_m: float
    width_m: float
    waiting: list[PedGroup] = field(default_factory=list)
    active: list[PedGroup] = field(default_factory=list)
    done: list[PedGroup] = field(default_factory=list)
    busy_until_s: float = -math.inf

    def start(self, g: PedGroup, t_s: float) -> None:
        """Skupina ``g`` vstoupí na přechod v čase ``t_s``."""
        g.t_start_s = t_s
        g.t_end_s = t_s + self.width_m / g.speed_ms
        self.active.append(g)
        self.busy_until_s = max(self.busy_until_s, g.t_end_s)

    def start_all_waiting(self, t_s: float) -> int:
        """Spustí všechny čekající skupiny v čase ``t_s``; vrátí jejich počet."""
        n = len(self.waiting)
        for g in self.waiting:
            self.start(g, t_s)
        self.waiting.clear()
        return n

    def finish(self, t_s: float) -> None:
        """Přesune skupiny, které dokončily přecházení, do ``done``."""
        if not self.active:
            return
        self.done.extend(g for g in self.active if g.t_end_s <= t_s)
        self.active = [g for g in self.active if g.t_end_s > t_s]

    def occupied(self, t_s: float) -> bool:
        """True, dokud jsou chodci na vozovce."""
        return t_s < self.busy_until_s

    def all_groups(self) -> list[PedGroup]:
        """Všechny dosud evidované skupiny chodců."""
        return [*self.done, *self.active, *self.waiting]


def draw_group(
    crossing: str,
    t_s: float,
    rng: np.random.Generator,
    size_range: tuple[int, int],
    speed_range: tuple[float, float],
    source: str = "walk",
    direction: int | None = None,
) -> PedGroup:
    """Navzorkuje skupinu chodců (vždy 3 rovnoměrné tahy pro reprodukovatelnost)."""
    u_size, u_dir, u_speed = rng.random(3)
    lo, hi = size_range
    size = lo + min(int(u_size * (hi - lo + 1)), hi - lo)
    d = direction if direction is not None else (1 if u_dir < 0.5 else -1)
    a, b = speed_range
    return PedGroup(crossing, size, t_s, d, a + (b - a) * float(u_speed), source)


def zebra_safe(cell: int, heads: np.ndarray, lengths: np.ndarray, speeds: np.ndarray) -> bool:
    """True, pokud je buňka zebry volná a nejbližší přijíždějící vozidlo stihne zastavit."""
    if heads.size == 0:
        return True
    rears = heads - lengths + 1
    if np.any((rears <= cell) & (heads >= cell)):
        return False
    before = np.flatnonzero(heads < cell)
    if before.size == 0:
        return True
    nearest = int(before[-1])
    return bool(cell - int(heads[nearest]) - 1 >= int(speeds[nearest]))


# =============================================================================== napojení


@dataclass
class OncomingStream:
    """Virtuální proud v protisměru pro akceptaci mezer při odbočení vlevo."""

    profile: DemandProfile
    rng: np.random.Generator
    next_t_s: float = -math.inf

    def _advance_from(self, t0: float) -> float:
        """Navzorkuje čas dalšího protijedoucího vozidla po čase ``t0`` metodou ředění."""
        lam_max = self.profile.max_rate_vph
        if lam_max <= 0:
            return math.inf
        t = t0
        while True:
            t += float(self.rng.exponential(3600.0 / lam_max))
            if self.rng.random() * lam_max < self.profile.rate_vph(t):
                return t

    def gap_ok(self, t_s: float, critical_s: float) -> bool:
        """True, pokud během ``critical_s`` po ``t_s`` neprojede protijedoucí vozidlo."""
        if self.next_t_s == -math.inf:
            self.next_t_s = self._advance_from(t_s)
        while self.next_t_s < t_s:
            self.next_t_s = self._advance_from(self.next_t_s)
        return self.next_t_s - t_s >= critical_s


@dataclass
class Access:
    """Průběžný stav vedlejšího napojení (vedlejší silnice, parkoviště, místní ulice)."""

    name: str
    label: str
    side: Literal["left", "right"]
    cell: int
    s_m: float
    turn_out_share: float
    parking: bool
    inflow: DemandProfile | None = None
    oncoming: OncomingStream | None = None
    queue: deque[Arrival] = field(default_factory=deque)
    yielding_vid: int = -1
    turn_wait_since: dict[int, float] = field(default_factory=dict)
    n_in: int = 0
    n_out: int = 0

    @property
    def is_left(self) -> bool:
        """Levá napojení kříží protisměrný jízdní proud."""
        return self.side == "left"


def scaled_profile(profile: DemandProfile, factor: float) -> DemandProfile:
    """Kopie ``profile`` s intenzitami příjezdů vynásobenými faktorem ``factor``."""
    return DemandProfile(
        profile.interval_s, tuple(r * factor for r in profile.rates_vph), profile.t0_s
    )


def opposite_share(direction_share_to_brno: float) -> float:
    """Poměr protisměrného / modelovaného proudu ze směrového podílu ``p``: ``(1 − p) / p``."""
    if not 0 < direction_share_to_brno <= 1:
        raise ValueError("direction share must be in (0, 1]")
    return (1.0 - direction_share_to_brno) / direction_share_to_brno
