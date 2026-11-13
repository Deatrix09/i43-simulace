"""Space-time diagram: queues appear as stripes moving against the driving direction.

Responsibility: plot a speed grid (ticks × [lanes ×] cells) as an image with time on the
vertical axis (downwards) and stationing [m] on the horizontal axis; occupied cells are
coloured by speed (stopped = darkest), empty cells stay the chart surface. Key points
(P2, P4, P5, P6) can be marked as vertical lines.

Long runs (thousands of ticks) are aggregated into time bins showing the *mean speed of
the vehicles in each cell* [km/h] – otherwise single vehicles shrink below one pixel.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.colors import BoundaryNorm, LinearSegmentedColormap, Normalize
from matplotlib.figure import Figure
from numpy.typing import NDArray

from i43sim import units
from i43sim.viz.style import (
    AXIS,
    BLUE_RAMP,
    FONT,
    INK_MUTED,
    INK_PRIMARY,
    INK_SECONDARY,
    SURFACE,
    speed_colormap,
    style_axes,
)

#: Target number of image rows for aggregated long runs.
TARGET_ROWS = 300


def _clock_formatter(start_clock: str):  # type: ignore[no-untyped-def]
    start = units.clock_to_s(start_clock)

    def fmt(t: float, _pos: int) -> str:
        return units.s_to_clock(start + t)[:5]

    return fmt


def plot_spacetime(
    speed: NDArray[np.int8],
    t_s: NDArray[np.floating],
    cell_length_m: float,
    lane: int = 0,
    markers_s_m: dict[str, float] | None = None,
    time_step_s: float = 1.0,
    vmax: int | None = None,
    title: str | None = None,
    aggregate_s: float | None = None,
    start_clock: str | None = None,
    hlines_s: dict[str, float] | None = None,
) -> Figure:
    """Space-time diagram of one lane.

    Args:
        speed: Speed array ``ticks × cells`` or ``ticks × lanes × cells`` [cells/step],
            -1 = empty cell.
        t_s: Tick times [s], shape ``(ticks,)``.
        cell_length_m: Cell length [m].
        lane: Lane to plot (ignored for 2D input).
        markers_s_m: Named stationing marks [m] (vertical dashed lines).
        time_step_s: Time step [s] (for the km/h colour scale).
        vmax: Highest speed on the colour scale [cells/step]; default = max in data.
        title: Optional chart title.
        aggregate_s: Time bin [s]; if set, show the mean speed [km/h] per bin and cell.
        start_clock: ``"HH:MM"`` of ``t = 0``; the time axis is then shown as clock time.
        hlines_s: Named times [s] marked by horizontal lines (e.g. end of warm-up).
    """
    grid = speed if speed.ndim == 2 else speed[:, lane, :]
    if grid.shape[0] != t_s.shape[0]:
        raise ValueError("speed and t_s must have the same number of ticks")
    if grid.shape[0] == 0:
        raise ValueError("no ticks to plot")
    top = int(vmax if vmax is not None else max(int(grid.max()), 1))
    top_kmh = units.cells_per_step_to_kmh(top, cell_length_m, time_step_s)
    width_m = grid.shape[1] * cell_length_m

    fig = Figure(figsize=(10.0, 7.0), dpi=150, facecolor=SURFACE)
    ax = fig.add_subplot()
    style_axes(ax, grid_axis="none")

    if aggregate_s is not None and aggregate_s > time_step_s:
        tick_dt = float(t_s[1] - t_s[0]) if t_s.size > 1 else time_step_s
        b = max(1, round(aggregate_s / tick_dt))
        n_bins = grid.shape[0] // b
        g = grid[: n_bins * b].reshape(n_bins, b, grid.shape[1]).astype(np.float64)
        occupied = g >= 0
        count = occupied.sum(axis=1)
        total = np.where(occupied, g, 0.0).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            mean_cells = np.where(count > 0, total / np.maximum(count, 1), np.nan)
        image = np.ma.masked_invalid(mean_cells * cell_length_m / time_step_s / units.MS_PER_KMH)
        cmap = LinearSegmentedColormap.from_list(
            "speed_kmh", list(reversed(BLUE_RAMP[3:])), N=256
        ).with_extremes(bad=SURFACE)
        norm: Normalize = Normalize(vmin=0.0, vmax=top_kmh)
        t0, t1 = float(t_s[0]) - tick_dt, float(t_s[n_bins * b - 1])
        bar_label = f"průměrná rychlost v buňce za {b * tick_dt:.0f} s [km/h]"
        ticks = None
    else:
        image = np.ma.masked_less(grid, 0)
        cmap = speed_colormap(top).with_extremes(bad=SURFACE)
        norm = BoundaryNorm(np.arange(-0.5, top + 1.5), cmap.N)
        t0, t1 = float(t_s[0]), float(t_s[-1])
        bar_label = "rychlost [buňky/s]"
        ticks = np.arange(top + 1)

    img = ax.imshow(
        image, cmap=cmap, norm=norm, aspect="auto", interpolation="nearest",
        extent=(0.0, width_m, t1, t0), rasterized=True,
    )  # fmt: skip

    last_label_s = -np.inf
    row = 0
    for name, s_m in sorted((markers_s_m or {}).items(), key=lambda kv: kv[1]):
        ax.axvline(s_m, color=AXIS, linewidth=1.0, linestyle=(0, (3, 3)))
        row = 1 - row if s_m - last_label_s < 0.05 * width_m else 0
        ax.text(
            s_m, 1.005 + 0.035 * row, name, transform=ax.get_xaxis_transform(),
            fontsize=8, color=INK_MUTED, ha="center", va="bottom",
        )  # fmt: skip
        last_label_s = s_m
    for name, t in (hlines_s or {}).items():
        if t0 <= t <= t1:
            ax.axhline(t, color=INK_PRIMARY, linewidth=0.8, linestyle=(0, (2, 2)))
            ax.text(
                0.01 * width_m, t, name, fontsize=7.5, color=INK_PRIMARY, ha="left",
                va="bottom", bbox={"boxstyle": "round,pad=0.2", "fc": SURFACE, "ec": "none"},
            )  # fmt: skip

    ax.set_xlabel("poloha [m] (směr jízdy →)", fontfamily=FONT)
    if start_clock:
        # ticks on whole quarter hours (half hours for long runs) of the clock
        step = 900 if t1 - t0 <= 3 * 3600 else 1800
        offset = -units.clock_to_s(start_clock) % step
        first = offset + step * np.ceil((t0 - offset) / step)
        ax.set_yticks(np.arange(first, t1 + 1e-9, step))
        ax.yaxis.set_major_formatter(_clock_formatter(start_clock))
        ax.set_ylabel("čas", fontfamily=FONT)
    else:
        ax.set_ylabel("čas [s]", fontfamily=FONT)
    if title:
        ax.set_title(title, loc="left", fontsize=11, color=INK_PRIMARY, fontfamily=FONT, pad=22)
    cbar = fig.colorbar(img, ax=ax, ticks=ticks, fraction=0.04, pad=0.02)
    if ticks is not None:
        cbar.ax.set_yticklabels(
            [
                f"{v} ({units.cells_per_step_to_kmh(v, cell_length_m, time_step_s):.0f} km/h)"
                for v in range(top + 1)
            ],
            fontsize=8,
        )
    cbar.ax.tick_params(labelsize=8, colors=INK_MUTED, labelcolor=INK_SECONDARY)
    cbar.set_label(bar_label, fontsize=8.5, color=INK_MUTED)
    cbar.outline.set_edgecolor(AXIS)
    fig.tight_layout()
    return fig


def plot_spacetime_from_run(
    run_directory: Path, lane: int = 0, markers: tuple[str, ...] = ()
) -> Figure:
    """Load a run directory (``occupancy.npz`` + ``meta.json``) and plot it.

    Runs longer than :data:`TARGET_ROWS` ticks are aggregated into time bins.

    Args:
        run_directory: Directory written by :func:`i43sim.export.write_run`.
        lane: Lane to plot.
        markers: Point codes from ``meta.polyline`` to mark (e.g. ``("P4", "P6")``).
    """
    from i43sim.export import read_meta, read_occupancy

    meta = read_meta(run_directory)
    occ = read_occupancy(run_directory)
    points = {p.code: p.s_m for p in meta.polyline}
    t_s = occ["t_s"]
    tick_dt = float(t_s[1] - t_s[0]) if t_s.size > 1 else meta.time_step_s
    aggregate = None
    if t_s.size > TARGET_ROWS:
        aggregate = max(1, round(t_s.size / TARGET_ROWS)) * tick_dt
    return plot_spacetime(
        occ["speed"],
        t_s,
        meta.cell_length_m,
        lane=lane,
        markers_s_m={c: points[c] for c in markers if c in points},
        time_step_s=meta.time_step_s,
        vmax=max(int(occ["speed"].max(initial=0)), 1),
        title=f"{meta.label}, seed {meta.seed}, pruh {lane}",
        aggregate_s=aggregate,
        start_clock=meta.start_clock,
        hlines_s={"konec zahřívání": meta.warmup_s},
    )
