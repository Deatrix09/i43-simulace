"""Scenario catalogue and ``--set`` overrides for interactive runs from the 3D viewer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import i43sim.support.cli as cli
from i43sim.support.catalog import EDITABLE_PARAMS, apply_sets, parse_sets, scenario_catalog
from i43sim.support.config import list_scenarios, load_scenario, scenario_variants
from i43sim.support.export import read_meta


def test_catalog_lists_all_scenarios_and_params() -> None:
    cat = scenario_catalog()
    assert [s["id"] for s in cat["scenarios"]] == list_scenarios()
    keys = [p["key"] for p in cat["params"]]
    assert len(keys) == len(set(keys)) == len(EDITABLE_PARAMS)
    s0 = next(s for s in cat["scenarios"] if s["id"] == "S0")
    p = s0["variants"][0]["params"]
    assert set(p) == set(keys)
    assert p["signal.red_duration_s"] == 17 and p["merge.strategy"] == "zip"
    s3 = next(s for s in cat["scenarios"] if s["id"] == "S3")
    assert [v["params"]["merge.strategy"] for v in s3["variants"]] == ["zip", "early"]
    s7 = next(s for s in cat["scenarios"] if s["id"] == "S7")
    assert s7["variants"][-1]["params"]["demand.constant_vph"] == 1800
    for par in cat["params"]:  # every select default is one of its options
        if par["kind"] == "select":
            for sc in cat["scenarios"]:
                for v in sc["variants"]:
                    assert v["params"][par["key"]] in par["options"], (sc["id"], par["key"])
    json.dumps(cat)  # serialisable for the viewer


def test_parse_and_apply_sets() -> None:
    sets = ["signal.red_duration_s=20", "merge.strategy=early", "demand.heavy_share=null"]
    assert parse_sets(sets) == {
        "signal": {"red_duration_s": 20},
        "merge": {"strategy": "early"},
        "demand": {"heavy_share": None},
    }  # fmt: skip
    with pytest.raises(ValueError):
        parse_sets(["signal.red_duration_s"])
    v = scenario_variants(load_scenario("S0"))
    w = apply_sets(v, ["signal.red_duration_s=25", "buses.enabled=false"])[0]
    assert w.config.signal.red_duration_s == 25 and not w.config.buses.enabled
    assert w.label == "S0{signal.red_duration_s=25,buses.enabled=false}"
    with pytest.raises(ValueError):  # pydantic validation of the merged config
        apply_sets(v, ["merge.strategy=sideways"])


def test_cli_export_with_sets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "OUTPUT_DIR", tmp_path / "outputs")
    out = tmp_path / "runs" / "custom"
    args = ["export", "--scenario", "S0", "--seed", "3", "--out", str(out), "--name", "custom",
            "--set", "window.warmup_s=60", "--set", "window.duration_s=300",
            "--set", "signal.red_duration_s=21"]  # fmt: skip
    res = CliRunner().invoke(cli.app, args)
    assert res.exit_code == 0, res.output
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["run"]["id"] == "custom" and m["run"]["seed"] == 3
    assert "signal.red_duration_s=21" in m["run"]["label"]
    run_dir = next((tmp_path / "outputs").glob("*/run_3"))
    assert read_meta(run_dir).config["signal"]["red_duration_s"] == 21
    assert all(b - a == pytest.approx(21) for a, b in m["signal"]["red"][:-1])
    bad = CliRunner().invoke(cli.app, [*args[:7], "--set", "merge.strategy=sideways"])
    assert bad.exit_code == 1


def test_cli_scenarios_json() -> None:
    res = CliRunner().invoke(cli.app, ["scenarios", "--json"])
    assert res.exit_code == 0
    assert {s["id"] for s in json.loads(res.output)["scenarios"]} >= {"S0", "S8"}
