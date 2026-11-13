"""Loading of ``data/usek.json`` and construction of a :class:`~i43sim.road.segment.Road`.

Responsibility: bridge between the validated data schema (:class:`i43sim.schemas.RoadData`)
and the simulation-side road object.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from i43sim.config import ROAD_DATA_FILE
from i43sim.road.segment import Road, Segment
from i43sim.schemas import RoadData, load_road_data_file


def load_road_data(path: Path = ROAD_DATA_FILE) -> RoadData:
    """Read and validate ``usek.json``."""
    return load_road_data_file(path)


def build_road(data: RoadData, cell_length_m: float) -> Road:
    """Create a :class:`Road` for the given cell length [m] from validated data.

    Grade per cell comes from the reference cell map of the same cell length.
    """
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
    grade = None
    if key in data.cell_maps:
        grade = np.asarray(data.cell_maps[key].grade_pct, dtype=np.float64)
    return Road(segments, points, cell_length_m, reference_grade_pct=grade)
