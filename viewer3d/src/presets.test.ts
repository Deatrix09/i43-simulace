import { describe, expect, it } from 'vitest';
import {
  diffLabel,
  meanCi,
  profileView,
  scenarioLabel,
  spreadData,
  tQuantile,
} from './compare/charts';
import { experimentConfig } from './compare/config';
import type { ExperimentData } from './compare/types';
import {
  makePreset,
  parsePreset,
  parseSetStrings,
  presetCommand,
  presetId,
  presetSummary,
} from './presets';

describe('presets', () => {
  it('makes file-safe ids from Czech names', () => {
    expect(presetId('Červená 20 s')).toBe('cervena-20-s');
    expect(presetId('  ../../etc/passwd ')).toBe('etc-passwd');
    expect(presetId('***')).toBe('konfigurace');
    expect(presetId('x'.repeat(100))).toHaveLength(60);
  });

  it('round-trips a run and an experiment preset through JSON', () => {
    const run = makePreset('Červená 20 s', {
      run: {
        scenario: 'S0',
        variant: 'S0',
        seed: 7,
        set: { 'signal.red_duration_s': 20, 'demand.heavy_share': null },
      },
    });
    const back = parsePreset(JSON.parse(JSON.stringify(run)));
    expect(back).toEqual(run);
    expect(presetCommand(run)).toBe(
      'uv run i43 export -s S0 --seed 7 --set signal.red_duration_s=20 --set demand.heavy_share=null',
    );
    const exp = makePreset('Zip S0 × S9', {
      experiment: {
        kind: 'compare',
        scenarios: ['S0', 'S9'],
        runs: 10,
        set: { 'buses.enabled': false },
      },
    });
    expect(parsePreset(JSON.parse(JSON.stringify(exp)))).toEqual(exp);
    expect(presetCommand(exp)).toBe(
      'uv run i43 compare -s S0 -s S9 -n 10 --set buses.enabled=false',
    );
    expect(presetSummary(exp)).toBe('porovnání S0 × S9, 10 běhů, 1 změna');
  });

  it('rejects foreign or malformed files', () => {
    const run = { scenario: 'S0', variant: 'S0', seed: 1, set: {} };
    const ok = makePreset('a', { run });
    expect(typeof parsePreset(null)).toBe('string');
    expect(typeof parsePreset({ ...ok, format: 'x' })).toBe('string');
    expect(typeof parsePreset({ ...ok, version: 2 })).toBe('string');
    expect(typeof parsePreset({ ...ok, name: '' })).toBe('string');
    expect(typeof parsePreset({ ...ok, target: 'shell' })).toBe('string');
    expect(typeof parsePreset({ ...ok, run: { ...run, seed: -1 } })).toBe('string');
    expect(typeof parsePreset({ ...ok, run: { ...run, set: { 'a b': 1 } } })).toBe('string');
    expect(typeof parsePreset({ ...ok, run: { ...run, set: { a: [1] } } })).toBe('string');
    // an invalid id is replaced by one derived from the name, never used as a path
    const p = parsePreset({ ...ok, id: '../x' });
    expect(typeof p !== 'string' && p.id).toBe('a');
  });

  it('parses key=value strings from experiment metadata', () => {
    expect(
      parseSetStrings(['a=20', 'b=0.5', 'c=null', 'd=true', 'e=zip', 'f=P4', 'broken']),
    ).toEqual({ a: 20, b: 0.5, c: null, d: true, e: 'zip', f: 'P4' });
  });
});

