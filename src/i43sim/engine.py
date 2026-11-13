"""SimPy environment that steps the cellular automaton every time step.

Responsibility: wire everything together for one run (one scenario variant, one seed).

Interface SimPy ↔ CA
--------------------
* The CA is a single SimPy process (:meth:`SimulationEngine.ca_process`) that performs one
  synchronous update per tick and then ``yield env.timeout(time_step_s)``.
* Tick ``k`` is processed at simulation time ``(k + 0.5) · Δt``. All other events
  (Poisson arrivals, bus entries, button presses, signal phase changes) live on the
  continuous SimPy clock and only *mutate shared state* (entry queue, signal phase, bus
  dwell blocks). Because ticks sit on half-steps, events at integer times are always
  applied before the next tick → deterministic ordering for a given seed.
* Each tick: (1) insert waiting vehicles into free entry cells, (2) build the ``blocked``
  mask (red signal cell, dwelling buses, lane end), (3) lane change + merge sub-step,
  (4) NaSch update per lane, (5) remove vehicles past the end and report them to
  :mod:`i43sim.metrics`, (6) record the state for export.
* Exported/recorded time of tick ``k`` is ``t_s = (k + 1) · Δt`` (state *after* the update).

Randomness: one ``numpy.random.Generator`` per run, created from the run seed; sub-streams
for arrivals, CA, pedestrians and buses are spawned with ``SeedSequence.spawn`` so that
changing one process does not shift the random numbers of the others.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from i43sim.config import SimulationConfig
from i43sim.metrics import RunMetrics
from i43sim.schemas import InputsData, RoadData


@dataclass(frozen=True, slots=True)
class RandomStreams:
    """Independent random generators of one run.

    Attributes:
        arrivals: Poisson arrivals and vehicle-type draws.
        ca: NaSch random slowdown and lane changes.
        pedestrians: Pedestrian arrivals at the signal.
        buses: Bus dwell times.
        heavy: Climb speed of heavy vehicles.
    """

    arrivals: np.random.Generator
    ca: np.random.Generator
    pedestrians: np.random.Generator
    buses: np.random.Generator
    heavy: np.random.Generator

    @classmethod
    def from_seed(cls, seed: int) -> RandomStreams:
        """Spawn the sub-streams from a single run seed (``SeedSequence.spawn``)."""
        raise NotImplementedError


class StateRecorder(Protocol):
    """Receives the CA state after every tick (export / metrics)."""

    def record(self, step: int, t_s: float, state: Any) -> None:
        """Store the state of tick ``step`` at time ``t_s`` [s]."""
        ...


@dataclass(frozen=True, slots=True)
class RunResult:
    """Outcome of one simulation run.

    Attributes:
        label: Scenario variant label.
        seed: Run seed.
        metrics: Aggregated metrics over the measured period.
        output_dir: Directory with exported files, if recording was enabled.
    """

    label: str
    seed: int
    metrics: RunMetrics
    output_dir: str | None


class SimulationEngine:
    """One simulation run of a fully merged configuration."""

    def __init__(
        self,
        config: SimulationConfig,
        road_data: RoadData,
        inputs: InputsData,
        seed: int,
        label: str = "run",
        recorder: StateRecorder | None = None,
    ) -> None:
        """Prepare a run.

        Args:
            config: Merged scenario variant configuration.
            road_data: Validated ``usek.json``.
            inputs: Validated ``vstupy.json``.
            seed: Seed of this run (reproducibility).
            label: Variant label used in outputs.
            recorder: Optional sink for per-tick state (trajectory export).
        """
        self.config = config
        self.road_data = road_data
        self.inputs = inputs
        self.seed = seed
        self.label = label
        self.recorder = recorder

    def setup(self) -> None:
        """Build road, vehicle types, signal, SimPy environment and processes."""
        raise NotImplementedError

    def ca_process(self, env: Any) -> Generator[Any, Any, None]:
        """SimPy process performing one CA tick per ``time_step_s``."""
        raise NotImplementedError

    def run(self) -> RunResult:
        """Run warm-up + measured period and return the result."""
        raise NotImplementedError
