"""Replications, confidence intervals, paired comparison; S9 underpass instead of the signal."""

from __future__ import annotations

import numpy as np
import pytest
from typer.testing import CliRunner

import i43sim.support.cli as cli
from i43sim.engine import SimulationEngine
from i43sim.support.config import (
    SimulationConfig,
    Variant,
    deep_merge,
    load_default_config_dict,
    load_inputs,
    load_road_data,
    load_scenario,
    scenario_variants,
)
from i43sim.support.experiments import (
    compare_paired,
    confidence_interval,
    flat_metrics,
    run_seeds,
    run_variant,
    summarize,
)


def test_run_seeds_reproducible_and_distinct() -> None:
    a = run_seeds(43, 5)
    assert a == run_seeds(43, 5) and len(set(a)) == 5
    assert run_seeds(44, 5) != a
    with pytest.raises(ValueError):
        run_seeds(1, 0)


def test_confidence_interval_student_t() -> None:
    ci = confidence_interval(np.array([1.0, 2.0, 3.0, 4.0, 5.0]), 0.95)
    # mean 3, s = 1.5811, t(0.975, 4) = 2.7764 → half width 1.9632
    assert ci.mean == pytest.approx(3.0)
    assert ci.high - ci.mean == pytest.approx(1.9632, abs=1e-3)
    assert ci.n == 5
    one = confidence_interval(np.array([7.0, np.nan]), 0.95)
    assert one.mean == 7.0 and one.n == 1 and np.isnan(one.low)


def short(scenario: str, **overrides: object) -> Variant:
    v = scenario_variants(load_scenario(scenario))[0]
    cfg = SimulationConfig.model_validate(
        deep_merge(
            v.config.model_dump(),
            deep_merge(
                {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 1500},
                 "demand": {"profile": "constant", "constant_vph": 1150}},
                overrides,
            ),
        )
    )  # fmt: skip
    return Variant(scenario_id=v.scenario_id, label=v.label, config=cfg)


def test_s9_underpass_replaces_the_signal() -> None:
    v = short("S9")
    e = SimulationEngine(v.config, load_road_data(), load_inputs(), seed=5)
    m = e.run().metrics
    assert e.signal is None and m.red_time_share == 0 and m.n_button_presses == 0
    under = [c for c in e.crossings if c.kind == "underpass"]
    assert len(under) == 1 and under[0].code == "P6"
    peds = e.pedestrians_table()
    p6 = peds[peds["crossing"] == "P6"]
    assert len(p6) > 10
    # nobody waits at an underpass; the walk includes the stairs (width 7 m + 40 m)
    started = p6[p6["t_start_s"].notna()]
    assert np.allclose(started["t_start_s"], started["t_arrive_s"], atol=1e-3)
    walk = (started["t_end_s"] - started["t_start_s"]).to_numpy()
    assert (walk >= 47 / 1.5 - 0.1).all() and (walk <= 47 / 1.0 + 0.1).all()
    assert set(p6["source"]) >= {"walk"}


def test_underpass_reduces_delay_compared_with_the_signal() -> None:
    base = run_variant(short("S0"), 3, 43)
    under = run_variant(short("S9"), 3, 43)
    table = compare_paired(base, under, 0.95).set_index("metric")
    assert table.loc["red_time_share", "S9"] == 0
    assert table.loc["mean_travel_time_s", "diff"] < 0  # faster without the signal
    assert table.loc["queue_zone_mean_m.semafor", "diff"] < 0
    s = summarize([base, under], 0.95)
    assert set(s["variant"]) == {"S0", "S9"} and (s["n"] <= 3).all()
    assert "queue_zone_mean_m.semafor" in flat_metrics(base.runs[0])
    with pytest.raises(ValueError):
        compare_paired(base, run_variant(short("S9"), 3, 44), 0.95)


def test_cli_compare(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import functools

    import i43sim.support.report as report

    monkeypatch.setattr(cli, "OUTPUT_DIR", tmp_path)
    # never touch the real experiments / web page from a test
    monkeypatch.setattr(
        report, "save_experiment", functools.partial(report.save_experiment, root=tmp_path / "exp")
    )
    monkeypatch.setattr(cli, "_rebuild_report", lambda: None)
    sets = ["window.warmup_s=60", "window.duration_s=600", "window.start_clock=07:00"]
    args = ["compare", "-s", "S0", "-s", "S9", "-n", "2"]
    for x in sets:
        args += ["--set", x]
    res = CliRunner().invoke(cli.app, args)
    assert res.exit_code == 0, res.output
    assert "S9 proti S0" in res.output
    assert list((tmp_path / "compare").glob("*.csv"))
    assert list((tmp_path / "exp").glob("*/experiment.json"))
    assert "underpass_point" not in load_default_config_dict()["pedestrians"]  # S0 has the signal
