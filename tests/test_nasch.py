"""Layer 2: basic NaSch rules and the closed ring."""

import numpy as np
import pytest

from i43sim.ca.nasch import (
    NaSchParams,
    accelerate,
    brake_to_gap,
    deterministic_flow,
    exact_flow_vmax1,
    gaps_ring,
    init_ring,
    mean_flow_ring,
    move,
    randomize,
    simulate_ring,
    step_ring,
)


def a(*vals: int) -> np.ndarray:
    return np.array(vals, dtype=np.int64)


# ----------------------------------------------------------------------- single rules


def test_accelerate_caps_at_vmax() -> None:
    assert accelerate(a(0, 1, 2, 3), 3).tolist() == [1, 2, 3, 3]
    assert accelerate(a(0, 2), a(1, 5)).tolist() == [1, 3]


def test_gaps_ring() -> None:
    # ring of 10 cells, vehicles (1 cell) at 0, 3, 4
    assert gaps_ring(a(0, 3, 4), a(1, 1, 1), 10).tolist() == [2, 0, 5]
    # longer leader: vehicle at 3 has length 2 → occupies 2..3
    assert gaps_ring(a(0, 3), a(1, 2), 10).tolist() == [1, 6]
    # a single vehicle sees its own rear
    assert gaps_ring(a(7), a(1), 10).tolist() == [9]
    assert gaps_ring(a(), a(), 10).size == 0


def test_brake_to_gap() -> None:
    assert brake_to_gap(a(3, 3, 0), a(5, 1, 0)).tolist() == [3, 1, 0]


def test_randomize_extremes() -> None:
    rng = np.random.default_rng(0)
    assert randomize(a(0, 1, 3), 0.0, rng).tolist() == [0, 1, 3]
    assert randomize(a(0, 1, 3), 1.0, rng).tolist() == [0, 0, 2]


def test_randomize_probability() -> None:
    rng = np.random.default_rng(1)
    v = np.full(200_000, 2, dtype=np.int64)
    share = float(np.mean(randomize(v, 0.2, rng) == 1))
    assert share == pytest.approx(0.2, abs=0.005)


def test_move() -> None:
    assert move(a(0, 5), a(2, 0)).tolist() == [2, 5]


def test_params_validated() -> None:
    with pytest.raises(ValueError):
        NaSchParams(vmax=0, p_slowdown=0.2)
    with pytest.raises(ValueError):
        NaSchParams(vmax=3, p_slowdown=1.5)


# ------------------------------------------------------------------------------- ring


@pytest.mark.parametrize("mode", ["random", "uniform", "jam"])
def test_init_ring(mode: str) -> None:
    rng = np.random.default_rng(2)
    x, v = init_ring(37, 100, rng, mode=mode, v0=1)  # type: ignore[arg-type]
    assert x.size == 37 and np.all(np.diff(x) > 0) and x.min() >= 0 and x.max() < 100
    assert np.all(v == 1)


def test_ring_invariants() -> None:
    """Vehicle count kept, no collisions, speeds bounded, no overtaking."""
    rng = np.random.default_rng(3)
    road, params = 200, NaSchParams(vmax=3, p_slowdown=0.3)
    x, v = init_ring(70, road, rng)
    ids = np.arange(x.size)
    for _ in range(500):
        gaps_before = gaps_ring(x, np.ones_like(x), road)
        x_new, v_new, order = step_ring(x, v, road, params, rng)
        # speed never exceeds vmax nor the previous gap of the same vehicle
        assert np.all((v_new >= 0) & (v_new <= params.vmax))
        assert np.all(v_new <= gaps_before[order])
        # positions are unique (no two vehicles in a cell) and sorted
        assert np.unique(x_new).size == x.size and np.all(np.diff(x_new) > 0)
        # the cyclic order of vehicles is a rotation of the previous one (no overtaking)
        new_ids = ids[order]
        k = int(np.argmin(new_ids))
        assert np.all(np.diff(np.roll(new_ids, -k)) > 0)
        x, v, ids = x_new, v_new, new_ids


