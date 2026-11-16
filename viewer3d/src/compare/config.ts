import { type ExperimentConfig, type ExperimentKind, parseSetStrings } from '../presets';
import type { ExperimentData } from './types';

/** Configuration of a finished experiment (to re-run, save or export it as a preset). */
export function experimentConfig(data: ExperimentData): ExperimentConfig {
  const m = data.meta;
  const sets = Array.isArray(m.params.sets)
    ? (m.params.sets as string[])
    : (m.scenarios[0]?.sets ?? []);
  return {
    kind: (['compare', 'validation', 'sensitivity', 'sweep'].includes(m.kind)
      ? m.kind
      : 'compare') as ExperimentKind,
    scenarios: m.scenarios.map((s) => s.id),
    runs: m.runs_per_scenario || Number(m.params.runs) || 5,
    set: parseSetStrings(sets),
  };
}
