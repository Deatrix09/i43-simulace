"""Comparison of the course of the morning with measured data (DP Londin 2022).

Only a comparison, not a validation or calibration: the measurement (Google Maps, tab. 3)
comes from the covid period, delays were smaller than today then and cannot be verified
now (zadavatel 11/2026).

Reference: ``data/validation/londin2022_zdrzeni_pondeli_rano.csv`` – Monday morning
6:00–9:00 in 10-min steps, direction Svitavy → Brno (= modelled direction), Google Maps
"typical traffic": length of restricted traffic [km] and the resulting "zdržení" [min]
(the author's travel time through the restricted stretch at 60 / 45 / 15 km/h).

The model side is the mean travel time *minus the free-flow time* of vehicles arriving at
the entry in the bin (incl. waiting before the model start), averaged over seeds, with a
Student-t CI. The definitions are not identical (Londin's stretch is longer, 4.5–5.9 km,
and his "zdržení" is a travel time at assumed speeds), so the comparison is about the
**timing** of the congestion (onset, peak, end) first and the magnitude second.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Final

import numpy as np
import pandas as pd

from i43sim.config import DATA_DIR
from i43sim.experiments import VariantResult, confidence_interval

LONDIN_FILE: Final = DATA_DIR / "validation" / "londin2022_zdrzeni_pondeli_rano.csv"
#: a bin counts as congested from this delay on [min]
CONGESTED_MIN: Final = 2.0


def load_reference(path: Path = LONDIN_FILE) -> pd.DataFrame:
    """Reference table: ``clock`` (HH:MM), ``delay_min``, ``restricted_km``."""
    df = pd.read_csv(path, comment="#")
    clock = df["cas"].astype(str).map(lambda c: c.zfill(5))
    return pd.DataFrame(
        {
            "clock": clock,
            "delay_min": df["zdrzeni_min"].astype(float),
            "restricted_km": df["delka_omezene_dopravy_km"].astype(float),
        }
    )


def profile_ci(
    result: VariantResult, column: str, level: float = 0.95, scale: float = 1.0
) -> pd.DataFrame:
    """Mean and CI over seeds of one profile column per clock bin (× ``scale``)."""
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
    i = int(np.nanargmax(df[column].to_numpy(np.float64)))
    return str(df["clock"].iloc[i])


def compare_to_reference(
    model: pd.DataFrame, reference: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Join model delay [min] (``profile_ci`` output) with the reference on the clock.

    Returns the joined table (clock, model mean/low/high, reference, difference) and summary
    statistics: bias, RMSE, Pearson correlation of the shapes, peak / onset / end times.
    """
    joined = reference.merge(model, on="clock", how="left")
    joined = joined.rename(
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
    stats = {
        "bins": len(ok),
        "bias_min": float(diff.mean()) if diff.size else nan,
        "rmse_min": float(math.sqrt(float((diff**2).mean()))) if diff.size else nan,
        "corr": corr,
        "peak_model": _clock_of_max(ok, "model_min"),
        "peak_ref": _clock_of_max(joined, "ref_min"),
        "peak_model_min": float(ok["model_min"].max()) if len(ok) else nan,
        "peak_ref_min": float(joined["ref_min"].max()),
        "onset_model": onset_m,
        "onset_ref": onset_r,
        "end_model": end_m,
        "end_ref": end_r,
        "threshold_min": CONGESTED_MIN,
    }
    return joined, stats
