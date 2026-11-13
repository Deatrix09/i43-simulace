"""Fundamental diagram: flow as a function of density.

Responsibility: verification of the bare automaton (layer 2, zadání "Validace"): run the
ring-road NaSch for a range of densities, measure the time-averaged flow and plot
q(ρ). The shape must match the literature (Nagel & Schreckenberg 1992) and its maximum is
compared with a typical single-lane capacity.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from matplotlib.figure import Figure
from numpy.typing import NDArray

from i43sim import units
from i43sim.ca.nasch import NaSchParams, deterministic_flow, mean_flow_ring
from i43sim.viz.style import FONT, INK_MUTED, INK_PRIMARY, INK_SECONDARY, SERIES, cz, style_axes


@dataclass(frozen=True, slots=True)
class FundamentalDiagram:
    """Measured points of the fundamental diagram.

    Attributes:
        params: Automaton parameters of the sweep.
        cell_length_m: Cell length [m].
        time_step_s: Time step [s].
        density_cells: Density [vehicles per cell].
        flow_cells: Flow [vehicles per step].
    """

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
        """v_max in km/h."""
        return units.cells_per_step_to_kmh(self.params.vmax, self.cell_length_m, self.time_step_s)

    def capacity(self) -> tuple[float, float]:
        """Maximum measured flow [veh/h] and the density where it occurs [veh/km]."""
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
    """Simulate the ring for each density [veh/cell] and measure the mean flow.

    The number of vehicles is ``round(ρ · road_cells)``; the reported density is the
    realised one (``n / road_cells``).
    """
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
    """Plot q(ρ) in physical units [veh/km] × [veh/h], one series per diagram.

    Each series gets a categorical slot in fixed order; the analytic ``p = 0`` curve of
    the same v_max is drawn as a thin dashed line in the same hue. The maximum of every
    series is labelled directly.
    """
    if len(diagrams) > len(SERIES):
        raise ValueError(f"at most {len(SERIES)} series per chart")
    fig = Figure(figsize=(8.0, 5.0), dpi=150, facecolor="#fcfcfb")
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
            markeredgecolor="#fcfcfb", markeredgewidth=2, zorder=5,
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
