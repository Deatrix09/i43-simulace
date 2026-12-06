import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { easeInOutCubic, flightPose } from '../camera/controls';
import { buildingShape, orientedBox, ringArea, type MapData } from './buildings';
import { RoadFrame } from './road';
import type { Manifest } from '../data/types';

const manifest = JSON.parse(
  readFileSync(resolve(__dirname, '../../public/runs/sample_S0/manifest.json'), 'utf8'),
) as Manifest;
const frame = RoadFrame.fromManifest(manifest);

describe('buildings', () => {
  it('projects lat/lon like the road axis', () => {
    const a = manifest.axis!;
    const v = new THREE.Vector3();
    for (const i of [0, Math.floor(a.s_m.length / 2), a.s_m.length - 1]) {
      const [x, z] = frame.fromLatLon(a.lat[i], a.lon[i]);
      frame.position(a.s_m[i], 0, v);
      expect(Math.hypot(x - v.x, z - v.z)).toBeLessThan(1.5);
    }
  });

  it('finds the long side of a rotated rectangle', () => {
    const th = 0.6;
    const pt = (a: number, b: number): [number, number] => [
      10 + a * Math.cos(th) - b * Math.sin(th),
      5 + a * Math.sin(th) + b * Math.cos(th),
    ];
    const ring = [pt(-6, -4), pt(6, -4), pt(6, 4), pt(-6, 4)];
    const box = orientedBox(ring);
    expect(box.halfLong).toBeCloseTo(6, 6);
    expect(box.halfShort).toBeCloseTo(4, 6);
    expect(Math.abs(box.ux * Math.cos(th) + box.uz * Math.sin(th))).toBeCloseTo(1, 6);
    expect(box.fill).toBeCloseTo(1, 6);
    expect(Math.abs(ringArea(ring))).toBeCloseTo(96, 6);
  });

  it('chooses heights and roofs by kind, levels and size', () => {
    const house = buildingShape({ id: 'w1', kind: 'house', levels: null, height: null }, 120);
    expect(house.roof).toBe('gable');
    expect(house.wall).toBeCloseTo(3.4);
    expect(buildingShape({ id: 'w2', kind: 'garage', levels: null, height: null }, 20).roof).toBe(
      'flat',
    );
    expect(
      buildingShape({ id: 'w3', kind: 'house', levels: 2, height: null }, 120).wall,
    ).toBeCloseTo(6.3);
    // unspecified "yes": a shed when small, a house when large
    expect(buildingShape({ id: 'w4', kind: 'yes', levels: null, height: null }, 20).wall).toBe(2.5);
    expect(buildingShape({ id: 'w5', kind: 'yes', levels: null, height: null }, 150).roof).toBe(
      'gable',
    );
  });

  it('ships the OSM buildings of both villages with attribution', () => {
    const data = JSON.parse(
      readFileSync(resolve(__dirname, '../../public/map/buildings.json'), 'utf8'),
    ) as MapData;
    expect(data.attribution).toMatch(/OpenStreetMap/);
    expect(data.buildings.length).toBeGreaterThan(300);
    // Lažany before the climbing lane, Lipůvka after its end
    expect(data.buildings.some((b) => b.s_m < 1200)).toBe(true);
    expect(data.buildings.some((b) => b.s_m > 2000)).toBe(true);
  });
});

describe('camera flight', () => {
  const f = {
    fromPos: new THREE.Vector3(0, 100, -200),
    fromTarget: new THREE.Vector3(0, 0, 0),
    toPos: new THREE.Vector3(1000, 40, -60),
    toTarget: new THREE.Vector3(1000, 0, 0),
    t0: 0,
    duration: 1000,
    lift: 300,
  };

  it('starts and lands exactly on the two views, eased', () => {
    const pos = new THREE.Vector3();
    const target = new THREE.Vector3();
    flightPose(f, 0, pos, target);
    expect(pos.distanceTo(f.fromPos)).toBeLessThan(1e-6);
    expect(target.distanceTo(f.fromTarget)).toBeLessThan(1e-6);
    flightPose(f, 1, pos, target);
    expect(pos.distanceTo(f.toPos)).toBeLessThan(1e-6);
    expect(target.distanceTo(f.toTarget)).toBeLessThan(1e-6);
    expect(easeInOutCubic(0.5)).toBeCloseTo(0.5);
    expect(easeInOutCubic(0.1)).toBeLessThan(0.1); // slow start
  });

  it('rises above the straight line in the middle of a long move', () => {
    const pos = new THREE.Vector3();
    const target = new THREE.Vector3();
    flightPose(f, 0.5, pos, target);
    expect(pos.y).toBeGreaterThan((f.fromPos.y + f.toPos.y) / 2 + 200);
  });
});
