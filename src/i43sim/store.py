"""Experiment store: everything one comparison / validation / sensitivity study produced.

Layout (one directory per experiment)::

    outputs/experiments/<name>/
        experiment.json    what ran: kind, scenarios (+ changed parameters), seeds, commit, date
        runs.parquet       one row per scenario × seed, all scalar metrics (``flat_metrics``)
        profiles.parquet   one row per scenario × seed × 10-min bin (``time_profile``)
        summary.parquet    scenario × metric: mean and Student-t CI
        paired.parquet     metric × other scenario: paired difference to the baseline (+ CI)
        <extra>.parquet    kind-specific tables (reference, validation, sensitivity, sweep)

Tables are ``.pkl`` (pandas pickle) instead when pyarrow's Parquet is blocked.

``i43 report build`` turns these directories into the JSON read by the comparison page of
the viewer (``viewer3d/compare.html``).
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pandas as pd

from i43sim.config import OUTPUT_DIR, PROJECT_ROOT
from i43sim.experiments import VariantResult, compare_paired, flat_metrics, summarize

EXPERIMENTS_DIR: Final = OUTPUT_DIR / "experiments"


def git_commit() -> str:
    """Short commit hash of the working tree ('' when git is not available)."""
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
    """One row per scenario × seed with all scalar metrics."""
    rows = []
    for r in results:
        for seed, m in zip(r.seeds, r.runs, strict=True):
            rows.append({"scenario": r.label, "seed": seed, **flat_metrics(m)})
    return pd.DataFrame(rows)


def profiles_frame(results: list[VariantResult]) -> pd.DataFrame:
    """Course of every run in clock bins, tagged with scenario and seed."""
    frames = [
        p.assign(scenario=r.label, seed=seed)
        for r in results
        for seed, p in zip(r.seeds, r.profiles, strict=False)
    ]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _write(table: pd.DataFrame, directory: Path, stem: str) -> None:
    """``<stem>.parquet``; if Parquet cannot be loaded, ``<stem>.pkl`` (pandas pickle).

    The fallback exists because Windows application control (Smart App Control / WDAC) can
    block pyarrow's ``_parquet`` DLL; the experiment must not be lost after a long run.
    """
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
    """Write one experiment directory (overwrites an experiment of the same name)."""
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
    # a sweep keeps its results only in its own table (results = [])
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
    """Experiment directories (those with an ``experiment.json``), sorted by name."""
    if not root.exists():
        return []
    return sorted(p.parent for p in root.glob("*/experiment.json"))


def load_experiment(directory: Path) -> dict[str, Any]:
    """``experiment.json`` as ``meta`` plus every parquet table under its file stem."""
    out: dict[str, Any] = {
        "meta": json.loads((directory / "experiment.json").read_text(encoding="utf-8"))
    }
    for path in sorted([*directory.glob("*.parquet"), *directory.glob("*.pkl")]):
        out[path.stem] = pd.read_pickle(path) if path.suffix == ".pkl" else pd.read_parquet(path)
    return out
