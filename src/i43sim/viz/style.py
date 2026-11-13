"""Shared chart style: colour tokens and axis styling for Matplotlib figures.

Responsibility: one place for the colours and chrome of all 2D charts, so every figure
reads as one system. Values are the validated light-mode reference palette (categorical
slots in fixed order, a one-hue blue sequential ramp, recessive grid and axes).
"""

from __future__ import annotations

from typing import Literal

from matplotlib import font_manager
from matplotlib.axes import Axes
from matplotlib.colors import ListedColormap

SURFACE = "#fcfcfb"
INK_PRIMARY = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"

#: Categorical slots in fixed order (never cycled): blue, orange, aqua.
SERIES = ("#2a78d6", "#eb6834", "#1baf7a")

#: Sequential blue ramp, light → dark (steps 100 … 700).
BLUE_RAMP = (
    "#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
    "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b",
)  # fmt: skip


def _pick_font(candidates: tuple[str, ...]) -> list[str]:
    """First installed system sans from ``candidates`` (DejaVu Sans ships with Matplotlib)."""
    installed = {f.name for f in font_manager.fontManager.ttflist}
    return [next((c for c in candidates if c in installed), "DejaVu Sans")]


FONT = _pick_font(("Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"))


def cz(value: float, digits: int | None = None) -> str:
    """Format a number the Czech way: decimal comma, thin-space thousands."""
    text = f"{value:,.{digits}f}" if digits is not None else f"{value:,g}"
    return text.replace(",", " ").replace(".", ",")


def speed_colormap(vmax: int) -> ListedColormap:
    """Ordinal colormap for speeds 0 … vmax [cells/step]: stopped = darkest.

    Uses ramp steps 250 … 700 so even the fastest vehicles stay visible (≥ 2:1) on
    the light surface, and a jam (v = 0) stands out as the darkest mark.
    """
    usable = BLUE_RAMP[3:]  # step 250 … 700
    n = vmax + 1
    picks = [usable[round(i * (len(usable) - 1) / max(n - 1, 1))] for i in range(n)]
    return ListedColormap(list(reversed(picks)), name=f"speed_0_{vmax}")


def style_axes(ax: Axes, grid_axis: Literal["both", "x", "y", "none"] = "both") -> None:
    """Recessive chrome: hairline grid, muted ticks, no top/right spines."""
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK_MUTED, labelcolor=INK_SECONDARY, labelsize=9)
    ax.xaxis.label.set_color(INK_SECONDARY)
    ax.yaxis.label.set_color(INK_SECONDARY)
    if grid_axis != "none":
        ax.grid(True, axis=grid_axis, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
