"""Pydantic schemas for the static data files ``data/usek.json`` and ``data/vstupy.json``.

Responsibility: validate structure *and* internal consistency of the measured/estimated
input data (contiguous stationing, total length 2 737.5 m, cell maps of the right size,
quarter-hour demand totals, …). The files are produced by ``scripts/convert_raw.py`` from
``data/raw/``; nothing here invents numbers.

Units are part of every field name: ``_m`` metres, ``_s`` seconds, ``_kmh`` km/h,
``_vph`` vehicles per hour, ``_pct`` percent, ``cells`` cell counts/indices.

Every record carries a :class:`Provenance` block; ``overeno=False`` marks values flagged as
unverified in the sources (podklady_I43.pdf §8).
"""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Tolerance for comparing lengths/stationing given with 0.1 m precision [m].
LENGTH_TOL_M = 0.11
#: Tolerance for sums of rounded (0.1) per-type intensities [veh/h].
VPH_SUM_TOL = 0.6
#: Tolerance for percentage shares summing to 100 [%].
PCT_SUM_TOL = 0.05

CellKey = Literal["7.5", "2.5"]
_HHMM = re.compile(r"^\d{2}:\d{2}$")
_HMMSS = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Provenance(_Strict):
    """Where a value comes from and whether it has been verified.

    Attributes:
        stav: ``zmereno`` (measured/open data), ``odhad`` (documented estimate),
            ``navrh`` (proposed model parameter) or ``doplnit`` (missing – to be filled in).
        overeno: ``False`` for anything flagged as unverified in the sources.
        zdroj: Source or method.
        neoverene_polozky: Names of the specific fields of the record that are unverified.
        poznamka: Free-text note.
    """

    stav: Literal["zmereno", "odhad", "navrh", "doplnit"]
    overeno: bool
    zdroj: str
    neoverene_polozky: list[str] = Field(default_factory=list)
    poznamka: str | None = None

    @model_validator(mode="after")
    def _verified_only_if_measured(self) -> Self:
        if self.overeno and (self.stav != "zmereno" or self.neoverene_polozky):
            raise ValueError(
                "overeno=True is only allowed for stav='zmereno' without neoverene_polozky"
            )
        return self


# =============================================================================== usek.json


