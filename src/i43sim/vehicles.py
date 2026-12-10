"""Vehicle types, arrival mix sampling and NumPy fleet state."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from enum import IntEnum

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.config import VehicleConfig
from i43sim.schemas import InputsData

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]

#: Driver / vehicle behaviour flags (``Fleet.trait`` bit mask).
TRAIT_CUT_IN = 1
TRAIT_LEFT_HEAVY = 2
TRAIT_SIDE_ROAD = 4
TRAIT_COURTEOUS = 8
TRAIT_ZIP_LEFT = 16


# --------------------------------------------------------------------------- vehicle types


class VehicleKind(IntEnum):
    """Vehicle type code stored in fleet arrays and exports."""

    AUTO = 0
    DODAVKA = 1
    LEHKE_NAKLADNI = 2
    NAKLADNI_SOLO = 3
    SOUPRAVA = 4
    AUTOBUS = 5

    @property
    def data_name(self) -> str:
        """Name used in ``vstupy.json`` (e.g. ``"souprava"``)."""
        return self.name.lower()

    @classmethod
    def from_data_name(cls, name: str) -> VehicleKind:
        """Inverse of :attr:`data_name`."""
        return cls[name.upper()]


@dataclass(frozen=True, slots=True)
class VehicleType:
    """Parameters of one vehicle type for a given cell length."""

    kind: VehicleKind
    length_m: float
    length_cells: int
    max_speed_kmh: float | None
    p_slowdown: float
    is_heavy: bool


def build_vehicle_types(
    inputs: InputsData, vehicles: VehicleConfig, cell_length_m: float
) -> dict[VehicleKind, VehicleType]:
    """Combine static input data and config into :class:`VehicleType` objects."""
    key = f"{cell_length_m:g}"
    out: dict[VehicleKind, VehicleType] = {}
    for spec in inputs.vehicle_types:
        kind = VehicleKind.from_data_name(spec.type)
        if spec.type not in vehicles.p_slowdown:
            raise KeyError(f"config vehicles.p_slowdown has no value for {spec.type!r}")
        out[kind] = VehicleType(
            kind=kind,
            length_m=spec.length_m,
            length_cells=spec.length_cells[key],  # type: ignore[index]
            max_speed_kmh=None if spec.max_speed_kmh is None else float(spec.max_speed_kmh),
            p_slowdown=vehicles.p_slowdown[spec.type],
            is_heavy=spec.type in vehicles.heavy_types,
        )
    return out


def vmax_map_for(
    vtype: VehicleType, speed_limit_kmh: NDArray[np.float64], cell_length_m: float, dt_s: float
) -> NDArray[np.int64]:
    """Per-cell v_max [cells/step] of a vehicle type (road limit capped by legal max)."""
    limit = (
        speed_limit_kmh
        if vtype.max_speed_kmh is None
        else np.minimum(speed_limit_kmh, vtype.max_speed_kmh)
    )
    return np.array([units.vmax_cells(v, cell_length_m, dt_s) for v in limit], dtype=np.int64)


# --------------------------------------------------------------------------- mix & fleet


def _normalise(shares: dict[VehicleKind, float]) -> dict[VehicleKind, float]:
    total = sum(shares.values())
    if total <= 0 or any(v < 0 for v in shares.values()):
        raise ValueError("shares must be non-negative with a positive sum")
    return {k: v / total for k, v in shares.items()}


class VehicleMix:
    """Time-dependent probability distribution of arriving vehicle types."""

    def __init__(
        self,
        shares_by_interval: list[dict[VehicleKind, float]],
        interval_s: float,
        t0_s: float = 0.0,
    ) -> None:
        if not shares_by_interval:
            raise ValueError("at least one interval is required")
        if interval_s <= 0:
            raise ValueError("interval_s must be positive")
        self.shares_by_interval = [_normalise(s) for s in shares_by_interval]
        self.interval_s = interval_s
        self.t0_s = t0_s

    def shares_at(self, t_s: float) -> dict[VehicleKind, float]:
        """Type shares valid at simulation time ``t_s`` [s]."""
        i = int((t_s - self.t0_s) // self.interval_s)
        return self.shares_by_interval[min(max(i, 0), len(self.shares_by_interval) - 1)]

    def sample(self, t_s: float, rng: np.random.Generator) -> VehicleKind:
        """Draw one vehicle type at ``t_s`` [s] using a single uniform draw."""
        shares = self.shares_at(t_s)
        kinds = sorted(shares)
        cum = np.cumsum([shares[k] for k in kinds])
        return kinds[min(int(np.searchsorted(cum, rng.random(), side="right")), len(kinds) - 1)]

    def with_heavy_share(self, heavy_share: float, heavy: set[VehicleKind]) -> VehicleMix:
        """Return a copy rescaled so heavy types have total share ``heavy_share``."""
        if not 0.0 <= heavy_share <= 1.0:
            raise ValueError("heavy_share must be in [0, 1]")
        out = []
        for shares in self.shares_by_interval:
            h = sum(v for k, v in shares.items() if k in heavy)
            o = sum(v for k, v in shares.items() if k not in heavy)
            if h <= 0 or o <= 0:
                raise ValueError("both heavy and other types need a positive share")
            out.append(
                {
                    k: (v / h * heavy_share if k in heavy else v / o * (1.0 - heavy_share))
                    for k, v in shares.items()
                }
            )
        return VehicleMix(out, self.interval_s, self.t0_s)


def _ints() -> IntArray:
    return np.empty(0, dtype=np.int64)


def _floats() -> FloatArray:
    return np.empty(0, dtype=np.float64)


@dataclass
class Fleet:
    """State of all vehicles on the road as parallel arrays sorted by ``head_cell``."""

    vid: IntArray = field(default_factory=_ints)
    kind: IntArray = field(default_factory=_ints)
    lane: IntArray = field(default_factory=_ints)
    head_cell: IntArray = field(default_factory=_ints)
    speed: IntArray = field(default_factory=_ints)
    length_cells: IntArray = field(default_factory=_ints)
    p_slowdown: FloatArray = field(default_factory=_floats)
    t_arrival_s: FloatArray = field(default_factory=_floats)
    t_enter_s: FloatArray = field(default_factory=_floats)
    n_stops: IntArray = field(default_factory=_ints)
    climb_cap: FloatArray = field(default_factory=_floats)
    trait: IntArray = field(default_factory=_ints)
    origin: IntArray = field(default_factory=_ints)
    exit_idx: IntArray = field(default_factory=_ints)

    @property
    def size(self) -> int:
        """Number of vehicles on the road."""
        return int(self.vid.shape[0])

    def spawn(
        self,
        vtype: VehicleType,
        lane: int,
        head_cell: int,
        speed: int,
        t_s: float,
        vid: int,
        t_arrival_s: float | None = None,
        climb_cap: float = math.inf,
        trait: int = 0,
        origin: int = -1,
        exit_idx: int = -1,
    ) -> None:
        """Insert a vehicle while preserving head-cell order."""
        i = int(np.searchsorted(self.head_cell, head_cell, side="left"))
        values: dict[str, float] = {
            "vid": vid,
            "kind": int(vtype.kind),
            "lane": lane,
            "head_cell": head_cell,
            "speed": speed,
            "length_cells": vtype.length_cells,
            "p_slowdown": vtype.p_slowdown,
            "t_arrival_s": t_s if t_arrival_s is None else t_arrival_s,
            "t_enter_s": t_s,
            "n_stops": 0,
            "climb_cap": climb_cap,
            "trait": trait,
            "origin": origin,
            "exit_idx": exit_idx,
        }
        for f in fields(self):
            arr = getattr(self, f.name)
            setattr(self, f.name, np.insert(arr, i, values[f.name]).astype(arr.dtype))

    def select(self, mask: NDArray[np.bool_] | NDArray[np.intp] | NDArray[np.int64]) -> Fleet:
        """Return a fleet subset selected by boolean mask or index array."""
        return Fleet(**{f.name: getattr(self, f.name)[mask] for f in fields(self)})

    def remove(self, mask: NDArray[np.bool_]) -> Fleet:
        """Return the fleet without vehicles selected by ``mask``."""
        return self.select(~mask)

    def occupancy(self, n_cells: int, n_lanes: int) -> IntArray:
        """Lane × cell grid with vehicle id in occupied cells and -1 elsewhere."""
        grid = np.full((n_lanes, n_cells), -1, dtype=np.int64)
        for k in range(int(self.length_cells.max(initial=0))):
            has = self.length_cells > k
            cells = self.head_cell[has] - k
            ok = (cells >= 0) & (cells < n_cells)
            grid[self.lane[has][ok], cells[ok]] = self.vid[has][ok]
        return grid
