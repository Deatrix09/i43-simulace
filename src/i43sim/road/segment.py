"""Road segments and per-cell maps of speed limit, number of lanes and grade.

Responsibility: turn the continuous description of the road (segments U1–U7 in metres,
points P0–P8) into arrays indexed by cell for a chosen cell length. Speed limits are kept
in km/h per cell; conversion to v_max in cells/step happens via :mod:`i43sim.units` and
depends on the vehicle type (legal caps, grade).

Lane indexing: lane 0 = right (main) lane, lane 1 = left (climbing) lane, which exists
only between the configured start/end points (P2 → P4 by default, P2 → P6 in S2).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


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
        raise NotImplementedError

    @property
    def n_cells(self) -> int:
        """Number of cells for the configured cell length."""
        raise NotImplementedError

    def cell_of(self, s_m: float) -> int:
        """Cell index of stationing ``s_m`` [m]."""
        raise NotImplementedError

    def cell_of_point(self, code: str) -> int:
        """Cell index of a named point (e.g. ``"P6"`` – signalised crossing)."""
        raise NotImplementedError

    def build_cell_maps(
        self,
        second_lane_cells: tuple[int, int] | None = None,
        limit_overrides_kmh: dict[str, float] | None = None,
    ) -> CellMaps:
        """Build per-cell maps.

        Args:
            second_lane_cells: ``(start, end)`` cell range of the left lane (end
                exclusive); ``None`` = single lane everywhere.
            limit_overrides_kmh: Segment code → replacement speed limit (scenario S6).

        Returns:
            Per-cell speed limit, lane count and grade.
        """
        raise NotImplementedError
