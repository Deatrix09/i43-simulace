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


def run_variant(
    variant: Variant,
    runs: int,
    base_seed: int,
    progress: Callable[[int, int], None] | None = None,
) -> VariantResult:
    """Run ``runs`` replications of one variant (no files written)."""
    from i43sim.engine import SimulationEngine

    road, inputs = load_road_data(), load_inputs()
    seeds = run_seeds(base_seed, runs)
    results = []
    for i, seed in enumerate(seeds):
        results.append(SimulationEngine(variant.config, road, inputs, seed).run().metrics)
        if progress:
            progress(i + 1, runs)
    return VariantResult(variant.label, tuple(seeds), tuple(results))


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
