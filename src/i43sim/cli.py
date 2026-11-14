"""Command-line interface ``i43`` (Typer).

Responsibility: thin entry points. Configuration and data are loaded and validated for
real (``i43 validate`` works already); the simulation commands are stubs until the model
layers are implemented and exit with code 2.

    uv run i43 run --scenario S0
    uv run i43 batch --scenario S0 --runs 30
    uv run i43 plot
    uv run i43 export --scenario S0 --seed 1
    uv run i43 validate
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Annotated

import pandas as pd
import typer

from i43sim.config import (
    OUTPUT_DIR,
    PROJECT_ROOT,
    SimulationConfig,
    Variant,
    deep_merge,
    list_scenarios,
    load_inputs,
    load_road_data,
    load_scenario,
    scenario_variants,
)
from i43sim.schemas import InputsData, RoadData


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
    typer.secho(f"{what}: zatím není implementováno.", fg=typer.colors.YELLOW, err=True)
    raise typer.Exit(code=2)


def _prepare(scenario: str) -> tuple[RoadData, InputsData, list[Variant]]:
    """Load and validate scenario + data; return the variants to run."""
    road = load_road_data()
    inputs = load_inputs()
    sc = load_scenario(scenario)
    try:
        variants = scenario_variants(sc)
    except ValueError as exc:  # e.g. sweep step still TODO
        typer.secho(f"{sc.id}: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    for v in variants:
        v.config.check_against(road)
    return road, inputs, variants


SPACETIME_MARKERS = ("P1", "P2", "P3", "P4", "P5", "P6")
VIEWER_RUNS_DIR = PROJECT_ROOT / "viewer3d" / "public" / "runs"


def _with_overrides(
    variants: list[Variant], cell_length: float | None, demand_scale: float | None
) -> list[Variant]:
    """Apply ``--cell-length`` / ``--demand-scale`` to all variants (label gets a suffix)."""
    overrides: dict[str, dict[str, float]] = {}
    suffix = ""
    if cell_length is not None:
        overrides["grid"] = {"cell_length_m": cell_length}
        suffix += f"@{cell_length:g}m"
    if demand_scale is not None:
        overrides["demand"] = {"scale": demand_scale}
        suffix += f"@x{demand_scale:g}"
    if not overrides:
        return variants
    return [
        Variant(
            scenario_id=v.scenario_id,
            label=v.label + suffix,
            config=SimulationConfig.model_validate(deep_merge(v.config.model_dump(), overrides)),
        )
        for v in variants
    ]


@app.command()
def run(
    scenario: ScenarioOpt = "S0",
    seed: SeedOpt = None,
    out: Annotated[Path, typer.Option("--out", help="Kořen výstupů.")] = OUTPUT_DIR,
    no_export: Annotated[bool, typer.Option("--no-export", help="Neukládat soubory běhu.")] = False,
    cell_length: Annotated[
        float | None,
        typer.Option("--cell-length", help="Přepíše délku buňky [m]: 7.5 nebo 2.5 (jemná)."),
    ] = None,
    demand_scale: Annotated[
        float | None,
        typer.Option(
            "--demand-scale", min=0.01, help="Násobek poptávky (vysoká poptávka I50 = 1.57)."
        ),
    ] = None,
) -> None:
    """Jeden běh scénáře (všech jeho variant) s daným seedem."""
    import time

    from i43sim.engine import N_LANES, SimulationEngine
    from i43sim.export import TrajectoryRecorder
    from i43sim.road.loader import build_road
    from i43sim.viz.spacetime import plot_spacetime_from_run

    road, inputs, variants = _prepare(scenario)
    variants = _with_overrides(variants, cell_length, demand_scale)
    warned = False
    for v in variants:
        cfg = v.config
        run_seed = cfg.experiment.base_seed if seed is None else seed
        recorder = None
        if cfg.output.record_trajectories and not no_export:
            n_cells = build_road(road, cfg.grid.cell_length_m).n_cells
            every = max(1, round(cfg.output.record_every_s / cfg.grid.time_step_s))
            recorder = TrajectoryRecorder(
                n_cells, N_LANES, cfg.grid.cell_length_m, cfg.grid.time_step_s, every
            )
        engine = SimulationEngine(
            cfg, road, inputs, run_seed, label=v.label, recorder=recorder,
            scenario_id=v.scenario_id,
        )  # fmt: skip
        t0 = time.perf_counter()
        result = engine.run(None if no_export else out)
        elapsed = time.perf_counter() - t0
        if not warned and result.features_not_modelled:
            typer.secho("Zatím se nemodeluje (výsledky je nezahrnují):", fg=typer.colors.YELLOW)
            for feat in result.features_not_modelled:
                typer.secho(f"  - {feat}", fg=typer.colors.YELLOW)
            warned = True
        m = result.metrics
        typer.echo(
            f"\n{v.label}  seed {run_seed}  ({elapsed:.1f} s)\n"
            f"  příjezdy / průjezdy:   {m.n_arrivals} / {m.n_vehicles} voz\n"
            f"  propustnost na konci:  {m.throughput_vph:.0f} voz/h\n"
            f"  průměrná doba průjezdu: {m.mean_travel_time_s:.0f} s "
            f"(z toho na silnici {m.mean_travel_time_road_s:.0f} s)\n"
            f"  max. kolona:           {m.max_queue_length_m:.0f} m "
            f"(čelo u s = {m.queue_head_s_m:.0f} m)\n"
            f"  zastavení na vozidlo:  {m.stops_per_vehicle:.2f}\n"
            f"  změny pruhu / vozidlo: {m.lane_changes_per_vehicle:.2f} "
            f"(z toho povinné zařazení na konci pruhu: {m.mandatory_merges})\n"
            f"  rychlost ve stoupání:  těžká {m.climb_speed_slowed_kmh:.0f} km/h, "
            f"ostatní {m.climb_speed_other_kmh:.0f} km/h\n"
            f"  max. fronta před vstupem: {m.max_entry_queue_veh} voz"
        )
        for zone in m.queue_zone_max_m:
            typer.echo(
                f"  kolona – {zone + ':':14s} max. {m.queue_zone_max_m[zone]:.0f} m, "
                f"průměr {m.queue_zone_mean_m[zone]:.1f} m"
            )
        if cfg.signal.enabled:
            typer.echo(
                f"  semafor:               {m.n_button_presses} stisků, {m.n_red_phases} "
                f"červených, červená {100 * m.red_time_share:.1f} % času"
            )
        if cfg.buses.enabled:
            typer.echo(
                f"  autobusy:              {m.n_buses} spojů, průjezd {m.bus_travel_time_s:.0f} s, "
                f"stání mimo zastávky {m.bus_lost_time_s:.0f} s"
            )
        if result.output_dir:
            run_path = Path(result.output_dir)
            fig = plot_spacetime_from_run(run_path, markers=SPACETIME_MARKERS)
            fig.savefig(run_path / "spacetime.png")
            if cfg.lanes.two_lanes_enabled:
                fig = plot_spacetime_from_run(run_path, lane=1, markers=SPACETIME_MARKERS)
                fig.savefig(run_path / "spacetime_lane1.png")
            typer.echo(f"  výstupy: {result.output_dir}")


@app.command()
def batch(
    scenario: ScenarioOpt = "S0",
    runs: Annotated[int, typer.Option("--runs", "-n", min=1, help="Počet replikací.")] = 30,
) -> None:
    """Opakované běhy scénáře a 95% intervaly spolehlivosti (CSV v outputs/batch/)."""
    from i43sim.experiments import run_variant, summarize

    _, _, variants = _prepare(scenario)
    results = []
    for v in variants:
        typer.echo(f"{v.label}: {runs} běhů …")
        results.append(run_variant(v, runs, v.config.experiment.base_seed, _progress))
    level = variants[0].config.experiment.confidence_level
    table = summarize(results, level)
    out = OUTPUT_DIR / "batch"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{variants[0].scenario_id}.csv"
    table.to_csv(path, index=False)
    for r in results:
        typer.echo(f"\n{r.label}")
        for key, label in KEY_METRICS:
            row = table[(table["variant"] == r.label) & (table["metric"] == key)]
            if not row.empty:
                x = row.iloc[0]
                typer.echo(
                    f"  {label:42s} {x['mean']:9.1f}  [{x['ci_low']:.1f}; {x['ci_high']:.1f}]"
                )
    typer.echo(f"\nTabulka: {path}")


#: Metrics shown by ``batch`` and ``compare`` (full tables go to CSV).
KEY_METRICS: tuple[tuple[str, str], ...] = (
    ("mean_travel_time_s", "průměrná doba průjezdu [s]"),
    ("mean_travel_time_road_s", "z toho na silnici [s]"),
    ("throughput_vph", "propustnost koridoru [voz/h]"),
    ("max_queue_length_m", "nejdelší kolona [m]"),
    ("max_entry_queue_veh", "nejvíc aut před vstupem (za Lažany) [voz]"),
    ("queue_zone_mean_m.semafor", "průměrná kolona vzniklá v Lipůvce před P6 [m]"),
    ("queue_zone_mean_m.spojeni", "průměrná kolona u spojení pruhů [m]"),
    ("queue_zone_mean_m.za_prechodem", "průměrná kolona za přechodem [m]"),
    ("queue_zone_reach_s_m.semafor", "ta kolona sahá nejdál po s [m] (0 = Lažany)"),
    ("stops_per_vehicle", "zastavení na vozidlo [-]"),
    ("red_time_share", "podíl červené [-]"),
    ("bus_travel_time_s", "průjezd autobusu [s]"),
    ("ped_wait_mean_s.P6", "čekání chodců u P6 [s]"),
    ("n_side_vehicles", "vozidel z vedlejších silnic [-]"),
)


def _progress(i: int, n: int) -> None:
    typer.echo(f"  běh {i}/{n}", err=True)


JobsOpt = Annotated[
    int, typer.Option("--jobs", "-j", min=0, help="Paralelních procesů (0 = jádra − 1).")
]
NameOpt = Annotated[
    str | None, typer.Option("--name", help="Název experimentu v outputs/experiments/.")
]


def _default_jobs() -> int:
    import os

    return max(1, (os.cpu_count() or 2) - 1)


def _scenario_variant(sid: str, sets: list[str]) -> Variant:
    """The single variant of a scenario with ``--set`` changes; label = scenario id."""
    from i43sim.catalog import apply_sets

    _, _, variants = _prepare(sid)
    if len(variants) != 1:
        typer.secho(f"{sid} má {len(variants)} variant – porovnej scénáře s jednou.",
                    fg=typer.colors.RED, err=True)  # fmt: skip
        raise typer.Exit(code=1)
    changed = apply_sets(variants, sets)[0]
    return Variant(scenario_id=changed.scenario_id, label=sid, config=changed.config)


def _scenario_meta(v: Variant, sets: list[str]) -> dict[str, object]:
    from i43sim.config import load_scenario

    sc = load_scenario(v.scenario_id)
    return {"id": v.label, "name": sc.name, "description": sc.description, "sets": sets}


def _rebuild_report() -> None:
    from i43sim.report import build

    files = build()
    typer.echo(f"Stránka Porovnání: {len(files) - 1} experimentů v {files[-1].parent}")


@app.command()
def compare(
    scenarios: Annotated[
        list[str] | None,
        typer.Option("--scenario", "-s", help="Scénáře k porovnání, první je základ (S0 S9)."),
    ] = None,
    runs: Annotated[int, typer.Option("--runs", "-n", min=2, help="Běhů na scénář.")] = 10,
    sets: Annotated[
        list[str] | None,
        typer.Option("--set", help="Změna parametru pro všechny scénáře (klíč=hodnota)."),
    ] = None,
    jobs: JobsOpt = 0,
    name: NameOpt = None,
) -> None:
    """Párové porovnání scénářů se stejnými seedy, např. semafor (S0) × podchod (S9)."""
    from i43sim.experiments import compare_paired, run_variant
    from i43sim.store import save_experiment
    from i43sim.validation import compare_to_reference, load_reference, profile_ci

    ids = scenarios or ["S0", "S9"]
    if len(ids) < 2:
        typer.secho("Zadej aspoň dva scénáře (-s S0 -s S9).", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    workers = jobs or _default_jobs()
    results = []
    variants = [_scenario_variant(sid, sets or []) for sid in ids]
    for v in variants:
        typer.echo(f"{v.label}: {runs} běhů …")
        # same base seed for all scenarios → the same seeds (paired comparison)
        results.append(
            run_variant(v, runs, v.config.experiment.base_seed, _progress, workers=workers)
        )
    level = 0.95
    out = OUTPUT_DIR / "compare"
    out.mkdir(parents=True, exist_ok=True)
    base = results[0]
    for other in results[1:]:
        table = compare_paired(base, other, level)
        path = out / f"{base.label}_{other.label}.csv"
        table.to_csv(path, index=False)
        typer.echo(f"\n{other.label} proti {base.label}  ({runs} párových běhů, 95% IS rozdílu)")
        typer.echo(f"  {'':42s} {base.label:>10s} {other.label:>10s}   rozdíl [95% IS]")
        for key, label in KEY_METRICS:
            row = table[table["metric"] == key]
            if row.empty:
                continue
            x = row.iloc[0]
            typer.echo(
                f"  {label:42s} {x[base.label]:10.1f} {x[other.label]:10.1f}   "
                f"{x['diff']:+8.1f} [{x['diff_low']:+.1f}; {x['diff_high']:+.1f}]"
            )
        typer.echo(f"  celá tabulka: {path}")
    # the reference curve goes with every experiment so the page can overlay it
    ref = load_reference()
    joined, stats = compare_to_reference(profile_ci(base, "delay_s", level, 1 / 60), ref)
    exp_name = name or "compare_" + "_".join(ids) + ("_" + _sets_tag(sets) if sets else "")
    path = save_experiment(
        exp_name, "compare", f"Porovnání {' × '.join(ids)}",
        [_scenario_meta(v, sets or []) for v in variants], results, baseline=ids[0],
        level=level,
        extra={"reference": ref, "validation": joined,
               "validation_stats": pd.DataFrame([stats])},
        params={"runs": runs, "sets": sets or []},
    )  # fmt: skip
    typer.echo(f"Experiment: {path}")
    _rebuild_report()


def _sets_tag(sets: list[str] | None) -> str:
    import hashlib

    return hashlib.sha1("&".join(sets or []).encode()).hexdigest()[:6]


@app.command("validate-delay")
def validate_delay(
    scenario: ScenarioOpt = "S0",
    runs: Annotated[int, typer.Option("--runs", "-n", min=2, help="Běhů (seedů).")] = 10,
    sets: Annotated[
        list[str] | None, typer.Option("--set", help="Změna parametru (klíč=hodnota).")
    ] = None,
    jobs: JobsOpt = 0,
    name: NameOpt = None,
) -> None:
    """Ověření průběhu rána: zdržení modelu po 10 min × DP Londin 2022 (pondělí, 6–9 h)."""
    from i43sim.experiments import run_variant
    from i43sim.store import save_experiment
    from i43sim.validation import compare_to_reference, load_reference, profile_ci

    v = _scenario_variant(scenario, sets or [])
    typer.echo(f"{v.label}: {runs} běhů …")
    res = run_variant(v, runs, v.config.experiment.base_seed, _progress,
                      workers=jobs or _default_jobs())  # fmt: skip
    ref = load_reference()
    joined, stats = compare_to_reference(profile_ci(res, "delay_s", 0.95, 1 / 60), ref)
    typer.echo("\n  čas    model [min] (95% IS)      Londin [min]   rozdíl")
    for r in joined.itertuples(index=False):
        typer.echo(
            f"  {r.clock}  {r.model_min:6.1f}  [{r.model_low:5.1f}; {r.model_high:5.1f}]"
            f"   {r.ref_min:8.1f}   {r.diff_min:+7.1f}"
        )
    typer.echo(
        f"\n  odchylka (bias) {stats['bias_min']:+.1f} min, RMSE {stats['rmse_min']:.1f} min, "
        f"korelace průběhu {stats['corr']:.2f}\n"
        f"  vrchol: model {stats['peak_model']} ({stats['peak_model_min']:.1f} min), "
        f"Londin {stats['peak_ref']} ({stats['peak_ref_min']:.1f} min)\n"
        f"  zdržení ≥ {stats['threshold_min']:g} min: model {stats['onset_model']}–"
        f"{stats['end_model']}, Londin {stats['onset_ref']}–{stats['end_ref']}"
    )
    exp_name = name or f"validation_{scenario}" + ("_" + _sets_tag(sets) if sets else "")
    path = save_experiment(
        exp_name, "validation", f"Ověření průběhu rána: {scenario} × Londin 2022",
        [_scenario_meta(v, sets or [])], [res], baseline=None,
        extra={"reference": ref, "validation": joined,
               "validation_stats": pd.DataFrame([stats])},
        params={"runs": runs, "sets": sets or []},
    )  # fmt: skip
    typer.echo(f"Experiment: {path}")
    _rebuild_report()


@app.command()
def sensitivity(
    base: Annotated[str, typer.Option("--base", help="Scénář se semaforem.")] = "S0",
    alt: Annotated[str, typer.Option("--alt", help="Porovnávaný scénář.")] = "S9",
    runs: Annotated[int, typer.Option("--runs", "-n", min=2, help="Seedů na případ.")] = 5,
    sets: Annotated[
        list[str] | None, typer.Option("--set", help="Změna pro všechny případy.")
    ] = None,
    jobs: JobsOpt = 0,
    name: NameOpt = None,
) -> None:
    """Citlivost rozdílu alt − base na předpoklady (každý zvlášť nízko / vysoko)."""
    from i43sim.sensitivity import default_assumptions, run_sensitivity
    from i43sim.store import save_experiment
    from i43sim.validation import compare_to_reference, load_reference, profile_ci

    assumptions = default_assumptions()
    total = (1 + 2 * len(assumptions)) * 2 * runs
    workers = jobs or _default_jobs()
    typer.echo(f"{len(assumptions)} předpokladů × 2 + výchozí, {base} a {alt}, {runs} seedů: "
               f"{total} běhů na {workers} procesech …")  # fmt: skip
    results, table = run_sensitivity(base, alt, assumptions, runs, workers, 0.95, _progress,
                                     sets or [])  # fmt: skip
    t = table[table["metric"] == "mean_travel_time_s"]
    typer.echo(f"\n  rozdíl doby průjezdu {alt} − {base} [s] (95% IS)")
    for r in t.itertuples(index=False):
        typer.echo(f"  {r.label:42s} {r.level:5s} {r.diff:+8.0f} [{r.diff_low:+.0f}; "
                   f"{r.diff_high:+.0f}]")  # fmt: skip
    ref = load_reference()
    joined, stats = compare_to_reference(profile_ci(results[0], "delay_s", 0.95, 1 / 60), ref)
    labels = {a.key: a for a in assumptions}
    exp_name = name or f"sensitivity_{base}_{alt}"
    path = save_experiment(
        exp_name, "sensitivity", f"Citlivost rozdílu {alt} − {base} na předpoklady",
        [{"id": base, "name": "základ", "description": "", "sets": sets or []},
         {"id": alt, "name": "porovnání", "description": "", "sets": sets or []}],
        results, baseline=base,
        extra={"sensitivity": table, "reference": ref, "validation": joined,
               "validation_stats": pd.DataFrame([stats])},
        params={"runs": runs, "assumptions": {k: {"low": a.low, "high": a.high, "note": a.note}
                                              for k, a in labels.items()}},
    )  # fmt: skip
    typer.echo(f"Experiment: {path}")
    _rebuild_report()


report_app = typer.Typer(help="Data pro stránku Porovnání (viewer3d/compare.html).")
app.add_typer(report_app, name="report")


@report_app.command("build")
def report_build() -> None:
    """Převede outputs/experiments/* do viewer3d/public/experiments/*.json."""
    _rebuild_report()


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
    if kind != "spacetime":
        _not_implemented(f"plot --kind {kind}")
    from i43sim.viz.spacetime import plot_spacetime_from_run

    if not (run_dir / "meta.json").exists():
        typer.secho(f"{run_dir} není adresář běhu (chybí meta.json)", fg=typer.colors.RED)
        raise typer.Exit(code=1)
    target = run_dir / "spacetime.png"
    plot_spacetime_from_run(run_dir, markers=SPACETIME_MARKERS).savefig(target)
    typer.echo(f"Uloženo: {target}")


@app.command()
def export(
    run_dir: Annotated[
        Path | None,
        typer.Option("--run-dir", help="Převést hotový běh (outputs/<varianta>/run_<seed>)."),
    ] = None,
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Spustit scénář a převést ho.")
    ] = None,
    seed: SeedOpt = None,
    variant: Annotated[
        str | None,
        typer.Option("--variant", help="Varianta scénáře (část popisku), např. zip nebo 1300."),
    ] = None,
    cell_length: Annotated[
        float | None, typer.Option("--cell-length", help="Délka buňky [m]: 7.5 nebo 2.5.")
    ] = None,
    demand_scale: Annotated[
        float | None, typer.Option("--demand-scale", min=0.01, help="Násobek poptávky.")
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Cíl (výchozí viewer3d/public/runs/<varianta>_seed<seed>/)."),
    ] = None,
    clock_from: Annotated[
        str | None, typer.Option("--from", help="Začátek výřezu HH:MM (např. 06:45).")
    ] = None,
    clock_to: Annotated[str | None, typer.Option("--to", help="Konec výřezu HH:MM.")] = None,
    chunk_frames: Annotated[
        int, typer.Option("--chunk-frames", min=1, help="Kroků na jeden binární soubor.")
    ] = 600,
    sets: Annotated[
        list[str] | None,
        typer.Option(
            "--set",
            help="Změna parametru klíč=hodnota (opakovatelné), např. signal.red_duration_s=20.",
        ),
    ] = None,
    name: Annotated[
        str | None, typer.Option("--name", help="Id běhu v index.json (výchozí: název --out).")
    ] = None,
) -> None:
    """Export běhu pro 3D přehrávač (viewer3d/): manifest.json + binární chunky."""
    from i43sim.export import read_meta, safe_label
    from i43sim.export_viewer import export_for_viewer

    if (run_dir is None) == (scenario is None):
        typer.secho("Zadej právě jedno z --run-dir a --scenario.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    if sets and scenario is None:
        typer.secho("--set jde jen se --scenario.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    if scenario is not None:
        run_dir = _run_for_export(scenario, seed, variant, cell_length, demand_scale, sets or [])
    assert run_dir is not None
    if not (run_dir / "meta.json").exists():
        typer.secho(f"{run_dir} není adresář běhu (chybí meta.json)", fg=typer.colors.RED)
        raise typer.Exit(code=1)
    meta = read_meta(run_dir)
    if out is None:
        out = VIEWER_RUNS_DIR / (name or f"{safe_label(meta.label)}_seed{meta.seed}")
    try:
        res = export_for_viewer(
            run_dir,
            out,
            clock_from=clock_from,
            clock_to=clock_to,
            chunk_frames=chunk_frames,
            run_id=name,
        )
    except ValueError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Přehrávač: {res.directory}  ({res.n_frames} kroků, {res.n_rows} řádků, "
        f"{res.n_vehicles} vozidel, {res.bytes_total / 1e6:.2f} MB)\n"
        f"Seznam běhů: {res.directory.parent / 'index.json'}"
    )


def _run_for_export(
    scenario: str,
    seed: int | None,
    variant: str | None,
    cell_length: float | None,
    demand_scale: float | None,
    sets: list[str],
) -> Path:
    """Run one variant of ``scenario`` with full trajectory recording; return its run dir."""
    from pydantic import ValidationError

    from i43sim.catalog import apply_sets
    from i43sim.engine import N_LANES, SimulationEngine
    from i43sim.export import TrajectoryRecorder
    from i43sim.road.loader import build_road

    road, inputs, variants = _prepare(scenario)
    variants = _with_overrides(variants, cell_length, demand_scale)
    if variant is not None:
        exact = [v for v in variants if v.label == variant]
        variants = exact or [v for v in variants if variant in v.label]
    if len(variants) != 1:
        labels = ", ".join(v.label for v in _prepare(scenario)[2])
        typer.secho(
            f"Vyber jednu variantu přes --variant (k dispozici: {labels})",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)
    try:
        v = apply_sets(variants, sets)[0]
        v.config.check_against(road)
    except (ValueError, ValidationError) as exc:
        typer.secho(f"Neplatná změna parametru: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    cfg = v.config
    run_seed = cfg.experiment.base_seed if seed is None else seed
    n_cells = build_road(road, cfg.grid.cell_length_m).n_cells
    recorder = TrajectoryRecorder(n_cells, N_LANES, cfg.grid.cell_length_m, cfg.grid.time_step_s)
    engine = SimulationEngine(
        cfg, road, inputs, run_seed, label=v.label, recorder=recorder, scenario_id=v.scenario_id
    )
    result = engine.run(OUTPUT_DIR)
    assert result.output_dir is not None
    typer.echo(f"Běh {v.label} seed {run_seed}: {result.output_dir}")
    return Path(result.output_dir)


@app.command()
def scenarios(
    as_json: Annotated[
        bool, typer.Option("--json", help="Strojově čitelný výstup (pro 3D přehrávač).")
    ] = False,
) -> None:
    """Scénáře S0–S8, jejich varianty a parametry, které lze měnit přes export --set."""
    import json

    from i43sim.catalog import scenario_catalog

    cat = scenario_catalog()
    if as_json:
        typer.echo(json.dumps(cat, ensure_ascii=False))
        return
    for sc in cat["scenarios"]:
        typer.echo(f"{sc['id']}  {sc['name']}  ({len(sc['variants'])} variant)")
        for v in sc["variants"]:
            typer.echo(f"    {v['label']}")
    typer.echo("\nParametry pro --set: " + ", ".join(p["key"] for p in cat["params"]))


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
