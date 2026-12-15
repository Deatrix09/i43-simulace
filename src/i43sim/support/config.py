"""Schémata YAML konfigurace, slučování scénářů a načítání datových souborů."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from i43sim.support.schemas import (
    RANDOM_VEHICLE_TYPES,
    InputsData,
    RoadData,
    load_inputs_file,
    load_road_data_file,
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"
SCENARIO_DIR = CONFIG_DIR / "scenarios"
OUTPUT_DIR = PROJECT_ROOT / "outputs"

ROAD_DATA_FILE = DATA_DIR / "usek.json"
INPUTS_FILE = DATA_DIR / "vstupy.json"
DEFAULT_CONFIG_FILE = CONFIG_DIR / "default.yaml"

SUPPORTED_CELL_LENGTHS_M: tuple[float, ...] = (7.5, 2.5)
_KNOWN_VEHICLE_TYPES: frozenset[str] = frozenset((*RANDOM_VEHICLE_TYPES, "autobus"))


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------- sekce konfigurace


class GridConfig(_Cfg):
    """Prostorová a časová diskretizace."""

    cell_length_m: float
    time_step_s: float = Field(gt=0)

    @model_validator(mode="after")
    def _supported_cell_length(self) -> Self:
        if self.cell_length_m not in SUPPORTED_CELL_LENGTHS_M:
            raise ValueError(f"cell_length_m must be one of {SUPPORTED_CELL_LENGTHS_M}")
        return self


class WindowConfig(_Cfg):
    """Simulované ranní okno (náběhová + měřená část)."""

    start_clock: str = Field(pattern=r"^\d{2}:\d{2}$")
    warmup_s: float = Field(ge=0)
    duration_s: float = Field(gt=0)


class VehicleConfig(_Cfg):
    """Pravděpodobnosti náhodného zpomalení a klasifikace těžkých vozidel."""

    p_slowdown: dict[str, float]
    heavy_types: list[str]

    @model_validator(mode="after")
    def _known_types(self) -> Self:
        unknown = (set(self.p_slowdown) | set(self.heavy_types)) - _KNOWN_VEHICLE_TYPES
        if unknown:
            raise ValueError(f"unknown vehicle types {sorted(unknown)}")
        if any(not 0.0 <= p <= 1.0 for p in self.p_slowdown.values()):
            raise ValueError("p_slowdown must be in [0, 1]")
        return self


class GradeConfig(_Cfg):
    """Omezení rychlosti těžkých vozidel ve stoupání."""

    enabled: bool
    climb_start_point: str
    climb_end_point: str
    climb_types: list[str]
    loaded_types: list[str]
    loaded_share: float = Field(ge=0, le=1)
    loaded_climb_kmh: tuple[float, float]
    other_climb_kmh: tuple[float, float]
    vmax_rounding: Literal["stochastic", "nearest"]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        unknown = (set(self.climb_types) | set(self.loaded_types)) - _KNOWN_VEHICLE_TYPES
        if unknown:
            raise ValueError(f"unknown vehicle types {sorted(unknown)}")
        if not set(self.loaded_types) <= set(self.climb_types):
            raise ValueError("grade.loaded_types must be a subset of grade.climb_types")
        for lo, hi in (self.loaded_climb_kmh, self.other_climb_kmh):
            if not 0 < lo <= hi:
                raise ValueError("climb speed range must satisfy 0 < low <= high")
        return self


class LaneConfig(_Cfg):
    """Dvoupruhový úsek a pravidla změny jízdního pruhu."""

    two_lanes_enabled: bool
    second_lane_start_point: str
    second_lane_end_point: str
    trucks_keep_right: bool
    rule_set: Literal["asymmetric", "symmetric"]
    lookahead_extra_cells: int = Field(ge=0)
    p_change: float = Field(ge=0, le=1)
    heavy_left_share: float = Field(default=0.0, ge=0, le=1)
    entry_by_type: bool = True
    light_keep_right: bool = False


class MergeConfig(_Cfg):
    """Chování při zařazování na konci stoupacího pruhu (zip vs. brzké)."""

    strategy: Literal["zip", "early"]
    zip_zone_points: tuple[str, str]
    early_merge_distance_m: float | None = Field(default=None, gt=0)
    cut_in_share: float = Field(default=0.0, ge=0, le=1)
    cut_in_distance_m: float = Field(default=0.0, ge=0)
    zip_compliance: float = Field(default=0.0, ge=0, le=1)
    zip_merge_m: float | None = Field(default=None, gt=0)


class SignalConfig(_Cfg):
    """Chodecký semafor na tlačítko v Lipůvce."""

    enabled: bool
    point: str
    red_duration_s: float | None = Field(default=None, gt=0)
    request_delay_s: float | None = Field(default=None, ge=0)
    all_red_before_ped_s: float = Field(default=2.0, ge=0)
    red_yellow_s: float = Field(default=2.0, ge=0)
    min_green_gap_s: float | None = Field(default=None, ge=0)
    pedestrian_rate_per_h: float | None = Field(default=None, ge=0)
    pedestrian_peak_rate_per_h: float | None = Field(default=None, ge=0)
    pedestrian_peak_window: tuple[str, str] | None = None
    bus_press_stops: list[str] = Field(default_factory=list)
    bus_press_probability: float = Field(default=0.0, ge=0, le=1)
    bus_press_delay_s: tuple[float, float] = (0.0, 0.0)

    @model_validator(mode="after")
    def _peak_complete(self) -> Self:
        if (self.pedestrian_peak_rate_per_h is None) != (self.pedestrian_peak_window is None):
            raise ValueError("signal: pedestrian_peak_rate_per_h and _window go together")
        return self


class BusConfig(_Cfg):
    """Autobusy dle jízdního řádu a autobusové zálivy."""

    enabled: bool
    dwell_time_s: tuple[float, float] | None = None
    bay_capacity: dict[str, int] = Field(default_factory=dict)
    bay_exit_priority: bool = True


class AccessConfig(_Cfg):
    """Vedlejší napojení zleva nebo zprava k modelované komunikaci."""

    name: str
    label: str
    point: str
    offset_m: float = 0.0
    side: Literal["left", "right"]
    turn_out_share: float = Field(default=0.0, ge=0, le=1)
    inflow_share_of_main: float = Field(default=0.0, ge=0)
    parking: bool = False


class TurnConfig(_Cfg):
    """Akceptace mezer pro odbočení vlevo přes virtuální protisměr."""

    critical_gap_left_from_major_s: float = Field(default=4.1, gt=0)
    critical_gap_left_from_minor_s: float = Field(default=7.1, gt=0)
    opposite_share_of_main: float | None = Field(default=None, ge=0)
    park_and_ride_cross_probability: float = Field(default=0.0, ge=0, le=1)
    park_walk_s: tuple[float, float] = (30.0, 90.0)


class ZebraConfig(_Cfg):
    """Neřízený přechod pro chodce (zebra)."""

    point: str
    rate_per_h: float = Field(ge=0)
    peak_rate_per_h: float = Field(ge=0)


class PedestrianConfig(_Cfg):
    """Chodci na řízeném přechodu, zebrách nebo v podchodu."""

    enabled: bool = True
    peak_window: tuple[str, str] = ("06:45", "08:15")
    group_size: tuple[int, int] = (1, 3)
    walk_speed_ms: tuple[float, float] = (1.0, 1.5)
    crossing_width_m: float = Field(default=7.0, gt=0)
    signal_green_s: float = Field(default=7.0, gt=0)
    zebras: list[ZebraConfig] = Field(default_factory=list)
    underpass_point: str | None = None
    underpass_extra_m: float = Field(default=40.0, ge=0)


class SideRoadConfig(_Cfg):
    """Vedlejší silnice zprava (II/379 u P7) a ohleduplnost řidičů."""

    enabled: bool = False
    point: str = "P7"
    demand_share_of_main: float | None = Field(default=None, ge=0)
    count_section_after: str = "6-0360"
    count_section_before: str = "6-0370"
    courtesy_kinds: list[str] = Field(default_factory=list)
    courtesy_probability_listed: float = Field(default=0.0, ge=0, le=1)
    courtesy_probability_other: float = Field(default=0.0, ge=0, le=1)
    courtesy_lookahead_m: float = Field(default=30.0, gt=0)


class DemandConfig(_Cfg):
    """Dopravní poptávka na vstupu do úseku."""

    profile: Literal["quarter_hourly", "constant"]
    scale: float = Field(gt=0)
    constant_vph: float | None = Field(default=None, gt=0)
    heavy_share: float | None = Field(default=None, ge=0, le=1)
    mix: Literal["profile", "morning_7_8", "daily"]
    scale_profile: list[tuple[str, str, float]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _constant_needs_value(self) -> Self:
        if self.profile == "constant" and self.constant_vph is None:
            raise ValueError("demand.profile='constant' requires demand.constant_vph")
        return self


class SpeedLimitConfig(_Cfg):
    """Volitelné přepisy rychlostních limitů na vybraných úsecích."""

    climb_segments: list[str]
    climb_limit_kmh: float | None = Field(default=None, gt=0)


class ExperimentConfig(_Cfg):
    """Nastavení replikací a intervalů spolehlivosti."""

    runs: int = Field(gt=0)
    confidence_level: float = Field(gt=0, lt=1)
    base_seed: int = Field(ge=0)


class MetricsConfig(_Cfg):
    """Práh detekce kolon a sledované zóny úzkých hrdel."""

    queue_max_speed_kmh: float = Field(ge=0)  # max. rychlost auta v koloně [km/h]
    queue_max_gap_m: float = Field(ge=0)  # max. mezera mezi auty ve stejné koloně [m]
    queue_zones: dict[str, tuple[str, str]] = Field(default_factory=dict)  # zóny {název: (od, do)}


class OutputConfig(_Cfg):
    """Možnosti exportu výstupů běhu."""

    dir: str
    record_trajectories: bool
    trajectory_format: Literal["parquet", "npz"]
    record_every_s: float = Field(gt=0)


class SimulationConfig(_Cfg):
    """Kořenové schéma ``config/default.yaml`` a sloučených variant scénářů."""

    grid: GridConfig
    window: WindowConfig
    vehicles: VehicleConfig
    grade: GradeConfig
    lanes: LaneConfig
    merge: MergeConfig
    signal: SignalConfig
    buses: BusConfig
    side_road: SideRoadConfig = Field(default_factory=SideRoadConfig)
    accesses: list[AccessConfig] = Field(default_factory=list)
    turns: TurnConfig = Field(default_factory=TurnConfig)
    pedestrians: PedestrianConfig = Field(default_factory=PedestrianConfig)
    demand: DemandConfig
    speed_limits: SpeedLimitConfig
    experiment: ExperimentConfig
    metrics: MetricsConfig
    output: OutputConfig

    def check_against(self, road: RoadData) -> None:
        """Ověří všechny odkazy na body a úseky proti ``usek.json``."""
        for code in (
            self.lanes.second_lane_start_point,
            self.lanes.second_lane_end_point,
            self.signal.point,
            *self.merge.zip_zone_points,
            self.grade.climb_start_point,
            self.grade.climb_end_point,
            self.side_road.point,
            *(a.point for a in self.accesses),
            *(z.point for z in self.pedestrians.zebras),
            *([self.pedestrians.underpass_point] if self.pedestrians.underpass_point else []),
        ):
            road.point(code)
        for seg in self.speed_limits.climb_segments:
            road.segment(seg)
        for a, b in self.metrics.queue_zones.values():
            road.point(a)
            road.point(b)


# ----------------------------------------------------------------------------- scénáře


class SweepRange(_Cfg):
    """Aritmetický rozsah hodnot pro sweep (včetně ``stop``)."""

    start: float
    stop: float
    step: float | None = Field(default=None, gt=0)

    def values(self) -> list[float]:
        """Rozvine rozsah na konkrétní hodnoty."""
        if self.step is None:
            raise ValueError("sweep range step is not set")
        n = round((self.stop - self.start) / self.step)
        return [self.start + i * self.step for i in range(n + 1)]


class Sweep(_Cfg):
    """Jednoparametrický sweep přes tečkovanou cestu v konfiguraci."""

    parameter: str = Field(pattern=r"^[a-z_]+(\.[a-z_0-9]+)+$")
    values: list[Any] | None = None
    range: SweepRange | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.values is None) == (self.range is None):
            raise ValueError("sweep needs exactly one of 'values' or 'range'")
        return self

    def expand(self) -> list[Any]:
        """Vrátí seznam hodnot pro sweep."""
        if self.values is not None:
            return list(self.values)
        assert self.range is not None
        return list(self.range.values())


class ScenarioConfig(_Cfg):
    """Kořenové schéma souboru ``config/scenarios/S*.yaml``."""

    id: str = Field(pattern=r"^S\d+$")
    name: str
    description: str
    research_questions: list[int]
    overrides: dict[str, Any] = Field(default_factory=dict)
    sweep: Sweep | None = None


class Variant(BaseModel):
    """Konkrétní sloučená konfigurace jedné varianty scénáře."""

    model_config = ConfigDict(frozen=True)

    scenario_id: str
    label: str
    config: SimulationConfig


# ---------------------------------------------------------------------------- načítání


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top-level YAML must be a mapping")
    return data


def deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Vrátí kopii ``base`` s rekurzivně sloučenými přepisy ``overrides``."""
    out = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def set_dotted(data: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    """Vrátí kopii ``data`` s hodnotou ``value`` nastavenou v cestě ``a.b.c``."""
    out = copy.deepcopy(data)
    node = out
    *parents, leaf = dotted.split(".")
    for key in parents:
        if not isinstance(node.get(key), dict):
            raise KeyError(f"unknown config path {dotted!r}")
        node = node[key]
    if leaf not in node:
        raise KeyError(f"unknown config path {dotted!r}")
    node[leaf] = value
    return out


def load_default_config_dict(path: Path = DEFAULT_CONFIG_FILE) -> dict[str, Any]:
    """Načte ``default.yaml`` jako běžný slovník."""
    return _read_yaml(path)


def load_default_config(path: Path = DEFAULT_CONFIG_FILE) -> SimulationConfig:
    """Načte a zvaliduje ``default.yaml``."""
    return SimulationConfig.model_validate(load_default_config_dict(path))


def scenario_path(scenario: str) -> Path:
    """Převede ID scénáře (``"S0"``) nebo cestu na jeho YAML soubor."""
    candidate = Path(scenario)
    return candidate if candidate.suffix in {".yaml", ".yml"} else SCENARIO_DIR / f"{scenario}.yaml"


def load_scenario(scenario: str) -> ScenarioConfig:
    """Načte a zvaliduje definici scénáře podle ID nebo cesty."""
    return ScenarioConfig.model_validate(_read_yaml(scenario_path(scenario)))


def list_scenarios() -> list[str]:
    """ID všech scénářů v ``config/scenarios``, seřazená číselně."""
    ids = [p.stem for p in SCENARIO_DIR.glob("S*.yaml")]
    return sorted(ids, key=lambda s: (int(s[1:]) if s[1:].isdigit() else 10**6, s))


def scenario_variants(
    scenario: ScenarioConfig, base: dict[str, Any] | None = None
) -> list[Variant]:
    """Sloučí přepisy scénáře do výchozí konfigurace a rozvine případný sweep."""
    base = load_default_config_dict() if base is None else base
    merged = deep_merge(base, scenario.overrides)
    if scenario.sweep is None:
        return [
            Variant(
                scenario_id=scenario.id,
                label=scenario.id,
                config=SimulationConfig.model_validate(merged),
            )
        ]
    return [
        Variant(
            scenario_id=scenario.id,
            label=f"{scenario.id}[{scenario.sweep.parameter}={value}]",
            config=SimulationConfig.model_validate(
                set_dotted(merged, scenario.sweep.parameter, value)
            ),
        )
        for value in scenario.sweep.expand()
    ]


def load_road_data(path: Path = ROAD_DATA_FILE) -> RoadData:
    """Načte a zvaliduje ``data/usek.json``."""
    return load_road_data_file(path)


def load_inputs(path: Path = INPUTS_FILE) -> InputsData:
    """Načte a zvaliduje ``data/vstupy.json``."""
    return load_inputs_file(path)
