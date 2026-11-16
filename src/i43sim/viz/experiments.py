"""Matplotlib charts of stored experiments (notebook ``notebooks/analyza_scenaru.ipynb``).

Responsibility: the same views as the comparison page of the viewer, for notebooks and the
written report – from an experiment loaded by :func:`i43sim.store.load_experiment`:

* :func:`plot_paired` – forest plot: paired difference other − baseline with 95 % CI,
* :func:`plot_profile` – course of the morning per scenario with CI bands (+ observation),
* :func:`plot_validation` – model − observation per 10 min,
* :func:`plot_spread` – every run (dot), mean and CI per scenario,
* :func:`plot_tornado` – sensitivity of the paired difference to each assumption,
* :func:`headline_table` / :func:`metrics_table` – the numbers as tables.

Colours follow the scenario (fixed mapping, never by position): S0 blue, S9 orange, … from
the validated light-mode palette of :mod:`i43sim.viz.style`; the observation is neutral ink.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from i43sim.experiments import confidence_interval
from i43sim.report import METRICS, PROFILE_COLUMNS
from i43sim.viz.style import (
    FONT,
    INK_MUTED,
    INK_PRIMARY,
    INK_SECONDARY,
    SURFACE,
    cz,
    style_axes,
)

#: scenario → colour (validated light palette slots, fixed order)
SLOTS = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6")
ORDER = ("S0", "S9", "S1", "S4", "S2", "S3", "S5", "S6", "S7", "S8")
BETTER = "#2a78d6"  # diverging pair: model below / above the observation
WORSE = "#eb6834"


def scenario_color(sid: str) -> str:
    """Stable colour of a scenario id."""
    base = sid.split("[")[0].split("{")[0]
    i = ORDER.index(base) if base in ORDER else len(ORDER)
    return SLOTS[i % len(SLOTS)]


def _figure(width: float, height: float) -> tuple[Figure, Axes]:
    fig = Figure(figsize=(width, height), facecolor=SURFACE, layout="constrained")
    ax = fig.add_subplot()
    for t in (ax.title, ax.xaxis.label, ax.yaxis.label):
        t.set_fontfamily(FONT)
    return fig, ax


def _minutes(clock: str) -> int:
    h, m = clock.split(":")
    return int(h) * 60 + int(m)


def _clock(x: float, _pos: object = None) -> str:
    return f"{int(x // 60)}:{int(x % 60):02d}"


def _title(ax: Axes, title: str, subtitle: str = "") -> None:
    ax.set_title(title, loc="left", fontsize=12, color=INK_PRIMARY, fontweight="bold", pad=18)
    if subtitle:
        ax.text(0, 1.02, subtitle, transform=ax.transAxes, fontsize=9, color=INK_SECONDARY)


def scenarios(exp: dict[str, Any]) -> list[str]:
    """Scenario ids of an experiment, baseline first."""
    return [str(s["id"]) for s in exp["meta"]["scenarios"]]


def headline_table(exp: dict[str, Any], metrics: list[str] | None = None) -> pd.DataFrame:
    """Baseline, other scenario and paired difference [95 % CI] in display units."""
    paired: pd.DataFrame | None = exp.get("paired")
    if paired is None or paired.empty:
        return pd.DataFrame()
    keys = metrics or [m for m in METRICS if m in set(paired["metric"])]
    rows = []
    base = exp["meta"]["baseline"]
    for _, r in paired[paired["metric"].isin(keys)].iterrows():
        info = METRICS[str(r["metric"])]
        k = float(info["scale"])
        lo, hi = float(r["diff_low"]) * k, float(r["diff_high"]) * k
        significant = np.isfinite(lo) and np.isfinite(hi) and lo * hi > 0
        better = (float(r["diff"]) < 0) == bool(info["lower_better"])
        rows.append(
            {
                "metrika": f"{info['label']} [{info['unit']}]",
                base: round(float(r["base"]) * k, 1),
                str(r["other"]): round(float(r["other_value"]) * k, 1),
                "rozdíl": round(float(r["diff"]) * k, 1),
                "95% IS rozdílu": f"[{cz(lo, 1)}; {cz(hi, 1)}]",
                "závěr": ("lepší" if better else "horší") if significant else "bez rozdílu",
            }
        )
    order = {f"{METRICS[m]['label']} [{METRICS[m]['unit']}]": i for i, m in enumerate(keys)}
    return (
        pd.DataFrame(rows).sort_values("metrika", key=lambda s: s.map(order)).reset_index(drop=True)
    )


def metrics_table(exp: dict[str, Any]) -> pd.DataFrame:
    """Mean [95 % CI] of every catalogued metric per scenario (display units)."""
    summary: pd.DataFrame = exp["summary"]
    out: dict[str, dict[str, str]] = {}
    for key, info in METRICS.items():
        k = float(info["scale"])
        row = {}
        for sid in scenarios(exp):
            r = summary[(summary["variant"] == sid) & (summary["metric"] == key)]
            if r.empty or not np.isfinite(r["mean"].iloc[0]):
                continue
            m, lo, hi = (float(r[c].iloc[0]) * k for c in ("mean", "ci_low", "ci_high"))
            row[sid] = f"{cz(m, 1)}  [{cz(lo, 1)}; {cz(hi, 1)}]"
        if row:
            out[f"{info['label']} [{info['unit']}]"] = row
    return pd.DataFrame(out).T


def plot_paired(exp: dict[str, Any], metrics: list[str] | None = None) -> Figure:
    """Forest plot: relative paired difference (other − baseline) / baseline with 95 % CI."""
    table: pd.DataFrame = exp["paired"]
    keys = metrics or [
        "mean_travel_time_s", "mean_delay_s", "max_queue_length_m", "max_entry_queue_veh",
        "bus_travel_time_s", "stops_per_vehicle", "throughput_vph",
    ]  # fmt: skip
    rows = table[table["metric"].isin(keys)].copy()
    rows["order"] = rows["metric"].map({k: i for i, k in enumerate(keys)})
    rows = rows.sort_values("order", ascending=False)
    fig, ax = _figure(9, 0.55 * len(rows) + 1.6)
    y = np.arange(len(rows))
    base = rows["base"].to_numpy(np.float64)
    rel = 100 * rows["diff"].to_numpy(np.float64) / base
    lo = 100 * rows["diff_low"].to_numpy(np.float64) / base
    hi = 100 * rows["diff_high"].to_numpy(np.float64) / base
    other = str(rows["other"].iloc[0])
    color = scenario_color(other)
    ax.hlines(y, lo, hi, color=color, linewidth=2.5)
    ax.plot(rel, y, "o", color=color, markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
    ax.axvline(0, color=INK_SECONDARY, linewidth=1)
    labels = [f"{METRICS[m]['label']}" for m in rows["metric"]]
    ax.set_yticks(y, labels)
    for yi, r, (_, row) in zip(y, rel, rows.iterrows(), strict=True):
        info = METRICS[str(row["metric"])]
        k = float(info["scale"])
        before, after = float(row["base"]) * k, float(row["other_value"]) * k
        txt = f"{cz(before, 1)} → {cz(after, 1)} {info['unit']}"
        ax.annotate(txt, (r, yi), xytext=(0, 9), textcoords="offset points", ha="center",
                    fontsize=8, color=INK_SECONDARY)  # fmt: skip
    ax.set_xlabel(f"změna proti {exp['meta']['baseline']} [%] (95% IS párového rozdílu)")
    style_axes(ax, "x")
    _title(ax, f"{other} proti {exp['meta']['baseline']}: o kolik se metriky změní",
           f"{exp['meta']['runs_per_scenario']} párových běhů se stejnými seedy")  # fmt: skip
    return fig


def _profile_ci(profiles: pd.DataFrame, sid: str, column: str, scale: float) -> pd.DataFrame:
    g = profiles[profiles["scenario"] == sid]
    rows = []
    for clock, gg in g.groupby("clock", sort=True):
        ci = confidence_interval(gg[column].to_numpy(np.float64) * scale, 0.95)
        rows.append({"t": _minutes(str(clock)), "mean": ci.mean, "low": ci.low, "high": ci.high})
    return pd.DataFrame(rows)


def plot_profile(
    exp: dict[str, Any], column: str = "delay_s", reference: bool = True, t0: str = "06:00",
    t1: str = "10:00",
) -> Figure:  # fmt: skip
    """Course of the morning: mean per scenario with its 95 % CI band (+ observation)."""
    info = PROFILE_COLUMNS[column]
    fig, ax = _figure(10, 4.2)
    a, b = _minutes(t0), _minutes(t1)
    profiles: pd.DataFrame = exp["profiles"]
    for sid in scenarios(exp):
        p = _profile_ci(profiles, sid, column, float(info["scale"]))
        p = p[(p["t"] >= a) & (p["t"] <= b)]
        if p.empty:
            continue
        c = scenario_color(sid)
        ax.fill_between(p["t"], p["low"].fillna(p["mean"]), p["high"].fillna(p["mean"]),
                        color=c, alpha=0.18, linewidth=0)  # fmt: skip
        ax.plot(p["t"], p["mean"], color=c, linewidth=2, label=sid)
    ref: pd.DataFrame | None = exp.get("reference")
    if reference and column == "delay_s" and ref is not None and not ref.empty:
        t = ref["clock"].map(_minutes)
        ax.plot(t, ref["delay_min"], "--o", color=INK_PRIMARY, linewidth=1.3, markersize=4,
                label="Londin 2022 (měření z doby covidu, jen srovnání)")  # fmt: skip
    ax.set_xlim(a, b + 8)
    ax.xaxis.set_major_formatter(_clock)
    ax.set_xticks(range(a, b + 1, 30))
    ax.set_ylabel(f"{info['label']} [{info['unit']}]")
    ax.set_ylim(bottom=0)
    style_axes(ax, "y")
    ax.legend(frameon=False, fontsize=9, loc="upper right", labelcolor=INK_SECONDARY)
    _title(ax, str(info["label"]), "čára = průměr běhů, pásmo = 95% interval spolehlivosti")
    return fig


def plot_validation(exp: dict[str, Any]) -> Figure:
    """Model − observation per 10 min (positive = the model overestimates the delay)."""
    val: pd.DataFrame = exp["validation"]
    stats = exp["validation_stats"].iloc[0]
    fig, ax = _figure(10, 3.6)
    t = val["clock"].map(_minutes).to_numpy()
    d = val["diff_min"].to_numpy(np.float64)
    ax.bar(t, d, width=8, color=np.where(d > 0, WORSE, BETTER))
    ax.axhline(0, color=INK_SECONDARY, linewidth=1)
    ax.xaxis.set_major_formatter(_clock)
    ax.set_xticks(range(int(t.min()), int(t.max()) + 1, 30))
    ax.set_ylabel("model − měření Londin [min]")
    style_axes(ax, "y")
    _title(
        ax,
        "Srovnání s měřením Londin 2022 (doba covidu, jen srovnání): model − měření",
        f"vrchol model {stats['peak_model']} ({cz(float(stats['peak_model_min']), 1)} min) × "
        f"Londin {stats['peak_ref']} ({cz(float(stats['peak_ref_min']), 1)} min); "
        f"odchylka {cz(float(stats['bias_min']), 1)} min, RMSE {cz(float(stats['rmse_min']), 1)} "
        f"min, korelace {cz(float(stats['corr']), 2)}",
    )
    return fig


def plot_spread(exp: dict[str, Any], metric: str = "mean_travel_time_s") -> Figure:
    """Every run as a dot, the mean (tick) and its 95 % CI (bar) per scenario."""
    info = METRICS[metric]
    k = float(info["scale"])
    runs: pd.DataFrame = exp["runs"]
    sids = scenarios(exp)
    fig, ax = _figure(9, 0.8 * len(sids) + 1.4)
    rng = np.random.default_rng(0)  # jitter only, does not touch the data
    for i, sid in enumerate(sids):
        v = runs.loc[runs["scenario"] == sid, metric].to_numpy(np.float64) * k
        c = scenario_color(sid)
        ax.scatter(v, i + rng.uniform(-0.12, 0.12, v.size), s=36, color=c,
                   edgecolor=SURFACE, linewidth=1.5, zorder=3)  # fmt: skip
        ci = confidence_interval(v, 0.95)
        ax.hlines(i, ci.low, ci.high, color=INK_PRIMARY, linewidth=3, zorder=2)
        ax.vlines(ci.mean, i - 0.25, i + 0.25, color=INK_PRIMARY, linewidth=2)
        ax.annotate(f"{cz(ci.mean, 1)} {info['unit']}", (ci.mean, i + 0.28), ha="center",
                    fontsize=9, color=INK_PRIMARY)  # fmt: skip
    ax.set_yticks(range(len(sids)), sids)
    ax.set_ylim(-0.6, len(sids) - 0.3)
    ax.set_xlabel(f"{info['label']} [{info['unit']}]")
    style_axes(ax, "x")
    _title(ax, f"Rozptyl běhů: {info['label'].lower()}",
           "bod = jeden běh (seed), svislá čárka = průměr, úsečka = 95% IS")  # fmt: skip
    return fig


def plot_tornado(exp: dict[str, Any], metric: str = "mean_travel_time_s") -> Figure:
    """Sensitivity: paired difference at the low (●) and high (■) value of each assumption."""
    sens: pd.DataFrame = exp["sensitivity"]
    info = METRICS[metric]
    k = float(info["scale"])
    t = sens[sens["metric"] == metric]
    base = t[t["level"] == "base"]
    rows = []
    for key, g in t[t["level"] != "base"].groupby("key", sort=False):
        lo = g[g["level"] == "low"].iloc[0]
        hi = g[g["level"] == "high"].iloc[0]
        rows.append((str(lo["label"]), lo, hi, abs(float(hi["diff"]) - float(lo["diff"]))))
        del key
    rows.sort(key=lambda r: r[3])
    fig, ax = _figure(10, 0.55 * len(rows) + 1.8)
    for i, (_label, lo, hi, _span) in enumerate(rows):
        a, b = float(lo["diff"]) * k, float(hi["diff"]) * k
        ax.barh(i, b - a, left=a, height=0.5, color="#86b6ef", alpha=0.5)
        for row, dy, marker, col in ((lo, -0.12, "o", "#5598e7"), (hi, 0.12, "s", "#184f95")):
            x = float(row["diff"]) * k
            ax.hlines(i + dy, float(row["diff_low"]) * k, float(row["diff_high"]) * k,
                      color=INK_MUTED, linewidth=1.2)  # fmt: skip
            ax.plot(x, i + dy, marker, color=col, markersize=7, markeredgecolor=SURFACE)
    ax.axvline(0, color=INK_PRIMARY, linewidth=1.2)
    if not base.empty:
        bv = float(base["diff"].iloc[0]) * k
        ax.axvline(bv, color=INK_SECONDARY, linewidth=1.2, linestyle="--")
        ax.annotate(f"výchozí {cz(bv, 1)} {info['unit']}", (bv, len(rows) - 0.4), ha="center",
                    fontsize=9, color=INK_SECONDARY)  # fmt: skip
    ax.set_yticks(range(len(rows)), [r[0] for r in rows])
    ax.set_ylim(-0.7, len(rows) + 0.1)
    other, base_id = scenarios(exp)[1], scenarios(exp)[0]
    ax.set_xlabel(f"rozdíl {other} − {base_id}: {info['label'].lower()} [{info['unit']}]")
    style_axes(ax, "x")
    _title(ax, "Citlivost: platí závěr i při jiných předpokladech?",
           "● nízká a ■ vysoká hodnota předpokladu, úsečky = 95% IS, 0 = žádný rozdíl")  # fmt: skip
    return fig
