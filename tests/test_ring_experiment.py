"""Layer 2 outputs: fundamental diagram measurement, plots and the ring experiment."""

import json
from pathlib import Path

import numpy as np
import pytest
from matplotlib.figure import Figure

from i43sim import units
from i43sim.ca.nasch import NaSchParams, init_ring, simulate_ring
from i43sim.ring import RingExperiment, run_ring_experiment
from i43sim.viz.fundamental import measure_ring, plot_fundamental
from i43sim.viz.spacetime import plot_spacetime
from i43sim.viz.style import cz, speed_colormap


def test_measure_ring_units() -> None:
    fd = measure_ring(
        NaSchParams(3, 0.0), 200, np.array([0.1, 0.5]), 200, 300, 7.5, 1.0,
        np.random.default_rng(0),
    )  # fmt: skip
    assert fd.density_cells.tolist() == [0.1, 0.5]
    # p = 0: q = min(ρ·vmax, 1 − ρ) → 0.3 and 0.5 veh/step
    assert fd.flow_cells == pytest.approx([0.3, 0.5])
    assert fd.flow_vph == pytest.approx([1080.0, 1800.0])
    assert fd.density_veh_per_km == pytest.approx([0.1 / 7.5 * 1000, 0.5 / 7.5 * 1000])
    assert fd.capacity() == pytest.approx((1800.0, 0.5 / 7.5 * 1000))
    assert fd.vmax_kmh == pytest.approx(81.0)


def test_plots_return_figures(tmp_path: Path) -> None:
    rng = np.random.default_rng(1)
    fd = measure_ring(NaSchParams(2, 0.2), 100, np.array([0.1, 0.3]), 50, 20, 7.5, 1.0, rng)
    fig = plot_fundamental([fd], title="test")
    assert isinstance(fig, Figure)
    fig.savefig(tmp_path / "fd.png")
    x, v = init_ring(20, 100, rng)
    hist = simulate_ring(x, v, 100, NaSchParams(2, 0.2), 30, rng)
    fig = plot_spacetime(hist.speed_grid(), np.arange(1, 31.0), 7.5, markers_s_m={"P6": 500.0})
    fig.savefig(tmp_path / "st.png")
    assert (tmp_path / "fd.png").stat().st_size > 0
    with pytest.raises(ValueError):
        plot_spacetime(hist.speed_grid(), np.arange(5.0), 7.5)


def test_style_helpers() -> None:
    assert cz(7.5) == "7,5"
    assert cz(1778.4, 0) == "1 778"
    assert speed_colormap(3).N == 4


def test_run_ring_experiment(tmp_path: Path) -> None:
    cfg = RingExperiment(
        vmax_values=(2, 3), p_slowdown=0.2, cell_length_m=7.5, time_step_s=1.0,
        fd_road_cells=100, fd_steps=50, fd_warmup_steps=20, fd_density_step=0.1,
        st_road_cells=60, st_density=0.2, st_steps=20, seed=43,
    )  # fmt: skip
    summaries = run_ring_experiment(cfg, tmp_path)
    assert [s.vmax for s in summaries] == [2, 3]
    for name in ("fundamental.png", "fundamental.csv", "summary.json", "spacetime_vmax3.png"):
        assert (tmp_path / name).exists(), name
    data = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    det = data["results"][1]["deterministic_capacity_vph"]
    assert det == pytest.approx(units.flow_per_step_to_vph(3 / 4, 1.0))
    # same seed → identical CSV
    run_ring_experiment(cfg, tmp_path / "again")
    assert (tmp_path / "fundamental.csv").read_text() == (
        tmp_path / "again" / "fundamental.csv"
    ).read_text()
