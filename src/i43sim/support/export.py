"""Export běhu (Parquet/NPZ/JSON) a kompaktní binární export pro ``viewer3d/``."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

import i43sim
from i43sim import units
from i43sim.support.config import DATA_DIR, PROJECT_ROOT, load_inputs, load_road_data
from i43sim.vehicles import Fleet

if TYPE_CHECKING:
    from i43sim.events import Access, Crossing, PedestrianSignal
    from i43sim.support.config import SimulationConfig
    from i43sim.support.schemas import InputsData, RoadData
    from i43sim.vehicles import VehicleKind, VehicleType

FORMAT_NAME: Final = "i43sim-run"
FORMAT_VERSION: Final = 3
VIEWER_FORMAT: Final = "i43sim-viewer"
VIEWER_FORMAT_VERSION: Final = 1
AXIS_FILE: Final = DATA_DIR / "osa_i43.json"
INDEX_FILE: Final = "index.json"
DEFAULT_CHUNK_FRAMES: Final = 600
_TYPE_CODES: Final[dict[str, str]] = {"<u4": "u32", "<i4": "i32", "<f4": "f32", "|u1": "u8"}

# Schéma tabulky trajektorií (trajectories.parquet -> podklad pro 3D animaci vozidel)
TRAJECTORY_COLUMNS: Final[dict[str, str]] = {
    "step": "int32",  # pořadové číslo kroku simulace
    "t_s": "float32",  # simulační čas kroku [s od start_clock]
    "vehicle_id": "int32",  # jednoznačné ID vozidla v běhu
    "kind": "uint8",  # číselný kód typu vozidla (auto, dodávka, kamion, autobus…)
    "lane": "int8",  # jízdní pruh (0 = pravý, 1 = levý stoupací)
    "head_cell": "int32",  # index buňky, ve které je předek vozidla
    "s_m": "float32",  # staničení předku vozidla [m od začátku Lažan P0]
    "speed_cells": "int8",  # rychlost v modelových jednotkách [buňky/krok]
    "v_ms": "float32",  # rychlost vozidla v SI [m/s] (přepočet pro 3D kartu a barvy)
}

# Schéma tabulky diskrétních událostí (semafor, zastávky autobusů, odbočení, zdvořilost)
EVENT_COLUMNS: Final[dict[str, str]] = {
    "t_s": "float32",  # čas události [s od start_clock]
    "event": "string",  # typ události (button_press, red_start, bus_stop_in, turn_off…)
    "s_m": "float32",  # poloha události na trase [m od P0]
    "ref": "string",  # doplňující odkaz (ID vozidla, linka busu, název vjezdu)
}

# Schéma souhrnné tabulky vozidel (vehicles.parquet -> vehicles.bin pro kartu vozidla ve 3D)
VEHICLE_COLUMNS: Final[dict[str, str]] = {
    "vehicle_id": "int32",  # jednoznačné ID vozidla
    "kind": "uint8",  # kód typu vozidla
    "t_arrival_s": "float32",  # čas příjezdu do systému / fronty před Lažany [s]
    "t_enter_s": "float32",  # čas skutečného vjezdu na vozovku [s]
    "t_exit_s": "float32",  # čas opuštění úseku [s] (NaN, pokud ještě nedojelo)
    "trip": "string",  # označení spoje autobusu (např. "07:18 301"), jinak prázdné
    "trait": "uint8",  # bitová maska vlastností řidiče (vřezávač, levý pruh, zdvořilý…)
    "origin": "int8",  # index vjezdu, odkud auto přijelo (−1 = hlavní silnice I/43)
    "exit_idx": "int8",  # index vjezdu/parkoviště, kam auto odbočilo (−1 = projelo rovně)
}

# Schéma tabulky skupin chodců (pedestrians.parquet -> 3D postavy na přechodech a v podchodu)
PEDESTRIAN_COLUMNS: Final[dict[str, str]] = {
    "crossing": "string",  # kód přechodu (např. P6)
    "s_m": "float32",  # poloha přechodu [m od P0]
    "t_arrive_s": "float32",  # čas příchodu skupiny k přechodu [s]
    "t_start_s": "float32",  # čas zahájení přecházení [s]
    "t_end_s": "float32",  # čas dokončení přechodu na druhou stranu [s]
    "size": "int8",  # počet osob ve skupině
    "direction": "int8",  # směr přecházení (+1 zprava doleva, −1 zleva doprava)
    "source": "string",  # původ chodců (walk = pěšky, bus = ze zastávky, parking = z parkoviště)
}

FILES: Final[dict[str, str]] = {
    "trajectories": "trajectories.parquet",
    "events": "events.parquet",
    "occupancy": "occupancy.npz",
    "timeseries": "timeseries.parquet",
    "metrics": "metrics.json",
    "vehicles": "vehicles.parquet",
    "pedestrians": "pedestrians.parquet",
}


# ========================================================================= run metadata & files


class _Meta(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PolylinePoint(_Meta):
    """Bod osy komunikace pro umístění ve 3D."""

    code: str
    s_m: float
    lat: float
    lon: float
    z_m: float
    kind: str = ""


class AccessMeta(_Meta):
    """Metadata vedlejší silnice, parkoviště nebo místní ulice."""

    name: str
    label: str
    side: str
    s_m: float
    parking: bool = False


class CrossingMeta(_Meta):
    """Metadata přechodu pro chodce."""

    code: str
    kind: str
    s_m: float
    width_m: float


class SegmentMeta(_Meta):
    """Metadata úseku silnice."""

    code: str
    s_start_m: float
    s_end_m: float
    lanes: int
    speed_limit_kmh: float


class VehicleTypeMeta(_Meta):
    """Metadata typu vozidla."""

    code: int
    name: str
    length_m: float
    length_cells: int


class ExportMeta(_Meta):
    """Schéma souboru ``meta.json`` v adresáři běhu."""

    format: Literal["i43sim-run"] = FORMAT_NAME
    format_version: int = FORMAT_VERSION
    created_utc: datetime
    i43sim_version: str
    scenario_id: str
    label: str
    seed: int
    cell_length_m: float
    time_step_s: float
    start_clock: str
    warmup_s: float
    duration_s: float
    n_steps: int
    n_cells: int
    n_lanes: int
    road_length_m: float
    polyline: list[PolylinePoint]
    segments: list[SegmentMeta]
    signal_s_m: float | None
    bus_stops_s_m: list[float]
    vehicle_types: list[VehicleTypeMeta]
    files: dict[str, str]
    config: dict[str, Any]
    accesses: list[AccessMeta] = []
    crossings: list[CrossingMeta] = []


class TrajectoryRecorder:
    """Sbírá stavy vozového parku po krocích pro tabulky trajektorií, obsazenosti a vozidel."""

    def __init__(
        self, n_cells: int, n_lanes: int, cell_length_m: float, time_step_s: float, every: int = 1
    ) -> None:
        if every < 1:
            raise ValueError("every must be >= 1")
        self.n_cells = n_cells
        self.n_lanes = n_lanes
        self.cell_length_m = cell_length_m
        self.time_step_s = time_step_s
        self.every = every
        self._rows: list[dict[str, NDArray[Any]]] = []
        self._speed: list[NDArray[np.int8]] = []
        self._kind: list[NDArray[np.int8]] = []
        self._t: list[float] = []
        self._veh: dict[int, list[float]] = {}

    def record(self, step: int, t_s: float, state: Fleet) -> None:
        """Zaznamená krok ``step`` v čase ``t_s`` [s]."""
        if step % self.every:
            return
        f = state
        inside = (f.head_cell >= 0) & (f.head_cell < self.n_cells)
        self._rows.append(
            {
                "step": np.full(f.size, step, dtype=np.int32),
                "t_s": np.full(f.size, t_s, dtype=np.float32),
                "vehicle_id": f.vid.astype(np.int32),
                "kind": f.kind.astype(np.uint8),
                "lane": f.lane.astype(np.int8),
                "head_cell": f.head_cell.astype(np.int32),
                "s_m": ((f.head_cell + 1) * self.cell_length_m).astype(np.float32),
                "speed_cells": f.speed.astype(np.int8),
                "v_ms": (f.speed * self.cell_length_m / self.time_step_s).astype(np.float32),
            }
        )
        speed = np.full((self.n_lanes, self.n_cells), -1, dtype=np.int8)
        kind = np.zeros((self.n_lanes, self.n_cells), dtype=np.int8)
        for k in range(int(f.length_cells.max(initial=0))):
            has = (f.length_cells > k) & inside
            cells = f.head_cell[has] - k
            ok = cells >= 0
            speed[f.lane[has][ok], cells[ok]] = f.speed[has][ok]
            kind[f.lane[has][ok], cells[ok]] = f.kind[has][ok] + 1
        self._speed.append(speed)
        self._kind.append(kind)
        self._t.append(t_s)
        veh = self._veh
        for vid, knd, t_arr, trait, orig, ex in zip(
            f.vid.tolist(), f.kind.tolist(), f.t_arrival_s.tolist(), f.trait.tolist(),
            f.origin.tolist(), f.exit_idx.tolist(), strict=True,
        ):  # fmt: skip
            row = veh.get(vid)
            if row is None:
                veh[vid] = [knd, t_arr, t_s, t_s, trait, orig, ex]
            else:
                row[3] = t_s

    @property
    def n_records(self) -> int:
        """Počet zaznamenaných kroků."""
        return len(self._t)

    def trajectories(self) -> pd.DataFrame:
        """Všechny zaznamenané řádky jako tabulka DataFrame."""
        if not self._rows:
            return pd.DataFrame({c: pd.Series(dtype=t) for c, t in TRAJECTORY_COLUMNS.items()})
        return pd.DataFrame(
            {c: np.concatenate([r[c] for r in self._rows]) for c in TRAJECTORY_COLUMNS}
        )

    def vehicles(self, bus_trips: dict[str, int] | None = None) -> pd.DataFrame:
        """Jeden souhrnný řádek za každé zaznamenané vozidlo."""
        trip_of = {vid: trip for trip, vid in (bus_trips or {}).items()}
        last_t = self._t[-1] if self._t else float("nan")
        ids = sorted(self._veh)
        rows = [self._veh[v] for v in ids]
        return pd.DataFrame(
            {
                "vehicle_id": ids,
                "kind": [int(r[0]) for r in rows],
                "t_arrival_s": [r[1] for r in rows],
                "t_enter_s": [r[2] for r in rows],
                "t_exit_s": [float("nan") if r[3] == last_t else r[3] for r in rows],
                "trip": [trip_of.get(v, "") for v in ids],
                "trait": [int(r[4]) for r in rows],
                "origin": [int(r[5]) for r in rows],
                "exit_idx": [int(r[6]) for r in rows],
            }
        ).astype(VEHICLE_COLUMNS)

    def occupancy(self) -> dict[str, NDArray[Any]]:
        """Hustá pole pro soubor ``occupancy.npz``."""
        shape = (0, self.n_lanes, self.n_cells)
        return {
            "speed": np.stack(self._speed) if self._speed else np.empty(shape, np.int8),
            "kind": np.stack(self._kind) if self._kind else np.empty(shape, np.int8),
            "t_s": np.asarray(self._t, dtype=np.float32),
        }


def safe_label(label: str) -> str:
    """Bezpečná podoba štítku varianty pro souborový systém."""
    return re.sub(r"[^A-Za-z0-9_.=-]+", "_", label).strip("_")


def run_dir(output_root: Path, label: str, seed: int) -> Path:
    """Adresář jednoho běhu: ``<root>/<label>/run_<seed>``."""
    return output_root / safe_label(label) / f"run_{seed}"


def _write_table(table: pd.DataFrame, path: Path) -> None:
    try:
        table.to_parquet(path, index=False)
    except ImportError:
        path.unlink(missing_ok=True)
        table.reset_index(drop=True).to_pickle(path.with_suffix(".pkl"))


def _read_table(path: Path) -> pd.DataFrame:
    if not path.exists() and path.with_suffix(".pkl").exists():
        table: pd.DataFrame = pd.read_pickle(path.with_suffix(".pkl"))
        return table
    return pd.read_parquet(path)


def _table_exists(path: Path) -> bool:
    return path.exists() or path.with_suffix(".pkl").exists()


def write_run(
    directory: Path,
    meta: ExportMeta,
    trajectories: pd.DataFrame,
    events: pd.DataFrame,
    occupancy: dict[str, NDArray[Any]],
    timeseries: dict[str, NDArray[np.float64]],
    metrics: dict[str, float],
    vehicles: pd.DataFrame | None = None,
    pedestrians: pd.DataFrame | None = None,
) -> None:
    """Zapíše všechny soubory jednoho simulačního běhu."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "meta.json").write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    np.savez_compressed(directory / FILES["occupancy"], **occupancy)  # type: ignore[arg-type]
    tables = {
        "trajectories": trajectories,
        "events": events,
        "timeseries": pd.DataFrame(timeseries),
        "vehicles": vehicles,
        "pedestrians": pedestrians,
    }
    for key, table in tables.items():
        if table is not None:
            _write_table(table, directory / FILES[key])
    (directory / FILES["metrics"]).write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, allow_nan=True) + "\n",
        encoding="utf-8",
    )


