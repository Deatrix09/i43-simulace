"""Vehicle mix sampling and the fleet state (structure of NumPy arrays).

Responsibility:
    * :class:`VehicleMix` – draws the type of a newly arriving vehicle from the share of
      types in the current 15-minute interval (or a scenario override, S5),
    * :class:`Fleet` – the state of all vehicles currently on the road as parallel NumPy
      arrays, kept sorted by head cell (upstream → downstream), so the CA rules can be
      applied vectorially.

All randomness comes from an explicitly passed ``numpy.random.Generator``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields

import numpy as np
from numpy.typing import NDArray

from i43sim.vehicles.types import VehicleKind, VehicleType

IntArray = NDArray[np.int64]
FloatArray = NDArray[np.float64]

#: Driver / vehicle behaviour flags (``Fleet.trait`` bit mask).
TRAIT_CUT_IN = 1  # forces its way right already before the merge zone
TRAIT_LEFT_HEAVY = 2  # heavy vehicle / bus that uses the left lane until the merge
TRAIT_SIDE_ROAD = 4  # entered from the side road (not part of the corridor metrics)
TRAIT_COURTEOUS = 8  # lets one side-road vehicle in
TRAIT_ZIP_LEFT = 16  # came from the climbing lane: merged right inside the zip zone


class VehicleMix:
    """Probability of each vehicle type at the entry, possibly time-dependent."""

    def __init__(
        self,
        shares_by_interval: list[dict[VehicleKind, float]],
        interval_s: float,
        t0_s: float = 0.0,
    ):
        """Create the mix.

        Args:
            shares_by_interval: Type shares [-] for each demand interval (normalised here).
            interval_s: Interval length [s] (900 s for the 15-minute profile).
            t0_s: Simulation time at which the first interval starts [s].
        """
        if not shares_by_interval:
            raise ValueError("at least one interval is required")
        if interval_s <= 0:
            raise ValueError("interval_s must be positive")
        self.shares_by_interval = [_normalise(s) for s in shares_by_interval]
        self.interval_s = interval_s
        self.t0_s = t0_s

    def shares_at(self, t_s: float) -> dict[VehicleKind, float]:
        """Type shares valid at simulation time ``t_s`` [s] (clamped to the profile)."""
        i = int((t_s - self.t0_s) // self.interval_s)
        i = min(max(i, 0), len(self.shares_by_interval) - 1)
        return self.shares_by_interval[i]

    def sample(self, t_s: float, rng: np.random.Generator) -> VehicleKind:
        """Draw a vehicle type for an arrival at simulation time ``t_s`` [s].

        Exactly one uniform number is drawn per call (reproducible stream).
        """
        shares = self.shares_at(t_s)
        kinds = sorted(shares)
        cum = np.cumsum([shares[k] for k in kinds])
        u = rng.random()
        return kinds[min(int(np.searchsorted(cum, u, side="right")), len(kinds) - 1)]

    def with_heavy_share(self, heavy_share: float, heavy: set[VehicleKind]) -> VehicleMix:
        """Return a copy where heavy types have total share ``heavy_share`` [-] (S5).

        The split among heavy types and among the other types keeps their original ratios.
        """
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


def _normalise(shares: dict[VehicleKind, float]) -> dict[VehicleKind, float]:
    total = sum(shares.values())
    if total <= 0 or any(v < 0 for v in shares.values()):
        raise ValueError("shares must be non-negative with a positive sum")
    return {k: v / total for k, v in shares.items()}


def _ints() -> IntArray:
    return np.empty(0, dtype=np.int64)


def _floats() -> FloatArray:
    return np.empty(0, dtype=np.float64)


@dataclass
class Fleet:
    """State of all vehicles on the road (aligned arrays, sorted by ``head_cell``).

    Attributes:
        vid: Unique vehicle id.
        kind: :class:`VehicleKind` code.
        lane: Lane index (0 = right/main, 1 = left/climbing).
        head_cell: Cell index of the vehicle front [cells].
        speed: Current speed [cells/step].
        length_cells: Occupied cells [cells].
        p_slowdown: Slowdown probability [-].
        t_arrival_s: Time the vehicle arrived at the entry (incl. waiting) [s].
        t_enter_s: Time the vehicle was inserted into the first cells [s].
        n_stops: Number of times the vehicle came to a stop (v > 0 → v = 0).
        climb_cap: Fractional speed cap on the climb [cells/step]; ``inf`` = none.
        trait: Behaviour flags (``TRAIT_*`` bit mask).
        origin: Index of the access it came from (−1 = model entry or timetable bus).
        exit_idx: Index of the access it will turn into (−1 = drives through to the end).
    """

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
        """Insert a vehicle keeping the order by head cell; caller checks free cells."""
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
        """Return a fleet with the vehicles selected by a mask or an index array."""
        return Fleet(**{f.name: getattr(self, f.name)[mask] for f in fields(self)})

    def remove(self, mask: NDArray[np.bool_]) -> Fleet:
        """Return the fleet without vehicles selected by ``mask`` (e.g. exited)."""
        return self.select(~mask)

    def occupancy(self, n_cells: int, n_lanes: int) -> IntArray:
        """Lane × cell grid with vehicle id in occupied cells and -1 elsewhere.

        Parts of vehicles outside ``0 … n_cells-1`` are clipped.
        """
        grid = np.full((n_lanes, n_cells), -1, dtype=np.int64)
        for k in range(int(self.length_cells.max(initial=0))):
            has = self.length_cells > k
            cells = self.head_cell[has] - k
            ok = (cells >= 0) & (cells < n_cells)
            grid[self.lane[has][ok], cells[ok]] = self.vid[has][ok]
        return grid
