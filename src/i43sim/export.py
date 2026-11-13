"""Export of run results for analysis and for the future 3D viewer (Three.js).

Responsibility: define and write/read the on-disk format of one run. The format is the
contract between the Python model and ``viewer3d/`` – see ``docs/architektura.md``.

Directory of one run::

    outputs/<variant_label>/run_<seed>/
        meta.json              ExportMeta (this module), UTF-8
        trajectories.parquet   one row per vehicle per recorded tick (TRAJECTORY_COLUMNS)
        events.parquet         signal / bus events (EVENT_COLUMNS)
        occupancy.npz          dense space-time arrays for 2D plots (OCCUPANCY_ARRAYS)
        metrics.json           RunMetrics

Positions: ``s_m`` is the stationing of the vehicle *front* [m] = downstream edge of its
head cell, ``(head_cell + 1) · cell_length_m``. The viewer interpolates linearly between
ticks and maps ``s_m`` to 3D through the road polyline in ``meta.json``.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

FORMAT_NAME: Final = "i43sim-run"
FORMAT_VERSION: Final = 1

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
    road_length_m: float
    polyline: list[PolylinePoint]
    segments: list[SegmentMeta]
    signal_s_m: float | None
    bus_stops_s_m: list[float]
    vehicle_types: list[VehicleTypeMeta]
    files: dict[str, str]
    config: dict[str, object]


def run_dir(output_root: Path, label: str, seed: int) -> Path:
    """Directory of one run: ``<root>/<label>/run_<seed>``."""
    raise NotImplementedError


def write_run(
    directory: Path,
    meta: ExportMeta,
    trajectories: object,
    events: object,
    occupancy: dict[str, object],
) -> None:
    """Write all files of one run (Parquet via pyarrow, NPZ compressed, JSON)."""
    raise NotImplementedError


def read_meta(directory: Path) -> ExportMeta:
    """Read and validate ``meta.json`` of a run."""
    raise NotImplementedError


def read_trajectories(directory: Path) -> object:
    """Read ``trajectories.parquet`` as a pandas DataFrame."""
    raise NotImplementedError
