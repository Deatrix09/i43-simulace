"""config/default.yaml and all scenarios S0–S12 load and validate."""

import pytest

from i43sim.support.config import (
    ScenarioConfig,
    deep_merge,
    list_scenarios,
    load_default_config,
    load_road_data,
    load_scenario,
    scenario_variants,
    set_dotted,
)

ALL = [f"S{i}" for i in range(13)]


def test_default_config() -> None:
    cfg = load_default_config()
    assert cfg.grid.cell_length_m == 7.5
    assert cfg.grid.time_step_s == 1.0
    assert cfg.window.warmup_s == 900
    assert cfg.window.duration_s == 14400  # 6:00–10:00
    assert cfg.window.start_clock == "05:45"
    assert cfg.demand.heavy_share is None  # vehicle mix from the census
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


@pytest.mark.parametrize("sid", ALL)
def test_scenario_variants_validate(sid: str) -> None:
    road = load_road_data()
    variants = scenario_variants(load_scenario(sid))
    assert variants
    for v in variants:
        v.config.check_against(road)


def test_expected_variant_counts() -> None:
    counts = {sid: len(scenario_variants(load_scenario(sid))) for sid in ALL}
    assert counts == {
        "S0": 1,
        "S1": 1,
        "S2": 1,
        "S3": 2,
        "S4": 3,
        "S5": 3,
        "S6": 2,
        "S7": 13,
        "S8": 4,
        "S9": 1,
        "S10": 1,
        "S11": 3,
        "S12": 1,
    }


def test_s10_strict_zip() -> None:
    (s10,) = scenario_variants(load_scenario("S10"))
    assert s10.config.merge.strategy == "zip"
    assert s10.config.merge.zip_compliance == 1.0
    (s0,) = scenario_variants(load_scenario("S0"))
    assert s0.config.merge.zip_compliance == 0.85  # pozorování 11/2026


def test_s9_underpass_instead_of_signal() -> None:
    (s9,) = scenario_variants(load_scenario("S9"))
    assert s9.config.signal.enabled is False
    assert s9.config.pedestrians.underpass_point == "P6"


def test_scenario_overrides_applied() -> None:
    (s1,) = scenario_variants(load_scenario("S1"))
    assert s1.config.signal.enabled is False
    (s2,) = scenario_variants(load_scenario("S2"))
    assert s2.config.lanes.second_lane_end_point == "P6"
    s4 = scenario_variants(load_scenario("S4"))
    assert [v.config.signal.min_green_gap_s for v in s4] == [60, 90, 120]
    s11 = scenario_variants(load_scenario("S11"))
    assert [v.config.signal.red_duration_s for v in s11] == [10, 13, 20]
    (s12,) = scenario_variants(load_scenario("S12"))
    assert s12.config.signal.red_duration_s == 12
    assert s12.config.signal.min_green_gap_s == 60


def test_s7_range() -> None:
    sc = load_scenario("S7")
    assert sc.sweep is not None and sc.sweep.range is not None
    assert (sc.sweep.range.start, sc.sweep.range.stop) == (600, 1800)
    values = [v.config.demand.constant_vph for v in scenario_variants(sc)]
    assert values[0] == 600 and values[-1] == 1800 and len(values) == 13
    with pytest.raises(ValueError, match="step"):
        ScenarioConfig.model_validate(
            {
                **sc.model_dump(),
                "sweep": {
                    "parameter": "demand.constant_vph",
                    "range": {"start": 600, "stop": 1800},
                },
            }
        ).sweep.range.values()  # type: ignore[union-attr]


def test_deep_merge_and_set_dotted() -> None:
    base = {"a": {"b": 1, "c": 2}, "d": 3}
    assert deep_merge(base, {"a": {"b": 9}}) == {"a": {"b": 9, "c": 2}, "d": 3}
    assert base["a"]["b"] == 1  # original untouched
    assert set_dotted(base, "a.c", 5)["a"]["c"] == 5
    with pytest.raises(KeyError):
        set_dotted(base, "a.x", 1)
