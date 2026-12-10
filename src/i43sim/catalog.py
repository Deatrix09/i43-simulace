"""Scenario catalogue for interactive runs and saved web presets."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

import yaml

from i43sim.config import (
    PROJECT_ROOT,
    SimulationConfig,
    Variant,
    deep_merge,
    list_scenarios,
    load_scenario,
    scenario_variants,
)

# ========================================================================= scenario catalogue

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
    """Return value of dotted key ``"a.b.c"`` from a nested dict."""
    node: Any = data
    for part in key.split("."):
        node = node[part]
    return node


def parse_sets(sets: list[str]) -> dict[str, Any]:
    """Parse ``["a.b=1", "c=zip"]`` into a nested override dict."""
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
    """Apply ``--set`` overrides to every variant."""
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
    """All scenarios, their variants and editable parameter values."""
    scenarios: list[dict[str, Any]] = []
    for sid in list_scenarios():
        sc = load_scenario(sid)
        try:
            variants = scenario_variants(sc)
        except ValueError as exc:
            scenarios.append(
                {"id": sc.id, "name": sc.name, "description": sc.description,
                 "variants": [], "error": str(exc)}
            )  # fmt: skip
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


# ========================================================================= saved presets

PRESET_DIR: Final = PROJECT_ROOT / "config" / "presets"
PRESET_FORMAT: Final = "i43-preset"
PRESET_VERSION: Final = 1
KINDS: Final = ("compare", "validation", "sensitivity", "sweep")
_ID_RE: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
_KEY_RE: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")

Value = bool | int | float | str | None


@dataclass(frozen=True)
class Preset:
    """Validated preset configuration saved from the web UI."""

    id: str
    name: str
    target: Literal["run", "experiment"]
    scenario: str = ""
    variant: str = ""
    seed: int = 0
    kind: str = ""
    scenarios: tuple[str, ...] = ()
    runs: int = 0
    set: dict[str, Value] = field(default_factory=dict)
    note: str = ""

    @property
    def sets(self) -> list[str]:
        """``--set`` strings formatted as YAML scalars."""
        return [f"{k}={format_value(v)}" for k, v in self.set.items()]

    def summary(self) -> str:
        """One-line Czech summary of what the preset runs."""
        changes = f", {len(self.set)} změn" if self.set else ""
        if self.target == "run":
            return f"běh {self.variant}, seed {self.seed}{changes}"
        return f"{self.kind} {' × '.join(self.scenarios)}, {self.runs} běhů{changes}"


def format_value(v: Value) -> str:
    """Format a scalar value for ``--set``."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _check_set(raw: Any, where: str) -> dict[str, Value]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{where}.set: čekám objekt")
    out: dict[str, Value] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not _KEY_RE.match(k):
            raise ValueError(f"{where}.set: neplatný klíč {k!r}")
        if v is not None and not isinstance(v, bool | int | float | str):
            raise ValueError(f"{where}.set: {k} má neplatnou hodnotu")
        out[k] = v
    return out


def parse_preset(data: Any, fallback_id: str = "") -> Preset:
    """Validate parsed JSON into a :class:`Preset`."""
    if not isinstance(data, dict):
        raise ValueError("konfigurace není JSON objekt")
    if data.get("format") != PRESET_FORMAT:
        raise ValueError(f"není to konfigurace i43 (format ≠ {PRESET_FORMAT})")
    version = data.get("version")
    if not isinstance(version, int) or version > PRESET_VERSION:
        raise ValueError(f"nepodporovaná verze {version!r}")
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("chybí název")
    pid = data.get("id")
    pid = pid if isinstance(pid, str) and _ID_RE.match(pid) else fallback_id
    note = str(data.get("note") or "")
    target = data.get("target")
    if target == "run":
        r = data.get("run")
        if not isinstance(r, dict):
            raise ValueError("chybí část run")
        scenario, variant, seed = r.get("scenario"), r.get("variant"), r.get("seed")
        if not isinstance(scenario, str) or not isinstance(variant, str):
            raise ValueError("run: chybí scénář nebo varianta")
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise ValueError("run: seed musí být celé nezáporné číslo")
        return Preset(
            id=pid,
            name=name,
            target="run",
            scenario=scenario,
            variant=variant,
            seed=seed,
            set=_check_set(r.get("set"), "run"),
            note=note,
        )
    if target == "experiment":
        e = data.get("experiment")
        if not isinstance(e, dict):
            raise ValueError("chybí část experiment")
        kind, scenarios, runs = e.get("kind"), e.get("scenarios"), e.get("runs")
        if kind not in KINDS:
            raise ValueError(f"experiment: neznámý druh {kind!r}")
        if not isinstance(scenarios, list) or not all(isinstance(s, str) for s in scenarios):
            raise ValueError("experiment: scenarios musí být seznam")
        if not isinstance(runs, int) or isinstance(runs, bool) or runs < 2:
            raise ValueError("experiment: runs musí být celé číslo ≥ 2")
        return Preset(
            id=pid,
            name=name,
            target="experiment",
            kind=str(kind),
            scenarios=tuple(scenarios),
            runs=runs,
            set=_check_set(e.get("set"), "experiment"),
            note=note,
        )
    raise ValueError("target musí být „run“ nebo „experiment“")


def load_preset(ref: str | Path, directory: Path | None = None) -> Preset:
    """Load a preset by id or JSON file path."""
    path = Path(ref)
    if not path.suffix and _ID_RE.match(str(ref)):
        path = (directory or PRESET_DIR) / f"{ref}.json"
    if not path.exists():
        raise FileNotFoundError(f"konfigurace {ref} neexistuje ({path})")
    return parse_preset(json.loads(path.read_text(encoding="utf-8")), fallback_id=path.stem)


def _sort_key(name: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", name.lower()) if not unicodedata.combining(c)
    )


def list_presets(directory: Path | None = None) -> tuple[list[Preset], list[str]]:
    """Return valid presets sorted by name and error strings for invalid files."""
    presets: list[Preset] = []
    errors: list[str] = []
    directory = directory or PRESET_DIR
    for path in sorted(directory.glob("*.json")) if directory.exists() else []:
        try:
            presets.append(load_preset(path))
        except (ValueError, OSError) as exc:
            errors.append(f"{path.name}: {exc}")
    presets.sort(key=lambda p: _sort_key(p.name))
    return presets, errors


def command_args(p: Preset) -> list[str]:
    """Build ``i43`` CLI arguments for running ``p``."""
    sets = [a for s in p.sets for a in ("--set", s)]
    if p.target == "run":
        return ["export", "--scenario", p.scenario, "--variant", p.variant,
                "--seed", str(p.seed), *sets]  # fmt: skip
    if p.kind == "compare":
        return ["compare", *[a for s in p.scenarios for a in ("-s", s)], "-n", str(p.runs), *sets]
    if p.kind == "validation":
        return ["validate-delay", "-s", p.scenarios[0] if p.scenarios else "S0",
                "-n", str(p.runs), *sets]  # fmt: skip
    if p.kind == "sweep":
        return ["sweep", *[a for s in p.scenarios for a in ("-s", s)], "-n", str(p.runs), *sets]
    base = p.scenarios[0] if p.scenarios else "S0"
    alt = p.scenarios[1] if len(p.scenarios) > 1 else "S9"
    return ["sensitivity", "--base", base, "--alt", alt, "-n", str(p.runs), *sets]
