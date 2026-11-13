"""Vehicle mix sampling and the fleet state (structure of NumPy arrays).

Responsibility:
    * :class:`VehicleMix` – draws the type of a newly arriving vehicle from the share of
      types in the current 15-minute interval (or a scenario override, S5),
    * :class:`Fleet` – the state of all vehicles currently on the road as parallel NumPy
      arrays, so the CA rules can be applied vectorially.

All randomness comes from an explicitly passed ``numpy.random.Generator``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from i43sim.vehicles.types import VehicleKind, VehicleType


class VehicleMix:
    """Probability of each vehicle type at the entry, possibly time-dependent."""

    def __init__(self, shares_by_interval: list[dict[VehicleKind, float]], interval_s: float):
        """Create the mix.

        Args:
            shares_by_interval: Type shares [-] (summing to 1) for each demand interval.
            interval_s: Interval length [s] (900 s for the 15-minute profile).
        """
        self.shares_by_interval = shares_by_interval
        self.interval_s = interval_s

    def sample(self, t_s: float, rng: np.random.Generator) -> VehicleKind:
        """Draw a vehicle type for an arrival at simulation time ``t_s`` [s]."""
        raise NotImplementedError

    def with_heavy_share(self, heavy_share: float, heavy: set[VehicleKind]) -> VehicleMix:
        """Return a copy where heavy types have total share ``heavy_share`` [-] (S5)."""
        raise NotImplementedError


@dataclass
class Fleet:
    """State of all vehicles on the road (one entry per vehicle, aligned arrays).

    Attributes:
        vid: Unique vehicle id.
        kind: :class:`VehicleKind` code.
        lane: Lane index (0 = right/main, 1 = left/climbing).
        head_cell: Cell index of the vehicle front [cells].
        speed: Current speed [cells/step].
        length_cells: Occupied cells [cells].
        p_slowdown: Slowdown probability [-].
        t_enter_s: Time of entering the model [s].
        n_stops: Number of times the vehicle came to a stop (v → 0).
    """

    vid: NDArray[np.int64] = field(default_factory=lambda: np.empty(0, dtype=np.int64))
    kind: NDArray[np.uint8] = field(default_factory=lambda: np.empty(0, dtype=np.uint8))
    lane: NDArray[np.int8] = field(default_factory=lambda: np.empty(0, dtype=np.int8))
    head_cell: NDArray[np.int32] = field(default_factory=lambda: np.empty(0, dtype=np.int32))
    speed: NDArray[np.int16] = field(default_factory=lambda: np.empty(0, dtype=np.int16))
    length_cells: NDArray[np.int16] = field(default_factory=lambda: np.empty(0, dtype=np.int16))
    p_slowdown: NDArray[np.float64] = field(default_factory=lambda: np.empty(0))
    t_enter_s: NDArray[np.float64] = field(default_factory=lambda: np.empty(0))
    n_stops: NDArray[np.int32] = field(default_factory=lambda: np.empty(0, dtype=np.int32))

    @property
    def size(self) -> int:
        """Number of vehicles on the road."""
        return int(self.vid.shape[0])

    def spawn(self, vtype: VehicleType, lane: int, head_cell: int, speed: int, t_s: float) -> int:
        """Insert a vehicle and return its id; caller checks that cells are free."""
        raise NotImplementedError

    def remove(self, mask: NDArray[np.bool_]) -> Fleet:
        """Return the fleet without vehicles selected by ``mask`` (e.g. exited)."""
        raise NotImplementedError

    def occupancy(self, n_cells: int, n_lanes: int) -> NDArray[np.int64]:
        """Lane × cell grid with vehicle id in occupied cells and -1 elsewhere."""
        raise NotImplementedError
