"""Vehicle types: car, van, light truck, rigid truck, semitrailer, bus.

Responsibility: immutable per-type parameters in model units (length in cells, legal speed
cap, slowdown probability) derived from ``data/vstupy.json`` (lengths, cells, legal caps)
and ``config/default.yaml`` (p_slowdown, climb speeds).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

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
    """Combine data and config into :class:`VehicleType` objects for ``cell_length_m`` [m]."""
    raise NotImplementedError
