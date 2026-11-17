"""Export of run results for analysis and for the future 3D viewer (Three.js).

Responsibility: define and write/read the on-disk format of one run. The format is the
contract between the Python model and ``viewer3d/`` – see ``docs/architektura.md``.

Directory of one run::

    outputs/<variant_label>/run_<seed>/
        meta.json              ExportMeta (this module), UTF-8
        trajectories.parquet   one row per vehicle per recorded tick (TRAJECTORY_COLUMNS)
        vehicles.parquet       one row per vehicle: arrival, first/last tick, bus trip
        events.parquet         signal / bus events (EVENT_COLUMNS)
        occupancy.npz          dense space-time arrays for 2D plots (OCCUPANCY_ARRAYS)
        timeseries.parquet     per-tick totals: vehicles on road, entry queue, longest queue
        metrics.json           RunMetrics

Positions: ``s_m`` is the stationing of the vehicle *front* [m] = downstream edge of its
head cell, ``(head_cell + 1) · cell_length_m``. The viewer interpolates linearly between
ticks and maps ``s_m`` to 3D through the road polyline in ``meta.json``. The browser
cannot read Parquet: ``i43sim.export_viewer`` converts a run directory into the compact
binary format of ``viewer3d/`` (``i43 export``).
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from i43sim.vehicles.fleet import Fleet

FORMAT_NAME: Final = "i43sim-run"
FORMAT_VERSION: Final = 3  # 2: vehicles.parquet, point kinds; 3: pedestrians, accesses

#: Columns of ``trajectories.parquet`` → Arrow/NumPy dtype.
TRAJECTORY_COLUMNS: Final[dict[str, str]] = {
    "step": "int32",  # tick index k [-]
    "t_s": "float32",  # simulation time (k + 1)·Δt [s] since window.start_clock
    "vehicle_id": "int32",  # unique within the run
    "kind": "uint8",  # VehicleKind code (see meta.vehicle_types)
    "lane": "int8",  # 0 = right/main, 1 = left/climbing
    "head_cell": "int32",  # cell of the vehicle front [cells]
    "s_m": "float32",  # stationing of the front [m]
    "speed_cells": "int8",  # speed [cells/step]
    "v_ms": "float32",  # speed [m/s]
}

#: Columns of ``events.parquet``.
EVENT_COLUMNS: Final[dict[str, str]] = {
    "t_s": "float32",  # event time [s]
    "event": "string",  # button_press | red_start | red_end | bus_stop_start | ...
    "s_m": "float32",  # where it happened [m]
    "ref": "string",  # e.g. bus trip id
}

#: Columns of ``vehicles.parquet``.
VEHICLE_COLUMNS: Final[dict[str, str]] = {
    "vehicle_id": "int32",
    "kind": "uint8",  # VehicleKind code
    "t_arrival_s": "float32",  # arrival at the model start (entry queue) [s]
    "t_enter_s": "float32",  # first recorded tick on the road [s]
    "t_exit_s": "float32",  # last recorded tick on the road [s]; nan = still on the road
    "trip": "string",  # bus trip id (GTFS), "" for other vehicles
    "trait": "uint8",  # driver behaviour flags at entry (vehicles.fleet.TRAIT_*)
    "origin": "int8",  # access index it joined from, −1 = model entry / bus
    "exit_idx": "int8",  # access index it turns into, −1 = drives through
}

#: Columns of ``pedestrians.parquet`` (one row per group).
PEDESTRIAN_COLUMNS: Final[dict[str, str]] = {
    "crossing": "string",  # point code (P6, ZEBRA_LIP, …)
    "s_m": "float32",
    "t_arrive_s": "float32",
    "t_start_s": "float32",  # nan = still waiting at the end of the run
    "t_end_s": "float32",
    "size": "int8",
    "direction": "int8",  # +1 from the right edge (bus-stop side) to the left, −1 back
    "source": "string",  # walk | bus | parking
}

#: Arrays in ``occupancy.npz`` (shape: ticks × lanes × cells).
OCCUPANCY_ARRAYS: Final[dict[str, str]] = {
    "kind": "int8",  # VehicleKind code + 1 in occupied cells, 0 = empty
    "speed": "int8",  # speed [cells/step], -1 = empty
    "t_s": "float32",  # time of each tick [s], shape (ticks,)
}


class _Meta(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PolylinePoint(_Meta):
    """Point of the road centre line for 3D placement (from usek.json points)."""

    code: str
    s_m: float
    lat: float
    lon: float
    z_m: float
    kind: str = ""  # usek.json point kind (model_start, bus_stop, signalized_crossing, …)


class AccessMeta(_Meta):
    """Side road / parking / local street joining the modelled road."""

    name: str
    label: str
    side: str
    s_m: float
    parking: bool = False


class CrossingMeta(_Meta):
    """Pedestrian crossing with simulated pedestrians."""

    code: str
    kind: str
    s_m: float
    width_m: float


class SegmentMeta(_Meta):
    """Segment summary for the viewer (lanes, limit)."""

    code: str
    s_start_m: float
    s_end_m: float
    lanes: int
    speed_limit_kmh: float


class VehicleTypeMeta(_Meta):
    """Vehicle type as needed for rendering."""

    code: int
    name: str
    length_m: float
    length_cells: int


class ExportMeta(_Meta):
    """Content of ``meta.json``."""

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
    features_not_modelled: list[str]
    files: dict[str, str]
    config: dict[str, Any]
    accesses: list[AccessMeta] = []
    crossings: list[CrossingMeta] = []


FILES: Final[dict[str, str]] = {
    "trajectories": "trajectories.parquet",
    "events": "events.parquet",
    "occupancy": "occupancy.npz",
    "timeseries": "timeseries.parquet",
    "metrics": "metrics.json",
    "vehicles": "vehicles.parquet",
    "pedestrians": "pedestrians.parquet",
}


class TrajectoryRecorder:
    """Collects the fleet state after every recorded tick (engine ``StateRecorder``)."""

    def __init__(
        self, n_cells: int, n_lanes: int, cell_length_m: float, time_step_s: float, every: int = 1
    ):
        """Create a recorder for a road of ``n_cells`` × ``n_lanes``; record every k-th tick."""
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
        # vehicle id → [kind, t_arrival, first t, last t, trait, origin, exit]
        self._veh: dict[int, list[float]] = {}

    def record(self, step: int, t_s: float, state: Fleet) -> None:
        """Store the state of tick ``step`` at time ``t_s`` [s]."""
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
        """Number of recorded ticks."""
        return len(self._t)

    def trajectories(self) -> pd.DataFrame:
        """All recorded rows as a DataFrame with :data:`TRAJECTORY_COLUMNS`."""
        if not self._rows:
            return pd.DataFrame({c: pd.Series(dtype=t) for c, t in TRAJECTORY_COLUMNS.items()})
        data = {c: np.concatenate([r[c] for r in self._rows]) for c in TRAJECTORY_COLUMNS}
        return pd.DataFrame(data)

    def vehicles(self, bus_trips: dict[str, int] | None = None) -> pd.DataFrame:
        """One row per recorded vehicle (:data:`VEHICLE_COLUMNS`).

        Args:
            bus_trips: Bus trip id → vehicle id (``SimulationEngine.bus_vid``).
        """
        trip_of = {vid: trip for trip, vid in (bus_trips or {}).items()}
        last_t = self._t[-1] if self._t else float("nan")
        ids = sorted(self._veh)
        rows = [self._veh[v] for v in ids]
        df = pd.DataFrame(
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
        )
        return df.astype(VEHICLE_COLUMNS)

    def occupancy(self) -> dict[str, NDArray[Any]]:
        """Dense arrays for ``occupancy.npz``."""
        shape = (0, self.n_lanes, self.n_cells)
        return {
            "speed": np.stack(self._speed) if self._speed else np.empty(shape, np.int8),
            "kind": np.stack(self._kind) if self._kind else np.empty(shape, np.int8),
            "t_s": np.asarray(self._t, dtype=np.float32),
        }


def safe_label(label: str) -> str:
    """File-system friendly version of a variant label."""
    return re.sub(r"[^A-Za-z0-9_.=-]+", "_", label).strip("_")


def run_dir(output_root: Path, label: str, seed: int) -> Path:
    """Directory of one run: ``<root>/<label>/run_<seed>``."""
    return output_root / safe_label(label) / f"run_{seed}"


def empty_events() -> pd.DataFrame:
    """An events table with the right columns and no rows."""
    return pd.DataFrame({c: pd.Series(dtype=t) for c, t in EVENT_COLUMNS.items()})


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
    """Write all files of one run (Parquet via pyarrow, NPZ compressed, JSON)."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "meta.json").write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    _write_table(trajectories, directory / FILES["trajectories"])
    _write_table(events, directory / FILES["events"])
    np.savez_compressed(directory / FILES["occupancy"], **occupancy)  # type: ignore[arg-type]
    _write_table(pd.DataFrame(timeseries), directory / FILES["timeseries"])
    if vehicles is not None:
        _write_table(vehicles, directory / FILES["vehicles"])
    if pedestrians is not None:
        _write_table(pedestrians, directory / FILES["pedestrians"])
    (directory / FILES["metrics"]).write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, allow_nan=True) + "\n",
        encoding="utf-8",
    )


