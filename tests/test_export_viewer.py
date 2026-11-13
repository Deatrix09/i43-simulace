"""Export for the 3D viewer: vehicles table, binary chunks, manifest, index, CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from i43sim.cli import app
from i43sim.config import (
    SimulationConfig,
    deep_merge,
    load_default_config_dict,
    load_inputs,
    load_road_data,
)
from i43sim.engine import N_LANES, SimulationEngine
from i43sim.export import (
    FORMAT_VERSION,
    TrajectoryRecorder,
    read_events,
    read_meta,
    read_trajectories,
    read_vehicles,
)
from i43sim.export_viewer import export_for_viewer
from i43sim.road.loader import build_road

DTYPES = {"u32": "<u4", "i32": "<i4", "f32": "<f4", "u8": "u1"}


def column(blob: bytes, spec: dict[str, Any]) -> np.ndarray:
    return np.frombuffer(blob, DTYPES[spec["type"]], spec["length"], spec["offset"])


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> tuple[SimulationEngine, Path]:
    """A short default run (signal + buses) written to a temporary output root."""
    cfg = SimulationConfig.model_validate(
        deep_merge(
            load_default_config_dict(),
            {
                "window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 1500},
                "signal": {"pedestrian_rate_per_h": 120},
                "buses": {"dwell_time_s": [60, 90]},
            },
        )
    )
    road = load_road_data()
    rec = TrajectoryRecorder(
        build_road(road, cfg.grid.cell_length_m).n_cells, N_LANES, cfg.grid.cell_length_m, 1.0
    )
    e = SimulationEngine(cfg, road, load_inputs(), seed=7, label="T", recorder=rec)
    result = e.run(tmp_path_factory.mktemp("out"))
    assert result.output_dir is not None
    return e, Path(result.output_dir)


def test_vehicles_table_matches_trajectories(run: tuple[SimulationEngine, Path]) -> None:
    e, d = run
    assert read_meta(d).format_version == FORMAT_VERSION == 2
    veh = read_vehicles(d).set_index("vehicle_id")
    traj = read_trajectories(d)
    g = traj.groupby("vehicle_id")["t_s"]
    assert set(veh.index) == set(g.groups)
    assert np.allclose(veh.loc[g.min().index, "t_enter_s"], g.min())
    last = traj["t_s"].max()
    exited = g.max() < last
    assert np.allclose(veh.loc[exited[exited].index, "t_exit_s"], g.max()[exited])
    assert veh.loc[exited[~exited].index, "t_exit_s"].isna().all()
    assert (veh["t_arrival_s"] <= veh["t_enter_s"] + 1e-6).all()
    trips = veh[veh["trip"] != ""]
    assert len(trips) > 0
    assert dict(zip(trips["trip"], trips.index, strict=True)) == {
        t: v for t, v in e.bus_vid.items() if v in trips.index
    }


def test_binary_frames_roundtrip(run: tuple[SimulationEngine, Path], tmp_path: Path) -> None:
    _, d = run
    out = tmp_path / "runs" / "t1"
    res = export_for_viewer(d, out, chunk_frames=250)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["format"] == "i43sim-viewer" and m["frames"]["count"] == res.n_frames
    traj = read_trajectories(d)
    t0, dt = m["frames"]["t0_s"], m["frames"]["dt_s"]
    rows = []
    for ch in m["chunks"]:
        blob = (out / ch["file"]).read_bytes()
        assert len(blob) == ch["bytes"]
        lay = ch["layout"]
        off = column(blob, lay["offsets"]).astype(np.int64)
        assert len(off) == ch["frame_count"] + 1 and off[-1] == ch["row_count"]
        frame = np.repeat(np.arange(ch["frame_count"]), np.diff(off)) + ch["frame_start"]
        rows.append(
            pd.DataFrame(
                {
                    "t_s": t0 + frame * dt,
                    "vehicle_id": column(blob, lay["id"]),
                    "s_m": column(blob, lay["s"]),
                    "v_ms": column(blob, lay["v"]),
                    "kind": column(blob, lay["kind"]),
                    "lane": column(blob, lay["lane"]),
                }
            )
        )
    got = pd.concat(rows).sort_values(["t_s", "vehicle_id"]).reset_index(drop=True)
    exp = traj.sort_values(["t_s", "vehicle_id"]).reset_index(drop=True)
    assert len(got) == len(exp) == res.n_rows
    assert np.allclose(got["t_s"], exp["t_s"])
    for c in ("vehicle_id", "s_m", "v_ms", "kind", "lane"):
        assert np.array_equal(got[c].to_numpy(), exp[c].to_numpy().astype(got[c].dtype)), c
    # vehicles.bin has every vehicle of the frames
    vb = (out / "vehicles.bin").read_bytes()
    assert set(column(vb, m["vehicles"]["layout"]["id"])) >= set(exp["vehicle_id"])


def test_signal_bays_and_series(run: tuple[SimulationEngine, Path], tmp_path: Path) -> None:
    e, d = run
    out = tmp_path / "runs" / "t2"
    export_for_viewer(d, out)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert e.signal is not None
    assert np.allclose(np.array(m["signal"]["red"]), np.array(e.signal.red_intervals))
    assert m["signal"]["s_m"] == pytest.approx(2489.9)
    ev = read_events(d)
    n_in = int((ev["event"] == "bus_bay_in").sum())
    assert n_in > 0 and len(m["bays"]) == n_in
    for b in m["bays"]:
        assert b["vehicle_id"] in e.bus_vid.values()
        assert b["t_out_s"] >= b["t_in_s"]
        assert b["front_s_m"] - 7.5 < b["stop_s_m"] <= b["front_s_m"]
    assert {s["name"] for s in m["bus_stops"] if s["bay_capacity"] == 1} == {
        "Lažany, rozcestí Újezd",
        "Lažany",
        "Lipůvka",
    }
    codes = {p["code"]: p for p in m["points"]}
    assert codes["P6"]["kind"] == "signalized_crossing"
    assert codes["P2"]["s_m"] == pytest.approx(1247.7)
    sb = (out / "series.bin").read_bytes()
    lay = m["series"]["layout"]
    assert {"queue_spojeni_m", "queue_semafor_m", "entry_queue"} <= set(lay)
    assert len(column(sb, lay["t_s"])) == m["series"]["count"]
    assert m["axis"] is None or len(m["axis"]["s_m"]) == len(m["axis"]["z_m"])


def test_time_cut_and_index(run: tuple[SimulationEngine, Path], tmp_path: Path) -> None:
    _, d = run
    root = tmp_path / "runs"
    full = export_for_viewer(d, root / "a")
    cut = export_for_viewer(d, root / "b", clock_from="07:10", clock_to="07:15")
    assert cut.n_frames == 301 < full.n_frames
    m = json.loads((root / "b" / "manifest.json").read_text(encoding="utf-8"))
    assert m["frames"]["t0_s"] == pytest.approx(600.0)
    assert all(b["t_out_s"] >= 600 and b["t_in_s"] <= 900 for b in m["bays"])
    export_for_viewer(d, root / "b", clock_from="07:10", clock_to="07:12")  # replace
    idx = json.loads((root / "index.json").read_text(encoding="utf-8"))["runs"]
    assert [r["id"] for r in idx] == ["a", "b"]
    assert idx[1]["from"] == "07:10:00" and idx[1]["to"] == "07:12:00"
    assert idx[1]["manifest"] == "b/manifest.json"
    with pytest.raises(ValueError):
        export_for_viewer(d, root / "c", clock_from="09:00")


def test_cli_export_run_dir(run: tuple[SimulationEngine, Path], tmp_path: Path) -> None:
    _, d = run
    out = tmp_path / "runs" / "cli"
    res = CliRunner().invoke(app, ["export", "--run-dir", str(d), "--out", str(out)])
    assert res.exit_code == 0, res.output
    assert (out / "manifest.json").exists() and (out / "frames_000.bin").exists()
    res = CliRunner().invoke(app, ["export", "--run-dir", str(d), "--scenario", "S0"])
    assert res.exit_code == 1
