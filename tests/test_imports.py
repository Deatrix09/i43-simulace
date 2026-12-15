"""Every module of the package imports without side effects or errors."""

import importlib
import pkgutil

import pytest

import i43sim

MODULES = sorted(
    m.name for m in pkgutil.walk_packages(i43sim.__path__, prefix=f"{i43sim.__name__}.")
)

EXPECTED = {
    "i43sim.support.cli",
    "i43sim.support.config",
    "i43sim.units",
    "i43sim.support.schemas",
    "i43sim.road",
    "i43sim.vehicles",
    "i43sim.ca",
    "i43sim.events",
    "i43sim.engine",
    "i43sim.metrics",
    "i43sim.support.experiments",
    "i43sim.support.export",
    "i43sim.support.report",
    "i43sim.support.catalog",
}


def test_all_expected_modules_exist() -> None:
    assert set(MODULES) >= EXPECTED


@pytest.mark.parametrize("name", MODULES)
def test_module_imports_and_is_documented(name: str) -> None:
    module = importlib.import_module(name)
    assert module.__doc__, f"{name} is missing a module docstring"
