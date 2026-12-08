"""Configuration: loading YAML model/scenario configs and data files, pydantic schemas.

Responsibility:
    * schemas of ``config/default.yaml`` (:class:`SimulationConfig`) and
      ``config/scenarios/S*.yaml`` (:class:`ScenarioConfig`),
    * deep-merging scenario overrides into the default config and expanding parameter
      sweeps into concrete run variants,
    * locating and loading ``data/usek.json`` and ``data/vstupy.json``.

Parameters that the sources do not give are ``None`` in YAML with a ``TODO doplnit``
comment; the simulation layers that need them must fail loudly until they are filled in.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from i43sim.schemas import (
    RANDOM_VEHICLE_TYPES,
    InputsData,
    RoadData,
    load_inputs_file,
    load_road_data_file,
)

#: Repository root (src/i43sim/config.py → parents[2]).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_DIR = PROJECT_ROOT / "config"
SCENARIO_DIR = CONFIG_DIR / "scenarios"
OUTPUT_DIR = PROJECT_ROOT / "outputs"

ROAD_DATA_FILE = DATA_DIR / "usek.json"
INPUTS_FILE = DATA_DIR / "vstupy.json"
DEFAULT_CONFIG_FILE = CONFIG_DIR / "default.yaml"

#: Cell lengths for which the data files contain cell maps [m].
SUPPORTED_CELL_LENGTHS_M: tuple[float, ...] = (7.5, 2.5)


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------- sub-sections


class GridConfig(_Cfg):
    """Discretisation of space and time."""

    cell_length_m: float = Field(description="cell length [m]: 7.5 (default) or 2.5 (fine)")
    time_step_s: float = Field(gt=0, description="CA time step [s]")

    @model_validator(mode="after")
    def _supported_cell_length(self) -> Self:
        # usek.json / vstupy.json carry cell maps and vehicle cell counts only for these two
        if self.cell_length_m not in SUPPORTED_CELL_LENGTHS_M:
            raise ValueError(f"cell_length_m must be one of {SUPPORTED_CELL_LENGTHS_M}")
        return self


class WindowConfig(_Cfg):
    """Simulated time window (clock times of the morning peak)."""

    start_clock: str = Field(pattern=r"^\d{2}:\d{2}$", description="warm-up start, HH:MM")
    warmup_s: float = Field(ge=0, description="warm-up excluded from statistics [s]")
    duration_s: float = Field(gt=0, description="measured period after warm-up [s]")


class VehicleConfig(_Cfg):
    """Driver/vehicle behaviour parameters of the CA."""

    p_slowdown: dict[str, float] = Field(
        description="NaSch random slowdown probability per vehicle type [-]"
    )
    heavy_types: list[str] = Field(description="types counted as 'kamion' (S5 share)")

    @model_validator(mode="after")
    def _known_types(self) -> Self:
        known = {*RANDOM_VEHICLE_TYPES, "autobus"}
        unknown = (set(self.p_slowdown) | set(self.heavy_types)) - known
        if unknown:
            raise ValueError(f"unknown vehicle types {sorted(unknown)}")
        if any(not 0.0 <= p <= 1.0 for p in self.p_slowdown.values()):
            raise ValueError("p_slowdown must be in [0, 1]")
        return self


class GradeConfig(_Cfg):
    """Climb speed of heavy vehicles (layer 5, :mod:`i43sim.ca.grade`)."""

    enabled: bool
    climb_start_point: str = Field(description="point code where the climb cap starts")
    climb_end_point: str = Field(description="point code where the climb cap ends")
    climb_types: list[str] = Field(description="vehicle types slowed by the grade")
    loaded_types: list[str] = Field(description="climb types that can be fully loaded")
    loaded_share: float = Field(ge=0, le=1, description="share of fully loaded vehicles [-]")
    loaded_climb_kmh: tuple[float, float] = Field(description="climb speed, loaded [km/h]")
    other_climb_kmh: tuple[float, float] = Field(description="climb speed, others [km/h]")
    vmax_rounding: Literal["stochastic", "nearest"]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        known = {*RANDOM_VEHICLE_TYPES, "autobus"}
        unknown = (set(self.climb_types) | set(self.loaded_types)) - known
        if unknown:
            raise ValueError(f"unknown vehicle types {sorted(unknown)}")
        if not set(self.loaded_types) <= set(self.climb_types):
            raise ValueError("grade.loaded_types must be a subset of grade.climb_types")
        for lo, hi in (self.loaded_climb_kmh, self.other_climb_kmh):
            if not 0 < lo <= hi:
                raise ValueError("climb speed range must satisfy 0 < low <= high")
        return self


class LaneConfig(_Cfg):
    """Two-lane section and lane-changing rules."""

    two_lanes_enabled: bool
    second_lane_start_point: str = Field(description="point code where lane 2 starts")
    second_lane_end_point: str = Field(description="point code where lane 2 ends (merge)")
    trucks_keep_right: bool
    rule_set: Literal["asymmetric", "symmetric"] = Field(
        description="Rickert et al. 1996: asymmetric = keep right (return whenever safe)"
    )
    lookahead_extra_cells: int = Field(ge=0, description="l = l_o = v + this [cells]")
    p_change: float = Field(ge=0, le=1, description="probability of a voluntary change [-]")
    heavy_left_share: float = Field(
        default=0.0,
        ge=0,
        le=1,
        description="share of heavy vehicles and buses that do use the left (climbing) lane "
        "and stay there until the merge, despite trucks_keep_right [-]",
    )
    entry_by_type: bool = Field(
        default=True,
        description="at P2 the single lane continues as the LEFT lane: slow vehicles (trucks, "
        "buses) turn right into the climbing lane, the others go straight on (left); "
        "false = everybody stays right (single lane = right lane, older model)",
    )
    light_keep_right: bool = Field(
        default=False,
        description="light vehicles return right whenever safe (asymmetric rule); false = "
        "they stay in the left (through) lane unless it is blocked",
    )


class MergeConfig(_Cfg):
    """Behaviour at the end of the climbing lane (zip vs. early merge)."""

    strategy: Literal["zip", "early"]
    zip_zone_points: tuple[str, str] = Field(
        description="points whose distance gives the zip merge zone before the lane end"
    )
    early_merge_distance_m: float | None = Field(default=None, gt=0)
    cut_in_share: float = Field(
        default=0.0,
        ge=0,
        le=1,
        description="share of drivers who force their way into the right lane already before "
        "the merge zone, accepting gaps where the follower has to brake [-]",
    )
    cut_in_distance_m: float = Field(
        default=0.0,
        ge=0,
        description="how far before the start of the mandatory merge zone they start [m]",
    )
    zip_compliance: float = Field(
        default=0.0,
        ge=0,
        le=1,
        description="strict zip 1:1: probability that a right-lane driver in the zip zone "
        "lets the first waiting left-lane vehicle in (when the vehicle ahead of him did not "
        "itself come from the left); 0 = merging into gaps only [-]",
    )
    zip_merge_m: float | None = Field(
        default=None,
        gt=0,
        description="zip: the merge point – the last metres before the lane end where the "
        "left-lane vehicles merge (one by one); before it both lanes are used. "
        "null = the whole zip zone (older model) [m]",
    )


class SignalConfig(_Cfg):
    """Pedestrian push-button signal in Lipůvka."""

    enabled: bool
    point: str = Field(description="point code of the signalised crossing")
    red_duration_s: float | None = Field(default=None, gt=0)
    request_delay_s: float | None = Field(default=None, ge=0)
    all_red_before_ped_s: float = Field(
        default=2.0,
        ge=0,
        description="all-red clearance pause between car red and pedestrian green [s]",
    )
    red_yellow_s: float = Field(
        default=2.0,
        ge=0,
        description="red + yellow aspect at the end of car red before green [s]",
    )
    min_green_gap_s: float | None = Field(default=None, ge=0)
    pedestrian_rate_per_h: float | None = Field(
        default=None, ge=0, description="button presses outside the peak window [1/h]"
    )
    pedestrian_peak_rate_per_h: float | None = Field(
        default=None, ge=0, description="button presses inside the peak window [1/h]"
    )
    pedestrian_peak_window: tuple[str, str] | None = Field(
        default=None, description="peak window of button presses, clock HH:MM – HH:MM"
    )

    bus_press_stops: list[str] = Field(
        default_factory=list,
        description="stops (vstupy.buses.stops) where alighting passengers walk back to the "
        "crossing and press the button",
    )
    bus_press_probability: float = Field(
        default=0.0, ge=0, le=1, description="probability that a bus stop causes a press [-]"
    )
    bus_press_delay_s: tuple[float, float] = Field(
        default=(0.0, 0.0), description="walk from the stop to the button, uniform [s]"
    )

    @model_validator(mode="after")
    def _peak_complete(self) -> Self:
        if (self.pedestrian_peak_rate_per_h is None) != (self.pedestrian_peak_window is None):
            raise ValueError("signal: pedestrian_peak_rate_per_h and _window go together")
        return self


class BusConfig(_Cfg):
    """Timetable-driven buses."""

    enabled: bool
    dwell_time_s: tuple[float, float] | None = None
    bay_capacity: dict[str, int] = Field(
        default_factory=dict,
        description="stop name (vstupy.buses.stops) → buses fitting into its bay; "
        "unlisted stops have no bay (bus stops in the lane)",
    )
    bay_exit_priority: bool = Field(
        default=True,
        description="leaving the bay the bus only needs free cells (drivers let it out); "
        "else it waits for a gap like at a STOP sign",
    )


class AccessConfig(_Cfg):
    """A minor access on the LEFT or RIGHT of the modelled direction (turn-outs and entries)."""

    name: str
    label: str
    point: str = Field(description="point code the access position is measured from")
    offset_m: float = Field(default=0.0, description="position = point + offset [m]")
    side: Literal["left", "right"]
    turn_out_share: float = Field(
        default=0.0, ge=0, le=1, description="share of main-road vehicles turning into it [-]"
    )
    inflow_share_of_main: float = Field(
        default=0.0, ge=0, description="vehicles joining from it, share of the main demand [-]"
    )
    parking: bool = Field(
        default=False, description="turning vehicles park; drivers may walk to the crossing"
    )


class TurnConfig(_Cfg):
    """Gap acceptance for left turns across the (virtual) opposite stream."""

    critical_gap_left_from_major_s: float = Field(default=4.1, gt=0)
    critical_gap_left_from_minor_s: float = Field(default=7.1, gt=0)
    opposite_share_of_main: float | None = Field(
        default=None,
        ge=0,
        description="opposite-direction flow / modelled flow; null = from the direction "
        "shares in vstupy.json (cars): (1 − p) / p",
    )
    park_and_ride_cross_probability: float = Field(default=0.0, ge=0, le=1)
    park_walk_s: tuple[float, float] = (30.0, 90.0)


class ZebraConfig(_Cfg):
    """Unsignalised zebra crossing where drivers give way to pedestrians."""

    point: str
    rate_per_h: float = Field(ge=0, description="pedestrian groups per hour outside the peak")
    peak_rate_per_h: float = Field(ge=0, description="groups per hour inside the peak window")


class PedestrianConfig(_Cfg):
    """Pedestrians (groups) at the signalised crossing and at zebras."""

    enabled: bool = True
    peak_window: tuple[str, str] = ("06:45", "08:15")
    group_size: tuple[int, int] = Field(default=(1, 3), description="uniform integer range")
    walk_speed_ms: tuple[float, float] = (1.0, 1.5)
    crossing_width_m: float = Field(default=7.0, gt=0)
    signal_green_s: float = Field(
        default=7.0, gt=0, description="pedestrian green at the signal (start window) [s]"
    )
    zebras: list[ZebraConfig] = Field(default_factory=list)
    underpass_point: str | None = Field(
        default=None,
        description="point where pedestrians use an underpass instead of crossing the road "
        "(scenario S9: underpass instead of the signal); they never block traffic",
    )
    underpass_extra_m: float = Field(
        default=40.0, ge=0, description="extra walking length of stairs / ramps (both sides) [m]"
    )


class SideRoadConfig(_Cfg):
    """Vehicles joining from a side road on the right (II/379 at P7) and courtesy."""

    enabled: bool = False
    point: str = Field(default="P7", description="point code of the junction")
    demand_share_of_main: float | None = Field(
        default=None,
        ge=0,
        description="side-road inflow as a share of the main-road demand [-]; "
        "null = from CSD 2025 (sections after / before the junction)",
    )
    count_section_after: str = "6-0360"
    count_section_before: str = "6-0370"
    courtesy_kinds: list[str] = Field(
        default_factory=list, description="vehicle types (vstupy names) with the higher courtesy"
    )
    courtesy_probability_listed: float = Field(
        default=0.0, ge=0, le=1, description="P(driver of a listed type lets one vehicle in) [-]"
    )
    courtesy_probability_other: float = Field(default=0.0, ge=0, le=1)
    courtesy_lookahead_m: float = Field(
        default=30.0, gt=0, description="drivers closer than this to the junction decide [m]"
    )


class DemandConfig(_Cfg):
    """Traffic demand at the entry."""

    profile: Literal["quarter_hourly", "constant"]
    scale: float = Field(gt=0, description="multiplier of the demand profile [-]")
    constant_vph: float | None = Field(default=None, gt=0)
    heavy_share: float | None = Field(default=None, ge=0, le=1)
    mix: Literal["profile", "morning_7_8", "daily"]
    scale_profile: list[tuple[str, str, float]] = Field(
        default_factory=list,
        description="time-of-day multipliers [(from HH:MM, to HH:MM, factor)] applied to the "
        "quarter-hourly profile on top of `scale`; 1 outside the listed periods",
    )

    @model_validator(mode="after")
    def _constant_needs_value(self) -> Self:
        if self.profile == "constant" and self.constant_vph is None:
            raise ValueError("demand.profile='constant' requires demand.constant_vph")
        return self


class SpeedLimitConfig(_Cfg):
    """Optional overrides of posted speed limits."""

    climb_segments: list[str]
    climb_limit_kmh: float | None = Field(default=None, gt=0)


class ExperimentConfig(_Cfg):
    """Replications and statistics."""

    runs: int = Field(gt=0)
    confidence_level: float = Field(gt=0, lt=1)
    base_seed: int = Field(ge=0)


class MetricsConfig(_Cfg):
    """Definition of a queue for the metrics (model choice, not a measurement)."""

    queue_max_speed_kmh: float = Field(ge=0, description="queued at or below this speed [km/h]")
    queue_max_gap_m: float = Field(ge=0, description="max. gap inside one queue [m]")
    queue_zones: dict[str, tuple[str, str]] = Field(
        default_factory=dict,
        description="bottleneck zone → (from point, to point]; a queue belongs to the zone "
        "containing its downstream end",
    )


class OutputConfig(_Cfg):
    """What to store from a run."""

    dir: str
    record_trajectories: bool
    trajectory_format: Literal["parquet", "npz"]
    record_every_s: float = Field(gt=0)


class SimulationConfig(_Cfg):
    """Root schema of ``config/default.yaml`` (and of every merged scenario variant)."""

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
        """Validate cross-references to ``usek.json`` (point and segment codes)."""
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


# ----------------------------------------------------------------------------- scenarios


class SweepRange(_Cfg):
    """Arithmetic range of sweep values (inclusive ``stop``)."""

    start: float
    stop: float
    step: float | None = Field(default=None, gt=0)

    def values(self) -> list[float]:
        """Expand the range; fails while ``step`` is still a TODO."""
        if self.step is None:
            raise ValueError("sweep range step is not set (TODO doplnit)")
        n = round((self.stop - self.start) / self.step)
        return [self.start + i * self.step for i in range(n + 1)]


class Sweep(_Cfg):
    """One-parameter sweep: dotted path into :class:`SimulationConfig` and its values."""

    parameter: str = Field(pattern=r"^[a-z_]+(\.[a-z_0-9]+)+$")
    values: list[Any] | None = None
    range: SweepRange | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.values is None) == (self.range is None):
            raise ValueError("sweep needs exactly one of 'values' or 'range'")
        return self

    def expand(self) -> list[Any]:
        """Return the list of values to run."""
        if self.values is not None:
            return list(self.values)
        assert self.range is not None
        return list(self.range.values())


class ScenarioConfig(_Cfg):
    """Root schema of ``config/scenarios/S*.yaml``."""

    id: str = Field(pattern=r"^S\d+$")
    name: str
    description: str
    research_questions: list[int]
    overrides: dict[str, Any] = Field(default_factory=dict)
    sweep: Sweep | None = None


class Variant(BaseModel):
    """A concrete, fully merged configuration for one scenario variant."""

    model_config = ConfigDict(frozen=True)

    scenario_id: str
    label: str
    config: SimulationConfig


# ------------------------------------------------------------------------------ loading


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top-level YAML must be a mapping")
    return data


def deep_merge(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``base`` with ``overrides`` merged in recursively."""
    out = copy.deepcopy(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def set_dotted(data: dict[str, Any], dotted: str, value: Any) -> dict[str, Any]:
    """Return a copy of ``data`` with ``a.b.c`` set to ``value`` (path must exist)."""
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
    """Load ``default.yaml`` as a plain dict (for merging)."""
    return _read_yaml(path)


def load_default_config(path: Path = DEFAULT_CONFIG_FILE) -> SimulationConfig:
    """Load and validate ``default.yaml``."""
    return SimulationConfig.model_validate(load_default_config_dict(path))


def scenario_path(scenario: str) -> Path:
    """Resolve a scenario id (``"S0"``) or a path to its YAML file."""
    candidate = Path(scenario)
    if candidate.suffix in {".yaml", ".yml"}:
        return candidate
    return SCENARIO_DIR / f"{scenario}.yaml"


def load_scenario(scenario: str) -> ScenarioConfig:
    """Load and validate a scenario definition by id or path."""
    return ScenarioConfig.model_validate(_read_yaml(scenario_path(scenario)))


def list_scenarios() -> list[str]:
    """Ids of all scenarios in ``config/scenarios``, in numeric order (S0 … S9, S10)."""
    ids = [p.stem for p in SCENARIO_DIR.glob("S*.yaml")]
    return sorted(ids, key=lambda s: (int(s[1:]) if s[1:].isdigit() else 10**6, s))


def scenario_variants(
    scenario: ScenarioConfig, base: dict[str, Any] | None = None
) -> list[Variant]:
    """Merge scenario overrides into the default config and expand its sweep."""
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
    variants = []
    for value in scenario.sweep.expand():
        cfg = set_dotted(merged, scenario.sweep.parameter, value)
        variants.append(
            Variant(
                scenario_id=scenario.id,
                label=f"{scenario.id}[{scenario.sweep.parameter}={value}]",
                config=SimulationConfig.model_validate(cfg),
            )
        )
    return variants


def load_road_data(path: Path = ROAD_DATA_FILE) -> RoadData:
    """Load and validate ``data/usek.json``."""
    return load_road_data_file(path)


def load_inputs(path: Path = INPUTS_FILE) -> InputsData:
    """Load and validate ``data/vstupy.json``."""
    return load_inputs_file(path)
