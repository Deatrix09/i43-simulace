"""Metriky běhu: doba průjezdu, kolony, propustnost, zastavení a zipové řazení."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.vehicles import Fleet

IntArray = NDArray[np.int64]
ZIP_DENSE_HEADWAY_S: Final = 6.0


@dataclass(frozen=True, slots=True)
class RunMetrics:
    """Souhrnné metriky jednoho simulačního běhu (měřené okno po rozběhu)."""

    mean_travel_time_s: float  # průměrná doba průjezdu vč. čekání před Lažany [s] (KPI, CLI)
    mean_travel_time_road_s: float  # doba jízdy jen na silnici bez fronty před vstupem [s]
    max_queue_length_m: float  # nejdelší kolona na modelovaném úseku [m] (KPI, CLI, citlivost)
    queue_head_s_m: float  # poloha čela nejdelší kolony [m od P0] (CLI výpis)
    throughput_vph: float  # propustnost koridoru [voz/h] (KPI karta, CLI)
    stops_per_vehicle: float  # průměrný počet zastavení (v == 0) na 1 vozidlo [-] (tabulka KPI)
    max_entry_queue_veh: int  # max. aut čekajících ve frontě před Lažany [voz] (CLI, citlivost)
    lane_changes_per_vehicle: float  # průměrný počet změn jízdního pruhu na 1 vozidlo [-]
    mandatory_merges: int  # počet vynucených zařazení na konci stoupacího pruhu [-]
    climb_speed_slowed_kmh: float  # prům. rychlost zpomalených kamionů ve stoupání P2–P4 [km/h]
    climb_speed_other_kmh: float  # prům. rychlost ostatních vozidel ve stoupání P2–P4 [km/h]
    n_vehicles: int  # počet vozidel hlavní trasy, která úsekem projela v měřeném okně [-]
    n_arrivals: int  # počet vozidel přijíždějících na začátek úseku v měřeném okně [-]
    queue_zone_max_m: dict[str, float] = field(default_factory=dict)  # max. kolona v zóně [m]
    queue_zone_mean_m: dict[str, float] = field(default_factory=dict)  # prům. kolona v zóně [m]
    queue_zone_reach_s_m: dict[str, float] = field(default_factory=dict)  # konec kolony zóny [m]
    n_button_presses: int = 0  # počet stisků tlačítka chodci u semaforu P6 [-]
    n_red_phases: int = 0  # počet červených fází semaforu v měřeném okně [-]
    red_time_share: float = 0.0  # podíl času červené pro vozidla na P6 [0..1] (CLI, report)
    n_buses: int = 0  # počet dokončených spojů autobusů IDS JMK [-]
    bus_travel_time_s: float = float("nan")  # prům. doba průjezdu busu vč. zastávek [s] (KPI)
    bus_lost_time_s: float = float("nan")  # prům. zpoždění busu v koloně mimo zastávky [s]
    n_cut_ins: int = 0  # počet „vřezání“ z pravého pruhu do levého ještě před zipem [-]
    n_side_vehicles: int = 0  # počet aut připojených z vedlejší silnice II/379 (P7) [-]
    side_wait_mean_s: float = float("nan")  # průměrné čekání vozidel na vedlejší II/379 [s]
    side_wait_max_s: float = float("nan")  # nejdelší čekání vozidla na vedlejší II/379 [s]
    n_courtesy: int = 0  # počet puštění auta z vedlejší silnice zdvořilým řidičem [-]
    n_bus_presses: int = 0  # počet stisků semaforu P6 od cestujících z autobusu [-]
    free_flow_time_s: float = float("nan")  # teoretický průjezd prázdnou silnicí [s] (rozklad)
    mean_delay_s: float = float("nan")  # prům. zdržení = průjezd − volná jízda [s] (citlivost)
    access_turn_offs: dict[str, int] = field(default_factory=dict)  # odbočení do vjezdů {název: n}
    left_turn_wait_mean_s: float = float("nan")  # prům. čekání odbočujících vlevo na mezeru [s]
    ped_groups: dict[str, int] = field(default_factory=dict)  # počet skupin chodců {přechod: n}
    ped_people: dict[str, int] = field(default_factory=dict)  # počet chodců {přechod: osob}
    ped_wait_mean_s: dict[str, float] = field(default_factory=dict)  # prům. čekání chodců [s]
    travel_time_p50_s: float = float("nan")  # medián doby průjezdu – polovina jízd [s] (graf)
    travel_time_p85_s: float = float("nan")  # 85. percentil doby průjezdu [s] (spolehlivost)
    travel_time_p95_s: float = float("nan")  # 95. percentil – nejhorších 5 % jízd [s] (KPI, graf)
    bus_trip_travel_s: dict[str, float] = field(default_factory=dict)  # doba jízdy spojů busu [s]
    bus_trip_lost_s: dict[str, float] = field(default_factory=dict)  # zdržení spojů busu [s]
    zip_merges: int = 0  # počet vozidel zařazených z končícího levého pruhu [-]
    zip_left_share: float = float("nan")  # podíl aut z levého pruhu v zúžení [0..1]
    zip_switch_share: float = float("nan")  # podíl střídání pruhů L/P v hustém provozu [0..1]
    zip_left_run_mean: float = float("nan")  # prům. počet aut zleva jedoucích za sebou (1 = zip)
    zip_right_run_mean: float = float("nan")  # prům. aut zprava mezi dvěma zleva (1 = zip 1:1)

    def to_dict(self) -> dict[str, Any]:
        """Převod na prostý slovník (pro export do JSON)."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class QueueDefinition:
    """Prahové hodnoty pro detekci kolony v modelových jednotkách."""

    max_speed_cells: int  # max. rychlost [buňky/krok], aby auto patřilo do kolony
    max_gap_cells: int  # max. mezera [buňky] mezi dvěma auty ve stejné koloně


