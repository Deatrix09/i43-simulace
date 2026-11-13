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

from i43sim.ca.nasch import NaSchParams


@dataclass(frozen=True, slots=True)
class FundamentalDiagram:
    """Measured points of the fundamental diagram.

    Attributes:
        density_veh_per_km: Density [veh/km].
        flow_vph: Flow [veh/h].
        density_cells: Density [vehicles per cell].
        flow_cells: Flow [vehicles per step].
    """

    density_veh_per_km: NDArray[np.float64]
    flow_vph: NDArray[np.float64]
    density_cells: NDArray[np.float64]
    flow_cells: NDArray[np.float64]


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
    """Simulate the ring for each density and measure the mean flow."""
    raise NotImplementedError


def plot_fundamental(fd: FundamentalDiagram, title: str | None = None) -> Figure:
    """Plot q(ρ) in physical units [veh/km] × [veh/h]."""
    raise NotImplementedError
