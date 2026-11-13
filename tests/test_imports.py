"""Every module of the package imports without side effects or errors."""

import importlib
import pkgutil

import pytest

import i43sim

MODULES = sorted(
    m.name for m in pkgutil.walk_packages(i43sim.__path__, prefix=f"{i43sim.__name__}.")
)

EXPECTED = {
    "i43sim.cli",
    "i43sim.config",
    "i43sim.units",
    "i43sim.schemas",
    "i43sim.road.segment",
    "i43sim.road.loader",
    "i43sim.vehicles.types",
    "i43sim.vehicles.fleet",
    "i43sim.ca.nasch",
    "i43sim.ca.lanes",
    "i43sim.ca.grade",
    "i43sim.events.arrivals",
    "i43sim.events.buses",
    "i43sim.events.signal",
    "i43sim.engine",
    "i43sim.metrics",
    "i43sim.experiments",
    "i43sim.export",
    "i43sim.viz.spacetime",
    "i43sim.viz.fundamental",
    "i43sim.viz.animation",
}


def test_all_expected_modules_exist() -> None:
    assert set(MODULES) >= EXPECTED


@pytest.mark.parametrize("name", MODULES)
def test_module_imports_and_is_documented(name: str) -> None:
    module = importlib.import_module(name)
    assert module.__doc__, f"{name} is missing a module docstring"


def test_stubs_raise_not_implemented() -> None:
    from i43sim.ca import lanes

    with pytest.raises(NotImplementedError):
        lanes.lane_change_step(None, None, None, None)  # type: ignore[arg-type]
