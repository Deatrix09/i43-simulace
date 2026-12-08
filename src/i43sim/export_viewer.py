"""Conversion of a run directory into the compact binary format of the 3D viewer.

Responsibility: read one run written by :func:`i43sim.export.write_run` (Parquet / NPZ /
JSON, not readable in a browser without heavy libraries) and write a directory that
``viewer3d/`` loads with ``fetch`` + typed arrays::

    <out>/
        manifest.json        everything small: run info, road, points, signal, bays, layout
        frames_000.bin …     vehicle states, one chunk per ``chunk_frames`` recorded ticks
        vehicles.bin         one row per vehicle (arrival, first/last tick)
        series.bin           per-tick totals and queue lengths (timeseries.parquet)

All binary data are little-endian columns; every column starts at a 4-byte aligned offset
given in ``manifest.json`` (``{"offset": bytes, "type": "u32|i32|f32|u8", "length": n}``).

Frame chunk columns (``n`` = rows in the chunk, ``F`` = frames in the chunk):

* ``offsets``  u32[F + 1]  rows of frame ``i`` are ``offsets[i] … offsets[i+1]-1``
* ``id``       i32[n]      vehicle id
* ``s``        f32[n]      stationing of the vehicle FRONT [m]
* ``v``        f32[n]      speed [m/s]
* ``kind``     u8[n]       VehicleKind code (``manifest.vehicle_types``)
* ``lane``     u8[n]       0 = right/main lane, 1 = left (climbing) lane

Frame ``i`` of the run is at time ``frames.t0_s + i·frames.dt_s`` (seconds since
``run.start_clock``). A bus dwelling in a bay is *not* in the frames; ``manifest.bays``
lists those intervals so the viewer can draw it in the bay.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from i43sim import units
from i43sim.config import DATA_DIR, PROJECT_ROOT, load_inputs, load_road_data
from i43sim.export import (
    ExportMeta,
    read_events,
    read_meta,
    read_occupancy,
    read_pedestrians,
    read_timeseries,
    read_trajectories,
    read_vehicles,
)

VIEWER_FORMAT: Final = "i43sim-viewer"
VIEWER_FORMAT_VERSION: Final = 1
AXIS_FILE: Final = DATA_DIR / "raw" / "osa_i43.json"
INDEX_FILE: Final = "index.json"
DEFAULT_CHUNK_FRAMES: Final = 600

_TYPE_CODES: Final[dict[str, str]] = {"<u4": "u32", "<i4": "i32", "<f4": "f32", "|u1": "u8"}


@dataclass(frozen=True, slots=True)
class ViewerExport:
    """Summary of one written viewer run."""

    directory: Path
    n_frames: int
    n_rows: int
    n_vehicles: int
    bytes_total: int


def _columns_blob(columns: dict[str, NDArray[Any]]) -> tuple[bytes, dict[str, dict[str, Any]]]:
    """Concatenate little-endian columns with 4-byte alignment; return blob + layout."""
    parts: list[bytes] = []
    layout: dict[str, dict[str, Any]] = {}
    offset = 0
    for name, arr in columns.items():
        a = np.ascontiguousarray(arr)
        dt = a.dtype.newbyteorder("<") if a.dtype.byteorder == ">" else a.dtype
        a = a.astype(dt, copy=False)
        code = _TYPE_CODES[a.dtype.str]
        raw = a.tobytes()
        layout[name] = {"offset": offset, "type": code, "length": int(a.size)}
        pad = (-len(raw)) % 4
        parts.append(raw + b"\0" * pad)
        offset += len(raw) + pad
    return b"".join(parts), layout


def _clock_window(meta: ExportMeta, clock: str | None) -> float | None:
    """``"HH:MM"`` → seconds since ``meta.start_clock`` (``None`` passes through)."""
    if clock is None:
        return None
    return float(units.clock_to_s(clock) - units.clock_to_s(meta.start_clock))


def _red_intervals(events: pd.DataFrame, t_end: float) -> list[tuple[float, float]]:
    starts = events.loc[events["event"] == "red_start", "t_s"].to_numpy(np.float64)
    ends = events.loc[events["event"] == "red_end", "t_s"].to_numpy(np.float64)
    out = []
    for i, a in enumerate(np.sort(starts)):
        b = float(np.sort(ends)[i]) if i < len(ends) else t_end
        out.append((float(a), b))
    return out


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
    """Replace NaN / ±inf (not valid JSON) by ``None``, recursively."""
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_finite(v) for v in obj]
    return obj


def _relative(path: Path) -> str:
    """Path relative to the project root when possible (no machine paths in the sample)."""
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


def export_for_viewer(
    run_dir: Path,
    out_dir: Path,
    *,
    clock_from: str | None = None,
    clock_to: str | None = None,
    chunk_frames: int = DEFAULT_CHUNK_FRAMES,
    run_id: str | None = None,
) -> ViewerExport:
    """Convert ``run_dir`` (``outputs/<label>/run_<seed>``) into ``out_dir`` for the viewer.

    Args:
        run_dir: Run directory written by the engine (format version ≥ 2).
        out_dir: Target directory, e.g. ``viewer3d/public/runs/S0_seed1``.
        clock_from: Optional start of a time cut-out, ``"HH:MM"``.
        clock_to: Optional end of the cut-out, ``"HH:MM"``.
        chunk_frames: Recorded ticks per binary chunk.
        run_id: Id in ``index.json`` (default: name of ``out_dir``).
    """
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

    a = _clock_window(meta, clock_from)
    b = _clock_window(meta, clock_to)
    keep = np.ones(t_frames.size, dtype=bool)
    if a is not None:
        keep &= t_frames >= a - 1e-6
    if b is not None:
        keep &= t_frames <= b + 1e-6
    if not keep.any():
        raise ValueError("časový výřez neobsahuje žádný krok")
    t_frames = t_frames[keep]
    t0, t1 = float(t_frames[0]), float(t_frames[-1])

    # trajectories → frame index, sorted by frame (stable keeps the engine order)
    t_rows = traj["t_s"].to_numpy(np.float64)
    in_win = (t_rows >= t0 - 1e-6) & (t_rows <= t1 + 1e-6)
    traj = traj[in_win]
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

    # vehicles seen in the window (+ buses that are in a bay during it)
    bays = [
        bi
        for bi in _bay_intervals(events, vehicles, meta.cell_length_m, t1)
        if bi["t_out_s"] >= t0 and bi["t_in_s"] <= t1
    ]
    seen = set(np.unique(ids).tolist()) | {bi["vehicle_id"] for bi in bays}
    veh = vehicles[vehicles["vehicle_id"].isin(seen)].sort_values("vehicle_id")
    vblob, vlayout = _columns_blob(
        {
            "id": veh["vehicle_id"].to_numpy(np.int32),
            "t_arrival": veh["t_arrival_s"].to_numpy(np.float32),
            "t_enter": veh["t_enter_s"].to_numpy(np.float32),
            "t_exit": veh["t_exit_s"].to_numpy(np.float32),
            "kind": veh["kind"].to_numpy(np.uint8),
            **({"trait": veh["trait"].to_numpy(np.uint8)} if "trait" in veh else {}),
            # access indices shifted by one (0 = none) to fit an unsigned byte
            **(
                {
                    "origin": (veh["origin"].to_numpy(np.int16) + 1).astype(np.uint8),
                    "exit": (veh["exit_idx"].to_numpy(np.int16) + 1).astype(np.uint8),
                }
                if "origin" in veh
                else {}
            ),
        }
    )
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
    # pedestrians: [crossing index, t_arrive, t_start, t_end, size, direction, source index]
    peds = read_pedestrians(run_dir)
    code_idx = {c["code"]: i for i, c in enumerate(crossings)}
    sources = ["walk", "bus", "parking"]
    ped_rows = []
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
        ped_rows.append(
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
    # turn-offs into accesses: [vehicle id, t, access index]
    acc_idx = {a["name"]: i for i, a in enumerate(accesses)}
    turns = []
    for t, ref in zip(
        events.loc[events["event"] == "turn_off", "t_s"],
        events.loc[events["event"] == "turn_off", "ref"],
        strict=True,
    ):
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
        "pedestrians": ped_rows,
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
    """Add or replace the run in ``<runs_root>/index.json`` (list of runs for the viewer)."""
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
