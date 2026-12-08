import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import * as THREE from 'three';
import { beforeAll, describe, expect, it } from 'vitest';
import { column, loadIndex, loadRun, SAMPLE_ENTRY, seriesAt, type Fetcher } from './data/loader';
import type { RunData } from './data/types';
import { clockToSeconds, PlaybackClock, secondsToClock } from './playback/clock';
import { SignalTimeline } from './playback/events';
import { baysOf, RoadFrame, RoadLayout } from './scene/road';
import { VehicleSampler } from './scene/vehicles';

// Tests run against the versioned sample run (public/runs/sample_S0).
const fsFetcher: Fetcher = async (path) => {
  const b = await readFile(join(__dirname, '..', 'public', 'runs', path));
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) as ArrayBuffer;
};

let run: RunData;
let frame: RoadFrame;
let layout: RoadLayout;

beforeAll(async () => {
  run = await loadRun(SAMPLE_ENTRY, fsFetcher);
  frame = RoadFrame.fromManifest(run.manifest);
  layout = new RoadLayout(run.manifest);
});

describe('loader', () => {
  it('reads all frames, vehicles and series of the sample', async () => {
    const m = run.manifest;
    expect(m.format).toBe('i43sim-viewer');
    expect(run.frames.offsets[run.frames.count]).toBe(m.frames.rows);
    expect(run.frames.id.length).toBe(m.frames.rows);
    // every vehicle in the frames has a type in the vehicle table
    for (let r = 0; r < run.frames.id.length; r += 97) {
      expect(run.vehicles.kind[run.frames.id[r]]).toBe(run.frames.kind[r]);
    }
    expect(seriesAt(run.series, 'on_road', 4500)).toBeGreaterThan(0);
    const missing: Fetcher = () => Promise.reject(new Error('404'));
    expect((await loadIndex(missing)).map((r) => r.id)).toEqual(['sample_S0']);
    const one = { ...SAMPLE_ENTRY, id: 'S0_seed43' };
    const indexed: Fetcher = () =>
      Promise.resolve(new TextEncoder().encode(JSON.stringify({ runs: [one] })).buffer);
    expect((await loadIndex(indexed)).map((r) => r.id)).toEqual(['S0_seed43']);
  });

  it('column views respect offsets and types', () => {
    const buf = new ArrayBuffer(12);
    new Float32Array(buf, 4, 2).set([1.5, 2.5]);
    expect(Array.from(column(buf, { offset: 4, type: 'f32', length: 2 }))).toEqual([1.5, 2.5]);
  });
});

describe('clock', () => {
  it('converts and seeks wall-clock times', () => {
    expect(clockToSeconds('7:30')).toBe(27000);
    expect(secondsToClock(27005)).toBe('7:30:05');
    const c = new PlaybackClock(1, 8100, '06:15');
    expect(c.seekClock('7:30')).toBe(true);
    expect(c.t).toBe(4500);
    expect(c.seekClock('9:00')).toBe(false);
    c.speed = 60;
    c.playing = true;
    c.tick(1);
    expect(c.t).toBe(4560);
  });
});

describe('signal', () => {
  it('is red exactly in the exported intervals', () => {
    const sig = new SignalTimeline(run.manifest.signal);
    for (const [a, b] of run.manifest.signal!.red) {
      expect(sig.isRed(a - 1e-3)).toBe(false);
      expect(sig.isRed(a)).toBe(true);
      expect(sig.isRed(b - 1e-3)).toBe(true);
      expect(sig.isRed(b)).toBe(false);
      expect(sig.aspectAt(a - 0.5)).toBe('yellow');
      expect(sig.aspectAt(a + 1.0)).toBe('red');
      expect(sig.aspectAt(b - 0.5)).toBe('red_yellow');
      expect(sig.aspectAt(b + 0.5)).toBe('green');
    }
  });
});

