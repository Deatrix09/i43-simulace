"""Úseky komunikace a mapy po buňkách (rychlostní limit, pruhy, sklon)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from i43sim import units
from i43sim.support.schemas import RoadData


@dataclass(frozen=True, slots=True)
class Segment:
    """Homogenní úsek komunikace ve spojitých souřadnicích [m]."""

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
        """Délka úseku [m]."""
        return self.s_end_m - self.s_start_m


@dataclass(frozen=True, slots=True)
class CellMaps:
    """Atributy komunikace po buňkách pro jednu délku buňky."""

    cell_length_m: float
    speed_limit_kmh: NDArray[np.float64]
    lanes: NDArray[np.int8]
    grade_pct: NDArray[np.float64]

    @property
    def n_cells(self) -> int:
        """Počet buněk podél komunikace."""
        return int(self.speed_limit_kmh.shape[0])


class Road:
    """Diskretizovaná komunikace: úseky, pojmenované body a mapy po buňkách."""

    def __init__(
        self,
        segments: list[Segment],
        points_s_m: dict[str, float],
        cell_length_m: float,
        reference_grade_pct: NDArray[np.float64] | None = None,
    ) -> None:
        self.segments = segments
        self.points_s_m = points_s_m
        self.cell_length_m = cell_length_m
        self.reference_grade_pct = reference_grade_pct

    @property
    def length_m(self) -> float:
        """Celková modelovaná délka [m]."""
        return self.segments[-1].s_end_m

    @property
    def n_cells(self) -> int:
        """Počet buněk pro nastavenou délku buňky."""
        return units.length_m_to_n_cells(self.length_m, self.cell_length_m)

    def cell_of(self, s_m: float) -> int:
        """Index buňky obsahující staničení ``s_m`` [m]."""
        if not 0.0 <= s_m <= self.length_m + 1e-9:
            raise ValueError(f"s = {s_m} m outside the model 0 … {self.length_m} m")
        return units.m_to_cell_index(s_m, self.cell_length_m)

    def cell_of_point(self, code: str) -> int:
        """Index buňky pojmenovaného bodu (např. ``"P6"``)."""
        return self.cell_of(self.points_s_m[code])

    def cell_range(self, s_start_m: float, s_end_m: float) -> tuple[int, int]:
        """Buňky se středem v ``[s_start_m, s_end_m)`` jako ``(first, end_exclusive)``."""
        c = self.cell_length_m
        first = max(0, math.ceil(s_start_m / c - 0.5 - 1e-9))
        end = min(self.n_cells, math.ceil(s_end_m / c - 0.5 - 1e-9))
        return first, max(first, end)

    def build_cell_maps(
        self,
        second_lane_cells: tuple[int, int] | None = None,
        limit_overrides_kmh: dict[str, float] | None = None,
    ) -> CellMaps:
        """Sestaví mapy rychlostního limitu, počtu pruhů a sklonu po buňkách."""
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
        if np.isnan(limit).any():  # pragma: no cover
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


def build_road(data: RoadData, cell_length_m: float) -> Road:
    """Vytvoří :class:`Road` pro ``cell_length_m`` [m] ze zvalidovaných dat komunikace."""
    segments = [
        Segment(
            code=s.code,
            name=s.name,
            s_start_m=s.s_start_m,
            s_end_m=s.s_end_m,
            lanes=s.lanes,
            lane_drop=s.lane_drop,
            speed_limit_kmh=float(s.speed_limit_kmh),
            grade_mean_pct=s.grade_mean_pct,
        )
        for s in data.segments
    ]
    points = {p.code: p.s_m for p in data.points if p.in_model}
    key = f"{cell_length_m:g}"
    grade = (
        np.asarray(data.cell_maps[key].grade_pct, dtype=np.float64)
        if key in data.cell_maps
        else None
    )
    return Road(segments, points, cell_length_m, reference_grade_pct=grade)
