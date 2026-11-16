"""Build the data of the comparison page (``viewer3d/compare.html``) from the experiment store.

``i43 report build`` reads every ``outputs/experiments/<name>/`` and writes::

    viewer3d/public/experiments/
        index.json        list of experiments (name, kind, title, scenarios, runs, date)
        <name>.json       everything one experiment needs for its charts

The metric catalogue (:data:`METRICS`: label, unit, scale, whether lower is better) lives
here, so the page and the CLI use the same names. NaN / inf become ``null``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from i43sim.config import PROJECT_ROOT
from i43sim.store import EXPERIMENTS_DIR, list_experiments, load_experiment

WEB_DIR: Final = PROJECT_ROOT / "viewer3d" / "public" / "experiments"

#: key (``flat_metrics``) → label, unit, factor to the shown unit, lower is better
METRICS: Final[dict[str, dict[str, Any]]] = {
    "mean_travel_time_s": {"label": "Průměrná doba průjezdu", "unit": "min", "scale": 1 / 60,
                           "lower_better": True, "note": "příjezd k Lažanům až vyústění II/379"},
    "mean_delay_s": {"label": "Průměrné zdržení", "unit": "min", "scale": 1 / 60,
                     "lower_better": True, "note": "doba průjezdu minus volná jízda"},
    "travel_time_p50_s": {"label": "Doba průjezdu – medián (P50)", "unit": "min",
                          "scale": 1 / 60, "lower_better": True,
                          "note": "polovina cest je kratší"},
    "travel_time_p85_s": {"label": "Doba průjezdu – P85", "unit": "min", "scale": 1 / 60,
                          "lower_better": True, "note": "85 % cest je kratších"},
    "travel_time_p95_s": {"label": "Doba průjezdu – nejpomalejších 5 % (P95)", "unit": "min",
                          "scale": 1 / 60, "lower_better": True,
                          "note": "spolehlivost: s čím musí řidič počítat"},
    "zip_left_share": {"label": "Podíl aut z levého pruhu na konci spojení", "unit": "%",
                       "scale": 100, "lower_better": False, "note": "zip: využití obou pruhů"},
    "zip_switch_share": {"label": "Střídání pruhů při zařazování", "unit": "%", "scale": 100,
                         "lower_better": False,
                         "note": "100 % = nikdy dvě auta zleva za sebou (hustý provoz)"},
    "zip_left_run_mean": {"label": "Aut zleva za sebou", "unit": "aut", "scale": 1,
                          "lower_better": True, "note": "1 = zip"},
    "zip_right_run_mean": {"label": "Aut zprava mezi dvěma zleva", "unit": "aut", "scale": 1,
                           "lower_better": False, "note": "1 = střídání 1:1"},
    "mean_travel_time_road_s": {"label": "Doba jízdy úsekem", "unit": "min", "scale": 1 / 60,
                                "lower_better": True, "note": "bez čekání před Lažany"},
    "max_queue_length_m": {"label": "Nejdelší kolona", "unit": "m", "scale": 1,
                           "lower_better": True, "note": "na modelovaném úseku"},
    "max_entry_queue_veh": {"label": "Nejvíc aut před Lažany", "unit": "aut", "scale": 1,
                            "lower_better": True, "note": "kolona za začátkem modelu"},
    "throughput_vph": {"label": "Propustnost", "unit": "voz/h", "scale": 1,
                       "lower_better": False, "note": "vozidla koridoru za hodinu"},
    "stops_per_vehicle": {"label": "Zastavení na vozidlo", "unit": "", "scale": 1,
                          "lower_better": True, "note": ""},
    "bus_travel_time_s": {"label": "Průjezd autobusu", "unit": "min", "scale": 1 / 60,
                          "lower_better": True, "note": "linky IDS JMK"},
    "red_time_share": {"label": "Podíl červené", "unit": "%", "scale": 100,
                       "lower_better": True, "note": "semafor v P6"},
    "queue_zone_mean_m.semafor": {"label": "Kolona vzniklá v Lipůvce", "unit": "m",
                                  "scale": 1, "lower_better": True, "note": "průměr, P5–P6"},
    "queue_zone_mean_m.spojeni": {"label": "Kolona u spojení pruhů", "unit": "m", "scale": 1,
                                  "lower_better": True, "note": "průměr, P2–P5"},
    "ped_wait_mean_s.P6": {"label": "Čekání chodců v P6", "unit": "s", "scale": 1,
                           "lower_better": True, "note": ""},
}  # fmt: skip

#: profile columns shown on the page: label, unit, factor
PROFILE_COLUMNS: Final[dict[str, dict[str, Any]]] = {
    "delay_s": {"label": "Zdržení podle času příjezdu", "unit": "min", "scale": 1 / 60},
    "travel_s": {"label": "Doba průjezdu podle času příjezdu", "unit": "min", "scale": 1 / 60},
    "travel_p95_s": {
        "label": "Doba průjezdu – nejpomalejších 5 % (P95)",
        "unit": "min",
        "scale": 1 / 60,
    },
    "congested_m": {"label": "Délka kolony vč. aut před Lažany", "unit": "m", "scale": 1},
    "queue_m": {"label": "Nejdelší kolona na úseku", "unit": "m", "scale": 1},
    "red_share": {"label": "Podíl červené", "unit": "%", "scale": 100},
}


def _clean(obj: Any) -> Any:
    """JSON-safe: NaN / inf → None, numpy scalars → Python numbers, recursively."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_clean(v) for v in obj]
    if isinstance(obj, np.generic):
        obj = obj.item()
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return obj


