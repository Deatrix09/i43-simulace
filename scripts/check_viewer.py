"""Compare vehicle positions drawn by the 3D viewer with the exported trajectories.

Usage (after ``npm run check-page`` in viewer3d/)::

    uv run python scripts/check_viewer.py viewer3d/captures/check_sample_S0.json

The viewer report contains, for a few times, every drawn vehicle with its front position
projected from the 3D scene back onto the road axis. For times that fall on a recorded tick
the stationing must match ``trajectories.parquet`` within one cell; buses drawn in a bay must
be exactly the ones whose bay interval covers the time.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from i43sim.export import read_meta, read_trajectories

ROOT = Path(__file__).resolve().parents[1]


def main(report_path: str) -> int:
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    runs = ROOT / "viewer3d" / "public" / "runs"
    manifest = json.loads((runs / report["run"] / "manifest.json").read_text(encoding="utf-8"))
    run_dir = ROOT / manifest["source_run"]
    if not run_dir.exists():
        run_dir = Path(manifest["source_run"])
    meta = read_meta(run_dir)
    cell = meta.cell_length_m
    traj = read_trajectories(run_dir)
    bays = manifest["bays"]
    ok = True
    for t_str, drawn in report["drawn"].items():
        t = float(t_str)
        on_tick = abs(t - round(t)) < 1e-6
        in_bay = {d["id"] for d in drawn if d["inBay"]}
        exp_bay = {b["vehicle_id"] for b in bays if b["t_in_s"] <= t < b["t_out_s"]}
        rows = traj[np.isclose(traj["t_s"], t)] if on_tick else traj.iloc[0:0]
        s_exp = dict(zip(rows["vehicle_id"].tolist(), rows["s_m"].tolist(), strict=True))
        road = [d for d in drawn if not d["inBay"]]
        if on_tick:
            ids_ok = {d["id"] for d in road} >= set(s_exp)
            dev = [abs(d["s"] - s_exp[d["id"]]) for d in road if d["id"] in s_exp]
            max_dev = max(dev, default=0.0)
            good = ids_ok and max_dev <= cell and in_bay == exp_bay
            print(
                f"t = {t:7.1f} s: {len(road)} vozidel ve vozovce (export {len(s_exp)}), "
                f"max. odchylka {max_dev:.2f} m (limit {cell} m), v zálivu {sorted(in_bay)} "
                f"(export {sorted(exp_bay)}) → {'OK' if good else 'CHYBA'}"
            )
        else:
            # between ticks: every vehicle lies between its positions at the two ticks
            t0, t1 = np.floor(t), np.ceil(t)
            a = traj[np.isclose(traj["t_s"], t0)].set_index("vehicle_id")["s_m"]
            b = traj[np.isclose(traj["t_s"], t1)].set_index("vehicle_id")["s_m"]
            both = [d for d in road if d["id"] in a.index and d["id"] in b.index]
            bad = [
                d["id"]
                for d in both
                if not (
                    min(a[d["id"]], b[d["id"]]) - 0.5 <= d["s"] <= max(a[d["id"]], b[d["id"]]) + 0.5
                )
            ]
            good = not bad and in_bay == exp_bay
            print(
                f"t = {t:7.1f} s (mezi kroky): {len(both)} vozidel mezi polohami v t = {t0:g} "
                f"a {t1:g} s, mimo interval {len(bad)} → {'OK' if good else 'CHYBA'}"
            )
        ok &= good
    print("Polohy sedí s exportem." if ok else "NESHODA s exportem!")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
