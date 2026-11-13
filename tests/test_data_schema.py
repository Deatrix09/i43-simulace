"""data/usek.json and data/vstupy.json load, validate and agree with podklady_I43.pdf."""

import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from i43sim import units
from i43sim.config import DATA_DIR, load_inputs, load_road_data
from i43sim.schemas import InputsData, RoadData


@pytest.fixture(scope="module")
def road() -> RoadData:
    return load_road_data()


@pytest.fixture(scope="module")
def inputs() -> InputsData:
    return load_inputs()


# Tabulka úseků, podklady_I43.pdf str. 1: kód, s od, s do, pruhy, limit
PODKLADY_SEGMENTS = [
    ("U1", 0.0, 1223.1, 1, 50),
    ("U2", 1223.1, 1247.7, 1, 90),
    ("U3", 1247.7, 1781.7, 2, 90),
    ("U4", 1781.7, 1939.5, 2, 90),
    ("U5", 1939.5, 1978.2, 1, 90),
    ("U6", 1978.2, 2489.9, 1, 50),
    ("U7", 2489.9, 2737.5, 1, 50),
]


def test_total_length(road: RoadData) -> None:
    assert road.length_m == 2737.5
    assert math.isclose(sum(s.length_m for s in road.segments), 2737.5, abs_tol=0.11)


@pytest.mark.parametrize(("code", "s0", "s1", "lanes", "limit"), PODKLADY_SEGMENTS)
def test_segments_match_podklady(
    road: RoadData, code: str, s0: float, s1: float, lanes: int, limit: int
) -> None:
    seg = road.segment(code)
    assert (seg.s_start_m, seg.s_end_m, seg.lanes, seg.speed_limit_kmh) == (s0, s1, lanes, limit)


def test_only_u4_is_lane_drop(road: RoadData) -> None:
    assert [s.code for s in road.segments if s.lane_drop] == ["U4"]


def test_rural_limit_marked_unverified(road: RoadData) -> None:
    for seg in road.segments:
        rural = seg.speed_limit_kmh == 90
        assert seg.provenance.overeno is not rural
        assert ("speed_limit_kmh" in seg.provenance.neoverene_polozky) is rural


def test_key_points(road: RoadData) -> None:
    assert road.point("P0").s_m == 0.0
    assert road.point("P6").s_m == 2489.9  # přechod se semaforem
    assert road.point("P6").kind == "signalized_crossing"
    assert road.point("P8").s_m == 2737.5
    assert not road.point("P9").in_model


@pytest.mark.parametrize("key", ["7.5", "2.5"])
def test_cell_maps_consistent_with_units(road: RoadData, key: str) -> None:
    cmap = road.cell_maps[key]  # type: ignore[index]
    assert cmap.n_cells == units.length_m_to_n_cells(road.length_m, cmap.cell_length_m)
    for p in road.points:
        if p.code in cmap.point_cells:
            assert cmap.point_cells[p.code] == units.m_to_cell_index(p.s_m, cmap.cell_length_m)
    for seg in road.segments:
        cells = seg.cells[key]  # type: ignore[index]
        assert cells.vmax_car == units.vmax_cells(seg.speed_limit_kmh, cmap.cell_length_m, 1.0)
        assert cells.start == units.m_to_cell_index(seg.s_start_m, cmap.cell_length_m)


def test_cell_counts_from_podklady(road: RoadData) -> None:
    # podklady str. 9: 365 buněk à 7,5 m, 1095 à 2,5 m
    assert road.cell_maps["7.5"].n_cells == 365
    assert road.cell_maps["2.5"].n_cells == 1095


def test_demand_profile(inputs: InputsData) -> None:
    q = inputs.demand.quarter_hourly
    assert q[0].start == "05:00" and q[-1].start == "08:45"
    assert len(q) == 16
    # podklady str. 8 uvádějí pro 7:30 „158 ekv. voz/h“ a „39,5 voz/15 min“, ale čtyři
    # čtvrthodiny 7–8 h dávají v součtu 619,5 = hodinovou intenzitu → 157,9 je počet vozidel
    # za 15 min a skutečná intenzita je 4 × 157,9 = 631,6 voz/h (oprava jednotek)
    q730 = next(x for x in q if x.start == "07:30")
    assert q730.vehicles_per_15min == 157.9
    assert q730.total_vph == pytest.approx(631.6)
    hour_7 = next(h for h in inputs.demand.hourly if h.start == "07:00")
    volume = sum(x.vehicles_per_15min for x in q if x.start.startswith("07:"))
    assert volume == pytest.approx(hour_7.total_vph, abs=0.2)
    assert inputs.demand.provenance.overeno is False


def test_quarter_hour_units_are_checked() -> None:
    raw = json.loads((DATA_DIR / "vstupy.json").read_text(encoding="utf-8"))
    for q in raw["demand"]["quarter_hourly"]:  # the original (wrong) reading: veh/h = value
        q["vehicles_per_15min"] = round(q["total_vph"] / 16, 3)
        q["total_vph"] = round(q["total_vph"] / 4, 3)
        q["by_type_vph"] = {k: v / 4 for k, v in q["by_type_vph"].items()}
    with pytest.raises(ValidationError, match="quarters carry"):
        InputsData.model_validate(raw)


def test_vehicle_mix_and_types(inputs: InputsData) -> None:
    assert math.isclose(sum(inputs.vehicle_mix.daily_pct.values()), 100.0, abs_tol=0.05)
    souprava = inputs.vehicle_type("souprava")
    assert souprava.length_m == 16.5
    assert souprava.length_cells == {"7.5": 3, "2.5": 8}
    assert souprava.max_speed_kmh == 80
    assert inputs.vehicle_type("auto").max_speed_kmh is None


def test_buses(inputs: InputsData) -> None:
    assert len(inputs.buses.arrivals) == 26
    assert {a.line for a in inputs.buses.arrivals} == {"301", "313", "152"}
    assert inputs.buses.dwell_time_s.provenance.overeno is False


def test_unverified_flag_rejected_when_inconsistent() -> None:
    raw = json.loads((DATA_DIR / "usek.json").read_text(encoding="utf-8"))
    raw["segments"][1]["provenance"]["overeno"] = True  # U2 has unverified items
    with pytest.raises(ValidationError):
        RoadData.model_validate(raw)


def test_broken_geometry_rejected() -> None:
    raw = json.loads((DATA_DIR / "usek.json").read_text(encoding="utf-8"))
    raw["segments"][2]["s_start_m"] += 5.0
    with pytest.raises(ValidationError):
        RoadData.model_validate(raw)


def test_data_files_are_generated_from_raw(tmp_path: Path) -> None:
    """data/*.json must equal the output of scripts/convert_raw.py (no manual edits)."""
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "scripts" / "convert_raw.py"
    spec = importlib.util.spec_from_file_location("convert_raw", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    usek_raw = mod.load("usek_data.json")
    vstupy_raw = mod.load("vstupni_data.json")
    vstupy = mod.build_vstupy(vstupy_raw)
    vstupy["traffic_counts"] = mod.convert_counts(usek_raw["scitani"])
    on_disk_usek = json.loads((DATA_DIR / "usek.json").read_text(encoding="utf-8"))
    on_disk_vstupy = json.loads((DATA_DIR / "vstupy.json").read_text(encoding="utf-8"))
    assert mod.build_usek(usek_raw) == on_disk_usek
    assert vstupy == on_disk_vstupy