def read_meta(directory: Path) -> ExportMeta:
    """Načte a ověří soubor ``meta.json``."""
    return ExportMeta.model_validate_json((directory / "meta.json").read_text(encoding="utf-8"))


def read_trajectories(directory: Path) -> pd.DataFrame:
    """Načte soubor ``trajectories.parquet``."""
    return _read_table(directory / FILES["trajectories"])


def read_vehicles(directory: Path) -> pd.DataFrame:
    """Načte soubor ``vehicles.parquet``."""
    return _read_table(directory / FILES["vehicles"])


def read_pedestrians(directory: Path) -> pd.DataFrame:
    """Načte ``pedestrians.parquet`` (prázdný DataFrame, pokud chybí)."""
    path = directory / FILES["pedestrians"]
    if not _table_exists(path):
        return pd.DataFrame({c: pd.Series(dtype=t) for c, t in PEDESTRIAN_COLUMNS.items()})
    return _read_table(path)


def read_timeseries(directory: Path) -> pd.DataFrame:
    """Načte soubor ``timeseries.parquet``."""
    return _read_table(directory / FILES["timeseries"])


def read_events(directory: Path) -> pd.DataFrame:
    """Načte soubor ``events.parquet``."""
    return _read_table(directory / FILES["events"])


def read_occupancy(directory: Path) -> dict[str, NDArray[Any]]:
    """Načte soubor ``occupancy.npz``."""
    with np.load(directory / FILES["occupancy"]) as data:
        return {k: data[k] for k in data.files}


