"""Space-time diagram: queues appear as stripes moving against the driving direction.

Responsibility: plot a speed grid (ticks × [lanes ×] cells) as an image with time on the
vertical axis (downwards) and stationing [m] on the horizontal axis; occupied cells are
coloured by speed (stopped = darkest), empty cells stay the chart surface. Key points
(P2, P4, P5, P6) can be marked as vertical lines.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.colors import BoundaryNorm
from matplotlib.figure import Figure
from numpy.typing import NDArray

from i43sim import units
from i43sim.viz.style import (
    AXIS,
    FONT,
    INK_MUTED,
    INK_PRIMARY,
    SURFACE,
    speed_colormap,
    style_axes,
)


def plot_spacetime(
    speed: NDArray[np.int8],
    t_s: NDArray[np.floating],
    cell_length_m: float,
    lane: int = 0,
    markers_s_m: dict[str, float] | None = None,
    time_step_s: float = 1.0,
    vmax: int | None = None,
    title: str | None = None,
) -> Figure:
    """Space-time diagram of one lane.

    Args:
        speed: Speed array ``ticks × cells`` or ``ticks × lanes × cells`` [cells/step],
            -1 = empty cell.
        t_s: Tick times [s], shape ``(ticks,)``.
        cell_length_m: Cell length [m].
        lane: Lane to plot (ignored for 2D input).
        markers_s_m: Named stationing marks [m].
        time_step_s: Time step [s] (for the km/h colour scale).
        vmax: Highest speed on the colour scale [cells/step]; default = max in data.
        title: Optional chart title.
    """
    grid = speed if speed.ndim == 2 else speed[:, lane, :]
    if grid.shape[0] != t_s.shape[0]:
        raise ValueError("speed and t_s must have the same number of ticks")
    top = int(vmax if vmax is not None else max(int(grid.max()), 1))
    cmap = speed_colormap(top).with_extremes(bad=SURFACE)
    norm = BoundaryNorm(np.arange(-0.5, top + 1.5), cmap.N)
    masked = np.ma.masked_less(grid, 0)

    fig = Figure(figsize=(10.0, 7.0), dpi=150, facecolor=SURFACE)
    ax = fig.add_subplot()
    style_axes(ax, grid_axis="none")
    extent = (0.0, grid.shape[1] * cell_length_m, float(t_s[-1]), float(t_s[0]))
    img = ax.imshow(
        masked, cmap=cmap, norm=norm, aspect="auto", interpolation="nearest",
        extent=extent, rasterized=True,
    )  # fmt: skip
    for name, s_m in (markers_s_m or {}).items():
        ax.axvline(s_m, color=AXIS, linewidth=1.0, linestyle=(0, (3, 3)))
        ax.text(s_m, extent[3], f" {name}", fontsize=8, color=INK_MUTED, va="bottom")
    ax.set_xlabel("poloha [m] (směr jízdy →)", fontfamily=FONT)
    ax.set_ylabel("čas [s]", fontfamily=FONT)
    if title:
        ax.set_title(title, loc="left", fontsize=11, color=INK_PRIMARY, fontfamily=FONT)
    cbar = fig.colorbar(img, ax=ax, ticks=np.arange(top + 1), fraction=0.04, pad=0.02)
    cbar.ax.set_yticklabels(
        [
            f"{v} ({units.cells_per_step_to_kmh(v, cell_length_m, time_step_s):.0f} km/h)"
            for v in range(top + 1)
        ],
        fontsize=8,
    )
    cbar.set_label("rychlost [buňky/s]", fontsize=8.5, color=INK_MUTED)
    cbar.outline.set_edgecolor(AXIS)
    fig.tight_layout()
    return fig


def plot_spacetime_from_run(run_directory: Path, lane: int = 0) -> Figure:
    """Load a run directory (``occupancy.npz`` + ``meta.json``) and plot it."""
    raise NotImplementedError
