"""Úložiště experimentů (Parquet/pickle) a generátor JSON pro ``viewer3d/compare.html``."""

from __future__ import annotations

import json
import math
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from i43sim.support.config import OUTPUT_DIR, PROJECT_ROOT
from i43sim.support.experiments import (
    VariantResult,
    compare_paired,
    confidence_interval,
    flat_metrics,
    summarize,
)

EXPERIMENTS_DIR: Final = OUTPUT_DIR / "experiments"
WEB_DIR: Final = PROJECT_ROOT / "viewer3d" / "public" / "experiments"

# Katalog skalárních metrik zapisovaných do JSON pro stránku Porovnání (viewer3d/compare.html):
# label = český název, unit = jednotka po přepočtu (scale), lower_better = menší hodnota je lepší.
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

PROFILE_COLUMNS: Final[dict[str, dict[str, Any]]] = {
    "delay_s": {"label": "Zdržení podle času příjezdu", "unit": "min", "scale": 1 / 60},  # zdržení
    "travel_s": {  # průměrná doba průjezdu v 10min okně [s -> min] (graf Průběh rána)
        "label": "Doba průjezdu podle času příjezdu",
        "unit": "min",
        "scale": 1 / 60,
    },
    "travel_p95_s": {  # 95. percentil doby průjezdu v daném 10min okně [s -> min]
        "label": "Doba průjezdu – nejpomalejších 5 % (P95)",
        "unit": "min",
        "scale": 1 / 60,
    },
    "congested_m": {"label": "Délka kolony vč. aut před Lažany", "unit": "m", "scale": 1},  # kolona
    "queue_m": {"label": "Nejdelší kolona na úseku", "unit": "m", "scale": 1},  # jen na vozovce
    "red_share": {"label": "Podíl červené", "unit": "%", "scale": 100},  # podíl červené v okně
}


# ========================================================================= experiment store


def git_commit() -> str:
    """Krátký hash git commitu (prázdný řetězec, pokud není dostupný)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError:
        return ""
    return out.stdout.strip()


def runs_frame(results: list[VariantResult]) -> pd.DataFrame:
    """Jeden řádek pro každou dvojici scénář × seed se všemi skalárními metrikami."""
    rows = [
        {"scenario": r.label, "seed": seed, **flat_metrics(m)}
        for r in results
        for seed, m in zip(r.seeds, r.runs, strict=True)
    ]
    return pd.DataFrame(rows)


def profiles_frame(results: list[VariantResult]) -> pd.DataFrame:
    """Spojí časové profily po oknech napříč scénáři a seedy."""
    frames = [
        p.assign(scenario=r.label, seed=seed)
        for r in results
        for seed, p in zip(r.seeds, r.profiles, strict=False)
    ]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _write(table: pd.DataFrame, directory: Path, stem: str) -> None:
    try:
        table.to_parquet(directory / f"{stem}.parquet", index=False)
    except ImportError:
        (directory / f"{stem}.parquet").unlink(missing_ok=True)
        table.reset_index(drop=True).to_pickle(directory / f"{stem}.pkl")


def save_experiment(
    name: str,
    kind: str,
    title: str,
    scenarios: list[dict[str, Any]],
    results: list[VariantResult],
    *,
    baseline: str | None = None,
    level: float = 0.95,
    extra: dict[str, pd.DataFrame] | None = None,
    params: dict[str, Any] | None = None,
    root: Path = EXPERIMENTS_DIR,
) -> Path:
    """Zapíše adresář jednoho experimentu (přepíše případný existující se stejným názvem)."""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    for old in [*directory.glob("*.parquet"), *directory.glob("*.pkl")]:
        old.unlink()
    seeds = sorted({s for r in results for s in r.seeds})
    meta = {
        "name": name,
        "kind": kind,
        "title": title,
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": git_commit(),
        "scenarios": scenarios,
        "baseline": baseline,
        "runs_per_scenario": max((len(r.runs) for r in results), default=0),
        "seeds": seeds,
        "level": level,
        "params": params or {},
    }
    (directory / "experiment.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if results:
        _write(runs_frame(results), directory, "runs")
        _write(summarize(results, level), directory, "summary")
    profiles = profiles_frame(results)
    if not profiles.empty:
        _write(profiles, directory, "profiles")
    if baseline is not None and results:
        base = next(r for r in results if r.label == baseline)
        paired = [
            compare_paired(base, r, level)
            .rename(columns={baseline: "base", r.label: "other_value"})
            .assign(other=r.label)
            for r in results
            if r.label != baseline
        ]
        if paired:
            _write(pd.concat(paired, ignore_index=True), directory, "paired")
    for key, table in (extra or {}).items():
        _write(table, directory, key)
    return directory


def list_experiments(root: Path = EXPERIMENTS_DIR) -> list[Path]:
    """Adresáře experimentů obsahující ``experiment.json``, seřazené podle názvu."""
    if not root.exists():
        return []
    return sorted(p.parent for p in root.glob("*/experiment.json"))


def load_experiment(directory: Path) -> dict[str, Any]:
    """Načte ``experiment.json`` pod klíč ``meta`` a všechny tabulky Parquet/pickle."""
    out: dict[str, Any] = {
        "meta": json.loads((directory / "experiment.json").read_text(encoding="utf-8"))
    }
    for path in sorted([*directory.glob("*.parquet"), *directory.glob("*.pkl")]):
        out[path.stem] = pd.read_pickle(path) if path.suffix == ".pkl" else pd.read_parquet(path)
    return out


# ========================================================================= web report JSON


def _clean(obj: Any) -> Any:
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
    out: dict[str, Any] = {}
    if profiles is None or profiles.empty:
        return out
    for scenario, g in profiles.groupby("scenario", sort=False):
        clocks = sorted(g["clock"].unique())
        by_clock = {c: grp for c, grp in g.groupby("clock")}
        sc: dict[str, Any] = {"clock": clocks}
        for col, info in PROFILE_COLUMNS.items():
            if col not in g:
                continue
            scale = info["scale"]
            cis = [
                confidence_interval(by_clock[c][col].to_numpy(np.float64) * scale, level)
                for c in clocks
            ]
            seeds = {
                str(seed): (gs.set_index("clock")[col].reindex(clocks) * scale).tolist()
                for seed, gs in g.groupby("seed")
            }
            sc[col] = {
                "mean": [ci.mean for ci in cis],
                "low": [ci.low for ci in cis],
                "high": [ci.high for ci in cis],
                "seeds": seeds,
            }
        out[str(scenario)] = sc
    return out


def experiment_json(directory: Path) -> dict[str, Any]:
    """Serializuje jeden uložený experiment pro ``viewer3d/compare.html``."""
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
    """Zapíše ``index.json`` a jeden soubor JSON pro každý experiment."""
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    index: list[dict[str, Any]] = []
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
    idx.write_text(
        json.dumps({"experiments": index}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    written.append(idx)
    return written
