"""Saved configurations (config/presets/*.json) → CLI commands (``i43 preset``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from i43sim import cli
from i43sim.presets import command_args, list_presets, load_preset, parse_preset

RUN = {
    "format": "i43-preset",
    "version": 1,
    "id": "cervena-21",
    "name": "Červená 21 s",
    "saved_utc": "2026-11-16T10:00:00Z",
    "target": "run",
    "run": {
        "scenario": "S0",
        "variant": "S0",
        "seed": 3,
        "set": {"window.warmup_s": 60, "window.duration_s": 300, "signal.red_duration_s": 21},
    },
}

EXPERIMENT = {
    "format": "i43-preset",
    "version": 1,
    "id": "zip-s0-s9",
    "name": "Zip, S0 × S9",
    "target": "experiment",
    "experiment": {
        "kind": "compare",
        "scenarios": ["S0", "S9"],
        "runs": 4,
        "set": {"merge.strategy": "early", "demand.heavy_share": None, "buses.enabled": False},
    },
}


def test_parse_and_command_args() -> None:
    run = parse_preset(RUN)
    assert run.target == "run" and run.seed == 3
    assert command_args(run) == [
        "export", "--scenario", "S0", "--variant", "S0", "--seed", "3",
        "--set", "window.warmup_s=60", "--set", "window.duration_s=300",
        "--set", "signal.red_duration_s=21",
    ]  # fmt: skip
    exp = parse_preset(EXPERIMENT)
    assert command_args(exp) == [
        "compare", "-s", "S0", "-s", "S9", "-n", "4",
        "--set", "merge.strategy=early", "--set", "demand.heavy_share=null",
        "--set", "buses.enabled=false",
    ]  # fmt: skip
    plain = {**EXPERIMENT["experiment"], "set": {}}
    sens = parse_preset({**EXPERIMENT, "experiment": {**plain, "kind": "sensitivity"}})
    assert command_args(sens) == ["sensitivity", "--base", "S0", "--alt", "S9", "-n", "4"]
    val = parse_preset({**EXPERIMENT, "experiment": {**plain, "kind": "validation"}})
    assert command_args(val) == ["validate-delay", "-s", "S0", "-n", "4"]


@pytest.mark.parametrize(
    "bad",
    [
        {**RUN, "format": "other"},
        {**RUN, "version": 99},
        {**RUN, "name": " "},
        {**RUN, "target": "shell"},
        {**RUN, "run": {**RUN["run"], "seed": -1}},
        {**RUN, "run": {**RUN["run"], "set": {"a;rm": 1}}},
        {**RUN, "run": {**RUN["run"], "set": {"signal.red_duration_s": [1, 2]}}},
        {**EXPERIMENT, "experiment": {**EXPERIMENT["experiment"], "kind": "rm"}},
        {**EXPERIMENT, "experiment": {**EXPERIMENT["experiment"], "runs": 1}},
    ],
)
def test_rejects_invalid_presets(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        parse_preset(bad)


def test_load_by_id_and_list(tmp_path: Path) -> None:
    (tmp_path / "cervena-21.json").write_text(json.dumps(RUN), encoding="utf-8")
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    (tmp_path / "zip-s0-s9.json").write_text(json.dumps(EXPERIMENT), encoding="utf-8")
    assert load_preset("cervena-21", tmp_path).name == "Červená 21 s"
    assert load_preset(tmp_path / "zip-s0-s9.json").kind == "compare"
    presets, errors = list_presets(tmp_path)
    assert [p.id for p in presets] == ["cervena-21", "zip-s0-s9"]
    assert len(errors) == 1 and errors[0].startswith("broken.json")
    with pytest.raises(FileNotFoundError):
        load_preset("nic", tmp_path)


def test_cli_preset_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "OUTPUT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(cli, "VIEWER_RUNS_DIR", tmp_path / "runs")
    path = tmp_path / "preset.json"
    path.write_text(json.dumps(RUN), encoding="utf-8")
    dry = CliRunner().invoke(cli.app, ["preset", "run", str(path), "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "uv run i43 export --scenario S0" in dry.output
    assert not (tmp_path / "outputs").exists()

    res = CliRunner().invoke(cli.app, ["preset", "run", str(path)])
    assert res.exit_code == 0, res.output
    manifest = next((tmp_path / "runs").glob("*/manifest.json"))
    m = json.loads(manifest.read_text(encoding="utf-8"))
    assert m["run"]["seed"] == 3 and "signal.red_duration_s=21" in m["run"]["label"]

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**RUN, "run": {**RUN["run"], "set": {"merge.strategy": "x"}}}))
    assert CliRunner().invoke(cli.app, ["preset", "run", str(bad)]).exit_code == 1
    assert CliRunner().invoke(cli.app, ["preset", "show", "neexistuje"]).exit_code == 1


def test_cli_preset_show_and_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import i43sim.presets as presets

    monkeypatch.setattr(presets, "PRESET_DIR", tmp_path)
    (tmp_path / "zip-s0-s9.json").write_text(json.dumps(EXPERIMENT), encoding="utf-8")
    res = CliRunner().invoke(cli.app, ["preset", "list"])
    assert res.exit_code == 0 and "zip-s0-s9" in res.output
    show = CliRunner().invoke(cli.app, ["preset", "show", str(tmp_path / "zip-s0-s9.json")])
    assert show.exit_code == 0
    assert "--set merge.strategy=early" in show.output
