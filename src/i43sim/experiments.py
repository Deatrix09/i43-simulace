"""Replikace, intervaly spolehlivosti, párové porovnání, sweep, citlivost a validace."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from scipy import stats

from i43sim.catalog import apply_sets
from i43sim.config import (
    DATA_DIR,
    Variant,
    load_default_config,
    load_inputs,
    load_road_data,
    load_scenario,
    scenario_variants,
)
from i43sim.metrics import RunMetrics

LONDIN_FILE: Final = DATA_DIR / "validation" / "londin2022_zdrzeni_pondeli_rano.csv"
CONGESTED_MIN: Final = 2.0

# Metriky vyhodnocované v citlivostní analýze (rozdíl alt − base pro každý předpoklad)
SENSITIVITY_METRICS: Final = (
    "mean_travel_time_s",  # celková průměrná doba průjezdu [s] (hlavní graf tornádo)
    "mean_delay_s",  # průměrné zdržení oproti volné jízdě [s]
    "max_queue_length_m",  # nejdelší kolona v úseku [m]
    "max_entry_queue_veh",  # maximum aut čekajících před Lažany [voz]
    "bus_travel_time_s",  # průměrná doba průjezdu autobusů IDS JMK [s]
)


# ========================================================================= replications & CIs


@dataclass(frozen=True, slots=True)
class ConfidenceInterval:
    """Výběrový průměr s oboustranným Studentovým t-intervalem spolehlivosti."""

    mean: float  # výběrový průměr přes všechny replikace (seedy)
    low: float  # dolní mez oboustranného intervalu spolehlivosti (IS)
    high: float  # horní mez oboustranného intervalu spolehlivosti (IS)
    level: float  # hladina spolehlivosti (typicky 0.95 = 95% IS)
    n: int  # počet platných replikací použitých pro výpočet


@dataclass(frozen=True, slots=True)
class VariantResult:
    """Všechny replikace jedné varianty scénáře."""

    label: str
    seeds: tuple[int, ...]
    runs: tuple[RunMetrics, ...]
    profiles: tuple[pd.DataFrame, ...] = ()


def run_seeds(base_seed: int, runs: int) -> list[int]:
    """Vygeneruje ``runs`` nezávislých 32bitových seedů ze základu ``base_seed``."""
    if runs < 1:
        raise ValueError("runs must be >= 1")
    return [int(c.generate_state(1)[0]) for c in np.random.SeedSequence(base_seed).spawn(runs)]


def confidence_interval(samples: NDArray[np.float64], level: float) -> ConfidenceInterval:
    """Studentův t-interval spolehlivosti průměru (nekonečné hodnoty ignoruje)."""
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
    """Počet replikací pro pološířku IS ≤ ``rel`` × |průměr| (vzorec FHWA)."""
    x = np.asarray(samples, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size < 2 or abs(float(x.mean())) < 1e-12:
        return 0
    t = float(stats.t.ppf(0.5 + level / 2, x.size - 1))
    n = (t * float(x.std(ddof=1)) / (rel * abs(float(x.mean())))) ** 2
    return max(int(x.size), math.ceil(n))


def flat_metrics(m: RunMetrics) -> dict[str, float]:
    """Zploští skalární a slovníková pole :class:`RunMetrics` na čísla ``name.key``."""
    out: dict[str, float] = {}
    for f in fields(m):
        v = getattr(m, f.name)
        if isinstance(v, dict):
            for k, x in v.items():
                out[f"{f.name}.{k}"] = float(x)
        elif isinstance(v, int | float):
            out[f.name] = float(v)
    return out


def precision_report(
    results: list[VariantResult], metric: str, level: float, rel: float = 0.05
) -> list[dict[str, float | int | str]]:
    """Relativní pološířka IS a potřebný počet běhů podle varianty pro ``metric``."""
    out: list[dict[str, float | int | str]] = []
    for r in results:
        x = np.array([flat_metrics(m).get(metric, np.nan) for m in r.runs], dtype=np.float64)
        ci = confidence_interval(x, level)
        half = (ci.high - ci.low) / 2 if ci.n > 1 else float("nan")
        out.append(
            {
                "variant": r.label,
                "runs": ci.n,
                "rel_half_width": half / abs(ci.mean) if ci.mean else float("nan"),
                "required_runs": required_runs(x, level, rel),
            }
        )
    return out


def _run_one(job: tuple[dict[str, object], int, float]) -> tuple[RunMetrics, pd.DataFrame]:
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
    """Spustí replikace sekvenčně nebo v poolu procesů se zachováním pořadí úloh."""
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
    """Spustí ``runs`` replikací varianty ``variant`` bez exportu trajektorií."""
    seeds = run_seeds(base_seed, runs)
    cfg = variant.config.model_dump()
    res = run_jobs([(cfg, seed, bin_s) for seed in seeds], workers, progress)
    return VariantResult(
        variant.label, tuple(seeds), tuple(m for m, _ in res), tuple(p for _, p in res)
    )


def summarize(results: list[VariantResult], level: float) -> pd.DataFrame:
    """Průměr a meze intervalu spolehlivosti pro každou dvojici varianta × metrika."""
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
    """Párové porovnání ``other − base`` se společnými náhodnými čísly."""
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


# ========================================================================= sweep


def sweep_table(
    by_level: dict[tuple[str, int], VariantResult], baseline: str, level: float = 0.95
) -> pd.DataFrame:
    """Agreguje výsledky intenzitního sweepu do jedné tabulky s párovými rozdíly."""
    from i43sim.report import METRICS

    rows = []
    for (sid, vph), res in by_level.items():
        summary = summarize([res], level)
        summary = summary[summary["metric"].isin(METRICS)]
        base = by_level.get((baseline, vph))
        diff = (
            compare_paired(base, res, level)[["metric", "diff", "diff_low", "diff_high"]].set_index(
                "metric"
            )
            if base is not None and sid != baseline
            else None
        )
        diffs: dict[str, dict[str, float]] = (
            {str(k): {str(c): float(v) for c, v in row.items()} for k, row in diff.iterrows()}
            if diff is not None
            else {}
        )
        nan = float("nan")
        for r in summary.itertuples(index=False):
            d = diffs.get(str(r.metric))
            rows.append(
                {
                    "scenario": sid,
                    "vph": vph,
                    "metric": r.metric,
                    "mean": r.mean,
                    "ci_low": r.ci_low,
                    "ci_high": r.ci_high,
                    "n": r.n,
                    "diff": float(d["diff"]) if d is not None else nan,
                    "diff_low": float(d["diff_low"]) if d is not None else nan,
                    "diff_high": float(d["diff_high"]) if d is not None else nan,
                }
            )
    return pd.DataFrame(rows)


def break_point(rows: pd.DataFrame, threshold_s: float = 120.0) -> float | None:
    """První intenzita [voz/h], kdy průměrné zdržení dosáhne ``threshold_s`` (interpolace)."""
    r = rows.sort_values("vph")
    v, m = r["vph"].to_numpy(float), r["mean"].to_numpy(float)
    for i in range(len(v)):
        if m[i] < threshold_s:
            continue
        if i == 0:
            return float(v[0])
        return float(v[i - 1] + (threshold_s - m[i - 1]) / (m[i] - m[i - 1]) * (v[i] - v[i - 1]))
    return None


# ========================================================================= sensitivity


@dataclass(frozen=True, slots=True)
class Assumption:
    """Jeden předpoklad modelu testovaný na nízké a vysoké hodnotě."""

    key: str
    label: str
    low: str
    high: str
    note: str = ""


def _peak_profile(factor: float) -> str:
    profile = load_default_config().demand.scale_profile
    peak = max(range(len(profile)), key=lambda i: profile[i][2])
    periods = [[a, b, factor if i == peak else f] for i, (a, b, f) in enumerate(profile)]
    return json.dumps(periods)


def default_assumptions() -> list[Assumption]:
    """Předpoklady měněné v citlivostní analýze po jednom parametru."""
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
    """Spustí citlivostní analýzu rozdílu ``alt − base`` po jednom parametru."""
    assumptions = assumptions if assumptions is not None else default_assumptions()
    base_v = scenario_variants(load_scenario(base_id))[0]
    alt_v = scenario_variants(load_scenario(alt_id))[0]
    seeds = run_seeds(base_v.config.experiment.base_seed, runs)
    cases: list[tuple[str, str, str, str, list[str]]] = [("base", "výchozí", "base", "", [])]
    for a in assumptions:
        for level_name, value in (("low", a.low), ("high", a.high)):
            cases.append((a.key, a.label, level_name, value, [f"{a.key}={value}"]))
    jobs = []
    for _, _, _, _, sets in cases:
        b = apply_sets([base_v], [*(extra_sets or []), *sets])[0]
        c = apply_sets([alt_v], [*(extra_sets or []), *sets])[0]
        for v in (b, c):
            cfg = v.config.model_dump()
            jobs += [(cfg, seed, 600.0) for seed in seeds]
    results = run_jobs(jobs, workers, progress)
    rows = []
    base_results: list[VariantResult] = []
    n = len(seeds)
    for i, (key, label, level_name, value, _) in enumerate(cases):
        chunk = results[i * 2 * n : (i + 1) * 2 * n]
        rb = VariantResult(
            base_id, tuple(seeds), tuple(m for m, _ in chunk[:n]), tuple(p for _, p in chunk[:n])
        )
        ra = VariantResult(
            alt_id, tuple(seeds), tuple(m for m, _ in chunk[n:]), tuple(p for _, p in chunk[n:])
        )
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


# ========================================================================= validation (Londin 2022)


def load_reference(path: Path = LONDIN_FILE) -> pd.DataFrame:
    """Načte referenční křivku pondělního rána podle měření Londin 2022."""
    df = pd.read_csv(path, comment="#")
    return pd.DataFrame(
        {
            "clock": df["cas"].astype(str).map(lambda c: c.zfill(5)),
            "delay_min": df["zdrzeni_min"].astype(float),
            "restricted_km": df["delka_omezene_dopravy_km"].astype(float),
        }
    )


def profile_ci(
    result: VariantResult, column: str, level: float = 0.95, scale: float = 1.0
) -> pd.DataFrame:
    """Průměr a IS přes seedy pro jeden sloupec ``time_profile`` po časových oknech."""
    if not result.profiles:
        return pd.DataFrame(columns=["clock", "mean", "low", "high", "n"])
    table = pd.concat([p[["clock", column]].assign(seed=i) for i, p in enumerate(result.profiles)])
    rows = []
    for clock, g in table.groupby("clock", sort=True):
        ci = confidence_interval(g[column].to_numpy(np.float64) * scale, level)
        rows.append({"clock": clock, "mean": ci.mean, "low": ci.low, "high": ci.high, "n": ci.n})
    return pd.DataFrame(rows)


def _first_last(clocks: pd.Series, values: pd.Series) -> tuple[str, str]:
    over = clocks[values.to_numpy() >= CONGESTED_MIN]
    if over.empty:
        return "", ""
    return str(over.iloc[0]), str(over.iloc[-1])


def _clock_of_max(df: pd.DataFrame, column: str) -> str:
    if df.empty:
        return ""
    return str(df["clock"].iloc[int(np.nanargmax(df[column].to_numpy(np.float64)))])


def compare_to_reference(
    model: pd.DataFrame, reference: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Spojí zdržení modelu [min] s referencí Londin 2022 a spočítá statistiky odchylek."""
    joined = reference.merge(model, on="clock", how="left").rename(
        columns={
            "mean": "model_min",
            "low": "model_low",
            "high": "model_high",
            "delay_min": "ref_min",
        }
    )
    joined["diff_min"] = joined["model_min"] - joined["ref_min"]
    ok = joined.dropna(subset=["model_min"])
    diff = ok["diff_min"].to_numpy(np.float64)
    nan = float("nan")
    corr = (
        float(np.corrcoef(ok["model_min"], ok["ref_min"])[0, 1])
        if len(ok) > 2 and ok["model_min"].std() > 0
        else nan
    )
    onset_m, end_m = _first_last(ok["clock"], ok["model_min"])
    onset_r, end_r = _first_last(joined["clock"], joined["ref_min"])
    # Souhrnné statistiky srovnání průběhu zdržení modelu s referenčním měřením Londin 2022
    stats = {
        "bins": len(ok),  # počet srovnatelných 10min časových oken
        "bias_min": float(diff.mean()) if diff.size else nan,  # odchylka model−měření [min]
        "rmse_min": float(math.sqrt(float((diff**2).mean()))) if diff.size else nan,  # RMSE [min]
        "corr": corr,  # Pearsonova korelace časových průběhů [-]
        "peak_model": _clock_of_max(ok, "model_min"),  # čas maxima zdržení v modelu (HH:MM)
        "peak_ref": _clock_of_max(joined, "ref_min"),  # čas maxima zdržení v měření (HH:MM)
        "peak_model_min": float(ok["model_min"].max()) if len(ok) else nan,  # špička modelu [min]
        "peak_ref_min": float(joined["ref_min"].max()),  # špička referenčního měření [min]
        "onset_model": onset_m,  # začátek kolony (zdržení ≥ práh) v modelu
        "onset_ref": onset_r,  # začátek kolony v měření
        "end_model": end_m,  # konec kolony v modelu
        "end_ref": end_r,  # konec kolony v měření
        "threshold_min": CONGESTED_MIN,  # práh zdržení [min] definující začátek/konec kolony
    }
    return joined, stats
