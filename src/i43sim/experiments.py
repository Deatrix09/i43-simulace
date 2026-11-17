"""Scenarios, replications, confidence intervals and paired scenario comparison.

Responsibility (zadání, Experimenty): run every scenario variant ``runs`` times with
independent seeds and report each metric with a 95 % confidence interval (Student t).
Seeds are derived from ``experiment.base_seed`` via ``numpy.random.SeedSequence`` so the
whole experiment is reproducible. Two scenarios run with the *same* seeds are compared
pairwise (common random numbers): the CI of the per-seed difference is much narrower than
the difference of two independent CIs.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, fields

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from scipy import stats

from i43sim.config import Variant, load_inputs, load_road_data, load_scenario, scenario_variants
from i43sim.metrics import RunMetrics


@dataclass(frozen=True, slots=True)
class ConfidenceInterval:
    """Mean with a two-sided confidence interval.

    Attributes:
        mean: Sample mean.
        low: Lower bound.
        high: Upper bound.
        level: Confidence level (e.g. 0.95).
        n: Number of replications.
    """

    mean: float
    low: float
    high: float
    level: float
    n: int


@dataclass(frozen=True, slots=True)
class VariantResult:
    """All replications of one scenario variant."""

    label: str
    seeds: tuple[int, ...]
    runs: tuple[RunMetrics, ...]
    #: course of each run in clock bins (``SimulationEngine.time_profile``), same order
    profiles: tuple[pd.DataFrame, ...] = ()


def run_seeds(base_seed: int, runs: int) -> list[int]:
    """Independent 32-bit seeds for ``runs`` replications (``SeedSequence.spawn``)."""
    if runs < 1:
        raise ValueError("runs must be >= 1")
    children = np.random.SeedSequence(base_seed).spawn(runs)
    return [int(c.generate_state(1)[0]) for c in children]


def confidence_interval(samples: NDArray[np.float64], level: float) -> ConfidenceInterval:
    """Student-t confidence interval of the mean (NaN samples are ignored)."""
    x = np.asarray(samples, dtype=np.float64)
    x = x[np.isfinite(x)]
    n = int(x.size)
    if n == 0:
        nan = float("nan")
        return ConfidenceInterval(nan, nan, nan, level, 0)
    mean = float(x.mean())
    if n == 1:
        return ConfidenceInterval(mean, float("nan"), float("nan"), level, 1)
    half = float(stats.t.ppf(0.5 + level / 2, n - 1)) * float(x.std(ddof=1)) / math.sqrt(n)
    return ConfidenceInterval(mean, mean - half, mean + half, level, n)


def required_runs(samples: NDArray[np.float64], level: float, rel: float = 0.05) -> int:
    """Replications needed for a CI half-width of at most ``rel`` × |mean|.

    FHWA Traffic Analysis Toolbox III, App. B (also Law & Kelton): from a pilot sample,
    ``n = (t_{n−1} · s / (rel · mean))²``; at least the pilot size itself. Returns 0 when the
    mean is zero or undefined (relative precision has no meaning there).
    """
    x = np.asarray(samples, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 2 or abs(float(x.mean())) < 1e-12:
        return 0
    t = float(stats.t.ppf(0.5 + level / 2, x.size - 1))
    n = (t * float(x.std(ddof=1)) / (rel * abs(float(x.mean())))) ** 2
    return max(int(x.size), math.ceil(n))


def precision_report(
    results: list[VariantResult], metric: str, level: float, rel: float = 0.05
) -> list[dict[str, float | int | str]]:
    """Per variant: runs, relative CI half-width of ``metric`` and runs needed for ``rel``."""
    out: list[dict[str, float | int | str]] = []
    for r in results:
        x = np.array([flat_metrics(m).get(metric, np.nan) for m in r.runs], dtype=np.float64)
        ci = confidence_interval(x, level)
        half = (ci.high - ci.low) / 2 if ci.n > 1 else float("nan")
        out.append({
            "variant": r.label, "runs": ci.n,
            "rel_half_width": half / abs(ci.mean) if ci.mean else float("nan"),
            "required_runs": required_runs(x, level, rel),
        })  # fmt: skip
    return out


def flat_metrics(m: RunMetrics) -> dict[str, float]:
    """Scalar view of one run: numbers as they are, dicts as ``name.key``."""
    out: dict[str, float] = {}
    for f in fields(m):
        v = getattr(m, f.name)
        if isinstance(v, dict):
            for k, x in v.items():
                out[f"{f.name}.{k}"] = float(x)
        elif isinstance(v, int | float):
            out[f.name] = float(v)
    return out


def _run_one(job: tuple[dict[str, object], int, float]) -> tuple[RunMetrics, pd.DataFrame]:
    """One replication (top-level so that worker processes can pickle it)."""
    from i43sim.config import SimulationConfig
    from i43sim.engine import SimulationEngine

    cfg, seed, bin_s = job
    engine = SimulationEngine(
        SimulationConfig.model_validate(cfg), load_road_data(), load_inputs(), seed
    )
    metrics = engine.run().metrics
    return metrics, engine.time_profile(bin_s)


def run_jobs(
    jobs: list[tuple[dict[str, object], int, float]],
    workers: int = 1,
    progress: Callable[[int, int], None] | None = None,
) -> list[tuple[RunMetrics, pd.DataFrame]]:
    """Run replications, in parallel processes when ``workers`` > 1 (results in job order)."""
    out: list[tuple[RunMetrics, pd.DataFrame] | None] = [None] * len(jobs)
    if workers <= 1 or len(jobs) == 1:
        for i, job in enumerate(jobs):
            out[i] = _run_one(job)
            if progress:
                progress(i + 1, len(jobs))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_run_one, job): i for i, job in enumerate(jobs)}
            for done, fut in enumerate(as_completed(futures), start=1):
                out[futures[fut]] = fut.result()
                if progress:
                    progress(done, len(jobs))
    return [r for r in out if r is not None]


def run_variant(
    variant: Variant,
    runs: int,
    base_seed: int,
    progress: Callable[[int, int], None] | None = None,
    workers: int = 1,
    bin_s: float = 600.0,
) -> VariantResult:
    """Run ``runs`` replications of one variant (no files written)."""
    seeds = run_seeds(base_seed, runs)
    cfg = variant.config.model_dump()
    res = run_jobs([(cfg, seed, bin_s) for seed in seeds], workers, progress)
    return VariantResult(
        variant.label, tuple(seeds), tuple(m for m, _ in res), tuple(p for _, p in res)
    )


def run_scenario(scenario_id: str, runs: int | None = None) -> list[VariantResult]:
    """Run all variants of a scenario; ``runs`` overrides ``experiment.runs``."""
    variants = scenario_variants(load_scenario(scenario_id))
    out = []
    for v in variants:
        n = runs if runs is not None else v.config.experiment.runs
        out.append(run_variant(v, n, v.config.experiment.base_seed))
    return out


def summarize(results: list[VariantResult], level: float) -> pd.DataFrame:
    """Table: one row per variant × metric with mean and CI bounds."""
    rows = []
    for r in results:
        table = pd.DataFrame([flat_metrics(m) for m in r.runs])
        for metric in table.columns:
            ci = confidence_interval(table[metric].to_numpy(np.float64), level)
            rows.append(
                {
                    "variant": r.label,
                    "metric": metric,
                    "mean": ci.mean,
                    "ci_low": ci.low,
                    "ci_high": ci.high,
                    "n": ci.n,
                }
            )
    return pd.DataFrame(rows)


def compare_paired(base: VariantResult, other: VariantResult, level: float) -> pd.DataFrame:
    """Per metric: mean of both and the CI of the paired difference ``other − base``.

    Both results must use the same seeds (common random numbers).
    """
    if base.seeds != other.seeds:
        raise ValueError("paired comparison needs the same seeds in both variants")
    a = pd.DataFrame([flat_metrics(m) for m in base.runs])
    b = pd.DataFrame([flat_metrics(m) for m in other.runs])
    rows = []
    for metric in [c for c in a.columns if c in b.columns]:
        xa = a[metric].to_numpy(np.float64)
        xb = b[metric].to_numpy(np.float64)
        d = confidence_interval(xb - xa, level)
        rows.append(
            {
                "metric": metric,
                base.label: float(np.nanmean(xa)) if np.isfinite(xa).any() else float("nan"),
                other.label: float(np.nanmean(xb)) if np.isfinite(xb).any() else float("nan"),
                "diff": d.mean,
                "diff_low": d.low,
                "diff_high": d.high,
                "n": d.n,
            }
        )
    return pd.DataFrame(rows)