def _records(df: pd.DataFrame | None) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    return [_clean(r) for r in df.to_dict(orient="records")]


def _profiles(profiles: pd.DataFrame | None, level: float) -> dict[str, Any]:
    """Per scenario and column: clock bins with mean and CI, plus the per-seed lines."""
    from i43sim.experiments import confidence_interval

    out: dict[str, Any] = {}
    if profiles is None or profiles.empty:
        return out
    for scenario, g in profiles.groupby("scenario", sort=False):
        clocks = sorted(g["clock"].unique())
        sc: dict[str, Any] = {"clock": clocks}
        for col, info in PROFILE_COLUMNS.items():
            if col not in g:
                continue
            mean, low, high = [], [], []
            for clock in clocks:
                ci = confidence_interval(
                    g.loc[g["clock"] == clock, col].to_numpy(np.float64) * info["scale"], level
                )
                mean.append(ci.mean)
                low.append(ci.low)
                high.append(ci.high)
            seeds = {
                str(seed): (gs.set_index("clock")[col].reindex(clocks) * info["scale"]).tolist()
                for seed, gs in g.groupby("seed")
            }
            sc[col] = {"mean": mean, "low": low, "high": high, "seeds": seeds}
        out[str(scenario)] = sc
    return out


def experiment_json(directory: Path) -> dict[str, Any]:
    """Everything the comparison page needs for one experiment."""
    exp = load_experiment(directory)
    meta = exp["meta"]
    runs = exp.get("runs")
    keep = ["scenario", "seed", *[m for m in METRICS if runs is not None and m in runs]]
    data: dict[str, Any] = _clean(
        {
            "meta": meta,
            "metrics": METRICS,
            "profile_columns": PROFILE_COLUMNS,
            "summary": _records(exp.get("summary")),
            "paired": _records(exp.get("paired")),
            "runs": _records(runs[keep] if runs is not None else None),
            "profiles": _profiles(exp.get("profiles"), float(meta.get("level", 0.95))),
            "reference": _records(exp.get("reference")),
            "validation": _records(exp.get("validation")),
            "validation_stats": _records(exp.get("validation_stats")),
            "sensitivity": _records(exp.get("sensitivity")),
            "sweep": _records(exp.get("sweep")),
        }
    )
    return data


def build(root: Path = EXPERIMENTS_DIR, out: Path = WEB_DIR) -> list[Path]:
    """Write ``index.json`` and one JSON per experiment; returns the written files."""
    out.mkdir(parents=True, exist_ok=True)
    written = []
    index = []
    for directory in list_experiments(root):
        data = experiment_json(directory)
        meta = data["meta"]
        path = out / f"{meta['name']}.json"
        path.write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
            encoding="utf-8",
        )
        written.append(path)
        index.append(
            {
                "name": meta["name"],
                "kind": meta["kind"],
                "title": meta["title"],
                "created_utc": meta["created_utc"],
                "scenarios": [s["id"] for s in meta["scenarios"]],
                "runs": meta["runs_per_scenario"] or meta.get("params", {}).get("runs", 0),
                "file": path.name,
            }
        )
    index.sort(key=lambda e: str(e["created_utc"]), reverse=True)
    idx = out / "index.json"
    idx.write_text(json.dumps({"experiments": index}, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")  # fmt: skip
    written.append(idx)
    return written