def build_time_profile(
    start_clock: str,
    t_end_s: float,
    free_flow_s: float,
    cell_m: float,
    exits: list[tuple[float, float]],
    timeseries: dict[str, NDArray[np.float64]],
    red_intervals: list[tuple[float, float]],
    bin_s: float = 600.0,
) -> pd.DataFrame:
    """Sestaví průběh běhu v časových oknech zarovnaných na hodiny (celé okno)."""
    start = units.clock_to_s(start_clock)
    first = math.floor(start / bin_s) * bin_s - start
    n_bins = math.ceil((t_end_s - first) / bin_s)
    edges = first + np.arange(n_bins + 1) * bin_s
    ex = np.array(exits, dtype=np.float64).reshape(-1, 2)
    idx = np.digitize(ex[:, 0], edges) - 1 if ex.size else np.empty(0, dtype=np.int64)
    tidx = np.digitize(timeseries["t_s"], edges) - 1
    rows = []
    nan = float("nan")
    for b in range(n_bins):
        a0, a1 = edges[b], edges[b + 1]
        sel = ex[idx == b, 1] if ex.size else np.empty(0)
        m = tidx == b
        q, eq = timeseries["queue_m"][m], timeseries["entry_queue"][m]
        red = sum(max(0.0, min(e, a1) - max(s, a0)) for s, e in red_intervals)
        # Sloupce časové řady po 10min oknech
        # (ukládá se do experimentu -> graf „Průběh ranní špičky“)
        rows.append(
            {
                "t_s": float(a0),  # začátek časového okna [s od startu simulace]
                "clock": units.s_to_clock(start + a0)[:5],  # reálný čas okna (HH:MM)
                "n": int(sel.size),  # počet vozidel projetých v tomto okně
                "travel_s": float(sel.mean()) if sel.size else nan,  # průměrný průjezd [s]
                "delay_s": float(sel.mean() - free_flow_s) if sel.size else nan,  # zdržení
                "travel_p95_s": float(np.percentile(sel, 95)) if sel.size else nan,  # P95 [s]
                "queue_m": float(q.mean()) if q.size else nan,  # průměrná kolona v úseku [m]
                "queue_max_m": float(q.max()) if q.size else nan,  # max. kolona v okně [m]
                "entry_queue": float(eq.mean()) if eq.size else nan,  # fronta před Lažany
                "congested_m": float((q + eq * cell_m).mean()) if q.size else nan,  # celk.
                "red_share": red / bin_s,  # podíl červené na semaforu v okně [0..1]
            }
        )
    return pd.DataFrame(rows)


