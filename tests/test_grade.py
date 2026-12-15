"""Layer 5: climb speed of heavy vehicles (draws, stochastic rounding, engine)."""

import math

import numpy as np
import pytest

from i43sim import units
from i43sim.ca import (
    NO_CAP,
    GradeParams,
    apply_climb_cap,
    climb_cap_cells,
    draw_climb_speed_kmh,
    round_cap,
)
from i43sim.engine import SimulationEngine
from i43sim.support.config import (
    SimulationConfig,
    deep_merge,
    load_default_config,
    load_default_config_dict,
    load_inputs,
    load_road_data,
)
from i43sim.vehicles import VehicleKind

K = VehicleKind


def params(**kw: object) -> GradeParams:
    base: dict[str, object] = {
        "climb_cells": (166, 259),
        "climb_kinds": frozenset({K.NAKLADNI_SOLO, K.SOUPRAVA, K.AUTOBUS}),
        "loaded_kinds": frozenset({K.SOUPRAVA}),
        "loaded_share": 0.5,
        "loaded_climb_kmh": (37.0, 45.0),
        "other_climb_kmh": (50.0, 60.0),
    }
    base.update(kw)
    return GradeParams(**base)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------ draws


def test_cars_are_not_slowed_but_consume_two_numbers() -> None:
    rng, ref = np.random.default_rng(1), np.random.default_rng(1)
    assert draw_climb_speed_kmh(K.AUTO, params(), rng) == NO_CAP
    ref.random(2)
    assert rng.random() == ref.random()


def test_loaded_and_other_speed_ranges() -> None:
    rng = np.random.default_rng(2)
    loaded = [draw_climb_speed_kmh(K.SOUPRAVA, params(loaded_share=1.0), rng) for _ in range(500)]
    assert min(loaded) >= 37 and max(loaded) <= 45
    empty = [draw_climb_speed_kmh(K.SOUPRAVA, params(loaded_share=0.0), rng) for _ in range(500)]
    assert min(empty) >= 50 and max(empty) <= 60
    # a rigid truck is never "fully loaded" in the model (only semitrailers are)
    solo = [
        draw_climb_speed_kmh(K.NAKLADNI_SOLO, params(loaded_share=1.0), rng) for _ in range(200)
    ]
    assert min(solo) >= 50


def test_loaded_share_and_uniform_mean() -> None:
    rng = np.random.default_rng(3)
    v = np.array([draw_climb_speed_kmh(K.SOUPRAVA, params(), rng) for _ in range(20_000)])
    loaded = v < 47.5
    assert loaded.mean() == pytest.approx(0.5, abs=0.02)
    assert v[loaded].mean() == pytest.approx(41.0, abs=0.2)
    assert v[~loaded].mean() == pytest.approx(55.0, abs=0.2)


def test_params_validation() -> None:
    with pytest.raises(ValueError, match="subset"):
        params(loaded_kinds=frozenset({K.AUTO}))
    with pytest.raises(ValueError, match="range"):
        params(loaded_climb_kmh=(45.0, 37.0))
    with pytest.raises(ValueError, match="non-empty"):
        params(climb_cells=(10, 10))


# --------------------------------------------------------------------------- rounding


def test_cap_conversion_via_units() -> None:
    assert climb_cap_cells(40.0, 7.5, 1.0) == pytest.approx(
        units.kmh_to_cells_per_step(40.0, 7.5, 1.0)
    )
    assert math.isinf(climb_cap_cells(NO_CAP, 7.5, 1.0))


@pytest.mark.parametrize("f", [1.37, 1.5, 1.67, 2.22, 4.11, 5.0])
def test_stochastic_rounding_preserves_mean(f: float) -> None:
    rng = np.random.default_rng(4)
    n = 50_000
    out = round_cap(np.full(n, f), "stochastic", rng.random(n))
    assert set(out.tolist()) <= {math.floor(f), math.ceil(f)}
    assert out.mean() == pytest.approx(f, abs=0.01)


def test_nearest_rounding_matches_speed_limit_rule() -> None:
    for kmh in (37.0, 40.0, 45.0, 55.0):
        for cell in (7.5, 2.5):
            f = climb_cap_cells(kmh, cell, 1.0)
            got = round_cap(np.array([f]), "nearest", np.zeros(1))[0]
            assert got == units.vmax_cells(kmh, cell, 1.0)
    assert round_cap(np.array([0.2]), "stochastic", np.array([0.9]))[0] == 1  # min. 1


