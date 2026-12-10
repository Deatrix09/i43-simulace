"""Pydantic schemas for ``data/usek.json`` and ``data/vstupy.json``."""

from __future__ import annotations

import itertools
import math
import re
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

LENGTH_TOL_M = 0.11
VPH_SUM_TOL = 0.6
PCT_SUM_TOL = 0.05

CellKey = Literal["7.5", "2.5"]
_HHMM = re.compile(r"^\d{2}:\d{2}$")
_HMMSS = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")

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

VehicleTypeName = Literal[
    "auto", "dodavka", "lehke_nakladni", "nakladni_solo", "souprava", "autobus"
]
RANDOM_VEHICLE_TYPES: tuple[str, ...] = (
    "auto",
    "dodavka",
    "lehke_nakladni",
    "nakladni_solo",
    "souprava",
)


class _DataModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


# --------------------------------------------------------------------------- usek.json


class SegmentCells(_DataModel):
    """Cell index range of a segment for one cell length."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)
    vmax_car_exact: float = Field(gt=0)
    vmax_car: int = Field(gt=0)


class Segment(_DataModel):
    """Homogeneous road segment (U1–U7)."""

    code: str = Field(pattern=r"^U\d+$")
    name: str
    s_start_m: float = Field(ge=0)
    s_end_m: float = Field(gt=0)
    length_m: float = Field(gt=0)
    lanes: Literal[1, 2]
    lane_drop: bool
    speed_limit_kmh: int = Field(gt=0)
    grade_mean_pct: float
    cells: dict[CellKey, SegmentCells]

    @model_validator(mode="after")
    def _length_consistent(self) -> Self:
        if not math.isclose(self.s_end_m - self.s_start_m, self.length_m, abs_tol=LENGTH_TOL_M):
            raise ValueError(f"{self.code}: s_end_m - s_start_m != length_m")
        if self.lane_drop and self.lanes != 2:
            raise ValueError(f"{self.code}: lane_drop requires lanes == 2")
        return self


class Point(_DataModel):
    """Named point on the road with stationing and GPS coordinates."""

    code: str
    kind: PointKind
    description: str
    s_m: float = Field(ge=0)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    z_m: float
    in_model: bool


class CellMap(_DataModel):
    """Precomputed per-cell maps for one cell length."""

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
            if not 0 <= idx <= self.n_cells:
                raise ValueError(f"point {code} cell {idx} outside 0..{self.n_cells}")
        return self


class RoadData(_DataModel):
    """Root schema of ``data/usek.json``."""

    schema_version: Literal[1]
    length_m: float = Field(gt=0)
    segments: list[Segment] = Field(min_length=1)
    points: list[Point]
    cell_maps: dict[CellKey, CellMap]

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


# --------------------------------------------------------------------------- vstupy.json


def _check_by_type_total(by_type: dict[str, float], total: float, label: str) -> None:
    if set(by_type) != set(RANDOM_VEHICLE_TYPES):
        raise ValueError(f"{label}: by_type keys must be {RANDOM_VEHICLE_TYPES}")
    if not math.isclose(sum(by_type.values()), total, abs_tol=VPH_SUM_TOL):
        raise ValueError(f"{label}: sum by type {sum(by_type.values()):.1f} != total {total}")


class HourlyDemand(_DataModel):
    """Hourly traffic intensity [veh/h] split by vehicle type."""

    start: str = Field(pattern=_HHMM.pattern)
    end: str = Field(pattern=_HHMM.pattern)
    by_type_vph: dict[str, float]
    total_vph: float = Field(ge=0)

    @model_validator(mode="after")
    def _sum(self) -> Self:
        _check_by_type_total(self.by_type_vph, self.total_vph, f"hour {self.start}")
        return self


class QuarterHourDemand(_DataModel):
    """15-minute traffic intensity [veh/h]."""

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


class Demand(_DataModel):
    """Morning demand profile (Poisson arrival rates)."""

    direction_share_to_brno: dict[str, float]
    hourly: list[HourlyDemand]
    quarter_hourly: list[QuarterHourDemand]

    @field_validator("quarter_hourly")
    @classmethod
    def _contiguous_quarters(cls, v: list[QuarterHourDemand]) -> list[QuarterHourDemand]:
        minutes = [int(q.start[:2]) * 60 + int(q.start[3:]) for q in v]
        if any(b - a != 15 for a, b in itertools.pairwise(minutes)):
            raise ValueError("quarter_hourly must be contiguous 15-minute steps")
        return v

    @model_validator(mode="after")
    def _quarters_add_up_to_hours(self) -> Self:
        for hour in self.hourly:
            qs = [q for q in self.quarter_hourly if q.start[:2] == hour.start[:2]]
            if len(qs) == 4:
                volume = sum(q.vehicles_per_15min for q in qs)
                if not math.isclose(volume, hour.total_vph, abs_tol=VPH_SUM_TOL):
                    raise ValueError(
                        f"hour {hour.start}: quarters carry {volume:.1f} vehicles, "
                        f"hourly intensity is {hour.total_vph} veh/h"
                    )
        return self


class VehicleMix(_DataModel):
    """Vehicle type shares [%] – daily and 7–8 h morning peak."""

    daily_pct: dict[str, float]
    morning_7_8_pct: dict[str, float]

    @model_validator(mode="after")
    def _sums(self) -> Self:
        for name in ("daily_pct", "morning_7_8_pct"):
            shares: dict[str, float] = getattr(self, name)
            if set(shares) != set(RANDOM_VEHICLE_TYPES):
                raise ValueError(f"{name}: keys must be {RANDOM_VEHICLE_TYPES}")
            if not math.isclose(sum(shares.values()), 100.0, abs_tol=PCT_SUM_TOL):
                raise ValueError(f"{name}: shares sum to {sum(shares.values())} != 100")
        return self


class VehicleTypeSpec(_DataModel):
    """Static parameters of one vehicle type."""

    type: VehicleTypeName
    length_m: float = Field(gt=0)
    length_cells: dict[CellKey, int]
    max_speed_kmh: int | None
    p_slowdown: float = Field(ge=0, le=1)


class BusStop(_DataModel):
    """Bus stop in the modelled direction."""

    name: str
    stop_id: str
    s_m: float = Field(ge=0)


class BusStopCall(_DataModel):
    """Scheduled departure of a bus trip from a stop."""

    s_m: float = Field(ge=0)
    name: str
    departure: str = Field(pattern=_HMMSS.pattern)


class BusArrival(_DataModel):
    """Timetable bus trip entering the model (GTFS)."""

    line: str
    entry_s_m: float = Field(ge=0)
    entry_time: str = Field(pattern=_HMMSS.pattern)
    stops: list[BusStopCall]
    trip_id: str


class DwellTime(_DataModel):
    """Bus dwell time range at a stop [s]."""

    min: float = Field(gt=0)
    max: float = Field(gt=0)


class Buses(_DataModel):
    """Bus lines, stops and timetable trips."""

    stops: list[BusStop]
    arrivals: list[BusArrival]
    dwell_time_s: DwellTime


class TrafficCounts(_DataModel):
    """Traffic census (CSD) counts around the modelled section."""

    csd_2025: dict[str, dict[str, float | str]]
    csd_2020: dict[str, dict[str, float | str]]


class InputsData(_DataModel):
    """Root schema of ``data/vstupy.json``."""

    schema_version: Literal[1]
    length_m: float
    demand: Demand
    vehicle_mix: VehicleMix
    vehicle_types: list[VehicleTypeSpec]
    buses: Buses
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
