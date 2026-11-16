import { describe, expect, it } from 'vitest';
import {
  busSummary,
  busTripDiffs,
  busTripRows,
  hasBusTrips,
  hasPercentiles,
  percentilePoints,
} from './reliability';
import { breakPoints, breakText, sweepPoints } from './sweep';
import type { ExperimentData } from './types';

const sum = (variant: string, metric: string, mean: number, lo = mean, hi = mean) => ({
  variant,
  metric,
  mean,
  ci_low: lo,
  ci_high: hi,
  n: 10,
});
const pair = (metric: string, diff: number, lo: number, hi: number) => ({
  metric,
  base: 0,
  other_value: 0,
  other: 'S9',
  diff,
  diff_low: lo,
  diff_high: hi,
  n: 10,
});

const data = {
  meta: { baseline: 'S0', scenarios: [], params: {} },
  metrics: {
    mean_delay_s: { label: 'Zdržení', unit: 'min', scale: 1 / 60, lower_better: true, note: '' },
  },
  profiles: { S0: { clock: [] }, S9: { clock: [] } },
  summary: [
    sum('S0', 'mean_travel_time_s', 600),
    sum('S0', 'travel_time_p50_s', 480),
    sum('S0', 'travel_time_p95_s', 1320, 1200, 1440),
    sum('S9', 'travel_time_p95_s', 300),
    sum('S0', 'bus_trip_lost_s.07:10 301', 240),
    sum('S9', 'bus_trip_lost_s.07:10 301', 30),
    sum('S0', 'bus_trip_lost_s.06:03 313', 12),
    sum('S0', 'bus_trip_travel_s.07:10 301', 420),
  ],
  paired: [
    pair('travel_time_p95_s', -1020, -1140, -900),
    pair('bus_trip_lost_s.07:10 301', -210, -240, -180),
    pair('bus_trip_lost_s.06:03 313', -6, -20, 8),
  ],
  sweep: [
    { scenario: 'S0', vph: 800, metric: 'mean_delay_s', mean: 30, ci_low: 20, ci_high: 40, n: 5, diff: null, diff_low: null, diff_high: null },
    { scenario: 'S0', vph: 1000, metric: 'mean_delay_s', mean: 210, ci_low: 200, ci_high: 220, n: 5, diff: null, diff_low: null, diff_high: null },
    { scenario: 'S9', vph: 800, metric: 'mean_delay_s', mean: 20, ci_low: 10, ci_high: 30, n: 5, diff: -10, diff_low: -20, diff_high: 0 },
    { scenario: 'S9', vph: 1000, metric: 'mean_delay_s', mean: 60, ci_low: 50, ci_high: 70, n: 5, diff: -150, diff_low: -170, diff_high: -130 },
  ], // prettier-ignore
} as unknown as ExperimentData;

describe('reliability', () => {
  it('reads the travel-time percentiles in minutes', () => {
    expect(hasPercentiles(data)).toBe(true);
    const pts = percentilePoints(data, 'all');
    const p95 = pts.find((p) => p.scenario === 'S0' && p.stat.startsWith('P95'));
    expect(p95).toMatchObject({ v: 22, low: 20, high: 24 });
    expect(percentilePoints(data, { scenario: 'S9' }).every((p) => p.scenario === 'S9')).toBe(true);
    const d = percentilePoints(data, 'diff');
    expect(d).toHaveLength(1);
    expect(d[0]).toMatchObject({ v: -17, sig: true, better: true });
  });

  it('splits bus trips into clock, line and measure', () => {
    expect(hasBusTrips(data)).toBe(true);
    const rows = busTripRows(data);
    const r = rows.find(
      (x) => x.key === '07:10 301' && x.scenario === 'S0' && x.measure === 'lost',
    );
    expect(r).toMatchObject({ clock: '07:10', line: '301', mean: 4 });
    expect(rows.filter((x) => x.measure === 'travel')).toHaveLength(1);
    const diffs = busTripDiffs(data);
    expect(diffs.find((d) => d.key === '07:10 301')).toMatchObject({ diff: -3.5, sig: true });
    expect(diffs.find((d) => d.key === '06:03 313')?.sig).toBe(false);
    expect(busSummary(data)).toContain('301 v 07:10 (4 min)');
    expect(busSummary(data)).toContain('Podchod − semafor: průkazně méně stání u 1 z 2 spojů');
  });
});

describe('sweep', () => {
  it('interpolates the break point between the levels', () => {
    // S0: 0.5 min at 800, 3.5 min at 1000 → 2 min at 900
    const [s0, s9] = breakPoints(data);
    expect(s0.vph).toBeCloseTo(900);
    expect(s9.vph).toBeNull(); // 1 min at most
    expect(breakText(data)).toContain('≈ 900 voz/h');
    expect(breakText(data)).toMatch(/ani při 1\s000 voz\/h/); // cs-CZ: non-breaking space
    const pts = sweepPoints(data, 'mean_delay_s');
    expect(pts.find((p) => p.scenario === 'S9' && p.vph === 1000)?.diff).toBeCloseTo(-2.5);
  });
});
