"""Scenarios, replications and confidence intervals.

Responsibility (zadání, Experimenty): run every scenario variant ``runs`` times (30) with
independent seeds over 2 h of the morning peak and report each metric with a 95 %
confidence interval (Student t). Seeds are derived from ``experiment.base_seed`` via
``numpy.random.SeedSequence`` so the whole experiment is reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from i43sim.config import Variant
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
    raise NotImplementedError


def confidence_interval(samples: NDArray[np.float64], level: float) -> ConfidenceInterval:
    """Student-t confidence interval of the mean."""
    raise NotImplementedError


def run_variant(variant: Variant, runs: int, base_seed: int) -> VariantResult:
    """Run ``runs`` replications of one variant."""
    raise NotImplementedError


def run_scenario(scenario_id: str, runs: int | None = None) -> list[VariantResult]:
    """Run all variants of a scenario (S0–S7); ``runs`` overrides the config."""
    raise NotImplementedError


def summarize(results: list[VariantResult], level: float) -> pd.DataFrame:
    """Table: one row per variant × metric with mean and CI bounds."""
    raise NotImplementedError