def _write_table(table: pd.DataFrame, path: Path) -> None:
    """Parquet; ``<name>.pkl`` (pandas pickle) when pyarrow's Parquet cannot be loaded.

    Windows application control (Smart App Control / WDAC) can block pyarrow's ``_parquet``
    DLL; the run must still be written.
    """
    try:
        table.to_parquet(path, index=False)
    except ImportError:
        path.unlink(missing_ok=True)
        table.reset_index(drop=True).to_pickle(path.with_suffix(".pkl"))


def _read_table(path: Path) -> pd.DataFrame:
    """Read a table written by :func:`_write_table` (Parquet or the ``.pkl`` fallback)."""
    if not path.exists() and path.with_suffix(".pkl").exists():
        table: pd.DataFrame = pd.read_pickle(path.with_suffix(".pkl"))
        return table
    return pd.read_parquet(path)


def _table_exists(path: Path) -> bool:
    return path.exists() or path.with_suffix(".pkl").exists()


def read_meta(directory: Path) -> ExportMeta:
    """Read and validate ``meta.json`` of a run."""
    return ExportMeta.model_validate_json((directory / "meta.json").read_text(encoding="utf-8"))


def read_trajectories(directory: Path) -> pd.DataFrame:
    """Read ``trajectories.parquet`` as a pandas DataFrame."""
    return _read_table(directory / FILES["trajectories"])


def read_vehicles(directory: Path) -> pd.DataFrame:
    """Read ``vehicles.parquet`` (format version ≥ 2)."""
    return _read_table(directory / FILES["vehicles"])


def read_pedestrians(directory: Path) -> pd.DataFrame:
    """Read ``pedestrians.parquet`` (format version ≥ 3; empty table before)."""
    path = directory / FILES["pedestrians"]
    if not _table_exists(path):
        return pd.DataFrame({c: pd.Series(dtype=t) for c, t in PEDESTRIAN_COLUMNS.items()})
    return _read_table(path)


def read_timeseries(directory: Path) -> pd.DataFrame:
    """Read ``timeseries.parquet`` (per-tick totals and queue lengths)."""
    return _read_table(directory / FILES["timeseries"])


def read_events(directory: Path) -> pd.DataFrame:
    """Read ``events.parquet`` (signal and bus events)."""
    return _read_table(directory / FILES["events"])


def read_occupancy(directory: Path) -> dict[str, NDArray[Any]]:
    """Read ``occupancy.npz``."""
    with np.load(directory / FILES["occupancy"]) as data:
        return {k: data[k] for k in data.files}
