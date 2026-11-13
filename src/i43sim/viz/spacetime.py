"""Space-time diagram: queues appear as stripes moving against the driving direction.

Responsibility: plot ``occupancy.npz`` (ticks × lanes × cells) as an image with time on
the vertical axis and stationing [m] on the horizontal axis, colour = speed; mark key
points (P2, P4, P5, P6) as vertical lines.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray


def plot_spacetime(
    speed: NDArray[np.int8],
    t_s: NDArray[np.float32],
    cell_length_m: float,
    lane: int = 0,
    markers_s_m: dict[str, float] | None = None,
) -> Figure:
    """Space-time diagram of one lane.

    Args:
        speed: Speed array ticks × lanes × cells [cells/step], -1 = empty.
        t_s: Tick times [s].
        cell_length_m: Cell length [m].
        lane: Lane to plot.
        markers_s_m: Named stationing marks [m].
    """
    raise NotImplementedError


def plot_spacetime_from_run(run_directory: Path, lane: int = 0) -> Figure:
    """Load a run directory (``occupancy.npz`` + ``meta.json``) and plot it."""
    raise NotImplementedError