def test_apply_cap_only_on_climb_and_only_capped() -> None:
    p = params(climb_cells=(10, 20))
    vmax = np.array([3, 3, 3, 3, 3], dtype=np.int64)
    head = np.array([5, 12, 15, 19, 20], dtype=np.int64)
    cap = np.array([1.5, 1.5, NO_CAP, 1.0, 1.0])
    rng, ref = np.random.default_rng(5), np.random.default_rng(5)
    on = apply_climb_cap(vmax, head, cap, p, rng)
    assert on.tolist() == [False, True, False, True, False]
    assert vmax[0] == 3 and vmax[2] == 3 and vmax[4] == 3
    assert vmax[1] in (1, 2) and vmax[3] == 1
    ref.random(5)  # one number per vehicle
    assert rng.random() == ref.random()


# ----------------------------------------------------------------------------- config


def test_default_config_matches_data_recommendation() -> None:
    import json

    from i43sim.support.config import INPUTS_FILE

    g = load_default_config().grade
    rec = json.loads(INPUTS_FILE.read_text(encoding="utf-8"))["heavy_vehicles_on_grade"][
        "model_recommendation"
    ]
    assert tuple(g.loaded_climb_kmh) == tuple(rec["loaded_semitrailer_kmh"])
    assert tuple(g.other_climb_kmh) == tuple(rec["other_heavy_kmh"])
    assert g.loaded_share == rec["loaded_semitrailer_share"]
    assert (g.climb_start_point, g.climb_end_point) == ("P2", "P4")


def test_config_rejects_inconsistent_types() -> None:
    raw = load_default_config_dict()
    with pytest.raises(ValueError, match="subset"):
        SimulationConfig.model_validate(deep_merge(raw, {"grade": {"loaded_types": ["auto"]}}))


# ----------------------------------------------------------------------------- engine


def lone_trucks(cell: float, rounding: str, enabled: bool = True) -> SimulationConfig:
    """Few semitrailers only, all fully loaded at 40 km/h, no random slowdown."""
    no_p = dict.fromkeys(
        ("auto", "dodavka", "lehke_nakladni", "nakladni_solo", "souprava", "autobus"), 0.0
    )
    return SimulationConfig.model_validate(
        deep_merge(
            load_default_config_dict(),
            {
                "grid": {"cell_length_m": cell},
                "window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 3600},
                "vehicles": {"p_slowdown": no_p, "heavy_types": ["souprava"]},
                "demand": {"profile": "constant", "constant_vph": 30, "heavy_share": 1.0},
                "signal": {"enabled": False},
                "buses": {"enabled": False},
                "grade": {
                    "enabled": enabled,
                    "loaded_share": 1.0,
                    "loaded_climb_kmh": [40, 40],
                    "vmax_rounding": rounding,
                },
            },
        )
    )


@pytest.mark.parametrize("cell", [7.5, 2.5])
def test_engine_lone_trucks_climb_at_drawn_speed(cell: float) -> None:
    m = SimulationEngine(lone_trucks(cell, "stochastic"), load_road_data(), load_inputs(), 6)
    r = m.run().metrics
    assert r.n_vehicles > 0
    assert r.climb_speed_slowed_kmh == pytest.approx(40.0, rel=0.03)
    assert math.isnan(r.climb_speed_other_kmh)


def test_engine_nearest_rounding_is_coarse_on_75m() -> None:
    r = (
        SimulationEngine(lone_trucks(7.5, "nearest"), load_road_data(), load_inputs(), 6)
        .run()
        .metrics
    )
    # 40 km/h = 1.48 cells/s → v_max 1 = 27 km/h
    assert r.climb_speed_slowed_kmh == pytest.approx(27.0)


def test_engine_grade_disabled() -> None:
    e = SimulationEngine(lone_trucks(7.5, "stochastic", enabled=False), load_road_data(),
                         load_inputs(), 6)  # fmt: skip
    r = e.run().metrics
    assert e.grade is None
    assert math.isnan(r.climb_speed_slowed_kmh)


def test_engine_default_slows_heavy_vehicles() -> None:
    cfg = SimulationConfig.model_validate(
        deep_merge(
            load_default_config_dict(),
            # base demand (no peak multiplier): free flow, so speeds reflect the grade only
            {"window": {"start_clock": "07:00", "warmup_s": 300, "duration_s": 1800},
             "demand": {"scale_profile": []}},
        )
    )  # fmt: skip
    r = SimulationEngine(cfg, load_road_data(), load_inputs(), 9).run().metrics
    assert r.climb_speed_slowed_kmh < 50 < r.climb_speed_other_kmh