class SegmentCells(_Strict):
    """Cell index range of a segment for one cell length (start inclusive, end exclusive)."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)
    vmax_car_exact: float = Field(gt=0, description="limit / (cell · 1 s) [cells/s]")
    vmax_car: int = Field(gt=0, description="rounded vmax for cars [cells/s]")


class Segment(_Strict):
    """One homogeneous part of the road (U1–U7)."""

    code: str = Field(pattern=r"^U\d+$")
    name: str
    s_start_m: float = Field(ge=0)
    s_end_m: float = Field(gt=0)
    length_m: float = Field(gt=0)
    lanes: Literal[1, 2]
    lane_drop: bool = Field(description="True where the left (climbing) lane ends: 2 → 1")
    speed_limit_kmh: int = Field(gt=0)
    z_start_m: float
    z_end_m: float
    grade_mean_pct: float
    grade_max50_pct: float | None
    grade_max100_pct: float | None
    cells: dict[CellKey, SegmentCells]
    provenance: Provenance

    @model_validator(mode="after")
    def _length_consistent(self) -> Self:
        if not math.isclose(self.s_end_m - self.s_start_m, self.length_m, abs_tol=LENGTH_TOL_M):
            raise ValueError(f"{self.code}: s_end_m - s_start_m != length_m")
        if self.lane_drop and self.lanes != 2:
            raise ValueError(f"{self.code}: lane_drop requires lanes == 2")
        return self


PointKind = Literal[
    "model_start",
    "model_end",
    "city_limit",
    "speed_camera",
    "crossing",
    "signalized_crossing",
    "bus_stop",
    "lane_start",
    "merge_start",
    "lane_end",
    "junction",
    "boundary",
]


class Point(_Strict):
    """Key point on the road (sign, crossing, stop, …) with stationing and GPS."""

    code: str
    kind: PointKind
    description: str
    s_m: float = Field(ge=0)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    z_m: float
    in_model: bool
    provenance: Provenance


class Climb(_Strict):
    """Summary statistics of a grade section from the DMR 5G elevation profile."""

    name: str
    s_start_m: float
    s_end_m: float
    length_m: float
    z_start_m: float
    z_end_m: float
    rise_m: float
    grade_mean_pct: float
    grade_max20_pct: float
    grade_max50_pct: float
    grade_max100_pct: float
    provenance: Provenance


class CellMap(_Strict):
    """Per-cell reference maps for one cell length, as computed in the sources."""

    cell_length_m: float = Field(gt=0)
    n_cells: int = Field(gt=0)
    vmax_car_cells_per_s: list[int]
    lanes: list[Literal[1, 2]]
    grade_pct: list[float]
    point_cells: dict[str, int]

    @model_validator(mode="after")
    def _arrays_match(self) -> Self:
        for name in ("vmax_car_cells_per_s", "lanes", "grade_pct"):
            if len(getattr(self, name)) != self.n_cells:
                raise ValueError(f"cell map {name} has wrong length (expected {self.n_cells})")
        for code, idx in self.point_cells.items():
            # end point of the model sits exactly on n_cells (exclusive bound)
            if not 0 <= idx <= self.n_cells:
                raise ValueError(f"point {code} cell {idx} outside 0..{self.n_cells}")
        return self


class RoadData(_Strict):
    """Root schema of ``data/usek.json``."""

    schema_version: Literal[1]
    description: str
    data_state: str
    direction: str
    length_m: float = Field(gt=0)
    segments: list[Segment] = Field(min_length=1)
    points: list[Point]
    climbs: list[Climb]
    cell_maps: dict[CellKey, CellMap]
    cell_maps_provenance: Provenance
    sources: list[str]

    @model_validator(mode="after")
    def _geometry_consistent(self) -> Self:
        segs = self.segments
        if not math.isclose(segs[0].s_start_m, 0.0, abs_tol=LENGTH_TOL_M):
            raise ValueError("first segment must start at s = 0")
        for a, b in itertools.pairwise(segs):
            if not math.isclose(a.s_end_m, b.s_start_m, abs_tol=LENGTH_TOL_M):
                raise ValueError(f"gap/overlap between {a.code} and {b.code}")
        if not math.isclose(segs[-1].s_end_m, self.length_m, abs_tol=LENGTH_TOL_M):
            raise ValueError("last segment must end at length_m")
        total = sum(s.length_m for s in segs)
        if not math.isclose(total, self.length_m, abs_tol=LENGTH_TOL_M):
            raise ValueError(f"sum of segment lengths {total} != length_m {self.length_m}")
        codes = [p.code for p in self.points]
        if len(codes) != len(set(codes)):
            raise ValueError("duplicate point codes")
        for key, cmap in self.cell_maps.items():
            if not math.isclose(cmap.n_cells * cmap.cell_length_m, self.length_m, abs_tol=0.5):
                raise ValueError(f"cell map {key}: n_cells · cell_length_m != length_m")
        return self

    def point(self, code: str) -> Point:
        """Return the point with the given code (e.g. ``"P6"``)."""
        for p in self.points:
            if p.code == code:
                return p
        raise KeyError(code)

    def segment(self, code: str) -> Segment:
        """Return the segment with the given code (e.g. ``"U3"``)."""
        for s in self.segments:
            if s.code == code:
                return s
        raise KeyError(code)


# ============================================================================= vstupy.json

VehicleTypeName = Literal[
    "auto", "dodavka", "lehke_nakladni", "nakladni_solo", "souprava", "autobus"
]
#: Vehicle types generated randomly at the entry (buses come from the timetable).
RANDOM_VEHICLE_TYPES: tuple[str, ...] = (
    "auto",
    "dodavka",
    "lehke_nakladni",
    "nakladni_solo",
    "souprava",
)


def _check_by_type_total(by_type: dict[str, float], total: float, label: str) -> None:
    if set(by_type) != set(RANDOM_VEHICLE_TYPES):
        raise ValueError(f"{label}: by_type keys must be {RANDOM_VEHICLE_TYPES}")
    if not math.isclose(sum(by_type.values()), total, abs_tol=VPH_SUM_TOL):
        raise ValueError(f"{label}: sum by type {sum(by_type.values()):.1f} != total {total}")


class HourlyDemand(_Strict):
    """Hourly intensity towards Brno [veh/h] split by vehicle type."""

    start: str = Field(pattern=_HHMM.pattern)
    end: str = Field(pattern=_HHMM.pattern)
    by_type_vph: dict[str, float]
    total_vph: float = Field(ge=0)

    @model_validator(mode="after")
    def _sum(self) -> Self:
        _check_by_type_total(self.by_type_vph, self.total_vph, f"hour {self.start}")
        return self


class QuarterHourDemand(_Strict):
    """15-minute intensity towards Brno, expressed as an hourly rate [veh/h]."""

    start: str = Field(pattern=_HHMM.pattern)
    by_type_vph: dict[str, float]
    total_vph: float = Field(ge=0)
    vehicles_per_15min: float = Field(ge=0)

    @model_validator(mode="after")
    def _sum(self) -> Self:
        _check_by_type_total(self.by_type_vph, self.total_vph, f"quarter {self.start}")
        if not math.isclose(self.total_vph / 4, self.vehicles_per_15min, abs_tol=0.01):
            raise ValueError(f"quarter {self.start}: total_vph/4 != vehicles_per_15min")
        return self


class Demand(_Strict):
    """Estimated morning demand profile (Poisson arrival rates)."""

    method: str
    k_bpd: float
    direction_share_to_brno: dict[str, float]
    hourly: list[HourlyDemand]
    quarter_hourly: list[QuarterHourDemand]
    checks_vph: dict[str, float]
    scenario_factors: dict[str, float | list[float]]
    note: str
    provenance: Provenance

    @field_validator("quarter_hourly")
    @classmethod
    def _contiguous_quarters(cls, v: list[QuarterHourDemand]) -> list[QuarterHourDemand]:
        minutes = [int(q.start[:2]) * 60 + int(q.start[3:]) for q in v]
        if any(b - a != 15 for a, b in itertools.pairwise(minutes)):
            raise ValueError("quarter_hourly must be contiguous 15-minute steps")
        return v

    @model_validator(mode="after")
    def _quarters_add_up_to_hours(self) -> Self:
        """The four quarters of a full hour must carry the hourly volume (units check)."""
        for hour in self.hourly:
            qs = [q for q in self.quarter_hourly if q.start[:2] == hour.start[:2]]
            if len(qs) != 4:
                continue
            volume = sum(q.vehicles_per_15min for q in qs)
            if not math.isclose(volume, hour.total_vph, abs_tol=VPH_SUM_TOL):
                raise ValueError(
                    f"hour {hour.start}: quarters carry {volume:.1f} vehicles, "
                    f"hourly intensity is {hour.total_vph} veh/h"
                )
        return self


class VehicleMix(_Strict):
    """Shares of vehicle types [%] – daily (measured) and 7–8 h (estimated)."""

    daily_pct: dict[str, float]
    daily_includes: dict[str, str]
    morning_7_8_pct: dict[str, float]
    buses: str
    provenance_daily: Provenance
    provenance_morning: Provenance

    @model_validator(mode="after")
    def _sums(self) -> Self:
        for name in ("daily_pct", "morning_7_8_pct"):
            shares: dict[str, float] = getattr(self, name)
            if set(shares) != set(RANDOM_VEHICLE_TYPES):
                raise ValueError(f"{name}: keys must be {RANDOM_VEHICLE_TYPES}")
            if not math.isclose(sum(shares.values()), 100.0, abs_tol=PCT_SUM_TOL):
                raise ValueError(f"{name}: shares sum to {sum(shares.values())} != 100")
        return self


class VehicleTypeSpec(_Strict):
    """Static description of a vehicle type (length, cells, legal max speed, p)."""

    type: VehicleTypeName
    includes: str
    length_m: float = Field(gt=0)
    length_cells: dict[CellKey, int]
    max_speed_kmh: int | None = Field(description="legal cap outside towns; None = road limit")
    speed_note: str
    p_slowdown: float = Field(ge=0, le=1)
    share_daily_pct: float | None
    provenance: Provenance


class HeavyGradeResult(_Strict):
    """Free-flow speed of one heavy vehicle class on the climb (power model)."""

    description: str
    v_end_lazany_kmh: float
    v_lane_start_kmh: float
    v_merge_kmh: float
    v_lane_end_kmh: float
    v_min_climb_kmh: float
    v_mean_climbing_lane_kmh: float
    vmax_climb_cells: dict[CellKey, int]
    profile_s_m_v_kmh: list[tuple[float, float]]


class Aashto(_Strict):
    """AASHTO 120 kg/kW design truck steady speeds read from the chart."""

    source: str
    steady_speed_kmh_by_grade_pct: dict[str, float]
    accuracy: str
    critical_length_criterion: str


class HeavyRecommendation(_Strict):
    """Recommended heavy-vehicle speeds on the climb for the model."""

    loaded_semitrailer_kmh: tuple[float, float]
    other_heavy_kmh: tuple[float, float]
    loaded_semitrailer_share: float = Field(ge=0, le=1)
    note: str
    provenance: Provenance


class HeavyOnGrade(_Strict):
    """Heavy vehicles on the climb: computed profiles, literature, recommendation."""

    method: str
    results: dict[str, HeavyGradeResult]
    aashto_120kg_kw: Aashto
    model_recommendation: HeavyRecommendation
    provenance: Provenance


class BusStop(_Strict):
    """Bus stop in the modelled direction."""

    name: str
    stop_id: str
    s_m: float = Field(ge=0)
    lat: float
    lon: float
    stop_type_note: str
    provenance: Provenance


class BusStopCall(_Strict):
    """Scheduled departure of a trip from a stop."""

    s_m: float = Field(ge=0)
    name: str
    departure: str = Field(pattern=_HMMSS.pattern)


class BusArrival(_Strict):
    """Deterministic bus trip entering the model (from GTFS)."""

    line: str
    destination: str
    route_kind: str
    entry_s_m: float = Field(ge=0)
    entry_description: str
    entry_time: str = Field(pattern=_HMMSS.pattern)
    stops: list[BusStopCall]
    trip_id: str
    provenance: Provenance


class DwellTime(_Strict):
    """Bus dwell time range at a stop [s]."""

    min: float = Field(gt=0)
    max: float = Field(gt=0)
    provenance: Provenance


class BusCount(_Strict):
    """Number of departures in Lipůvka per 15 minutes, by line."""

    start: str = Field(pattern=_HHMM.pattern)
    by_line: dict[str, int]


class Buses(_Strict):
    """Bus lines, stops and timetable-driven arrivals."""

    lines: dict[str, str]
    stops: list[BusStop]
    counts_per_15min_lipuvka: list[BusCount]
    arrivals: list[BusArrival]
    dwell_time_s: DwellTime
    note: str
    provenance: Provenance


class TrafficCounts(_Strict):
    """ŘSD national traffic census (CSD) data around the model."""

    modelled_section: str
    csd_2025: dict[str, dict[str, float | str]]
    csd_2020: dict[str, dict[str, float | str]]
    provenance: Provenance


class TrafficComposition(_Strict):
    """CSD composition by category (raw tables, kept for the report)."""

    data: dict[str, dict[str, object]]
    provenance: Provenance


class InputsData(_Strict):
    """Root schema of ``data/vstupy.json``."""

    schema_version: Literal[1]
    description: str
    length_m: float
    traffic_composition_csd: TrafficComposition
    demand: Demand
    vehicle_mix: VehicleMix
    vehicle_types: list[VehicleTypeSpec]
    heavy_vehicles_on_grade: HeavyOnGrade
    buses: Buses
    sources: list[str]
    traffic_counts: TrafficCounts

    @model_validator(mode="after")
    def _types_complete(self) -> Self:
        names = [t.type for t in self.vehicle_types]
        if len(names) != len(set(names)):
            raise ValueError("duplicate vehicle types")
        missing = set(RANDOM_VEHICLE_TYPES) - set(names)
        if missing:
            raise ValueError(f"vehicle_types missing {sorted(missing)}")
        for arr in self.buses.arrivals:
            if arr.entry_s_m > self.length_m:
                raise ValueError(f"bus trip {arr.trip_id} enters outside the model")
        return self

    def vehicle_type(self, name: str) -> VehicleTypeSpec:
        """Return the spec of vehicle type ``name``."""
        for t in self.vehicle_types:
            if t.type == name:
                return t
        raise KeyError(name)


def load_road_data_file(path: Path) -> RoadData:
    """Read and validate ``usek.json``."""
    return RoadData.model_validate_json(path.read_text(encoding="utf-8"))


def load_inputs_file(path: Path) -> InputsData:
    """Read and validate ``vstupy.json``."""
    return InputsData.model_validate_json(path.read_text(encoding="utf-8"))
