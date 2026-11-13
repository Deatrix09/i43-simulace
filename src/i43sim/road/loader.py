"""Loading of ``data/usek.json`` and construction of a :class:`~i43sim.road.segment.Road`.

Responsibility: bridge between the validated data schema (:class:`i43sim.schemas.RoadData`)
and the simulation-side road object. Loading/validation is implemented; building the
discretised road is a stub for layer 3 (open road).
"""

from __future__ import annotations

from pathlib import Path

from i43sim.config import ROAD_DATA_FILE
from i43sim.road.segment import Road
from i43sim.schemas import RoadData, load_road_data_file


def load_road_data(path: Path = ROAD_DATA_FILE) -> RoadData:
    """Read and validate ``usek.json``."""
    return load_road_data_file(path)


def build_road(data: RoadData, cell_length_m: float) -> Road:
    """Create a :class:`Road` for the given cell length [m] from validated data."""
    raise NotImplementedError