def build_pedestrians_table(crossings: list[Crossing]) -> pd.DataFrame:
    """Sestaví tabulku všech skupin chodců z daného běhu."""
    rows = [
        (g.crossing, c.s_m, g.t_arrive_s, g.t_start_s, g.t_end_s, g.size, g.direction, g.source)
        for c in crossings
        for g in c.all_groups()
    ]
    df = pd.DataFrame(rows, columns=list(PEDESTRIAN_COLUMNS))
    return (
        df.sort_values("t_arrive_s", kind="stable")
        .reset_index(drop=True)
        .astype(PEDESTRIAN_COLUMNS)
    )


def build_events_table(
    events: list[tuple[float, str, float, str]],
    signal: PedestrianSignal | None,
    signal_s_m: float | None,
) -> pd.DataFrame:
    """Sestaví tabulku událostí semaforu, autobusů a odbočování z daného běhu."""
    rows = list(events)
    if signal is not None and signal_s_m is not None:
        rows += [(t, "button_press", signal_s_m, "") for t in signal.presses]
        for a, b in signal.red_intervals:
            rows += [(a, "red_start", signal_s_m, ""), (b, "red_end", signal_s_m, "")]
    df = pd.DataFrame(rows, columns=list(EVENT_COLUMNS))
    return df.sort_values("t_s", kind="stable").reset_index(drop=True).astype(EVENT_COLUMNS)


