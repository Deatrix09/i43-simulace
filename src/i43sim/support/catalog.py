"""Katalog scénářů a přepis parametrů pomocí ``--set``."""

from __future__ import annotations

from typing import Any, Final

import yaml

from i43sim.support.config import (
    SimulationConfig,
    Variant,
    deep_merge,
    list_scenarios,
    load_scenario,
    scenario_variants,
)


def _num(
    key: str, label: str, lo: float, hi: float, step: float, *, nullable: bool = False
) -> dict[str, Any]:
    d: dict[str, Any] = {"key": key, "label": label, "kind": "number", "min": lo, "max": hi}
    d["step"] = step
    if nullable:
        d["nullable"] = True
    return d


def _select(key: str, label: str, options: list[Any]) -> dict[str, Any]:
    return {"key": key, "label": label, "kind": "select", "options": options}


def _bool(key: str, label: str) -> dict[str, Any]:
    return {"key": key, "label": label, "kind": "bool"}


EDITABLE_PARAMS: Final[list[dict[str, Any]]] = [
    # Poptávka a síť
    _num("demand.scale", "násobek poptávky", 0.25, 3.0, 0.05),
    _num(
        "demand.constant_vph", "konstantní poptávka [voz/h] (jen S7)", 100, 3000, 50, nullable=True
    ),
    _select("demand.heavy_share", "podíl kamionů", [None, 0.05, 0.1, 0.13, 0.15, 0.2, 0.25, 0.3]),
    _select("grid.cell_length_m", "délka buňky [m]", [7.5, 2.5]),
    # Chodecký semafor (P6)
    _bool("signal.enabled", "semafor zapnutý"),
    _num("signal.red_duration_s", "červená [s]", 5, 60, 1),
    _num("signal.min_green_gap_s", "min. odstup červených [s]", 10, 180, 5),
    _num("signal.pedestrian_rate_per_h", "stisky mimo špičku [/h]", 0, 240, 5),
    _num("signal.pedestrian_peak_rate_per_h", "stisky ve špičce 6:45–8:00 [/h]", 0, 480, 5),
    # Stoupací pruh a zařazování
    _select("merge.strategy", "zařazování", ["zip", "early"]),
    _num("merge.cut_in_share", "podíl „vřezávačů“ před zipem", 0, 1, 0.05),
    _num("merge.zip_compliance", "zip 1:1 – podíl řidičů, kteří pustí", 0, 1, 0.05),
    _num("lanes.heavy_left_share", "podíl kamionů a busů v levém pruhu", 0, 1, 0.05),
    _bool("lanes.entry_by_type", "v P2 auta rovně vlevo, kamiony vpravo"),
    _bool("lanes.light_keep_right", "osobní se vracejí doprava"),
    _select("lanes.second_lane_end_point", "konec stoupacího pruhu", ["P4", "P6"]),
    _select("speed_limits.climb_limit_kmh", "limit mimo obec [km/h]", [None, 70, 90]),
    # Autobusy, chodci, vedlejší silnice a stoupání
    _bool("buses.enabled", "autobusy"),
    _num("signal.bus_press_probability", "stisk po výstupu z busu (Lipůvka)", 0, 1, 0.05),
    _bool("side_road.enabled", "přítok z II/379 (P7)"),
    _bool("pedestrians.enabled", "chodci na přechodech"),
    _num("turns.park_and_ride_cross_probability", "řidič z parkoviště jde na bus", 0, 1, 0.05),
    _num("side_road.courtesy_probability_listed", "kamion/bus pustí z II/379", 0, 1, 0.05),
    _num("side_road.courtesy_probability_other", "auto pustí z II/379", 0, 1, 0.01),
    _bool("grade.enabled", "pomalé kamiony ve stoupání"),
]


def get_dotted(data: dict[str, Any], key: str) -> Any:
    """Vrátí hodnotu tečkovaného klíče ``"a.b.c"`` ze zanořeného slovníku."""
    node: Any = data
    for part in key.split("."):
        node = node[part]
    return node


def parse_sets(sets: list[str]) -> dict[str, Any]:
    """Převede ``["a.b=1", "c=zip"]`` na zanořený slovník přepisů."""
    out: dict[str, Any] = {}
    for item in sets:
        key, sep, raw = item.partition("=")
        key = key.strip()
        if not sep or not key or any(not p for p in key.split(".")):
            raise ValueError(f"--set očekává klíč=hodnota, dostal „{item}“")
        node = out
        parts = key.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError(f"--set: konflikt klíčů u „{key}“")
        node[parts[-1]] = yaml.safe_load(raw) if raw.strip() else None
    return out


def apply_sets(variants: list[Variant], sets: list[str]) -> list[Variant]:
    """Aplikuje přepisy ``--set`` na každou variantu."""
    if not sets:
        return variants
    overrides = parse_sets(sets)
    suffix = "{" + ",".join(s.strip() for s in sets) + "}"
    return [
        Variant(
            scenario_id=v.scenario_id,
            label=v.label + suffix,
            config=SimulationConfig.model_validate(deep_merge(v.config.model_dump(), overrides)),
        )
        for v in variants
    ]


def scenario_catalog() -> dict[str, Any]:
    """Všechny scénáře, jejich varianty a hodnoty upravitelných parametrů."""
    scenarios: list[dict[str, Any]] = []
    for sid in list_scenarios():
        sc = load_scenario(sid)
        entry: dict[str, Any] = {
            "id": sc.id,
            "name": sc.name,
            "description": sc.description,
            "variants": [],
        }
        try:
            variants = scenario_variants(sc)
        except ValueError as exc:
            entry["error"] = str(exc)
        else:
            for v in variants:
                dumped = v.config.model_dump()
                entry["variants"].append(
                    {
                        "label": v.label,
                        "params": {p["key"]: get_dotted(dumped, p["key"]) for p in EDITABLE_PARAMS},
                        "seed": v.config.experiment.base_seed,
                    }
                )
        scenarios.append(entry)
    return {"params": EDITABLE_PARAMS, "scenarios": scenarios}
