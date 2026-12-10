"""Travel-time percentiles, per-trip bus records and the intensity sweep (``i43 sweep``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from i43sim import cli
from i43sim.catalog import command_args, parse_preset
from i43sim.experiments import VariantResult, flat_metrics
from i43sim.metrics import MetricsCollector, QueueDefinition


def _collector() -> MetricsCollector:
    return MetricsCollector(
        warmup_s=100.0, queue_definition=QueueDefinition(1, 1), cell_length_m=7.5
    )


def test_percentiles_and_bus_trips() -> None:
    m = _collector()
    m.on_exit(50.0, 0.0, 0.0, 0)  # warm-up: ignored
    for i, travel in enumerate(range(100, 200)):  # 100 exits, travel 100..199 s
        m.on_exit(1000.0 + i, 1000.0 + i - travel, 1000.0 + i - travel, 0)
    m.on_bus_exit(50.0, 0.0, 9.0, "05:10 301")  # warm-up: ignored
    m.on_bus_exit(700.0, 400.0, 12.0, "07:10 301")
    m.on_bus_exit(900.0, 500.0, 3.0, "07:40 313")
    r = m.result(3600.0)
    assert r.travel_time_p50_s == pytest.approx(np.percentile(range(100, 200), 50))
    assert r.travel_time_p95_s == pytest.approx(np.percentile(range(100, 200), 95))
    assert r.travel_time_p50_s < r.travel_time_p85_s < r.travel_time_p95_s
    assert r.bus_trip_travel_s == {"07:10 301": 300.0, "07:40 313": 400.0}
    assert r.bus_trip_lost_s == {"07:10 301": 12.0, "07:40 313": 3.0}
    flat = flat_metrics(r)
    assert flat["bus_trip_lost_s.07:10 301"] == 12.0
    assert flat["travel_time_p95_s"] == r.travel_time_p95_s
    assert np.isnan(_collector().result(3600.0).travel_time_p50_s)


def test_engine_records_bus_trips_and_p95_profile() -> None:
    from i43sim.config import load_inputs, load_road_data, load_scenario, scenario_variants
    from i43sim.engine import SimulationEngine

    v = scenario_variants(load_scenario("S0"))[0]
    cfg = v.config.model_copy(deep=True)
    cfg.window.warmup_s = 60
    cfg.window.duration_s = 3600
    engine = SimulationEngine(cfg, load_road_data(), load_inputs(), seed=3)
    r = engine.run().metrics
    assert r.bus_trip_travel_s, "at least one bus trip in an hour of the morning"
    key = next(iter(r.bus_trip_travel_s))
    clock, line = key.split(" ")
    assert len(clock) == 5 and line in {"301", "313", "152"}
    assert r.travel_time_p95_s >= r.travel_time_p50_s
    prof = engine.time_profile()
    assert "travel_p95_s" in prof
    ok = prof["travel_p95_s"].notna()
    assert (prof.loc[ok, "travel_p95_s"] >= prof.loc[ok, "travel_s"] - 1e-9).all()


def _variant_result(label: str, values: list[float]) -> VariantResult:
    from i43sim.metrics import RunMetrics

    def run(x: float) -> RunMetrics:
        return RunMetrics(
            mean_travel_time_s=x, mean_travel_time_road_s=x, max_queue_length_m=0.0,
            queue_head_s_m=0.0, throughput_vph=800.0, stops_per_vehicle=0.0,
            max_entry_queue_veh=0, lane_changes_per_vehicle=0.0, mandatory_merges=0,
            climb_speed_slowed_kmh=0.0, climb_speed_other_kmh=0.0, n_vehicles=1,
            n_arrivals=1, mean_delay_s=x - 166.0,
        )  # fmt: skip

    return VariantResult(label, (1, 2, 3), tuple(run(x) for x in values))


def test_sweep_table_pairs_each_level_with_the_baseline() -> None:
    by_level = {
        ("S0", 600): _variant_result("S0", [200, 210, 220]),
        ("S9", 600): _variant_result("S9", [190, 200, 210]),
        ("S0", 1400): _variant_result("S0", [400, 450, 500]),
        ("S9", 1400): _variant_result("S9", [250, 260, 270]),
    }
    t = cli.sweep_table(by_level, "S0")
    row = t[(t["scenario"] == "S9") & (t["vph"] == 1400) & (t["metric"] == "mean_delay_s")]
    assert row["mean"].iloc[0] == pytest.approx(260 - 166)
    assert row["diff"].iloc[0] == pytest.approx(-190)
    base = t[(t["scenario"] == "S0") & (t["metric"] == "mean_delay_s")]
    assert base["diff"].isna().all()  # the baseline has no difference to itself
    assert set(t["metric"]) <= set(__import__("i43sim.report").report.METRICS)


def test_cli_sweep(monkeypatch: pytest.MonkeyPatch) -> None:
    import i43sim.report as report

    saved: dict[str, Any] = {}

    def fake_save(name: str, kind: str, title: str, scenarios: list[dict[str, Any]],
                  results: list[VariantResult], **kw: Any) -> Path:  # fmt: skip
        saved.update(name=name, kind=kind, scenarios=scenarios, results=results, **kw)
        return Path(name)

    monkeypatch.setattr(report, "save_experiment", fake_save)
    monkeypatch.setattr(cli, "_rebuild_report", lambda: None)
    args = ["sweep", "--from", "600", "--to", "1000", "--step", "400", "-n", "2", "-j", "1",
            "--set", "window.warmup_s=60", "--set", "window.duration_s=600"]  # fmt: skip
    res = CliRunner().invoke(cli.app, args)
    assert res.exit_code == 0, res.output
    assert "zdržení ≥ 2 min" in res.output
    assert saved["kind"] == "sweep" and saved["baseline"] == "S0" and saved["results"] == []
    table: pd.DataFrame = saved["extra"]["sweep"]
    assert set(table["vph"]) == {600, 1000}
    assert set(table["scenario"]) == {"S0", "S9"}
    assert saved["params"]["levels"] == [600, 1000]
    bad = CliRunner().invoke(cli.app, ["sweep", "--from", "900", "--to", "600"])
    assert bad.exit_code == 1


def test_sweep_preset_command() -> None:
    p = parse_preset({
        "format": "i43-preset", "version": 1, "name": "Bod zlomu", "target": "experiment",
        "experiment": {"kind": "sweep", "scenarios": ["S0", "S9"], "runs": 5, "set": {}},
    })  # fmt: skip
    assert command_args(p) == ["sweep", "-s", "S0", "-s", "S9", "-n", "5"]
