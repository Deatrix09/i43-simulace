"""Layer 2 verification: basic NaSch on a closed ring (one lane, one v_max).

Responsibility (zadání, Postup vypracování, krok 2): verify the bare automaton before any
extension is added –

* the **fundamental diagram** q(ρ) for v_max of the town (2 cells/s ≈ 54 km/h) and the
  rural section (3 cells/s ≈ 81 km/h) with the default slowdown probability,
* the **space-time diagram** showing jams that appear "from nothing" in an initially
  homogeneous flow,

and store CSV/JSON/PNG results in ``outputs/ring/``. Experiment settings (ring length,
number of steps, densities) are numerical choices, not road data.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from i43sim import units
from i43sim.ca.nasch import NaSchParams, init_ring, simulate_ring
from i43sim.viz.fundamental import FundamentalDiagram, measure_ring, plot_fundamental
from i43sim.viz.spacetime import plot_spacetime
from i43sim.viz.style import cz


@dataclass(frozen=True, slots=True)
class RingExperiment:
    """Settings of the layer-2 ring experiment.

    Attributes:
        vmax_values: v_max values to sweep [cells/step].
        p_slowdown: Random slowdown probability [-].
        cell_length_m: Cell length [m].
        time_step_s: Time step [s].
        fd_road_cells: Ring length for the fundamental diagram [cells].
        fd_steps: Measured steps per density [-].
        fd_warmup_steps: Discarded steps per density [-].
        fd_density_step: Density resolution of the sweep [veh/cell].
        st_road_cells: Ring length for the space-time diagram [cells].
        st_density: Density of the space-time run [veh/cell].
        st_steps: Steps shown in the space-time diagram [-].
        seed: Root seed.
    """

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
    """Key numbers of the experiment (written to ``summary.json``)."""

    vmax: int
    vmax_kmh: float
    p_slowdown: float
    capacity_vph: float
    critical_density_veh_per_km: float
    deterministic_capacity_vph: float


def run_ring_experiment(cfg: RingExperiment, out_dir: Path) -> list[RingSummary]:
    """Run the sweep and the space-time demo, write results to ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    seeds = np.random.SeedSequence(cfg.seed).spawn(len(cfg.vmax_values) + 1)
    densities = np.arange(cfg.fd_density_step, 1.0, cfg.fd_density_step)

    diagrams: list[FundamentalDiagram] = []
    for vmax, ss in zip(cfg.vmax_values, seeds[:-1], strict=True):
        diagrams.append(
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
        )

    summaries = [_summary(fd) for fd in diagrams]
    _write_csv(diagrams, out_dir / "fundamental.csv")
    (out_dir / "summary.json").write_text(
        json.dumps(
            {"settings": asdict(cfg), "results": [asdict(s) for s in summaries]},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    fig = plot_fundamental(
        diagrams,
        title=f"Fundamentální diagram NaSch na okruhu (buňka {cz(cfg.cell_length_m)} m)",
    )
    fig.savefig(out_dir / "fundamental.png")

    # Space-time: homogeneous start at v_max, below the deterministic critical density
    vmax = max(cfg.vmax_values)
    rng = np.random.default_rng(seeds[-1])
    n = round(cfg.st_density * cfg.st_road_cells)
    x0, v0 = init_ring(n, cfg.st_road_cells, rng, mode="uniform", v0=vmax)
    hist = simulate_ring(
        x0, v0, cfg.st_road_cells, NaSchParams(vmax, cfg.p_slowdown), cfg.st_steps, rng
    )
    t_s = (np.arange(hist.n_steps) + 1) * cfg.time_step_s
    fig = plot_spacetime(
        hist.speed_grid(),
        t_s,
        cfg.cell_length_m,
        time_step_s=cfg.time_step_s,
        vmax=vmax,
        title=(
            f"Kolony „z ničeho“: okruh {cfg.st_road_cells} buněk, "
            f"ρ = {cz(cfg.st_density)} voz/buňka, v_max = {vmax}, p = {cz(cfg.p_slowdown)}"
        ),
    )
    fig.savefig(out_dir / f"spacetime_vmax{vmax}.png")
    np.savez_compressed(
        out_dir / f"spacetime_vmax{vmax}.npz", x=hist.x, v=hist.v, road_cells=hist.road_cells
    )
    return summaries


def _summary(fd: FundamentalDiagram) -> RingSummary:
    q_max, k_max = fd.capacity()
    det_q = units.flow_per_step_to_vph(
        fd.params.vmax / (fd.params.vmax + 1), fd.time_step_s
    )  # max of min(ρ·vmax, 1−ρ) at ρ = 1/(vmax+1)
    return RingSummary(
        vmax=fd.params.vmax,
        vmax_kmh=round(fd.vmax_kmh, 1),
        p_slowdown=fd.params.p_slowdown,
        capacity_vph=round(q_max, 1),
        critical_density_veh_per_km=round(k_max, 2),
        deterministic_capacity_vph=round(det_q, 1),
    )


def _write_csv(diagrams: list[FundamentalDiagram], path: Path) -> None:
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