def queue_ranges(
    head_cell: IntArray,
    speed: IntArray,
    length_cells: IntArray,
    definition: QueueDefinition,
) -> list[tuple[int, int]]:
    """Detekuje kolony v jednom seřazeném pruhu jako rozsahy indexů ``(first, last)``."""
    queued = np.flatnonzero(speed <= definition.max_speed_cells)
    if queued.size == 0:
        return []
    out: list[tuple[int, int]] = []
    start = prev = int(queued[0])
    for i in (int(q) for q in queued[1:]):
        gap = int(head_cell[i] - length_cells[i] - head_cell[prev])
        if i != prev + 1 or gap > definition.max_gap_cells:
            out.append((start, prev))
            start = i
        prev = i
    out.append((start, prev))
    return out


def _queue_extent(
    first: int, last: int, head: IntArray, length: IntArray, cell_m: float
) -> tuple[float, float]:
    """Vrátí ``(poloha_čela_m, délka_kolony_m)`` pro rozsah vozidel ``first..last``."""
    rear_cell = int(head[first] - length[first] + 1)
    front_cell = int(head[last])
    return (front_cell + 1) * cell_m, (front_cell - rear_cell + 1) * cell_m


@dataclass(frozen=True, slots=True)
class ZipOrder:
    """Statistiky střídání pruhů při zařazování na konci stoupacího pruhu."""

    merges: int  # počet vozidel zařazených z levého pruhu
    left_share: float  # podíl vozidel z levého pruhu na celkovém průjezdu zúžením
    switch_share: float  # podíl střídání pruhů L/P v hustém provozu (1 = čistý zip)
    left_run_mean: float  # průměrná délka „vláčku“ aut zleva za sebou
    right_run_mean: float  # průměrný počet aut zprava mezi dvěma auty zleva


def _mean_or_nan(values: Sequence[float]) -> float:
    """Vrátí aritmetický průměr hodnot, nebo ``NaN`` pro prázdnou posloupnost."""
    return float(np.mean(values)) if values else float("nan")


def zip_order(passes: list[tuple[float, bool]], dense_s: float = ZIP_DENSE_HEADWAY_S) -> ZipOrder:
    """Spočítá metriky střídání pruhů z dvojic ``(pass_time_s, came_from_left)``."""
    nan = float("nan")
    n = len(passes)
    if n == 0:
        return ZipOrder(0, nan, nan, nan, nan)
    lefts = sum(1 for _, left in passes if left)
    segments: list[list[bool]] = [[passes[0][1]]]
    for (t0, _), (t1, left) in itertools.pairwise(passes):
        if t1 - t0 <= dense_s:
            segments[-1].append(left)
        else:
            segments.append([left])
    pairs = switches = 0
    left_runs: list[int] = []
    right_runs: list[int] = []
    for seg in segments:
        for a, b in itertools.pairwise(seg):
            if a or b:
                pairs += 1
                switches += int(a != b)
        runs = [(left, sum(1 for _ in grp)) for left, grp in itertools.groupby(seg)]
        left_runs += [k for left, k in runs if left]
        right_runs += [k for i, (left, k) in enumerate(runs) if not left and 0 < i < len(runs) - 1]
    return ZipOrder(
        merges=lefts,
        left_share=lefts / n,
        switch_share=switches / pairs if pairs else nan,
        left_run_mean=_mean_or_nan(left_runs),
        right_run_mean=_mean_or_nan(right_runs),
    )


