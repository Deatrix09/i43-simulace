"""Time profiles, validation against Londin 2022, experiment store, sensitivity, page data."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from i43sim.config import (
    SimulationConfig,
    Variant,
    deep_merge,
    load_inputs,
    load_road_data,
    load_scenario,
    scenario_variants,
)
from i43sim.engine import SimulationEngine
from i43sim.experiments import run_variant
from i43sim.report import build
from i43sim.sensitivity import Assumption, run_sensitivity
from i43sim.store import list_experiments, load_experiment, save_experiment
from i43sim.validation import compare_to_reference, load_reference, profile_ci

SHORT = ["window.start_clock=06:50", "window.warmup_s=600", "window.duration_s=1800"]


def short(scenario: str) -> Variant:
    v = scenario_variants(load_scenario(scenario))[0]
    cfg = SimulationConfig.model_validate(
        deep_merge(
            v.config.model_dump(),
            {"window": {"start_clock": "06:50", "warmup_s": 600, "duration_s": 1800}},
        )
    )
    return Variant(scenario_id=v.scenario_id, label=v.label, config=cfg)


def test_time_profile_bins_and_delay() -> None:
    v = short("S0")
    e = SimulationEngine(v.config, load_road_data(), load_inputs(), seed=3)
    m = e.run().metrics
    p = e.time_profile(600)
    # bins aligned to the clock, the first one starts at 06:50
    assert list(p["clock"][:3]) == ["06:50", "07:00", "07:10"]
    assert e.free_flow_s == pytest.approx(m.free_flow_time_s) and 120 < e.free_flow_s < 250
    ok = p.dropna(subset=["travel_s"])
    assert np.allclose(ok["delay_s"], ok["travel_s"] - e.free_flow_s)
    assert (p["red_share"].between(0, 1)).all() and (p["congested_m"] >= p["queue_m"] - 1e-9).all()
    assert int(p["n"].sum()) == len(e.metrics.exits)
    assert m.mean_delay_s == pytest.approx(m.mean_travel_time_s - m.free_flow_time_s)


def test_reference_and_comparison() -> None:
    ref = load_reference()
    assert ref["clock"].iloc[0] == "06:00" and ref["clock"].iloc[-1] == "09:00"
    assert ref["delay_min"].max() == pytest.approx(6.83)
    model = pd.DataFrame(
        {"clock": ref["clock"], "mean": ref["delay_min"] + 1.0, "low": 0.0, "high": 9.0, "n": 5}
    )
    joined, stats = compare_to_reference(model, ref)
    assert stats["bias_min"] == pytest.approx(1.0) and stats["rmse_min"] == pytest.approx(1.0)
    assert stats["corr"] == pytest.approx(1.0)
    assert stats["peak_model"] == stats["peak_ref"] == "07:40"
    assert stats["onset_ref"] == "07:00" and stats["end_ref"] == "08:40"  # 2.88 min ≥ 2
    assert np.allclose(joined["diff_min"], 1.0)


def test_store_and_page_data(tmp_path: Path) -> None:
    a = run_variant(short("S0"), 2, 43)
    b = run_variant(short("S9"), 2, 43)
    assert len(a.profiles) == 2 and a.seeds == b.seeds
    ref = load_reference()
    joined, stats = compare_to_reference(profile_ci(a, "delay_s", 0.95, 1 / 60), ref)
    root = tmp_path / "experiments"
    d = save_experiment(
        "t", "compare", "Test", [{"id": "S0", "name": "a", "description": "", "sets": []},
                                 {"id": "S9", "name": "b", "description": "", "sets": []}],
        [a, b], baseline="S0", root=root,
        extra={"reference": ref, "validation": joined, "validation_stats": pd.DataFrame([stats])},
    )  # fmt: skip
    assert list_experiments(root) == [d]
    exp = load_experiment(d)
    assert set(exp) >= {"meta", "runs", "profiles", "summary", "paired", "reference"}
    assert len(exp["runs"]) == 4 and set(exp["paired"]["other"]) == {"S9"}
    files = build(root, tmp_path / "web")
    data = json.loads(files[0].read_text(encoding="utf-8"))  # strict JSON, no NaN
    assert set(data["profiles"]) == {"S0", "S9"}
    s0 = data["profiles"]["S0"]
    assert len(s0["clock"]) == len(s0["delay_s"]["mean"]) and len(s0["delay_s"]["seeds"]) == 2
    assert data["metrics"]["mean_travel_time_s"]["unit"] == "min"
    assert data["reference"][0]["clock"] == "06:00"
    index = json.loads((tmp_path / "web" / "index.json").read_text(encoding="utf-8"))
    assert index["experiments"][0]["name"] == "t"


def test_sensitivity_table() -> None:
    tiny = [Assumption("signal.red_duration_s", "červená", "10", "25")]
    base, table = run_sensitivity("S0", "S9", tiny, runs=2, workers=1, extra_sets=SHORT)
    assert [r.label for r in base] == ["S0", "S9"]
    t = table[table["metric"] == "mean_travel_time_s"].set_index("level")
    assert set(t.index) == {"base", "low", "high"}
    # S9 has no signal: its value is the same whatever the red duration
    assert t.loc["low", "alt"] == pytest.approx(t.loc["high", "alt"])
    # a longer red makes the signal worse → the underpass gains more
    assert t.loc["high", "diff"] <= t.loc["low", "diff"]
    assert all(math.isfinite(x) for x in t["diff"])
