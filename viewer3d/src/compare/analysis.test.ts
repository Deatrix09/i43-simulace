import { describe, expect, it } from 'vitest';
import {
  congestionWindows,
  effectRows,
  heatCells,
  pairedCount,
  timeParts,
  verdictText,
} from './analysis';
import type { ExperimentData } from './types';

const clock = ['07:00', '07:10', '07:20', '07:30'];
const series = (mean: number[], seeds: Record<string, number[]>) => ({
  mean,
  low: mean,
  high: mean,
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
      { id: 'S0', name: 'Výchozí stav', description: '', sets: [] },
      { id: 'S9', name: 'Podchod místo semaforu', description: '', sets: [] },
    ],
    baseline: 'S0',
    runs_per_scenario: 2,
    seeds: [1, 2],
    level: 0.95,
    params: {},
  },
  metrics: {
    mean_travel_time_s: { label: 'Doba', unit: 'min', scale: 1 / 60, lower_better: true, note: '' },
    throughput_vph: {
      label: 'Propustnost',
      unit: 'voz/h',
      scale: 1,
      lower_better: false,
      note: '',
    },
    stops: { label: 'Zastavení', unit: '', scale: 1, lower_better: true, note: '' },
  },
  profile_columns: { delay_s: { label: 'Zdržení', unit: 'min', scale: 1 / 60 } },
  summary: [
    { variant: 'S0', metric: 'mean_travel_time_s', mean: 600, ci_low: 0, ci_high: 0, n: 2 },
    { variant: 'S0', metric: 'mean_travel_time_road_s', mean: 420, ci_low: 0, ci_high: 0, n: 2 },
    { variant: 'S0', metric: 'mean_delay_s', mean: 432, ci_low: 0, ci_high: 0, n: 2 },
  ],
  paired: [
    { metric: 'mean_travel_time_s', base: 600, other_value: 240, other: 'S9',
      diff: -360, diff_low: -400, diff_high: -320, n: 2 },
    { metric: 'throughput_vph', base: 800, other_value: 805, other: 'S9',
      diff: 5, diff_low: -3, diff_high: 13, n: 2 },
    { metric: 'stops', base: 0, other_value: 0, other: 'S9', diff: 0, diff_low: 0, diff_high: 0, n: 2 },
  ], // prettier-ignore
  runs: [
    { scenario: 'S0', seed: 1, mean_travel_time_s: 600 },
    { scenario: 'S0', seed: 2, mean_travel_time_s: 660 },
    { scenario: 'S9', seed: 1, mean_travel_time_s: 240 },
    { scenario: 'S9', seed: 2, mean_travel_time_s: 700 },
  ],
  profiles: {
    S0: { clock, delay_s: series([1, 3, 5, 2], { '1': [1, 3, 5, 2], '2': [1, 3, 5, 2] }) },
    S9: { clock, delay_s: series([1, 1, 1, 1], { '1': [1, 1, 1, 1], '2': [1, 1, 1, 1] }) },
  },
  reference: [
    { clock: '07:00', delay_min: 1, restricted_km: 1 },
    { clock: '07:10', delay_min: 2.5, restricted_km: 1 },
  ],
  validation: [],
  validation_stats: [],
  sensitivity: [],
} as unknown as ExperimentData;

describe('analysis', () => {
  it('turns paired rows into % effects and skips a zero baseline', () => {
    const rows = effectRows(data);
    expect(rows.map((r) => r.metric)).toEqual(['mean_travel_time_s', 'throughput_vph']);
    const t = rows[0];
    expect(t.diff).toBeCloseTo(-6);
    expect(t.pct).toBeCloseTo(-60);
    expect(t.sig && t.better).toBe(true);
    expect(rows[1].sig).toBe(false); // CI crosses zero
  });

  it('writes a verdict that leads with the key indicator', () => {
    const v = verdictText(data) ?? '';
    expect(v).toContain('Podchod (S9) proti Semafor (S0), 2 párové běhy');
    expect(v).toContain('doba -6 min (-60 %)');
    expect(v).toContain('Bez průkazné změny: propustnost');
  });

  it('splits the travel time into free flow, delay on the road and waiting', () => {
    const parts = timeParts(data, ['S0', 'S9']);
    expect(parts.map((p) => [p.part, Math.round(p.value * 10) / 10])).toEqual([
      ['volná jízda', 2.8],
      ['zdržení na úseku', 4.2],
      ['čekání před Lažany', 3],
    ]); // S9 has no summary rows → left out
    expect(parts.at(-1)?.to).toBeCloseTo(10);
  });

  it('finds the congestion window, its length and peak', () => {
    const [s0, s9, ref] = congestionWindows(data, ['S0', 'S9']);
    expect([s0.onset, s0.end, s0.minutes, s0.peakT, s0.peak]).toEqual([430, 460, 30, 440, 5]);
    expect(s9.onset).toBeNull();
    expect(ref.row).toContain('Londin');
    expect([ref.onset, ref.end]).toEqual([430, 440]);
  });

  it('scales the heat map to the baseline peak and counts consistent runs', () => {
    const cells = heatCells(data, { from: null, to: null, seeds: false, band: false });
    const at = cells.find((c) => c.clock === '07:20');
    expect(at?.diff).toBe(-4);
    expect(at?.rel).toBeCloseTo(-80); // −4 of the S0 peak 5
    expect(pairedCount(data, 'mean_travel_time_s')).toBe(
      '1 z 2 běhů je s S9 nižších nebo stejných než s S0',
    );
  });
});