class MetricsCollector:
    """Shromažďuje pozorování po krocích a vozidlech během jednoho běhu."""

    def __init__(
        self,
        warmup_s: float,
        queue_definition: QueueDefinition,
        cell_length_m: float,
        time_step_s: float = 1.0,
        queue_zones_m: dict[str, tuple[float, float]] | None = None,
    ) -> None:
        self.warmup_s = warmup_s
        self.queue_definition = queue_definition
        self.cell_length_m = cell_length_m
        self.time_step_s = time_step_s
        self.queue_zones_m = dict(queue_zones_m or {})
        self._zone_max = dict.fromkeys(self.queue_zones_m, 0.0)
        self._zone_reach = dict.fromkeys(self.queue_zones_m, float("nan"))
        self._zone_sum = dict.fromkeys(self.queue_zones_m, 0.0)
        self._zone_ticks = 0
        self._zone_of_vid: dict[int, str] = {}
        self._max_queue = (0.0, float("nan"))
        self._max_entry = 0
        self._arrivals = 0
        self._travel: list[float] = []
        self._travel_road: list[float] = []
        self._stops: list[int] = []
        self.exits: list[tuple[float, float]] = []
        self._lane_changes = 0
        self._mandatory = 0
        self._cut_ins = 0
        self._merge_passes: list[tuple[float, bool]] = []
        self._climb = np.zeros((2, 2), dtype=np.float64)
        self._signal = (0, 0, 0.0)
        self._bus_travel: list[float] = []
        self._bus_lost: list[float] = []
        self._bus_trip_travel: dict[str, float] = {}
        self._bus_trip_lost: dict[str, float] = {}
        self._bus_presses = 0
        self._side_wait: list[float] = []
        self._courtesy = 0
        self._turn_offs: dict[str, int] = {}
        self._turn_wait: list[float] = []
        self._ped: dict[str, tuple[int, int, float]] = {}
        self.series_t_s: list[float] = []
        self.series_on_road: list[int] = []
        self.series_entry_queue: list[int] = []
        self.series_queue_m: list[float] = []
        self.series_queue_head_s_m: list[float] = []
        self.series_zone_m: dict[str, list[float]] = {z: [] for z in self.queue_zones_m}
        self.series_extra: dict[str, list[float]] = {}

    def on_arrival(self, t_s: float) -> None:
        """Zaznamená příjezd vozidla na vstup úseku."""
        if t_s >= self.warmup_s:
            self._arrivals += 1

    def on_tick(self, t_s: float, fleet: Fleet, entry_queue: int) -> None:
        """Zaznamená délky kolon a obsazenost po jednom kroku."""
        best = (0.0, float("nan"))
        zone_now = dict.fromkeys(self.queue_zones_m, 0.0)
        zone_of_vid: dict[int, str] = {}
        reach_now: dict[str, float] = {}
        for lane in np.unique(fleet.lane):
            m = fleet.lane == lane
            head, length_c, vid = fleet.head_cell[m], fleet.length_cells[m], fleet.vid[m]
            for first, last in queue_ranges(head, fleet.speed[m], length_c, self.queue_definition):
                head_s, length = _queue_extent(first, last, head, length_c, self.cell_length_m)
                if length > best[0]:
                    best = (length, head_s)
                members = [int(v) for v in vid[first : last + 1]]
                zone = self._queue_cause(members, head_s)
                for v in members:
                    zone_of_vid[v] = zone
                if zone in zone_now:
                    zone_now[zone] = max(zone_now[zone], length)
                    tail = max(head_s - length, 0.0)
                    reach_now[zone] = min(reach_now.get(zone, tail), tail)
        self._zone_of_vid = zone_of_vid
        self.series_t_s.append(t_s)
        self.series_on_road.append(fleet.size)
        self.series_entry_queue.append(entry_queue)
        self.series_queue_m.append(best[0])
        self.series_queue_head_s_m.append(best[1])
        for z, length in zone_now.items():
            self.series_zone_m[z].append(length)
        if t_s < self.warmup_s:
            return
        self._zone_ticks += 1
        for z, length in zone_now.items():
            self._zone_max[z] = max(self._zone_max[z], length)
            self._zone_sum[z] += length
        for z, tail in reach_now.items():
            old = self._zone_reach[z]
            self._zone_reach[z] = tail if math.isnan(old) else min(old, tail)
        if best[0] > self._max_queue[0]:
            self._max_queue = best
        self._max_entry = max(self._max_entry, entry_queue)

    def _queue_cause(self, members: list[int], head_s: float) -> str:
        """Určí zónu vzniku kolony (dědí se z vozidel předchozího kroku, jinak dle čela)."""
        for v in reversed(members):
            zone = self._zone_of_vid.get(v)
            if zone is not None:
                return zone
        for z, (a, b) in self.queue_zones_m.items():
            if a < head_s <= b:
                return z
        return ""

    def on_lane_changes(
        self, t_s: float, n_changes: int, n_mandatory: int, n_cut_ins: int = 0
    ) -> None:
        """Zaznamená změny jízdních pruhů v jednom kroku."""
        if t_s >= self.warmup_s:
            self._lane_changes += n_changes
            self._mandatory += n_mandatory
            self._cut_ins += n_cut_ins

    def on_side_entry(self, t_s: float, t_arrival_s: float, courtesy: bool) -> None:
        """Zaznamená vjezd vozidla z vedlejší silnice na hlavní."""
        if t_s >= self.warmup_s:
            self._side_wait.append(t_s - t_arrival_s)
            self._courtesy += int(courtesy)

    def on_bus_press(self, t_s: float) -> None:
        """Zaznamená stisk tlačítka semaforu cestujícími vystupujícími z autobusu."""
        if t_s >= self.warmup_s:
            self._bus_presses += 1

    def on_series(self, name: str, value: float) -> None:
        """Zaznamená doplňkovou časovou řadu po krocích."""
        self.series_extra.setdefault(name, []).append(float(value))

    def on_turn_off(self, t_s: float, access: str, wait_s: float) -> None:
        """Zaznamená odbočení vozidla do vjezdu."""
        if t_s >= self.warmup_s:
            self._turn_offs[access] = self._turn_offs.get(access, 0) + 1
            self._turn_wait.append(wait_s)

    def set_pedestrians(self, per_crossing: dict[str, tuple[int, int, float]]) -> None:
        """Uloží trojice ``(groups, people, mean_wait_s)`` pro jednotlivé přechody."""
        self._ped = dict(per_crossing)

    def on_climb(
        self, t_s: float, speed: IntArray, on_climb: NDArray[np.bool_], slowed: NDArray[np.bool_]
    ) -> None:
        """Nasčítá rychlosti ve stoupání pro zpomalená a nezpomalená vozidla."""
        if t_s < self.warmup_s:
            return
        for row, m in enumerate((on_climb & slowed, on_climb & ~slowed)):
            self._climb[row] += (float(speed[m].sum()), float(m.sum()))

    def _climb_kmh(self, row: int) -> float:
        """Průměrná rychlost ve stoupání [km/h] pro řádek ``row`` (0 = zpomalená, 1 = ostatní)."""
        total, n = self._climb[row]
        if n == 0:
            return float("nan")
        return units.cells_per_step_to_kmh(total / n, self.cell_length_m, self.time_step_s)

    def on_bus_exit(self, t_s: float, t_enter_s: float, lost_s: float, trip: str = "") -> None:
        """Zaznamená výjezd autobusu z modelovaného úseku."""
        if t_s < self.warmup_s:
            return
        self._bus_travel.append(t_s - t_enter_s)
        self._bus_lost.append(lost_s)
        if trip:
            self._bus_trip_travel[trip] = t_s - t_enter_s
            self._bus_trip_lost[trip] = lost_s

    def on_merge_pass(self, t_s: float, from_left: bool) -> None:
        """Zaznamená průjezd vozidla koncem stoupacího pruhu."""
        if t_s >= self.warmup_s:
            self._merge_passes.append((t_s, from_left))

    def set_signal(self, presses: int, red_phases: int, red_s: float) -> None:
        """Uloží souhrnné údaje semaforu pro chodce za měřené období."""
        self._signal = (presses, red_phases, red_s)

    def on_exit(self, t_s: float, t_arrival_s: float, t_enter_s: float, n_stops: int) -> None:
        """Zaznamená výjezd vozidla hlavní trasy z úseku."""
        self.exits.append((t_arrival_s, t_s - t_arrival_s))
        if t_s < self.warmup_s:
            return
        self._travel.append(t_s - t_arrival_s)
        self._travel_road.append(t_s - t_enter_s)
        self._stops.append(n_stops)

    def result(self, measured_duration_s: float) -> RunMetrics:
        """Agreguje nasbíraná pozorování do :class:`RunMetrics`."""
        n = len(self._travel)
        nan = float("nan")
        zo = zip_order(self._merge_passes)
        p50, p85, p95 = (
            (float(x) for x in np.percentile(self._travel, [50, 85, 95])) if n else (nan,) * 3
        )
        return RunMetrics(
            mean_travel_time_s=_mean_or_nan(self._travel),
            mean_travel_time_road_s=_mean_or_nan(self._travel_road),
            max_queue_length_m=self._max_queue[0],
            queue_head_s_m=self._max_queue[1],
            throughput_vph=n * 3600.0 / measured_duration_s,
            stops_per_vehicle=_mean_or_nan(self._stops),
            max_entry_queue_veh=self._max_entry,
            lane_changes_per_vehicle=self._lane_changes / n if n else nan,
            mandatory_merges=self._mandatory,
            climb_speed_slowed_kmh=self._climb_kmh(0),
            climb_speed_other_kmh=self._climb_kmh(1),
            n_vehicles=n,
            n_arrivals=self._arrivals,
            queue_zone_max_m=dict(self._zone_max),
            queue_zone_reach_s_m=dict(self._zone_reach),
            queue_zone_mean_m={
                z: (s / self._zone_ticks if self._zone_ticks else nan)
                for z, s in self._zone_sum.items()
            },
            n_button_presses=self._signal[0],
            n_red_phases=self._signal[1],
            red_time_share=self._signal[2] / measured_duration_s,
            n_buses=len(self._bus_travel),
            bus_travel_time_s=_mean_or_nan(self._bus_travel),
            bus_lost_time_s=_mean_or_nan(self._bus_lost),
            n_cut_ins=self._cut_ins,
            n_side_vehicles=len(self._side_wait),
            side_wait_mean_s=_mean_or_nan(self._side_wait),
            side_wait_max_s=float(np.max(self._side_wait)) if self._side_wait else nan,
            n_courtesy=self._courtesy,
            n_bus_presses=self._bus_presses,
            access_turn_offs=dict(self._turn_offs),
            left_turn_wait_mean_s=_mean_or_nan(self._turn_wait),
            ped_groups={k: v[0] for k, v in self._ped.items()},
            ped_people={k: v[1] for k, v in self._ped.items()},
            ped_wait_mean_s={k: v[2] for k, v in self._ped.items()},
            travel_time_p50_s=p50,
            travel_time_p85_s=p85,
            travel_time_p95_s=p95,
            bus_trip_travel_s=dict(sorted(self._bus_trip_travel.items())),
            bus_trip_lost_s=dict(sorted(self._bus_trip_lost.items())),
            zip_merges=zo.merges,
            zip_left_share=zo.left_share,
            zip_switch_share=zo.switch_share,
            zip_left_run_mean=zo.left_run_mean,
            zip_right_run_mean=zo.right_run_mean,
        )

    def timeseries(self) -> dict[str, NDArray[np.float64]]:
        """Časové řady po krocích za celý běh."""
        return {
            "t_s": np.asarray(self.series_t_s, dtype=np.float64),  # čas od startu [s]
            "on_road": np.asarray(self.series_on_road, dtype=np.float64),  # aut na vozovce (HUD)
            "entry_queue": np.asarray(self.series_entry_queue, dtype=np.float64),  # před Lažany
            "queue_m": np.asarray(self.series_queue_m, dtype=np.float64),  # nejdelší kolona [m]
            "queue_head_s_m": np.asarray(self.series_queue_head_s_m, dtype=np.float64),  # čelo [m]
            **{  # kolona podle zón vzniku [m] (HUD: spojeni, semafor)
                f"queue_{z}_m": np.asarray(v, dtype=np.float64)
                for z, v in self.series_zone_m.items()
            },
            **{  # doplňkové řady (side_queue, parked, pedestrians_*)
                k: np.asarray(v, dtype=np.float64)
                for k, v in self.series_extra.items()
                if len(v) == len(self.series_t_s)
            },
        }
