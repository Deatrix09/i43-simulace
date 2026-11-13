"""Vehicle types: car, van, light truck, rigid truck, semitrailer, bus.

Responsibility: immutable per-type parameters in model units (length in cells, legal speed
cap, slowdown probability) derived from ``data/vstupy.json`` (lengths, cells, legal caps)
and ``config/default.yaml`` (p_slowdown, climb speeds).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.config import VehicleConfig
from i43sim.schemas import InputsData


class VehicleKind(IntEnum):
    """Vehicle type code stored in the fleet arrays (``uint8``) and in exports."""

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
    """Parameters of one vehicle type for a given cell length.

    Attributes:
        kind: Type code.
        length_m: Physical length [m].
        length_cells: Occupied cells incl. gap (from ``vstupy.json``) [cells].
        max_speed_kmh: Legal speed cap outside towns [km/h]; ``None`` = road limit only.
        p_slowdown: NaSch random slowdown probability [-].
        is_heavy: Counted as heavy vehicle ('kamion') for scenario S5.
    """

    kind: VehicleKind
    length_m: float
    length_cells: int
    max_speed_kmh: float | None
    p_slowdown: float
    is_heavy: bool


def build_vehicle_types(
    inputs: InputsData, vehicles: VehicleConfig, cell_length_m: float
) -> dict[VehicleKind, VehicleType]:
    """Combine data and config into :class:`VehicleType` objects for ``cell_length_m`` [m].

    Lengths in cells and legal speed caps come from ``vstupy.json``; the slowdown
    probability and the 'heavy' flag from the config.
    """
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
    """Per-cell v_max [cells/step] of a vehicle type: road limit capped by the legal max."""
    limit = speed_limit_kmh
    if vtype.max_speed_kmh is not None:
        limit = np.minimum(limit, vtype.max_speed_kmh)
    return np.array([units.vmax_cells(v, cell_length_m, dt_s) for v in limit], dtype=np.int64)
