"""Rozhraní příkazové řádky ``i43`` (Typer)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Annotated

import numpy as np
import pandas as pd
import typer
from pydantic import ValidationError

from i43sim.catalog import apply_sets, scenario_catalog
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
from i43sim.experiments import (
    VariantResult,
    break_point,
    compare_paired,
    compare_to_reference,
    confidence_interval,
    default_assumptions,
    flat_metrics,
    load_reference,
    precision_report,
    profile_ci,
    required_runs,
    run_jobs,
    run_seeds,
    run_sensitivity,
    run_variant,
    sweep_table,
)
from i43sim.schemas import InputsData, RoadData


def _robust_stdio() -> None:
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
    str, typer.Option("--scenario", "-s", help="Scénář S0–S12 nebo cesta k YAML.")
]
SeedOpt = Annotated[int | None, typer.Option("--seed", help="Seed běhu (výchozí z konfigurace).")]
JobsOpt = Annotated[
    int, typer.Option("--jobs", "-j", min=0, help="Paralelních procesů (0 = jádra − 1).")
]
NameOpt = Annotated[
    str | None, typer.Option("--name", help="Název experimentu v outputs/experiments/.")
]

VIEWER_RUNS_DIR = PROJECT_ROOT / "viewer3d" / "public" / "runs"

# Klíčové metriky z RunMetrics, které `i43 compare` vypisuje do přehledové tabulky v terminálu
KEY_METRICS: tuple[tuple[str, str], ...] = (
    ("mean_travel_time_s", "průměrná doba průjezdu [s]"),  # celkem vč. čekání před Lažany
    ("mean_travel_time_road_s", "z toho na silnici [s]"),  # čistý čas jízdy na úseku P0–P8
    ("throughput_vph", "propustnost koridoru [voz/h]"),  # projetá vozidla za hodinu
    ("max_queue_length_m", "nejdelší kolona [m]"),  # špičková délka kolony na vozovce
    ("max_entry_queue_veh", "nejvíc aut před vstupem (za Lažany) [voz]"),  # fronta mimo model
    ("queue_zone_mean_m.semafor", "průměrná kolona vzniklá v Lipůvce před P6 [m]"),  # zóna P5–P6
    ("queue_zone_mean_m.spojeni", "průměrná kolona u spojení pruhů [m]"),  # zóna zúžení P2–P5
    ("queue_zone_mean_m.za_prechodem", "průměrná kolona za přechodem [m]"),  # zóna za P6
    ("queue_zone_reach_s_m.semafor", "ta kolona sahá nejdál po s [m] (0 = Lažany)"),  # konec kolony
    ("stops_per_vehicle", "zastavení na vozidlo [-]"),  # počet zastavení (v == 0) na 1 auto
    ("red_time_share", "podíl červené [-]"),  # zlomek času červené fáze semaforu P6
    ("bus_travel_time_s", "průjezd autobusu [s]"),  # průměr spojů IDS JMK vč. zastávek
    ("ped_wait_mean_s.P6", "čekání chodců u P6 [s]"),  # průměrné čekání chodce na přechodu P6
    ("n_side_vehicles", "vozidel z vedlejších silnic [-]"),  # přítok z II/379 (P7)
)


def _prepare(scenario: str) -> tuple[RoadData, InputsData, list[Variant]]:
    road, inputs, sc = load_road_data(), load_inputs(), load_scenario(scenario)
    try:
        variants = scenario_variants(sc)
    except ValueError as exc:
        typer.secho(f"{sc.id}: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    for v in variants:
        v.config.check_against(road)
    return road, inputs, variants


def _with_overrides(
    variants: list[Variant], cell_length: float | None, demand_scale: float | None
) -> list[Variant]:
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


def _progress(i: int, n: int) -> None:
    typer.echo(f"  běh {i}/{n}", err=True)


def _default_jobs() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


def _scenario_variant(sid: str, sets: list[str]) -> Variant:
    scenario, _, pick = sid.partition(":")
    _, _, variants = _prepare(scenario)
    if pick:
        variants = [v for v in variants if pick in v.label]
    if len(variants) != 1:
        hint = "vyber variantu, např. S3:early" if not pick else f"„{pick}“ nesedí na jednu"
        typer.secho(f"{sid}: {len(variants)} variant – {hint}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    changed = apply_sets(variants, sets)[0]
    return Variant(scenario_id=changed.scenario_id, label=sid, config=changed.config)


def _scenario_meta(v: Variant, sets: list[str]) -> dict[str, object]:
    sc = load_scenario(v.scenario_id)
    variant = v.label.partition(":")[2]
    name = f"{sc.name} – {variant}" if variant else sc.name
    return {"id": v.label, "name": name, "description": sc.description, "sets": sets}


def _rebuild_report() -> None:
    from i43sim.report import build

    files = build()
    typer.echo(f"Stránka Porovnání: {len(files) - 1} experimentů v {files[-1].parent}")


def _file_safe(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.=-]+", "-", label)


def _sets_tag(sets: list[str] | None) -> str:
    return hashlib.sha1("&".join(sets or []).encode()).hexdigest()[:6]


def _print_precision(results: list[VariantResult], level: float = 0.95) -> None:
    key = "mean_travel_time_s"
    typer.echo("\n  přesnost (průměrná doba průjezdu, cíl: polovina 95% IS ≤ 5 % průměru)")
    rows = precision_report(results, key, level)
    base = results[0]
    for other in results[1:]:
        a = np.array([flat_metrics(m)[key] for m in base.runs], dtype=np.float64)
        b = np.array([flat_metrics(m)[key] for m in other.runs], dtype=np.float64)
        d = b - a
        ci = confidence_interval(d, level)
        half = (ci.high - ci.low) / 2
        rows.append(
            {
                "variant": f"{other.label}−{base.label}",
                "runs": ci.n,
                "rel_half_width": half / abs(ci.mean) if ci.mean else float("nan"),
                "required_runs": required_runs(d, level),
            }
        )
    for r in rows:
        ok = int(r["required_runs"]) <= int(r["runs"])
        typer.echo(
            f"  {r['variant']:>10s}: {r['runs']} běhů, ±{float(r['rel_half_width']) * 100:.1f} %"
            f" → potřeba {r['required_runs']} běhů {'✓' if ok else '– přidej běhy (-n)'}"
        )


# ------------------------------------------------------------------------ single run


@app.command()
def run(
    scenario: ScenarioOpt = "S0",
    seed: SeedOpt = None,
    out: Annotated[Path, typer.Option("--out", help="Kořen výstupů.")] = OUTPUT_DIR,
    no_export: Annotated[bool, typer.Option("--no-export", help="Neukládat soubory běhu.")] = False,
    cell_length: Annotated[
        float | None,
        typer.Option("--cell-length", help="Přepíše délku buňky [m]: 7.5 nebo 2.5."),
    ] = None,
    demand_scale: Annotated[
        float | None,
        typer.Option("--demand-scale", min=0.01, help="Násobek poptávky."),
    ] = None,
) -> None:
    """Jeden běh scénáře (všech jeho variant) s daným seedem."""
    from i43sim.engine import N_LANES, SimulationEngine
    from i43sim.export import TrajectoryRecorder
    from i43sim.road import build_road

    road, inputs, variants = _prepare(scenario)
    variants = _with_overrides(variants, cell_length, demand_scale)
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
            cfg, road, inputs, run_seed, label=v.label, recorder=recorder, scenario_id=v.scenario_id
        )
        t0 = time.perf_counter()
        result = engine.run(None if no_export else out)
        elapsed = time.perf_counter() - t0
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
            typer.echo(f"  výstupy: {result.output_dir}")


# ------------------------------------------------------------------------ experiments


@app.command()
def compare(
    scenarios: Annotated[
        list[str] | None,
        typer.Option("--scenario", "-s", help="Scénáře k porovnání, první je základ."),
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
    from i43sim.report import save_experiment

    ids = scenarios or ["S0", "S9"]
    if len(ids) < 2:
        typer.secho("Zadej aspoň dva scénáře (-s S0 -s S9).", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    workers = jobs or _default_jobs()
    variants = [_scenario_variant(sid, sets or []) for sid in ids]
    results = []
    for v in variants:
        typer.echo(f"{v.label}: {runs} běhů …")
        results.append(
            run_variant(v, runs, v.config.experiment.base_seed, _progress, workers=workers)
        )
    level = 0.95
    out = OUTPUT_DIR / "compare"
    out.mkdir(parents=True, exist_ok=True)
    base = results[0]
    for other in results[1:]:
        table = compare_paired(base, other, level)
        path = out / f"{_file_safe(base.label)}_{_file_safe(other.label)}.csv"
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
    _print_precision(results, level)
    ref = load_reference()
    joined, ref_stats = compare_to_reference(profile_ci(base, "delay_s", level, 1 / 60), ref)
    exp_name = name or "compare_" + "_".join(map(_file_safe, ids)) + (
        "_" + _sets_tag(sets) if sets else ""
    )
    path = save_experiment(
        exp_name,
        "compare",
        f"Porovnání {' × '.join(ids)}",
        [_scenario_meta(v, sets or []) for v in variants],
        results,
        baseline=ids[0],
        level=level,
        extra={
            "reference": ref,
            "validation": joined,
            "validation_stats": pd.DataFrame([ref_stats]),
        },
        params={"runs": runs, "sets": sets or []},
    )
    typer.echo(f"Experiment: {path}")
    _rebuild_report()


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
    """Srovnání průběhu rána s měřením DP Londin 2022."""
    from i43sim.report import save_experiment

    v = _scenario_variant(scenario, sets or [])
    typer.echo(f"{v.label}: {runs} běhů …")
    res = run_variant(
        v, runs, v.config.experiment.base_seed, _progress, workers=jobs or _default_jobs()
    )
    _print_precision([res])
    ref = load_reference()
    joined, ref_stats = compare_to_reference(profile_ci(res, "delay_s", 0.95, 1 / 60), ref)
    typer.echo("\n  čas    model [min] (95% IS)      Londin [min]   rozdíl")
    for r in joined.itertuples(index=False):
        typer.echo(
            f"  {r.clock}  {r.model_min:6.1f}  [{r.model_low:5.1f}; {r.model_high:5.1f}]"
            f"   {r.ref_min:8.1f}   {r.diff_min:+7.1f}"
        )
    typer.echo(
        f"\n  odchylka {ref_stats['bias_min']:+.1f} min, RMSE {ref_stats['rmse_min']:.1f} min, "
        f"korelace {ref_stats['corr']:.2f}"
    )
    exp_name = name or f"validation_{_file_safe(scenario)}" + (
        "_" + _sets_tag(sets) if sets else ""
    )
    path = save_experiment(
        exp_name,
        "validation",
        f"Srovnání průběhu rána s měřením: {scenario} × Londin 2022",
        [_scenario_meta(v, sets or [])],
        [res],
        baseline=None,
        extra={
            "reference": ref,
            "validation": joined,
            "validation_stats": pd.DataFrame([ref_stats]),
        },
        params={"runs": runs, "sets": sets or []},
    )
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
    """Citlivost rozdílu alt − base na předpoklady."""
    from i43sim.report import save_experiment

    assumptions = default_assumptions()
    total = (1 + 2 * len(assumptions)) * 2 * runs
    workers = jobs or _default_jobs()
    typer.echo(
        f"{len(assumptions)} předpokladů × 2 + výchozí, {base} a {alt}, {runs} seedů: "
        f"{total} běhů na {workers} procesech …"
    )
    results, table = run_sensitivity(
        base, alt, assumptions, runs, workers, 0.95, _progress, sets or []
    )
    t = table[table["metric"] == "mean_travel_time_s"]
    typer.echo(f"\n  rozdíl doby průjezdu {alt} − {base} [s] (95% IS)")
    for r in t.itertuples(index=False):
        typer.echo(
            f"  {r.label:42s} {r.level:5s} {r.diff:+8.0f} [{r.diff_low:+.0f}; {r.diff_high:+.0f}]"
        )
    ref = load_reference()
    joined, ref_stats = compare_to_reference(profile_ci(results[0], "delay_s", 0.95, 1 / 60), ref)
    labels = {a.key: a for a in assumptions}
    exp_name = name or f"sensitivity_{_file_safe(base)}_{_file_safe(alt)}"
    path = save_experiment(
        exp_name, "sensitivity", f"Citlivost rozdílu {alt} − {base} na předpoklady",
        [{"id": base, "name": "základ", "description": "", "sets": sets or []},
         {"id": alt, "name": "porovnání", "description": "", "sets": sets or []}],
        results, baseline=base,
        extra={"sensitivity": table, "reference": ref, "validation": joined,
               "validation_stats": pd.DataFrame([ref_stats])},
        params={"runs": runs, "assumptions": {k: {"low": a.low, "high": a.high, "note": a.note}
                                              for k, a in labels.items()}},
    )  # fmt: skip
    typer.echo(f"Experiment: {path}")
    _rebuild_report()


@app.command()
def sweep(
    scenarios: Annotated[
        list[str] | None, typer.Option("--scenario", "-s", help="Scénáře, první je základ.")
    ] = None,
    vph_from: Annotated[
        int, typer.Option("--from", min=100, help="Nejnižší intenzita [voz/h].")
    ] = 600,
    vph_to: Annotated[
        int, typer.Option("--to", min=100, help="Nejvyšší intenzita [voz/h].")
    ] = 1800,
    step: Annotated[int, typer.Option("--step", min=25, help="Krok intenzity [voz/h].")] = 100,
    runs: Annotated[int, typer.Option("--runs", "-n", min=2, help="Seedů na úroveň.")] = 5,
    sets: Annotated[
        list[str] | None, typer.Option("--set", help="Změna pro všechny případy (klíč=hodnota).")
    ] = None,
    jobs: JobsOpt = 0,
    name: NameOpt = None,
) -> None:
    """Bod zlomu: stálá intenzita od --from do --to voz/h pro každý scénář."""
    from i43sim.report import save_experiment

    ids = scenarios or ["S0", "S9"]
    if vph_to < vph_from:
        typer.secho("--to musí být ≥ --from.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    levels = list(range(vph_from, vph_to + 1, step))
    extra_sets = [*(sets or [])]
    variants = {
        (sid, vph): _scenario_variant(
            sid, [*extra_sets, "demand.profile=constant", f"demand.constant_vph={vph}"]
        )
        for sid in ids
        for vph in levels
    }
    first = next(iter(variants.values()))
    seeds = run_seeds(first.config.experiment.base_seed, runs)
    keys = list(variants)
    job_list = [(variants[k].config.model_dump(), seed, 600.0) for k in keys for seed in seeds]
    workers = jobs or _default_jobs()
    typer.echo(
        f"{len(ids)} scénáře × {len(levels)} intenzit × {runs} seedů = "
        f"{len(job_list)} běhů na {workers} procesech …"
    )
    out = run_jobs(job_list, workers, _progress)
    by_level = {
        k: VariantResult(k[0], tuple(seeds), tuple(m for m, _ in out[i * runs : (i + 1) * runs]))
        for i, k in enumerate(keys)
    }
    table = sweep_table(by_level, ids[0])
    delay = table[table["metric"] == "mean_delay_s"]
    typer.echo("\n  intenzita   " + "".join(f"{sid:>12s}" for sid in ids) + "   zdržení [min]")
    for vph in levels:
        cells = []
        for sid in ids:
            row = delay[(delay["scenario"] == sid) & (delay["vph"] == vph)]
            cells.append(f"{row['mean'].iloc[0] / 60:12.1f}" if not row.empty else " " * 12)
        typer.echo(f"  {vph:6d}/h   " + "".join(cells))
    for sid in ids:
        bp = break_point(delay[delay["scenario"] == sid])
        point = f"při ≈ {round(bp, -1):.0f} voz/h" if bp is not None else "v rozsahu nenastane"
        typer.echo(f"  {sid}: zdržení ≥ 2 min {point}")
    exp_name = name or "sweep_" + "_".join(map(_file_safe, ids)) + (
        "_" + _sets_tag(sets) if sets else ""
    )
    path = save_experiment(
        exp_name, "sweep", f"Bod zlomu podle intenzity: {' × '.join(ids)}",
        [_scenario_meta(variants[(sid, levels[0])], sets or []) for sid in ids], [],
        baseline=ids[0], extra={"sweep": table},
        params={"runs": runs, "levels": levels, "seeds": seeds, "sets": sets or []},
    )  # fmt: skip
    typer.echo(f"Experiment: {path}")
    _rebuild_report()


# ------------------------------------------------------------------------ export, report, validate


report_app = typer.Typer(help="Data pro stránku Porovnání (viewer3d/compare.html).")
app.add_typer(report_app, name="report")


@report_app.command("build")
def report_build() -> None:
    """Převede outputs/experiments/* do viewer3d/public/experiments/*.json."""
    _rebuild_report()


def _run_for_export(
    scenario: str,
    seed: int | None,
    variant: str | None,
    cell_length: float | None,
    demand_scale: float | None,
    sets: list[str],
) -> Path:
    from i43sim.engine import N_LANES, SimulationEngine
    from i43sim.export import TrajectoryRecorder
    from i43sim.road import build_road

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
def export(
    run_dir: Annotated[
        Path | None, typer.Option("--run-dir", help="Převést hotový běh.")
    ] = None,
    scenario: Annotated[
        str | None, typer.Option("--scenario", "-s", help="Spustit scénář a převést ho.")
    ] = None,
    seed: SeedOpt = None,
    variant: Annotated[str | None, typer.Option("--variant", help="Varianta scénáře.")] = None,
    cell_length: Annotated[float | None, typer.Option("--cell-length")] = None,
    demand_scale: Annotated[float | None, typer.Option("--demand-scale", min=0.01)] = None,
    out: Annotated[Path | None, typer.Option("--out")] = None,
    clock_from: Annotated[str | None, typer.Option("--from")] = None,
    clock_to: Annotated[str | None, typer.Option("--to")] = None,
    chunk_frames: Annotated[int, typer.Option("--chunk-frames", min=1)] = 600,
    sets: Annotated[list[str] | None, typer.Option("--set")] = None,
    name: Annotated[str | None, typer.Option("--name")] = None,
) -> None:
    """Export běhu pro 3D přehrávač (viewer3d/)."""
    from i43sim.export import export_for_viewer, read_meta, safe_label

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
            run_dir, out, clock_from=clock_from, clock_to=clock_to,
            chunk_frames=chunk_frames, run_id=name,
        )  # fmt: skip
    except ValueError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Přehrávač: {res.directory}  ({res.n_frames} kroků, {res.n_rows} řádků, "
        f"{res.n_vehicles} vozidel, {res.bytes_total / 1e6:.2f} MB)\n"
        f"Seznam běhů: {res.directory.parent / 'index.json'}"
    )


@app.command()
def scenarios(
    as_json: Annotated[bool, typer.Option("--json", help="Strojově čitelný JSON výstup.")] = False,
) -> None:
    """Scénáře, varianty a parametry pro --set."""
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
def validate() -> None:
    """Zkontroluje data/*.json a všechny scénáře."""
    road = load_road_data()
    inputs = load_inputs()
    typer.echo(f"usek.json OK: {len(road.segments)} úseků, {road.length_m} m")
    typer.echo(
        f"vstupy.json OK: {len(inputs.demand.quarter_hourly)} čtvrthodin, "
        f"{len(inputs.buses.arrivals)} spojů autobusů"
    )
    for sid in list_scenarios():
        sc = load_scenario(sid)
        variants = scenario_variants(sc)
        for v in variants:
            v.config.check_against(road)
        typer.echo(f"{sid} OK: {len(variants)} variant(y)")


if __name__ == "__main__":  # pragma: no cover
    app()
