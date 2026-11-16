"""Saved configurations („presety“) of the viewer and the comparison page.

Responsibility: read ``config/presets/<id>.json`` (written by the viewer's dev server, or an
exported file anywhere on disk) and turn it into the arguments of the CLI command that runs
it again (``i43 export`` for a run, ``i43 compare | validate-delay | sensitivity`` for an
experiment). The format is defined in ``viewer3d/src/presets.ts``::

    {"format": "i43-preset", "version": 1, "id": "cervena-20-s", "name": "Červená 20 s",
     "target": "run", "run": {"scenario": "S0", "variant": "S0", "seed": 43,
                              "set": {"signal.red_duration_s": 20}}}

    {"format": "i43-preset", "version": 1, "id": "...", "name": "...",
     "target": "experiment", "experiment": {"kind": "compare", "scenarios": ["S0", "S9"],
                                            "runs": 10, "set": {}}}

Values in ``set`` are checked by the commands themselves (``apply_sets`` + pydantic), so a
preset can never do more than the equivalent ``--set`` on the command line.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Literal

from i43sim.config import PROJECT_ROOT

PRESET_DIR: Final = PROJECT_ROOT / "config" / "presets"
PRESET_FORMAT: Final = "i43-preset"
PRESET_VERSION: Final = 1
KINDS: Final = ("compare", "validation", "sensitivity", "sweep")
_ID_RE: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,59}$")
_KEY_RE: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")

Value = bool | int | float | str | None


@dataclass(frozen=True)
class Preset:
    """A validated preset; exactly one of ``run`` / ``experiment`` is used (by ``target``)."""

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
        """``--set`` strings (``key=value``, YAML scalars as the CLI parses them)."""
        return [f"{k}={format_value(v)}" for k, v in self.set.items()]

    def summary(self) -> str:
        """One line for listings: what the preset runs."""
        changes = f", {len(self.set)} změn" if self.set else ""
        if self.target == "run":
            return f"běh {self.variant}, seed {self.seed}{changes}"
        return f"{self.kind} {' × '.join(self.scenarios)}, {self.runs} běhů{changes}"


def format_value(v: Value) -> str:
    """Value → ``--set`` text: ``None`` → ``null``, ``True`` → ``true`` (YAML)."""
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
    """Validated :class:`Preset` from parsed JSON; raises ``ValueError`` with a Czech message."""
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
        return Preset(id=pid, name=name, target="run", scenario=scenario, variant=variant,
                      seed=seed, set=_check_set(r.get("set"), "run"), note=note)  # fmt: skip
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
        return Preset(id=pid, name=name, target="experiment", kind=str(kind),
                      scenarios=tuple(scenarios), runs=runs,
                      set=_check_set(e.get("set"), "experiment"), note=note)  # fmt: skip
    raise ValueError("target musí být „run“ nebo „experiment“")


def load_preset(ref: str | Path, directory: Path | None = None) -> Preset:
    """Preset by id (``config/presets/<id>.json``) or by path to a JSON file."""
    path = Path(ref)
    if not path.suffix and _ID_RE.match(str(ref)):
        path = (directory or PRESET_DIR) / f"{ref}.json"
    if not path.exists():
        raise FileNotFoundError(f"konfigurace {ref} neexistuje ({path})")
    data = json.loads(path.read_text(encoding="utf-8"))
    return parse_preset(data, fallback_id=path.stem)


def _sort_key(name: str) -> str:
    """Case- and diacritics-insensitive key (Č sorts with C, not after Z)."""
    return "".join(
        c for c in unicodedata.normalize("NFD", name.lower()) if not unicodedata.combining(c)
    )


def list_presets(directory: Path | None = None) -> tuple[list[Preset], list[str]]:
    """All valid presets in ``directory`` (sorted by name) and errors of the invalid files."""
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
    """Arguments of the ``i43`` command that runs the preset (without ``uv run i43``)."""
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