def test_reproducible() -> None:
    def run(seed: int) -> np.ndarray:
        rng = np.random.default_rng(seed)
        x, v = init_ring(50, 300, rng)
        hist = simulate_ring(x, v, 300, NaSchParams(3, 0.2), 200, rng)
        return hist.x

    assert np.array_equal(run(42), run(42))
    assert not np.array_equal(run(42), run(43))


def test_history_tracks_vehicles() -> None:
    rng = np.random.default_rng(4)
    x, v = init_ring(20, 100, rng)
    hist = simulate_ring(x, v, 100, NaSchParams(2, 0.2), 300, rng, record_from=100)
    assert hist.x.shape == (200, 20) and hist.n_vehicles == 20
    # each vehicle advances by its own speed between consecutive records
    dx = np.mod(np.diff(hist.x, axis=0), 100)
    assert np.array_equal(dx, hist.v[1:])
    grid = hist.speed_grid()
    assert grid.shape == (200, 100)
    assert np.all((grid >= 0).sum(axis=1) == 20)


# ---------------------------------------------------------- fundamental diagram theory


@pytest.mark.parametrize("vmax", [1, 2, 3])
@pytest.mark.parametrize("rho", [0.1, 0.2, 0.5, 0.8])
def test_deterministic_flow_p0(vmax: int, rho: float) -> None:
    """p = 0: after relaxation q = min(ρ·vmax, 1 − ρ) exactly (uniform start)."""
    road = 400
    n = round(rho * road)
    rng = np.random.default_rng(5)
    x, v = init_ring(n, road, rng, mode="uniform")
    hist = simulate_ring(x, v, road, NaSchParams(vmax, 0.0), 600, rng, record_from=400)
    expected = float(deterministic_flow(np.array([n / road]), vmax)[0])
    assert hist.flow_per_step().mean() == pytest.approx(expected, abs=1e-9)


@pytest.mark.parametrize("p", [0.2, 0.5])
@pytest.mark.parametrize("rho", [0.2, 0.5, 0.7])
def test_exact_solution_vmax1(p: float, rho: float) -> None:
    """vmax = 1 has an exact solution (Schadschneider & Schreckenberg 1993)."""
    rng = np.random.default_rng(6)
    q = mean_flow_ring(round(rho * 1000), 1000, NaSchParams(1, p), 3000, 500, rng)
    assert q == pytest.approx(float(exact_flow_vmax1(np.array([rho]), p)[0]), abs=0.005)


def test_noise_lowers_capacity_and_keeps_shape() -> None:
    rng = np.random.default_rng(7)
    rhos = np.arange(0.05, 1.0, 0.05)
    q = np.array(
        [mean_flow_ring(round(r * 500), 500, NaSchParams(3, 0.2), 1000, 500, rng) for r in rhos]
    )
    det = deterministic_flow(rhos, 3)
    assert np.all(q <= det + 1e-9)  # randomisation never increases flow
    assert q.max() < det.max()  # capacity drop
    i = int(np.argmax(q))
    assert 0 < i < len(rhos) - 1  # single interior maximum: free / congested branch
    assert np.all(np.diff(q[i:]) < 0.01)  # congested branch decreasing
    assert q[-1] < 0.05  # almost no flow near ρ = 1


def test_jams_from_nothing() -> None:
    """Homogeneous free flow below critical density breaks into stop-and-go with p > 0."""
    road, vmax = 365, 3
    n = round(0.2 * road)  # below 1/(vmax+1) = 0.25 → stable for p = 0
    for p, expect_jams in ((0.0, False), (0.2, True)):
        rng = np.random.default_rng(8)
        x, v = init_ring(n, road, rng, mode="uniform", v0=vmax)
        hist = simulate_ring(x, v, road, NaSchParams(vmax, p), 600, rng)
        stopped = int((hist.v == 0).sum())
        assert (stopped > 0) is expect_jams