describe('road', () => {
  it('has the climbing lane and the merge at the exported stationing', () => {
    expect(layout.p2).toBeCloseTo(1247.7, 1);
    expect(layout.p3).toBeCloseTo(1781.7, 1);
    expect(layout.p4).toBeCloseTo(1939.5, 1);
    expect(layout.lanesAt(1247.6)).toBe(1);
    expect(layout.lanesAt(1247.8)).toBe(2);
    expect(layout.lanesAt(1939.4)).toBe(2);
    expect(layout.lanesAt(1939.6)).toBe(1);
    expect(layout.climbFraction(1247.7 - 10)).toBeCloseTo(0.5, 6);
    expect(layout.climbFraction(1781.7)).toBe(1);
    expect(layout.laneCentre(1500, 0)).toBeGreaterThan(layout.laneCentre(1500, 1));
    // climbing lane added on the right: centre line, opposite lane and the through (left)
    // lane run straight across P2, only the right edge moves out
    for (const s of [1200, 1240, 1247.7, 1500, 1781.7]) {
      expect(layout.centreLine(s)).toBe(0);
      expect(layout.left(s)).toBe(-3.5);
    }
    expect(layout.laneCentre(1500, 1)).toBe(layout.laneCentre(1200, 0));
    expect(layout.laneCentre(1240, 0)).toBe(layout.laneCentre(1200, 0)); // taper: single lane
    expect(layout.right(1500)).toBeCloseTo(layout.right(1200) + 3.5, 6);
  });

  it('ends the LEFT lane in P3–P4, the right lane runs on straight', () => {
    const { p2, p3, p4 } = layout;
    const along = (a: number, b: number, n = 40) =>
      Array.from({ length: n + 1 }, (_, k) => a + ((b - a) * k) / n);
    // right edge and the right lane (lane 0) are constant from P2 to the end: no S-bend
    for (const s of along(p2, run.manifest.run.road_length_m)) {
      expect(layout.right(s)).toBe(7);
      expect(layout.laneCentre(s, 0)).toBe(5.25);
    }
    // the left lane narrows to 0 at P4 (full width up to P3, monotone in between)
    expect(layout.leftLaneWidth(p3)).toBe(3.5);
    expect(layout.leftLaneWidth(p4)).toBe(0);
    let prev = Infinity;
    for (const s of along(p3, p4)) {
      const w = layout.leftLaneWidth(s);
      expect(w).toBeLessThanOrEqual(prev);
      prev = w;
      // the hatched wedge lies between the centre line and the left lane, never inverted
      expect(layout.leftLaneEdge(s)).toBeGreaterThanOrEqual(layout.centreLine(s) - 1e-9);
      expect(layout.left(s)).toBeCloseTo(layout.centreLine(s) - 3.5, 9);
    }
    expect(layout.leftLaneEdge((p3 + p4) / 2) - layout.centreLine((p3 + p4) / 2)).toBeGreaterThan(
      1,
    );
    // the centre line and the opposite lane shift right by one lane, smoothly (no jump)
    for (let s = p3; s < p4; s += 0.5) {
      expect(Math.abs(layout.centreLine(s + 0.5) - layout.centreLine(s))).toBeLessThan(0.05);
    }
    expect(layout.centreLine(p3 + 1) - layout.centreLine(p3)).toBeLessThan(1e-3); // smooth start
    for (const s of [p4, p4 + 40, 2500]) {
      expect(layout.centreLine(s)).toBe(3.5);
      expect(layout.left(s)).toBe(0);
    }
    // the single lane after P4 lies between the new centre line and the unchanged right edge
    expect(layout.laneCentre(p4 + 40, 0)).toBeCloseTo(
      (layout.centreLine(p4 + 40) + layout.right(p4 + 40)) / 2,
      9,
    );
    // a vehicle still in the left lane at P4 is on the lane line (nosing into lane 0)
    expect(layout.laneCentre(p4, 1)).toBe(layout.laneLine(p4));
    expect(layout.laneCentre(p3, 1)).toBe(layout.laneCentre(1500, 1));
  });

  it('places every key point at its GPS position (±2 m)', () => {
    const p0 = run.manifest.axis!;
    const ky = (Math.PI / 180) * 6_371_008.8;
    const kx = ky * Math.cos((p0.lat[0] * Math.PI) / 180);
    const v = new THREE.Vector3();
    for (const p of run.manifest.points) {
      frame.position(p.s_m, 0, v);
      const x = (p.lon - p0.lon[0]) * kx;
      const z = -(p.lat - p0.lat[0]) * ky;
      expect(Math.hypot(v.x - x, v.z - z)).toBeLessThan(2);
      expect(frame.project(x, z).s).toBeCloseTo(p.s_m, 0);
    }
  });

  it('follows the DMR 5G profile (rise of the climb)', () => {
    expect(frame.altitude(2010) - frame.altitude(690)).toBeCloseTo(49.9, 0);
  });
});

describe('vehicles', () => {
  it('draws exported positions at frame times and interpolates in between', () => {
    const sampler = new VehicleSampler(run, layout, baysOf(run.manifest, layout));
    const F = run.frames;
    const k = Math.floor(F.count / 2); // middle of the sample window
    const t = F.t0 + k * F.dt;
    const st = sampler.sample(t);
    const exp = new Map<number, number>();
    for (let r = F.offsets[k]; r < F.offsets[k + 1]; r++) exp.set(F.id[r], F.s[r]);
    let matched = 0;
    for (let i = 0; i < st.count; i++) {
      if (st.inBay[i]) continue;
      expect(exp.get(st.id[i])).toBeCloseTo(st.s[i], 3);
      matched++;
    }
    expect(matched).toBe(exp.size);
    const mid = sampler.sample(t + 0.5);
    const next = new Map<number, number>();
    for (let r = F.offsets[k + 1]; r < F.offsets[k + 2]; r++) next.set(F.id[r], F.s[r]);
    for (let i = 0; i < mid.count; i++) {
      const a = exp.get(mid.id[i]);
      const b = next.get(mid.id[i]);
      if (a === undefined || b === undefined) continue;
      expect(mid.s[i]).toBeGreaterThanOrEqual(Math.min(a, b) - 1e-3);
      expect(mid.s[i]).toBeLessThanOrEqual(Math.max(a, b) + 1e-3);
    }
  });

  it('draws a dwelling bus in its bay, once', () => {
    const sampler = new VehicleSampler(run, layout, baysOf(run.manifest, layout));
    const b = run.manifest.bays[0];
    const st = sampler.sample((b.t_in_s + b.t_out_s) / 2);
    const idx = Array.from(st.id.subarray(0, st.count)).flatMap((id, i) =>
      id === b.vehicle_id ? [i] : [],
    );
    expect(idx).toHaveLength(1);
    expect(st.inBay[idx[0]]).toBe(1);
    expect(st.s[idx[0]]).toBeCloseTo(b.front_s_m, 3);
    expect(st.lateral[idx[0]]).toBeGreaterThan(layout.right(b.front_s_m));
  });
});
