"""Scenario catalogue for interactive runs (3D viewer → ``i43 scenarios`` / ``i43 export --set``).

Responsibility: list the scenarios S0–S8 with their variants and the values of a small set of
parameters that the viewer lets the user change before running a simulation. The parameter
list here is the single source of truth: the viewer builds its controls from it and its dev
server only forwards keys listed here to ``i43 export --set``.
"""

from __future__ import annotations

from typing import Any, Final

import yaml

from i43sim.config import (
    SimulationConfig,
    Variant,
    deep_merge,
    list_scenarios,
    load_scenario,
    scenario_variants,
)

#: Editable parameters: dotted config key → UI description. ``options`` lists allowed values
#: (``None`` = take the value from the data / profile); numbers have a range.
EDITABLE_PARAMS: Final[list[dict[str, Any]]] = [
    {"key": "demand.scale", "label": "násobek poptávky", "kind": "number",
     "min": 0.25, "max": 3.0, "step": 0.05},
    {"key": "demand.constant_vph", "label": "konstantní poptávka [voz/h] (jen S7)",
     "kind": "number", "min": 100, "max": 3000, "step": 50, "nullable": True},
    {"key": "demand.heavy_share", "label": "podíl kamionů", "kind": "select",
     "options": [None, 0.05, 0.1, 0.13, 0.15, 0.2, 0.25, 0.3]},
    {"key": "grid.cell_length_m", "label": "délka buňky [m]", "kind": "select",
     "options": [7.5, 2.5]},
    {"key": "signal.enabled", "label": "semafor zapnutý", "kind": "bool"},
    {"key": "signal.red_duration_s", "label": "červená [s]", "kind": "number",
     "min": 5, "max": 60, "step": 1},
    {"key": "signal.min_green_gap_s", "label": "min. odstup červených [s]", "kind": "number",
     "min": 10, "max": 180, "step": 5},
    {"key": "signal.pedestrian_rate_per_h", "label": "stisky mimo špičku [/h]",
     "kind": "number", "min": 0, "max": 240, "step": 5},
    {"key": "signal.pedestrian_peak_rate_per_h", "label": "stisky ve špičce 6:45–8:00 [/h]",
     "kind": "number", "min": 0, "max": 480, "step": 5},
    {"key": "merge.strategy", "label": "zařazování", "kind": "select",
     "options": ["zip", "early"]},
    {"key": "merge.cut_in_share", "label": "podíl „vřezávačů“ před zipem", "kind": "number",
     "min": 0, "max": 1, "step": 0.05},
    {"key": "merge.zip_compliance", "label": "zip 1:1 – podíl řidičů, kteří pustí",
     "kind": "number", "min": 0, "max": 1, "step": 0.05},
    {"key": "lanes.heavy_left_share", "label": "podíl kamionů a busů v levém pruhu",
     "kind": "number", "min": 0, "max": 1, "step": 0.05},
    {"key": "lanes.entry_by_type", "label": "v P2 auta rovně vlevo, kamiony vpravo",
     "kind": "bool"},
    {"key": "lanes.light_keep_right", "label": "osobní se vracejí doprava", "kind": "bool"},
    {"key": "lanes.second_lane_end_point", "label": "konec stoupacího pruhu", "kind": "select",
     "options": ["P4", "P6"]},
    {"key": "speed_limits.climb_limit_kmh", "label": "limit mimo obec [km/h]", "kind": "select",
     "options": [None, 70, 90]},
    {"key": "buses.enabled", "label": "autobusy", "kind": "bool"},
    {"key": "signal.bus_press_probability", "label": "stisk po výstupu z busu (Lipůvka)",
     "kind": "number", "min": 0, "max": 1, "step": 0.05},
    {"key": "side_road.enabled", "label": "přítok z II/379 (P7)", "kind": "bool"},
    {"key": "pedestrians.enabled", "label": "chodci na přechodech", "kind": "bool"},
    {"key": "turns.park_and_ride_cross_probability", "label": "řidič z parkoviště jde na bus",
     "kind": "number", "min": 0, "max": 1, "step": 0.05},
    {"key": "side_road.courtesy_probability_listed", "label": "kamion/bus pustí z II/379",
     "kind": "number", "min": 0, "max": 1, "step": 0.05},
    {"key": "side_road.courtesy_probability_other", "label": "auto pustí z II/379",
     "kind": "number", "min": 0, "max": 1, "step": 0.01},
    {"key": "grade.enabled", "label": "pomalé kamiony ve stoupání", "kind": "bool"},
]  # fmt: skip

EDITABLE_KEYS: Final = frozenset(p["key"] for p in EDITABLE_PARAMS)


def get_dotted(data: dict[str, Any], key: str) -> Any:
    """Value of a dotted key (``"signal.red_duration_s"``) in a nested dict."""
    node: Any = data
    for part in key.split("."):
        node = node[part]
    return node


def parse_sets(sets: list[str]) -> dict[str, Any]:
    """``["signal.red_duration_s=20", "merge.strategy=early"]`` → nested override dict.

    Values are parsed as YAML scalars (``null``, ``true``, ``7.5``, ``zip``).
    """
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
    """Apply ``--set`` overrides to all variants; the label records the changes."""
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
    """All scenarios with variants and the current values of the editable parameters."""
    scenarios: list[dict[str, Any]] = []
    for sid in list_scenarios():
        sc = load_scenario(sid)
        try:
            variants = scenario_variants(sc)
        except ValueError as exc:  # sweep still TODO → not runnable
            scenarios.append({"id": sc.id, "name": sc.name, "description": sc.description,
                              "variants": [], "error": str(exc)})  # fmt: skip
            continue
        scenarios.append(
            {
                "id": sc.id,
                "name": sc.name,
                "description": sc.description,
                "variants": [
                    {
                        "label": v.label,
                        "params": {
                            p["key"]: get_dotted(v.config.model_dump(), p["key"])
                            for p in EDITABLE_PARAMS
                        },
                        "seed": v.config.experiment.base_seed,
                    }
                    for v in variants
                ],
            }
        )
    return {"params": EDITABLE_PARAMS, "scenarios": scenarios}
