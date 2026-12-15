"""Number of replications for a relative precision and the experiment store fallback."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from i43sim.support import report
from i43sim.support.experiments import required_runs


def test_required_runs_matches_the_fhwa_formula() -> None:
    x = np.array([600.0, 640, 700, 580, 660, 620, 690, 610, 650, 670])
    t = stats.t.ppf(0.975, x.size - 1)
    expected = math.ceil((t * x.std(ddof=1) / (0.05 * x.mean())) ** 2)
    assert required_runs(x, 0.95, 0.05) == max(10, expected)
    # a tighter target needs more runs; never fewer than the pilot
    assert required_runs(x, 0.95, 0.01) > required_runs(x, 0.95, 0.05) >= 10
    assert required_runs(np.array([0.0, 0.0, 0.0]), 0.95) == 0  # no relative precision
    assert required_runs(np.array([5.0]), 0.95) == 0  # one run: no variance


def test_store_falls_back_to_pickle_when_parquet_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def blocked(self: pd.DataFrame, *a: object, **k: object) -> None:
        raise ImportError("DLL load failed while importing _parquet")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", blocked)
    ref = pd.DataFrame({"clock": ["07:00", "07:10"], "delay_min": [5.0, 5.0]})
    d = report.save_experiment(
        "x", "validation", "t", [], [], extra={"reference": ref}, root=tmp_path
    )
    assert (d / "reference.pkl").exists() and not (d / "reference.parquet").exists()
    loaded = report.load_experiment(d)
    pd.testing.assert_frame_equal(loaded["reference"], ref)
