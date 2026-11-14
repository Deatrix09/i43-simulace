"""Matplotlib charts of stored experiments (notebook): render without errors, sane tables."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import pandas as pd
import pytest

matplotlib.use("Agg")

from i43sim.config import SimulationConfig, Variant, deep_merge, load_scenario, scenario_variants
from i43sim.experiments import run_variant
from i43sim.sensitivity import Assumption, run_sensitivity
from i43sim.store import load_experiment, save_experiment
from i43sim.validation import compare_to_reference, load_reference, profile_ci
from i43sim.viz.experiments import (
    headline_table,
    metrics_table,
    plot_paired,
    plot_profile,
    plot_spread,
    plot_tornado,
    plot_validation,
    scenario_color,
)

SHORT = ["window.start_clock=06:50", "window.warmup_s=600", "window.duration_s=1800"]


def short(sid: str) -> Variant:
    v = scenario_variants(load_scenario(sid))[0]
    cfg = SimulationConfig.model_validate(
        deep_merge(v.config.model_dump(),
                   {"window": {"start_clock": "06:50", "warmup_s": 600, "duration_s": 1800}})
    )  # fmt: skip
    return Variant(scenario_id=v.scenario_id, label=v.label, config=cfg)


@pytest.fixture(scope="module")
def exp(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    a = run_variant(short("S0"), 2, 43)
    b = run_variant(short("S9"), 2, 43)
    _, sens = run_sensitivity(
        "S0", "S9", [Assumption("signal.red_duration_s", "červená", "10", "25")], 2, 1,
        extra_sets=SHORT,
    )  # fmt: skip
    ref = load_reference()
    joined, stats = compare_to_reference(profile_ci(a, "delay_s", 0.95, 1 / 60), ref)
    d = save_experiment(
        "t", "compare", "T", [{"id": "S0", "name": "", "description": "", "sets": []},
                              {"id": "S9", "name": "", "description": "", "sets": []}],
        [a, b], baseline="S0", root=Path(tmp_path_factory.mktemp("exp")),
        extra={"reference": ref, "validation": joined, "validation_stats": pd.DataFrame([stats]),
               "sensitivity": sens},
    )  # fmt: skip
    return load_experiment(d)


def test_tables(exp: dict[str, object]) -> None:
    h = headline_table(exp)
    assert {"S0", "S9", "rozdíl", "závěr"} <= set(h.columns) and len(h) > 5
    assert set(h["závěr"]) <= {"lepší", "horší", "bez rozdílu"}
    m = metrics_table(exp)
    assert list(m.columns) == ["S0", "S9"] and "Průměrná doba průjezdu [min]" in m.index


def test_charts_render(exp: dict[str, object]) -> None:
    for fig in (
        plot_paired(exp),
        plot_profile(exp, "delay_s", t0="06:50", t1="07:30"),
        plot_profile(exp, "congested_m"),
        plot_validation(exp),
        plot_spread(exp, "mean_travel_time_s"),
        plot_tornado(exp, "mean_travel_time_s"),
    ):
        fig.canvas.draw()  # renders without errors
        assert fig.axes


def test_colours_follow_the_scenario() -> None:
    assert scenario_color("S0") == "#2a78d6" and scenario_color("S9") == "#eb6834"
    assert scenario_color("S0{signal.red_duration_s=25}") == scenario_color("S0")
