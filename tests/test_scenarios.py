"""config/default.yaml and all scenarios S0–S8 load and validate."""

import pytest

from i43sim.config import (
    ScenarioConfig,
    deep_merge,
    list_scenarios,
    load_default_config,
    load_road_data,
    load_scenario,
    scenario_variants,
    set_dotted,
)

ALL = [f"S{i}" for i in range(9)]


def test_default_config() -> None:
    cfg = load_default_config()
    assert cfg.grid.cell_length_m == 7.5
    assert cfg.grid.time_step_s == 1.0
    assert cfg.window.warmup_s == 900
    assert cfg.window.duration_s == 7200
    assert cfg.experiment.runs == 30
    assert cfg.vehicles.p_slowdown["auto"] == 0.2
    assert cfg.vehicles.p_slowdown["souprava"] == 0.3
    cfg.check_against(load_road_data())


def test_all_scenarios_present() -> None:
    assert list_scenarios() == ALL


@pytest.mark.parametrize("sid", ALL)
def test_scenario_loads(sid: str) -> None:
    sc = load_scenario(sid)
    assert isinstance(sc, ScenarioConfig)
    assert sc.id == sid


@pytest.mark.parametrize("sid", [s for s in ALL if s != "S7"])
def test_scenario_variants_validate(sid: str) -> None:
    road = load_road_data()
    variants = scenario_variants(load_scenario(sid))
    assert variants
    for v in variants:
        v.config.check_against(road)


def test_expected_variant_counts() -> None:
    counts = {sid: len(scenario_variants(load_scenario(sid))) for sid in ALL if sid != "S7"}
    assert counts == {"S0": 1, "S1": 1, "S2": 1, "S3": 2, "S4": 3, "S5": 3, "S6": 2, "S8": 4}


def test_scenario_overrides_applied() -> None:
    (s1,) = scenario_variants(load_scenario("S1"))
    assert s1.config.signal.enabled is False
    (s2,) = scenario_variants(load_scenario("S2"))
    assert s2.config.lanes.second_lane_end_point == "P6"
    s4 = scenario_variants(load_scenario("S4"))
    assert [v.config.signal.min_green_gap_s for v in s4] == [60, 90, 120]


def test_s7_requires_step_todo() -> None:
    sc = load_scenario("S7")
    assert sc.sweep is not None and sc.sweep.range is not None
    assert (sc.sweep.range.start, sc.sweep.range.stop) == (600, 1800)
    with pytest.raises(ValueError, match="TODO"):
        scenario_variants(sc)


def test_deep_merge_and_set_dotted() -> None:
    base = {"a": {"b": 1, "c": 2}, "d": 3}
    assert deep_merge(base, {"a": {"b": 9}}) == {"a": {"b": 9, "c": 2}, "d": 3}
    assert base["a"]["b"] == 1  # original untouched
    assert set_dotted(base, "a.c", 5)["a"]["c"] == 5
    with pytest.raises(KeyError):
        set_dotted(base, "a.x", 1)