def build_export_meta(
    cfg: SimulationConfig,
    road_data: RoadData,
    inputs: InputsData,
    *,
    scenario_id: str,
    label: str,
    seed: int,
    cell_m: float,
    dt: float,
    n_steps: int,
    n_cells: int,
    n_lanes: int,
    road_length_m: float,
    types: dict[VehicleKind, VehicleType],
    accesses: list[Access],
    crossings: list[Crossing],
) -> ExportMeta:
    """Sestaví metadata jednoho běhu pro soubor ``meta.json``."""
    return ExportMeta(
        created_utc=datetime.now(UTC),
        i43sim_version=i43sim.__version__,
        scenario_id=scenario_id,
        label=label,
        seed=seed,
        cell_length_m=cell_m,
        time_step_s=dt,
        start_clock=cfg.window.start_clock,
        warmup_s=cfg.window.warmup_s,
        duration_s=cfg.window.duration_s,
        n_steps=n_steps,
        n_cells=n_cells,
        n_lanes=n_lanes,
        road_length_m=road_length_m,
        polyline=[
            PolylinePoint(code=p.code, s_m=p.s_m, lat=p.lat, lon=p.lon, z_m=p.z_m, kind=p.kind)
            for p in sorted(road_data.points, key=lambda p: p.s_m)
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
            for s in road_data.segments
        ],
        signal_s_m=road_data.point(cfg.signal.point).s_m if cfg.signal.enabled else None,
        bus_stops_s_m=[s.s_m for s in inputs.buses.stops],
        vehicle_types=[
            VehicleTypeMeta(
                code=int(k), name=k.data_name, length_m=t.length_m, length_cells=t.length_cells
            )
            for k, t in sorted(types.items())
        ],
        accesses=[
            AccessMeta(name=a.name, label=a.label, side=a.side, s_m=a.s_m, parking=a.parking)
            for a in accesses
        ],
        crossings=[
            CrossingMeta(code=c.code, kind=c.kind, s_m=c.s_m, width_m=c.width_m) for c in crossings
        ],
        files=dict(FILES),
        config=cfg.model_dump(mode="json"),
    )


# ========================================================================= 3D viewer export


@dataclass(frozen=True, slots=True)
class ViewerExport:
    """Souhrn jednoho exportovaného adresáře pro 3D přehrávač."""

    directory: Path
    n_frames: int
    n_rows: int
    n_vehicles: int
    bytes_total: int


def _columns_blob(columns: dict[str, NDArray[Any]]) -> tuple[bytes, dict[str, dict[str, Any]]]:
    parts: list[bytes] = []
    layout: dict[str, dict[str, Any]] = {}
    offset = 0
    for name, arr in columns.items():
        a = np.ascontiguousarray(arr)
        dt = a.dtype.newbyteorder("<") if a.dtype.byteorder == ">" else a.dtype
        a = a.astype(dt, copy=False)
        raw = a.tobytes()
        layout[name] = {"offset": offset, "type": _TYPE_CODES[a.dtype.str], "length": int(a.size)}
        pad = (-len(raw)) % 4
        parts.append(raw + b"\0" * pad)
        offset += len(raw) + pad
    return b"".join(parts), layout


def _clock_window(meta: ExportMeta, clock: str | None) -> float | None:
    if clock is None:
        return None
    return float(units.clock_to_s(clock) - units.clock_to_s(meta.start_clock))