// two scenarios, three seeds, four 10-min bins
const seedsS0 = { '1': [1, 2, 3, 1], '2': [2, 3, 4, 2], '3': [3, 4, 5, 3] };
const seedsS9 = { '1': [1, 1, 1, 1], '2': [1, 1, 2, 1], '3': [2, 2, 2, 1] };
const series = (seeds: Record<string, number[]>) => ({
  mean: [0, 1, 2, 3].map((i) => Object.values(seeds).reduce((a, s) => a + s[i], 0) / 3),
  low: [0, 0, 0, 0],
  high: [9, 9, 9, 9],
  seeds,
});
const data = {
  meta: {
    name: 'compare_S0_S9',
    kind: 'compare',
    title: 'Porovnání',
    created_utc: '',
    commit: '',
    scenarios: [
      { id: 'S0', name: 'a', description: '', sets: ['signal.red_duration_s=20'] },
      { id: 'S9', name: 'b', description: '', sets: ['signal.red_duration_s=20'] },
    ],
    baseline: 'S0',
    runs_per_scenario: 3,
    seeds: [1, 2, 3],
    level: 0.95,
    params: { runs: 3, sets: ['signal.red_duration_s=20'] },
  },
  metrics: { m: { label: 'Doba', unit: 'min', scale: 1, lower_better: true, note: '' } },
  profile_columns: { delay_s: { label: 'Zdržení', unit: 'min', scale: 1 / 60 } },
  summary: [],
  paired: [
    {
      metric: 'm',
      base: 10,
      other_value: 4,
      other: 'S9',
      diff: -6,
      diff_low: -8,
      diff_high: -4,
      n: 3,
    },
  ],
  runs: [
    { scenario: 'S0', seed: 1, m: 9 },
    { scenario: 'S0', seed: 2, m: 10 },
    { scenario: 'S0', seed: 3, m: 11 },
    { scenario: 'S9', seed: 1, m: 4 },
    { scenario: 'S9', seed: 2, m: 3 },
    { scenario: 'S9', seed: 3, m: 5 },
  ],
  profiles: {
    S0: { clock: ['07:00', '07:10', '07:20', '07:30'], delay_s: series(seedsS0) },
    S9: { clock: ['07:00', '07:10', '07:20', '07:30'], delay_s: series(seedsS9) },
  },
  reference: [{ clock: '07:10', delay_min: 5, restricted_km: 1 }],
  validation: [],
  validation_stats: [],
  sensitivity: [],
} as unknown as ExperimentData;

describe('profile data', () => {
  const all = { from: null, to: null, seeds: false, band: true };

  it('computes a t-based CI of the mean', () => {
    expect(tQuantile(2)).toBeCloseTo(4.303);
    const ci = meanCi([1, 2, 3]);
    expect(ci?.mean).toBe(2);
    expect(ci?.high).toBeCloseTo(2 + (4.303 * 1) / Math.sqrt(3), 6);
    expect(meanCi([])).toBeNull();
    expect(meanCi([5])).toEqual({ mean: 5, low: 5, high: 5 });
  });

  it('builds the paired difference per seed against the baseline', () => {
    const v = profileView(data, 'delay_s', 'diff', all);
    expect(v.mode).toBe('diff');
    expect(new Set(v.points.map((p) => p.scenario))).toEqual(new Set(['S9']));
    const at = v.points.find((p) => p.clock === '07:20');
    // S9 − S0 at 07:20: (1−3, 2−4, 2−5) = (−2, −2, −3)
    expect(at?.mean).toBeCloseTo(-7 / 3);
    expect(at?.n).toBe(3);
    expect(v.seeds.filter((s) => s.t === 7 * 60 + 20)).toHaveLength(3);
    expect(v.reference).toEqual([]); // the observation is not a difference
  });

  it('keeps values, reference and the time window in the value mode', () => {
    const v = profileView(data, 'delay_s', 'value', { ...all, from: 7 * 60 + 10, to: 7 * 60 + 20 });
    expect(v.domain).toEqual([430, 440]);
    expect(v.points.map((p) => p.clock)).toEqual(['07:10', '07:20', '07:10', '07:20']);
    expect(v.reference).toHaveLength(1);
  });

  it('names the semafor × podchod scenarios in plain words', () => {
    expect(scenarioLabel('S0')).toBe('Semafor (S0)');
    expect(scenarioLabel('S9')).toBe('Podchod (S9)');
    expect(scenarioLabel('S4', 'Odstup zelených')).toBe('S4 – Odstup zelených');
    expect(diffLabel('S9', 'S0')).toBe('podchod − semafor');
    expect(diffLabel('S1', 'S0')).toBe('S1 − S0');
  });

  it('shows one scenario, or the paired difference per seed', () => {
    const one = profileView(data, 'delay_s', 'value', all, 'S9');
    expect(new Set(one.points.map((p) => p.scenario))).toEqual(new Set(['S9']));
    const s9 = spreadData(data, 'm', { scenario: 'S9' });
    expect(s9.points.map((p) => p.v)).toEqual([4, 3, 5]);
    const d = spreadData(data, 'm', 'diff');
    expect(d.diff).toBe(true);
    expect(d.points.map((p) => [p.seed, p.v])).toEqual([
      ['1', -5],
      ['2', -7],
      ['3', -6],
    ]);
    expect(d.points[0].row).toBe('podchod − semafor');
    expect(d.summary).toEqual([
      { row: 'podchod − semafor', scenario: 'S9', mean: -6, low: -8, high: -4 },
    ]);
    expect(spreadData(data, 'm', 'all').points).toHaveLength(6);
  });

  it('turns an experiment back into its configuration', () => {
    expect(experimentConfig(data)).toEqual({
      kind: 'compare',
      scenarios: ['S0', 'S9'],
      runs: 3,
      set: { 'signal.red_duration_s': 20 },
    });
  });
});
