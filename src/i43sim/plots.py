"""Matplotlib plots (space-time, fundamental diagram) and closed-ring experiment."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from matplotlib import font_manager
from matplotlib.axes import Axes
from matplotlib.colors import BoundaryNorm, LinearSegmentedColormap, ListedColormap, Normalize
from matplotlib.figure import Figure
from numpy.typing import NDArray

from i43sim import units
from i43sim.ca import (
    NaSchParams,
    deterministic_flow,
    init_ring,
    mean_flow_ring,
    simulate_ring,
)

# ========================================================================= style & helpers

SURFACE = "#fcfcfb"
INK_PRIMARY = "#0b0b0b"
INK_SECONDARY = "#52514e"
INK_MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"

SERIES = ("#2a78d6", "#eb6834", "#1baf7a")
BLUE_RAMP = (
    "#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5",
    "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b",
)  # fmt: skip

TARGET_ROWS = 300


def _pick_font(candidates: tuple[str, ...]) -> list[str]:
    installed = {f.name for f in font_manager.fontManager.ttflist}
    return [next((c for c in candidates if c in installed), "DejaVu Sans")]


FONT = _pick_font(("Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"))


def cz(value: float, digits: int | None = None) -> str:
    """Format a number in Czech style (decimal comma, thin-space thousands)."""
    text = f"{value:,.{digits}f}" if digits is not None else f"{value:,g}"
    return text.replace(",", " ").replace(".", ",")


def speed_colormap(vmax: int) -> ListedColormap:
    """Discrete speed colormap (0 = darkest)."""
    usable = BLUE_RAMP[3:]
    n = vmax + 1
    picks = [usable[round(i * (len(usable) - 1) / max(n - 1, 1))] for i in range(n)]
    return ListedColormap(list(reversed(picks)), name=f"speed_0_{vmax}")


def style_axes(ax: Axes, grid_axis: Literal["both", "x", "y", "none"] = "both") -> None:
    """Apply clean axis styling."""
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


# ========================================================================= space-time diagram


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
    """Plot a space-time speed diagram of one lane."""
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
    """Load ``occupancy.npz`` and ``meta.json`` from ``run_directory`` and plot."""
    from i43sim.export import read_meta, read_occupancy

    meta = read_meta(run_directory)
    occ = read_occupancy(run_directory)
    points = {p.code: p.s_m for p in meta.polyline}
    t_s = occ["t_s"]
    tick_dt = float(t_s[1] - t_s[0]) if t_s.size > 1 else meta.time_step_s
    aggregate = (
        max(1, round(t_s.size / TARGET_ROWS)) * tick_dt if t_s.size > TARGET_ROWS else None
    )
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


# ========================================================================= fundamental diagram & ring


@dataclass(frozen=True, slots=True)
class FundamentalDiagram:
    """Measured points of a NaSch fundamental diagram q(ρ)."""

    params: NaSchParams
    cell_length_m: float
    time_step_s: float
    density_cells: NDArray[np.float64]
    flow_cells: NDArray[np.float64]

    @property
    def density_veh_per_km(self) -> NDArray[np.float64]:
        """Density [veh/km]."""
        return self.density_cells * 1000.0 / self.cell_length_m

    @property
    def flow_vph(self) -> NDArray[np.float64]:
        """Flow [veh/h]."""
        return self.flow_cells * units.SECONDS_PER_HOUR / self.time_step_s

    @property
    def vmax_kmh(self) -> float:
        """v_max [km/h]."""
        return units.cells_per_step_to_kmh(self.params.vmax, self.cell_length_m, self.time_step_s)

    def capacity(self) -> tuple[float, float]:
        """Maximum measured flow [veh/h] and critical density [veh/km]."""
        i = int(np.argmax(self.flow_cells))
        return float(self.flow_vph[i]), float(self.density_veh_per_km[i])


def measure_ring(
    params: NaSchParams,
    road_cells: int,
    densities: NDArray[np.float64],
    steps: int,
    warmup_steps: int,
    cell_length_m: float,
    time_step_s: float,
    rng: np.random.Generator,
) -> FundamentalDiagram:
    """Measure mean flow on a ring across ``densities``."""
    n_vehicles = np.unique(np.clip(np.rint(densities * road_cells), 0, road_cells).astype(int))
    flows = np.array(
        [mean_flow_ring(int(n), road_cells, params, steps, warmup_steps, rng) for n in n_vehicles]
    )
    return FundamentalDiagram(
        params=params,
        cell_length_m=cell_length_m,
        time_step_s=time_step_s,
        density_cells=n_vehicles / road_cells,
        flow_cells=flows,
    )


def plot_fundamental(
    diagrams: list[FundamentalDiagram],
    title: str | None = None,
    show_deterministic: bool = True,
) -> Figure:
    """Plot q(ρ) in physical units [veh/km] × [veh/h]."""
    if len(diagrams) > len(SERIES):
        raise ValueError(f"at most {len(SERIES)} series per chart")
    fig = Figure(figsize=(8.0, 5.0), dpi=150, facecolor=SURFACE)
    ax = fig.add_subplot()
    style_axes(ax)
    for fd, color in zip(diagrams, SERIES, strict=False):
        q_max, k_max = fd.capacity()
        label = (
            f"v_max = {fd.params.vmax} buňky/s ({fd.vmax_kmh:.0f} km/h), "
            f"p = {cz(fd.params.p_slowdown)}\n"
            f"max {cz(q_max, 0)} voz/h při {cz(k_max, 0)} voz/km (bod)"
        )
        if show_deterministic:
            rho = np.linspace(0.0, 1.0, 401)
            q_det = (
                deterministic_flow(rho, fd.params.vmax) * units.SECONDS_PER_HOUR / fd.time_step_s
            )
            ax.plot(
                rho * 1000.0 / fd.cell_length_m, q_det, color=color, linewidth=1.0,
                linestyle=(0, (4, 3)), alpha=0.8,
            )  # fmt: skip
        ax.plot(fd.density_veh_per_km, fd.flow_vph, color=color, linewidth=2.0, label=label)
        ax.plot(
            [k_max], [q_max], marker="o", markersize=7, color=color,
            markeredgecolor=SURFACE, markeredgewidth=2, zorder=5,
        )  # fmt: skip
    cell_m = diagrams[0].cell_length_m if diagrams else 7.5
    ax.set_xlim(0, 1000.0 / cell_m)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("hustota [voz/km]", fontfamily=FONT)
    ax.set_ylabel("intenzita [voz/h]", fontfamily=FONT)
    ax.yaxis.set_major_formatter(lambda y, _pos: cz(y, 0))
    if title:
        ax.set_title(title, loc="left", fontsize=11, color=INK_PRIMARY, fontfamily=FONT)
    if diagrams:
        leg = ax.legend(
            loc="upper right", frameon=False, fontsize=8.5, labelcolor=INK_SECONDARY,
            title="simulace (plná), p = 0 analyticky (čárkovaná)", title_fontsize=8,
        )  # fmt: skip
        leg.get_title().set_color(INK_MUTED)
    fig.tight_layout()
    return fig


@dataclass(frozen=True, slots=True)
class RingExperiment:
    """Settings of the closed-ring NaSch verification experiment."""

    vmax_values: tuple[int, ...]
    p_slowdown: float
    cell_length_m: float
    time_step_s: float
    fd_road_cells: int
    fd_steps: int
    fd_warmup_steps: int
    fd_density_step: float
    st_road_cells: int
    st_density: float
    st_steps: int
    seed: int


@dataclass(frozen=True, slots=True)
class RingSummary:
    """Summary metrics of one ring fundamental-diagram sweep."""

    vmax: int
    vmax_kmh: float
    p_slowdown: float
    capacity_vph: float
    critical_density_veh_per_km: float
    deterministic_capacity_vph: float


def run_ring_experiment(cfg: RingExperiment, out_dir: Path) -> list[RingSummary]:
    """Run the ring FD sweep and space-time demo and write CSV/JSON/PNG/NPZ outputs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    seeds = np.random.SeedSequence(cfg.seed).spawn(len(cfg.vmax_values) + 1)
    densities = np.arange(cfg.fd_density_step, 1.0, cfg.fd_density_step)
    diagrams = [
        measure_ring(
            NaSchParams(vmax=vmax, p_slowdown=cfg.p_slowdown),
            cfg.fd_road_cells,
            densities,
            cfg.fd_steps,
            cfg.fd_warmup_steps,
            cfg.cell_length_m,
            cfg.time_step_s,
            np.random.default_rng(ss),
        )
        for vmax, ss in zip(cfg.vmax_values, seeds[:-1], strict=True)
    ]
    summaries = [_ring_summary(fd) for fd in diagrams]
    _write_ring_csv(diagrams, out_dir / "fundamental.csv")
    (out_dir / "summary.json").write_text(
        json.dumps(
            {"settings": asdict(cfg), "results": [asdict(s) for s in summaries]},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    plot_fundamental(
        diagrams, title=f"Fundamentální diagram NaSch na okruhu (buňka {cz(cfg.cell_length_m)} m)"
    ).savefig(out_dir / "fundamental.png")

    vmax = max(cfg.vmax_values)
    rng = np.random.default_rng(seeds[-1])
    x0, v0 = init_ring(
        round(cfg.st_density * cfg.st_road_cells), cfg.st_road_cells, rng, mode="uniform", v0=vmax
    )
    hist = simulate_ring(
        x0, v0, cfg.st_road_cells, NaSchParams(vmax, cfg.p_slowdown), cfg.st_steps, rng
    )
    t_s = (np.arange(hist.n_steps) + 1) * cfg.time_step_s
    plot_spacetime(
        hist.speed_grid(),
        t_s,
        cfg.cell_length_m,
        time_step_s=cfg.time_step_s,
        vmax=vmax,
        title=(
            f"Kolony „z ničeho“: okruh {cfg.st_road_cells} buněk, "
            f"ρ = {cz(cfg.st_density)} voz/buňka, v_max = {vmax}, p = {cz(cfg.p_slowdown)}"
        ),
    ).savefig(out_dir / f"spacetime_vmax{vmax}.png")
    np.savez_compressed(
        out_dir / f"spacetime_vmax{vmax}.npz", x=hist.x, v=hist.v, road_cells=hist.road_cells
    )
    return summaries


def _ring_summary(fd: FundamentalDiagram) -> RingSummary:
    q_max, k_max = fd.capacity()
    det_q = units.flow_per_step_to_vph(fd.params.vmax / (fd.params.vmax + 1), fd.time_step_s)
    return RingSummary(
        vmax=fd.params.vmax,
        vmax_kmh=round(fd.vmax_kmh, 1),
        p_slowdown=fd.params.p_slowdown,
        capacity_vph=round(q_max, 1),
        critical_density_veh_per_km=round(k_max, 2),
        deterministic_capacity_vph=round(det_q, 1),
    )


def _write_ring_csv(diagrams: list[FundamentalDiagram], path: Path) -> None:
    lines = [
        "vmax_cells,p_slowdown,density_veh_per_cell,flow_veh_per_step,density_veh_per_km,flow_vph"
    ]
    for fd in diagrams:
        for rho, q, k, qh in zip(
            fd.density_cells, fd.flow_cells, fd.density_veh_per_km, fd.flow_vph, strict=True
        ):
            lines.append(
                f"{fd.params.vmax},{fd.params.p_slowdown},{rho:.4f},{q:.5f},{k:.3f},{qh:.2f}"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