def _red_intervals(events: pd.DataFrame, t_end: float) -> list[tuple[float, float]]:
    starts = np.sort(events.loc[events["event"] == "red_start", "t_s"].to_numpy(np.float64))
    ends = np.sort(events.loc[events["event"] == "red_end", "t_s"].to_numpy(np.float64))
    return [(float(a), float(ends[i]) if i < len(ends) else t_end) for i, a in enumerate(starts)]


def _bay_intervals(
    events: pd.DataFrame, vehicles: pd.DataFrame, cell_m: float, t_end: float
) -> list[dict[str, Any]]:
    vid_of = {
        str(t): int(v) for t, v in zip(vehicles["trip"], vehicles["vehicle_id"], strict=True) if t
    }
    out: list[dict[str, Any]] = []
    ev = events[events["event"].isin(["bus_bay_in", "bus_bay_out"])].sort_values(
        "t_s", kind="stable"
    )
    open_: dict[str, dict[str, Any]] = {}
    for t, event, s, trip in zip(ev["t_s"], ev["event"], ev["s_m"], ev["ref"], strict=True):
        trip = str(trip)
        if event == "bus_bay_in":
            front = (units.m_to_cell_index(float(s), cell_m) + 1) * cell_m
            open_[trip] = {
                "trip": trip,
                "vehicle_id": vid_of.get(trip, -1),
                "stop_s_m": round(float(s), 2),
                "front_s_m": round(float(front), 2),
                "t_in_s": float(t),
                "t_out_s": t_end,
            }
        elif trip in open_:
            item = open_.pop(trip)
            item["t_out_s"] = float(t)
            out.append(item)
    out.extend(open_.values())
    return sorted(out, key=lambda b: b["t_in_s"])


def _finite(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_finite(v) for v in obj]
    return obj


def _relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def _axis() -> dict[str, Any] | None:
    if not AXIS_FILE.exists():
        return None
    doc = json.loads(AXIS_FILE.read_text(encoding="utf-8"))
    return {
        "s_m": doc["s_m"],
        "lat": doc["lat"],
        "lon": doc["lon"],
        "z_m": doc["z_m"],
        "source": doc["provenance"]["zdroj"],
        "downloaded_utc": doc["provenance"]["stazeno_utc"],
    }


def _pedestrian_rows(
    peds: pd.DataFrame, crossings: list[dict[str, Any]], t0: float, t1: float
) -> list[list[Any]]:
    code_idx = {c["code"]: i for i, c in enumerate(crossings)}
    sources = ["walk", "bus", "parking"]
    rows = []
    for cr, ta, ts_, te, size, direction, src in zip(
        peds["crossing"].astype(str),
        peds["t_arrive_s"].to_numpy(np.float64),
        peds["t_start_s"].to_numpy(np.float64),
        peds["t_end_s"].to_numpy(np.float64),
        peds["size"].to_numpy(np.int64),
        peds["direction"].to_numpy(np.int64),
        peds["source"].astype(str),
        strict=True,
    ):
        t_a = float(ta)
        t_st = float(ts_) if np.isfinite(ts_) else t1 + 3600.0
        t_e = float(te) if np.isfinite(te) else t_st + 10.0
        if t_e < t0 or t_a > t1 or cr not in code_idx:
            continue
        rows.append(
            [
                code_idx[cr],
                round(t_a, 2),
                round(t_st, 2),
                round(t_e, 2),
                int(size),
                int(direction),
                sources.index(src) if src in sources else 0,
            ]
        )
    return rows


