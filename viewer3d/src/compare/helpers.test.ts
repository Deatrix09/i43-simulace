import { describe, expect, it } from 'vitest';
import { busTripRows, timeParts } from './helpers';
import type { ExperimentData } from './types';

function fixture(): ExperimentData {
  return {
    meta: {
      name: 'compare_test',
      kind: 'compare',
      title: 'Test',
      created_utc: '2026-12-08T00:00:00Z',
      commit: 'test',
      scenarios: [
        { id: 'S0', name: 'Semafor', description: '', sets: [] },
        { id: 'S9', name: 'Podchod', description: '', sets: [] },
      ],
      baseline: 'S0',
      runs_per_scenario: 10,
      seeds: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
      level: 0.95,
      params: {},
    },
    metrics: {},
    profile_columns: {},
    summary: [
      { variant: 'S0', metric: 'mean_travel_time_s', mean: 600, ci_low: 570, ci_high: 630, n: 10 },
      {
        variant: 'S0',
        metric: 'mean_travel_time_road_s',
        mean: 420,
        ci_low: 400,
        ci_high: 440,
        n: 10,
      },
      { variant: 'S0', metric: 'mean_delay_s', mean: 480, ci_low: 450, ci_high: 510, n: 10 },
      {
        variant: 'S0',
        metric: 'bus_trip_travel_s.07:18 301',
        mean: 900,
        ci_low: 840,
        ci_high: 960,
        n: 10,
      },
      {
        variant: 'S9',
        metric: 'bus_trip_lost_s.07:18 301',
        mean: 60,
        ci_low: 30,
        ci_high: 90,
        n: 10,
      },
    ],
    paired: [],
    runs: [],
    profiles: { S0: { clock: ['07:00'] }, S9: { clock: ['07:00'] } },
    sensitivity: [],
  };
}

describe('compare helpers', () => {
  it('splits travel time into free flow, road delay and entry queue in minutes', () => {
    const parts = timeParts(fixture(), ['S0', 'S9']);
    expect(parts.map((p) => [p.part, p.from, p.to, p.value])).toEqual([
      ['volná jízda', 0, 2, 2],
      ['zdržení na úseku', 2, 7, 5],
      ['čekání před Lažany', 7, 10, 3],
    ]);
  });

  it('extracts per-trip bus rows converted to minutes', () => {
    const rows = busTripRows(fixture());
    expect(rows).toHaveLength(2);
    expect(rows[0]).toMatchObject({
      clock: '07:18',
      line: '301',
      scenario: 'S0',
      measure: 'travel',
      mean: 15,
      low: 14,
      high: 16,
    });
    expect(rows[1]).toMatchObject({
      clock: '07:18',
      line: '301',
      scenario: 'S9',
      measure: 'lost',
      mean: 1,
    });
  });
});
