"""Sensitivity of the signal × underpass result to the assumptions (one at a time).

For every assumption a low and a high value is set for *both* scenarios (S0 with the
signal, S9 with the underpass), each pair runs with the same seeds and the paired
difference S9 − S0 is recorded. The tornado chart of the comparison page shows how far each
assumption moves the difference; if no bar crosses zero the conclusion does not depend on
the assumption within the tested range.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import pandas as pd

from i43sim.catalog import apply_sets
from i43sim.config import Variant, load_default_config, load_scenario, scenario_variants
from i43sim.experiments import VariantResult, compare_paired, run_jobs, run_seeds


@dataclass(frozen=True, slots=True)
class Assumption:
    """One tested assumption: dotted config key, label and the tested values (YAML)."""

    key: str
    label: str
    low: str
    high: str
    note: str = ""


def _peak_profile(factor: float) -> str:
    """``demand.scale_profile`` of the default config with another peak factor (YAML).

    The peak is the period with the highest factor (6:30–8:15 by default).
    """
    profile = load_default_config().demand.scale_profile
    peak = max(range(len(profile)), key=lambda i: profile[i][2])
    periods = [[a, b, factor if i == peak else f] for i, (a, b, f) in enumerate(profile)]
    return json.dumps(periods)


def default_assumptions() -> list[Assumption]:
    """The assumptions without measured values (config/default.yaml) and the tested range."""
    return [
        Assumption("signal.pedestrian_rate_per_h", "chodci u P6 mimo špičku [skupin/h]",
                   "15", "60"),
        Assumption("signal.pedestrian_peak_rate_per_h", "chodci u P6 ve špičce [skupin/h]",
                   "60", "240"),
        Assumption("demand.scale_profile", "poptávka ve špičce 6:30–8:15 [násobek]",
                   _peak_profile(1.6), _peak_profile(2.2), "1,6 / 2,2 (výchozí 1,95)"),
        Assumption("signal.red_duration_s", "délka červené [s]", "14", "20",
                   "naměřeno 17 s (Londin 2022)"),
        Assumption("signal.min_green_gap_s", "min. odstup červených [s]", "20", "60"),
        Assumption("pedestrians.underpass_extra_m", "delší cesta podchodem [m]", "20", "80"),
        Assumption("side_road.courtesy_probability_listed", "ochota pouštět (kamion, bus)",
                   "0.2", "0.7"),
        Assumption("merge.cut_in_share", "podíl vřezávajících se řidičů", "0", "0.3"),
        Assumption("lanes.heavy_left_share", "kamiony a busy v levém pruhu", "0", "0.5"),
    ]  # fmt: skip


#: metrics recorded for every case (keys of ``experiments.flat_metrics``)
SENSITIVITY_METRICS: Final = (
    "mean_travel_time_s",
    "mean_delay_s",
    "max_queue_length_m",
    "max_entry_queue_veh",
    "bus_travel_time_s",
)


def run_sensitivity(
    base_id: str = "S0",
    alt_id: str = "S9",
    assumptions: list[Assumption] | None = None,
    runs: int = 5,
    workers: int = 1,
    level: float = 0.95,
    progress: Callable[[int, int], None] | None = None,
    extra_sets: list[str] | None = None,
) -> tuple[list[VariantResult], pd.DataFrame]:
    """Run the base case and every assumption low/high for both scenarios.

    Returns the base-case results (for the usual summary) and the sensitivity table:
    one row per assumption × level × metric with both means and the paired difference.
    """
    assumptions = assumptions if assumptions is not None else default_assumptions()
    base_v = scenario_variants(load_scenario(base_id))[0]
    alt_v = scenario_variants(load_scenario(alt_id))[0]
    seeds = run_seeds(base_v.config.experiment.base_seed, runs)
    cases: list[tuple[str, str, str, str, list[str]]] = [("base", "výchozí", "base", "", [])]
    for a in assumptions:
        for level_name, value in (("low", a.low), ("high", a.high)):
            cases.append((a.key, a.label, level_name, value, [f"{a.key}={value}"]))
    jobs = []
    variants: list[tuple[Variant, Variant]] = []
    for _, _, _, _, sets in cases:
        b = apply_sets([base_v], [*(extra_sets or []), *sets])[0]
        c = apply_sets([alt_v], [*(extra_sets or []), *sets])[0]
        variants.append((b, c))
        for v in (b, c):
            cfg = v.config.model_dump()
            jobs += [(cfg, seed, 600.0) for seed in seeds]
    results = run_jobs(jobs, workers, progress)
    rows = []
    base_results: list[VariantResult] = []
    n = len(seeds)
    for i, (key, label, level_name, value, _) in enumerate(cases):
        chunk = results[i * 2 * n : (i + 1) * 2 * n]
        rb = VariantResult(base_id, tuple(seeds), tuple(m for m, _ in chunk[:n]),
                           tuple(p for _, p in chunk[:n]))  # fmt: skip
        ra = VariantResult(alt_id, tuple(seeds), tuple(m for m, _ in chunk[n:]),
                           tuple(p for _, p in chunk[n:]))  # fmt: skip
        if key == "base":
            base_results = [rb, ra]
        table = compare_paired(rb, ra, level)
        by_metric = {str(r["metric"]): r for r in table.to_dict(orient="records")}
        for metric in SENSITIVITY_METRICS:
            row = by_metric.get(metric)
            if row is None:
                continue
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "level": level_name,
                    "value": value if len(value) < 40 else "",
                    "metric": metric,
                    "base": float(row[base_id]),
                    "alt": float(row[alt_id]),
                    "diff": float(row["diff"]),
                    "diff_low": float(row["diff_low"]),
                    "diff_high": float(row["diff_high"]),
                    "n": int(row["n"]),
                }
            )
    return base_results, pd.DataFrame(rows)