def export_for_viewer(
    run_dir: Path,
    out_dir: Path,
    *,
    clock_from: str | None = None,
    clock_to: str | None = None,
    chunk_frames: int = DEFAULT_CHUNK_FRAMES,
    run_id: str | None = None,
) -> ViewerExport:
    """Převede ``run_dir`` do binárního formátu načítaného v ``viewer3d/``."""
    if chunk_frames < 1:
        raise ValueError("chunk_frames must be >= 1")
    meta = read_meta(run_dir)
    if meta.format_version < 2:
        raise ValueError(f"{run_dir}: formát běhu v{meta.format_version}, spusť běh znovu (v2+)")
    traj = read_trajectories(run_dir)
    events = read_events(run_dir)
    vehicles = read_vehicles(run_dir)
    series = read_timeseries(run_dir)
    t_frames = read_occupancy(run_dir)["t_s"].astype(np.float64)
    if t_frames.size < 2:
        raise ValueError(f"{run_dir}: méně než 2 zaznamenané kroky")
    dt = float(np.median(np.diff(t_frames)))

    a, b = _clock_window(meta, clock_from), _clock_window(meta, clock_to)
    keep = np.ones(t_frames.size, dtype=bool)
    if a is not None:
        keep &= t_frames >= a - 1e-6
    if b is not None:
        keep &= t_frames <= b + 1e-6
    if not keep.any():
        raise ValueError("časový výřez neobsahuje žádný krok")
    t_frames = t_frames[keep]
    t0, t1 = float(t_frames[0]), float(t_frames[-1])

    t_rows = traj["t_s"].to_numpy(np.float64)
    traj = traj[(t_rows >= t0 - 1e-6) & (t_rows <= t1 + 1e-6)]
    frame = np.rint((traj["t_s"].to_numpy(np.float64) - t0) / dt).astype(np.int64)
    order = np.argsort(frame, kind="stable")
    frame = frame[order]
    tr = traj.iloc[order]
    ids = tr["vehicle_id"].to_numpy(np.int32)
    s = tr["s_m"].to_numpy(np.float32)
    v = tr["v_ms"].to_numpy(np.float32)
    kind = tr["kind"].to_numpy(np.uint8)
    lane = tr["lane"].to_numpy(np.int8).astype(np.uint8)
    n_frames = t_frames.size
    counts = np.bincount(frame, minlength=n_frames)
    row_start = np.concatenate([[0], np.cumsum(counts)])

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frames_*.bin"):
        old.unlink()
    chunks: list[dict[str, Any]] = []
    total = 0
    for i, f0 in enumerate(range(0, n_frames, chunk_frames)):
        f1 = min(f0 + chunk_frames, n_frames)
        r0, r1 = int(row_start[f0]), int(row_start[f1])
        blob, layout = _columns_blob(
            {
                "offsets": (row_start[f0 : f1 + 1] - r0).astype(np.uint32),
                "id": ids[r0:r1],
                "s": s[r0:r1],
                "v": v[r0:r1],
                "kind": kind[r0:r1],
                "lane": lane[r0:r1],
            }
        )
        name = f"frames_{i:03d}.bin"
        (out_dir / name).write_bytes(blob)
        total += len(blob)
        chunks.append(
            {
                "file": name,
                "frame_start": f0,
                "frame_count": f1 - f0,
                "row_count": r1 - r0,
                "bytes": len(blob),
                "layout": layout,
            }
        )

    bays = [
        bi
        for bi in _bay_intervals(events, vehicles, meta.cell_length_m, t1)
        if bi["t_out_s"] >= t0 and bi["t_in_s"] <= t1
    ]
    seen = set(np.unique(ids).tolist()) | {bi["vehicle_id"] for bi in bays}
    veh = vehicles[vehicles["vehicle_id"].isin(seen)].sort_values("vehicle_id")
    vcols: dict[str, NDArray[Any]] = {
        "id": veh["vehicle_id"].to_numpy(np.int32),
        "t_arrival": veh["t_arrival_s"].to_numpy(np.float32),
        "t_enter": veh["t_enter_s"].to_numpy(np.float32),
        "t_exit": veh["t_exit_s"].to_numpy(np.float32),
        "kind": veh["kind"].to_numpy(np.uint8),
    }
    if "trait" in veh:
        vcols["trait"] = veh["trait"].to_numpy(np.uint8)
    if "origin" in veh:
        vcols["origin"] = (veh["origin"].to_numpy(np.int16) + 1).astype(np.uint8)
        vcols["exit"] = (veh["exit_idx"].to_numpy(np.int16) + 1).astype(np.uint8)
    vblob, vlayout = _columns_blob(vcols)
    (out_dir / "vehicles.bin").write_bytes(vblob)
    total += len(vblob)

    ts = series[(series["t_s"] >= t0 - dt - 1e-6) & (series["t_s"] <= t1 + 1e-6)]
    sblob, slayout = _columns_blob({c: ts[c].to_numpy(np.float32) for c in ts.columns})
    (out_dir / "series.bin").write_bytes(sblob)
    total += len(sblob)

    red = [(x, y) for x, y in _red_intervals(events, t1) if y >= t0 and x <= t1]
    presses = events.loc[events["event"] == "button_press", "t_s"].to_numpy(np.float64)
    presses = presses[(presses >= t0) & (presses <= t1)]
    cfg = meta.config
    bay_cap: dict[str, int] = cfg.get("buses", {}).get("bay_capacity", {})
    stops = [
        {"name": st.name, "s_m": st.s_m, "bay_capacity": int(bay_cap.get(st.name, 0))}
        for st in load_inputs().buses.stops
    ]
    desc = {pt.code: pt.description for pt in load_road_data().points}
    accesses = [a.model_dump() for a in meta.accesses]
    crossings = [c.model_dump() for c in meta.crossings]
    acc_idx = {a["name"]: i for i, a in enumerate(accesses)}
    turn_ev = events.loc[events["event"] == "turn_off"]
    turns: list[list[Any]] = []
    for t, ref in zip(turn_ev["t_s"], turn_ev["ref"], strict=True):
        name, _, vid = str(ref).rpartition(":")
        if t0 - 10 <= float(t) <= t1 and name in acc_idx:
            turns.append([int(vid), round(float(t), 2), acc_idx[name]])
    metrics_file = run_dir / "metrics.json"
    manifest: dict[str, Any] = {
        "format": VIEWER_FORMAT,
        "format_version": VIEWER_FORMAT_VERSION,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "source_run": _relative(run_dir),
        "run": {
            "id": run_id or out_dir.name,
            "scenario_id": meta.scenario_id,
            "label": meta.label,
            "seed": meta.seed,
            "cell_length_m": meta.cell_length_m,
            "time_step_s": meta.time_step_s,
            "start_clock": meta.start_clock,
            "warmup_s": meta.warmup_s,
            "duration_s": meta.duration_s,
            "road_length_m": meta.road_length_m,
            "n_lanes": meta.n_lanes,
            "i43sim_version": meta.i43sim_version,
        },
        "frames": {
            "t0_s": t0,
            "dt_s": dt,
            "count": n_frames,
            "max_rows": int(counts.max(initial=0)),
            "rows": int(row_start[-1]),
        },
        "chunks": chunks,
        "vehicles": {
            "file": "vehicles.bin",
            "count": len(veh),
            "layout": vlayout,
            "bus_trips": {
                str(int(i)): str(t)
                for i, t in zip(veh["vehicle_id"], veh["trip"], strict=True)
                if t
            },
        },
        "series": {"file": "series.bin", "count": len(ts), "layout": slayout},
        "vehicle_types": [vt.model_dump() for vt in meta.vehicle_types],
        "points": [p.model_dump() | {"description": desc.get(p.code, "")} for p in meta.polyline],
        "segments": [sg.model_dump() for sg in meta.segments],
        "bus_stops": stops,
        "signal": None
        if meta.signal_s_m is None
        else {
            "s_m": meta.signal_s_m,
            "red": [[x, y] for x, y in red],
            "presses_s": presses.tolist(),
            "yellow_s": float(cfg.get("signal", {}).get("request_delay_s") or 2.0),
            "red_yellow_s": float(cfg.get("signal", {}).get("red_yellow_s", 2.0)),
        },
        "bays": bays,
        "accesses": accesses,
        "crossings": crossings,
        "pedestrians": _pedestrian_rows(read_pedestrians(run_dir), crossings, t0, t1),
        "turns": turns,
        "queue_zones": cfg.get("metrics", {}).get("queue_zones", {}),
        "axis": _axis(),
        "metrics": _finite(json.loads(metrics_file.read_text(encoding="utf-8")))
        if metrics_file.exists()
        else None,
    }
    text = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    (out_dir / "manifest.json").write_text(text, encoding="utf-8")
    total += len(text.encode("utf-8"))
    update_index(out_dir.parent, manifest)
    return ViewerExport(out_dir, n_frames, int(row_start[-1]), len(veh), total)


def update_index(runs_root: Path, manifest: dict[str, Any]) -> Path:
    """Přidá nebo aktualizuje záznam běhu v ``<runs_root>/index.json``."""
    path = runs_root / INDEX_FILE
    runs: list[dict[str, Any]] = []
    if path.exists():
        runs = json.loads(path.read_text(encoding="utf-8")).get("runs", [])
    run = manifest["run"]
    t0 = manifest["frames"]["t0_s"]
    t1 = t0 + (manifest["frames"]["count"] - 1) * manifest["frames"]["dt_s"]
    start = units.clock_to_s(run["start_clock"])
    entry = {
        "id": run["id"],
        "label": run["label"],
        "scenario_id": run["scenario_id"],
        "seed": run["seed"],
        "cell_length_m": run["cell_length_m"],
        "from": units.s_to_clock(start + t0),
        "to": units.s_to_clock(start + t1),
        "manifest": f"{run['id']}/manifest.json",
    }
    runs = [r for r in runs if r.get("id") != run["id"]] + [entry]
    runs.sort(key=lambda r: str(r["id"]))
    path.write_text(
        json.dumps({"runs": runs}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path
