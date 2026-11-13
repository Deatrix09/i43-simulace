"""Command-line interface ``i43`` (Typer).

Responsibility: thin entry points. Configuration and data are loaded and validated for
real (``i43 validate`` works already); the simulation commands are stubs until the model
layers are implemented and exit with code 2.

    uv run i43 run --scenario S0
    uv run i43 batch --scenario S0 --runs 30
    uv run i43 plot
    uv run i43 export
    uv run i43 validate
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Annotated

import typer

from i43sim.config import (
    OUTPUT_DIR,
    list_scenarios,
    load_inputs,
    load_road_data,
    load_scenario,
    scenario_variants,
)


def _robust_stdio() -> None:
    """Avoid UnicodeEncodeError on legacy Windows code pages (cp1250) and in pipes."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            encoding = stream.encoding if stream.isatty() else "utf-8"
            stream.reconfigure(encoding=encoding, errors="replace")


_robust_stdio()

app = typer.Typer(
    name="i43",
    help="Simulace ranní dopravy na I/43 Lažany -> Lipůvka (NaSch + SimPy).",
    no_args_is_help=True,
    add_completion=False,
)

ScenarioOpt = Annotated[
    str, typer.Option("--scenario", "-s", help="Scénář S0–S7 nebo cesta k YAML.")
]
SeedOpt = Annotated[int | None, typer.Option("--seed", help="Seed běhu (výchozí z konfigurace).")]


def _not_implemented(what: str) -> None:
    typer.secho(
        f"{what}: zatím není implementováno (fáze 1 – kostra projektu).",
        fg=typer.colors.YELLOW,
        err=True,
    )
    raise typer.Exit(code=2)


def _prepare(scenario: str) -> None:
    """Load and validate scenario + data; print the variants that would run."""
    road = load_road_data()
    load_inputs()
    sc = load_scenario(scenario)
    try:
        variants = scenario_variants(sc)
    except ValueError as exc:  # e.g. sweep step still TODO
        typer.secho(f"{sc.id}: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    for v in variants:
        v.config.check_against(road)
        typer.echo(f"  variant {v.label}")


@app.command()
def run(scenario: ScenarioOpt = "S0", seed: SeedOpt = None) -> None:
    """Jeden běh scénáře (všech jeho variant) s daným seedem."""
    _prepare(scenario)
    _not_implemented("run")


@app.command()
def batch(
    scenario: ScenarioOpt = "S0",
    runs: Annotated[int, typer.Option("--runs", "-n", min=1, help="Počet replikací.")] = 30,
) -> None:
    """Opakované běhy scénáře a 95% intervaly spolehlivosti."""
    _prepare(scenario)
    _not_implemented("batch")


@app.command()
def plot(
    run_dir: Annotated[
        Path, typer.Option("--run-dir", help="Adresář běhu v outputs/.")
    ] = OUTPUT_DIR,
    kind: Annotated[
        str, typer.Option("--kind", help="spacetime | fundamental | scenarios | animation")
    ] = "spacetime",
) -> None:
    """Grafy: časoprostorový diagram, fundamentální diagram, srovnání scénářů, MP4."""
    _not_implemented("plot")


@app.command()
def export(
    run_dir: Annotated[
        Path, typer.Option("--run-dir", help="Adresář běhu v outputs/.")
    ] = OUTPUT_DIR,
    target: Annotated[Path, typer.Option("--target", help="Cíl pro 3D přehrávač.")] = Path(
        "viewer3d/public/data"
    ),
) -> None:
    """Export trajektorií pro 3D přehrávač (viewer3d/)."""
    _not_implemented("export")


@app.command()
def ring(
    out: Annotated[Path, typer.Option("--out", help="Výstupní adresář.")] = OUTPUT_DIR / "ring",
    p: Annotated[
        float | None, typer.Option("--p", min=0.0, max=1.0, help="p přibrzdění (výchozí: auto).")
    ] = None,
    cells: Annotated[int, typer.Option("--cells", min=10, help="Délka okruhu pro FD.")] = 1000,
    steps: Annotated[int, typer.Option("--steps", min=1, help="Měřené kroky na hustotu.")] = 2000,
    warmup: Annotated[int, typer.Option("--warmup", min=0, help="Zahřívací kroky.")] = 1000,
    density_step: Annotated[float, typer.Option("--density-step", min=0.001, max=0.5)] = 0.01,
    st_density: Annotated[float, typer.Option("--st-density", min=0.0, max=1.0)] = 0.2,
    st_steps: Annotated[int, typer.Option("--st-steps", min=1)] = 600,
    seed: SeedOpt = None,
) -> None:
    """Krok 2: NaSch na okruhu – fundamentální a časoprostorový diagram."""
    from i43sim import units
    from i43sim.config import load_default_config
    from i43sim.ring import RingExperiment, run_ring_experiment

    cfg = load_default_config()
    road = load_road_data()
    dt, cell = cfg.grid.time_step_s, cfg.grid.cell_length_m
    # v_max of the town (50 km/h) and rural (90 km/h) limits from usek.json
    limits = sorted({seg.speed_limit_kmh for seg in road.segments})
    vmax_values = tuple(sorted({units.vmax_cells(v, cell, dt) for v in limits}))
    experiment = RingExperiment(
        vmax_values=vmax_values,
        p_slowdown=cfg.vehicles.p_slowdown["auto"] if p is None else p,
        cell_length_m=cell,
        time_step_s=dt,
        fd_road_cells=cells,
        fd_steps=steps,
        fd_warmup_steps=warmup,
        fd_density_step=density_step,
        st_road_cells=road.cell_maps["7.5" if cell == 7.5 else "2.5"].n_cells,
        st_density=st_density,
        st_steps=st_steps,
        seed=cfg.experiment.base_seed if seed is None else seed,
    )
    typer.echo(f"v_max {vmax_values} buněk/s z limitů {limits} km/h, p = {experiment.p_slowdown}")
    for s in run_ring_experiment(experiment, out):
        typer.echo(
            f"v_max {s.vmax} ({s.vmax_kmh:.0f} km/h): max {s.capacity_vph:.0f} voz/h "
            f"při {s.critical_density_veh_per_km:.1f} voz/km "
            f"(p = 0 analyticky {s.deterministic_capacity_vph:.0f} voz/h)"
        )
    typer.echo(f"Výstupy: {out}")


@app.command()
def validate() -> None:
    """Zkontroluje data/*.json a všechny scénáře S0–S7."""
    road = load_road_data()
    inputs = load_inputs()
    typer.echo(f"usek.json OK: {len(road.segments)} úseků, {road.length_m} m")
    typer.echo(
        f"vstupy.json OK: {len(inputs.demand.quarter_hourly)} čtvrthodin, "
        f"{len(inputs.buses.arrivals)} spojů autobusů"
    )
    failed = False
    for sid in list_scenarios():
        sc = load_scenario(sid)
        try:
            variants = scenario_variants(sc)
            for v in variants:
                v.config.check_against(road)
            typer.echo(f"{sid} OK: {len(variants)} variant(y)")
        except ValueError as exc:
            typer.secho(f"{sid}: {exc}", fg=typer.colors.YELLOW)
            failed = True
    if failed:
        typer.secho("Některé scénáře mají nedoplněné parametry (TODO).", fg=typer.colors.YELLOW)


if __name__ == "__main__":  # pragma: no cover
    app()
