import { describe, expect, it } from 'vitest';
import type { Manifest, Series } from '../data/types';
import { SignalTimeline } from './events';
import { PetriModel } from './petri';

function mockManifest(withSignal: boolean): Manifest {
  return {
    format: 'i43sim-viewer',
    format_version: 1,
    created_utc: '2026-12-08T00:00:00Z',
    source_run: 'test',
    run: {
      id: withSignal ? 'S0_test' : 'S9_test',
      scenario_id: withSignal ? 'S0' : 'S9',
      label: withSignal ? 'S0' : 'S9',
      seed: 1,
      start_clock: '06:00:00',
      warmup_s: 0,
      duration_s: 600,
      cell_length_m: 7.5,
      time_step_s: 1,
      road_length_m: 2737.5,
      n_lanes: 2,
      i43sim_version: '0.1.0',
    },
    frames: { t0_s: 0, dt_s: 1, count: 10, max_rows: 1, rows: 10 },
    chunks: [],
    vehicles: { file: 'vehicles.bin', count: 0, layout: {}, bus_trips: {} },
    series: { file: 'series.bin', count: 10, layout: {} },
    vehicle_types: [],
    points: [],
    segments: [],
    bus_stops: [],
    bays: [],
    signal: withSignal
      ? {
          s_m: 2489.9,
          red: [
            [100, 117],
            [147, 164],
          ],
          presses_s: [95, 130],
          yellow_s: 2,
          red_yellow_s: 2,
        }
      : null,
    crossings: [{ code: 'P6', kind: withSignal ? 'signal' : 'underpass', s_m: 2489.9, width_m: 4 }],
    pedestrians: [
      [0, 94, 100, 106, 2, 1, 0],
      [0, 129, 147, 153, 1, -1, 1],
    ],
    queue_zones: {},
    axis: null,
    metrics: {},
  };
}

const emptySeries: Series = { t0: 0, dt: 1, count: 0, columns: {} };

describe('PetriModel (semafor P6)', () => {
  it('tracks P1..P5 tokens through green, request, red and cooldown phases', () => {
    const m = mockManifest(true);
    const sig = new SignalTimeline(m.signal);
    const petri = new PetriModel(m);

    expect(petri.redDurationS).toBe(17);
    expect(petri.minGreenGapS).toBe(30);

    // Klidová zelená před prvním příchodem chodce
    const sGreen = petri.evaluate(50, sig, emptySeries);
    expect(sGreen.tokens).toEqual({ p1: 1, p2: 1, p3: 0, p4: 0, p5: 0 });
    expect(sGreen.aspect).toBe('green');

    // Po stisku tlačítka (t=95) čekají 2 chodci, P1 → P4 (REQUESTED)
    const sReq = petri.evaluate(97, sig, emptySeries);
    expect(sReq.tokens).toEqual({ p1: 0, p2: 1, p3: 2, p4: 1, p5: 0 });
    expect(sReq.requested).toBe(true);

    // Během červené (t=103) je token v P5, chodci přecházejí (T4 aktivní)
    const sRed = petri.evaluate(103, sig, emptySeries);
    expect(sRed.tokens).toEqual({ p1: 0, p2: 0, p3: 0, p4: 0, p5: 1 });
    expect(sRed.crossingNow).toBe(2);
    expect(sRed.firing.t4).toBe(true);
    expect(sRed.redRemainingS).toBeCloseTo(14);

    // Hned po skončení červené (t=120) běží ochranný odstup 30 s (P2 = 0)
    const sCool = petri.evaluate(120, sig, emptySeries);
    expect(sCool.tokens).toEqual({ p1: 1, p2: 0, p3: 0, p4: 0, p5: 0 });
    expect(sCool.cooldownRemainingS).toBeCloseTo(27);

    // Další stisk během odstupu (t=135): P4 = 1, P2 = 0 (čeká na konec odstupu v t=147)
    const sWaitGap = petri.evaluate(135, sig, emptySeries);
    expect(sWaitGap.tokens).toEqual({ p1: 0, p2: 0, p3: 1, p4: 1, p5: 0 });
    expect(sWaitGap.cooldownRemainingS).toBeCloseTo(12);
  });

  it('handles S9 underpass (no signal) with independent pedestrian crossing', () => {
    const m = mockManifest(false);
    const sig = new SignalTimeline(m.signal);
    const petri = new PetriModel(m);

    const s = petri.evaluate(102, sig, emptySeries);
    expect(s.hasSignal).toBe(false);
    expect(s.crossingKind).toBe('underpass');
    expect(s.crossingNow).toBe(2);
    expect(s.firing.t4).toBe(true);
  });
});
