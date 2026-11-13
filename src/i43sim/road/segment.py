"""Road segments and per-cell maps of speed limit, number of lanes and grade.

Responsibility: turn the continuous description of the road (segments U1–U7 in metres,
points P0–P8) into arrays indexed by cell for a chosen cell length. Speed limits are kept
in km/h per cell; conversion to v_max in cells/step happens via :mod:`i43sim.units` and
depends on the vehicle type (legal caps, grade).

Lane indexing: lane 0 = right (main) lane, lane 1 = left (climbing) lane, which exists
only between the configured start/end points (P2 → P4 by default, P2 → P6 in S2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from i43sim import units


@dataclass(frozen=True, slots=True)
class Segment:
    """A homogeneous part of the road in continuous coordinates.

    Attributes:
        code: Segment code (``"U1"`` … ``"U7"``).
        name: Human-readable name.
        s_start_m: Start stationing [m].
        s_end_m: End stationing [m].
        lanes: Number of lanes in the modelled direction.
        lane_drop: True if the left lane ends at ``s_end_m`` (2 → 1 merge).
        speed_limit_kmh: Posted speed limit [km/h].
        grade_mean_pct: Mean grade [%] (positive = uphill in driving direction).
    """

    code: str
    name: str
    s_start_m: float
    s_end_m: float
    lanes: int
    lane_drop: bool
    speed_limit_kmh: float
    grade_mean_pct: float

    @property
    def length_m(self) -> float:
        """Segment length [m]."""
        return self.s_end_m - self.s_start_m


@dataclass(frozen=True, slots=True)
class CellMaps:
    """Per-cell attributes of the road for one cell length.

    Attributes:
        cell_length_m: Cell length [m].
        speed_limit_kmh: Posted limit per cell [km/h], shape ``(n_cells,)``.
        lanes: Number of lanes per cell (1 or 2), shape ``(n_cells,)``.
        grade_pct: Grade per cell [%], shape ``(n_cells,)``.
    """

    cell_length_m: float
    speed_limit_kmh: NDArray[np.float64]
    lanes: NDArray[np.int8]
    grade_pct: NDArray[np.float64]

    @property
    def n_cells(self) -> int:
        """Number of cells along the road."""
        return int(self.speed_limit_kmh.shape[0])


class Road:
    """Discretised road: segments, named points and per-cell maps."""

    def __init__(
        self,
        segments: list[Segment],
        points_s_m: dict[str, float],
        cell_length_m: float,
        reference_grade_pct: NDArray[np.float64] | None = None,
    ) -> None:
        """Create the road.

        Args:
            segments: Contiguous segments from s = 0 to the model end.
            points_s_m: Stationing of named points [m], e.g. ``{"P6": 2489.9}``.
            cell_length_m: Cell length [m].
            reference_grade_pct: Per-cell grade [%] from ``usek.json`` cell maps (the
                DMR 5G profile itself is not part of the data, so grade per cell is taken
                from the precomputed map).
        """
        self.segments = segments
        self.points_s_m = points_s_m
        self.cell_length_m = cell_length_m
        self.reference_grade_pct = reference_grade_pct

    @property
    def length_m(self) -> float:
        """Total modelled length [m]."""
        return self.segments[-1].s_end_m

    @property
    def n_cells(self) -> int:
        """Number of cells for the configured cell length."""
        return units.length_m_to_n_cells(self.length_m, self.cell_length_m)

    def cell_of(self, s_m: float) -> int:
        """Cell index of stationing ``s_m`` [m] (the model end maps to ``n_cells``)."""
        if not 0.0 <= s_m <= self.length_m + 1e-9:
            raise ValueError(f"s = {s_m} m outside the model 0 … {self.length_m} m")
        return units.m_to_cell_index(s_m, self.cell_length_m)

    def cell_of_point(self, code: str) -> int:
        """Cell index of a named point (e.g. ``"P6"`` – signalised crossing)."""
        return self.cell_of(self.points_s_m[code])

    def cell_range(self, s_start_m: float, s_end_m: float) -> tuple[int, int]:
        """Cells whose centre lies in ``[s_start_m, s_end_m)`` as ``(first, end_exclusive)``."""
        c = self.cell_length_m
        first = max(0, math.ceil(s_start_m / c - 0.5 - 1e-9))
        end = min(self.n_cells, math.ceil(s_end_m / c - 0.5 - 1e-9))
        return first, max(first, end)

    def build_cell_maps(
        self,
        second_lane_cells: tuple[int, int] | None = None,
        limit_overrides_kmh: dict[str, float] | None = None,
    ) -> CellMaps:
        """Build per-cell maps.

        A cell belongs to the segment that contains its *centre* ``(i + ½)·c`` – the same
        rule as the reference maps in ``usek.json`` (checked in tests).

        Args:
            second_lane_cells: ``(start, end)`` cell range of the left lane (end
                exclusive); ``None`` = single lane everywhere.
            limit_overrides_kmh: Segment code → replacement speed limit (scenario S6).

        Returns:
            Per-cell speed limit, lane count and grade.
        """
        n = self.n_cells
        overrides = limit_overrides_kmh or {}
        unknown = set(overrides) - {s.code for s in self.segments}
        if unknown:
            raise KeyError(f"unknown segment codes {sorted(unknown)}")
        limit = np.full(n, np.nan)
        for seg in self.segments:
            a, b = self.cell_range(seg.s_start_m, seg.s_end_m)
            if seg is self.segments[-1]:
                b = n
            limit[a:b] = overrides.get(seg.code, seg.speed_limit_kmh)
        if np.isnan(limit).any():  # pragma: no cover - guarded by schema contiguity
            raise ValueError("cell map has cells not covered by any segment")
        lanes = np.ones(n, dtype=np.int8)
        if second_lane_cells is not None:
            a, b = second_lane_cells
            if not 0 <= a < b <= n:
                raise ValueError(f"invalid second lane cell range {second_lane_cells}")
            lanes[a:b] = 2
        if self.reference_grade_pct is not None:
            if self.reference_grade_pct.shape != (n,):
                raise ValueError("reference grade map does not match the number of cells")
            grade = self.reference_grade_pct.astype(np.float64)
        else:
            grade = np.zeros(n)
        return CellMaps(
            cell_length_m=self.cell_length_m, speed_limit_kmh=limit, lanes=lanes, grade_pct=grade
        )
