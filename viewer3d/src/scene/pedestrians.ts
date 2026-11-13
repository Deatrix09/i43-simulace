import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import type { CrossingInfo, PedestrianRow } from '../data/types';
import type { RoadFrame, RoadLayout } from './road';

/**
 * Pedestrians from manifest.pedestrians: every group waits at the kerb from its arrival,
 * then walks across between t_start and t_end (export times). One person = one instance
 * (body + head). Body colour by source: on foot (white), from the bus (bus green), from
 * the parking lot (car blue) – the same colours as the vehicles they belong to.
 */

export const PED_COLORS = [0xf3f2ee, 0x1fa34a, 0x3987e5];
export const PED_LABELS = ['pěšky', 'z autobusu', 'z parkoviště'];

const MAX_PEOPLE = 400;
const LOOKBACK_S = 1800; // longest plausible wait at a crossing

function person(): THREE.BufferGeometry {
  const body = new THREE.CylinderGeometry(0.22, 0.26, 1.25, 8);
  body.translate(0, 0.62, 0);
  const head = new THREE.SphereGeometry(0.17, 10, 8);
  head.translate(0, 1.45, 0);
  const paint = (g: THREE.BufferGeometry, c: number) => {
    const n = g.getAttribute('position').count;
    g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(n * 3).fill(c), 3));
  };
  paint(body, 1);
  paint(head, 0.62); // darker head reads as a face at any body colour
  const g = mergeGeometries([body.toNonIndexed(), head.toNonIndexed()], false)!;
  g.computeVertexNormals();
  return g;
}

export class PedestrianLayer {
  readonly mesh: THREE.InstancedMesh;
  private readonly rows: PedestrianRow[];
  private readonly arrive: Float64Array;
  private readonly colors: THREE.Color[];
  private readonly m = new THREE.Matrix4();
  private readonly q = new THREE.Quaternion();
  private readonly p = new THREE.Vector3();
  private readonly t = new THREE.Vector3();
  private readonly up = new THREE.Vector3(0, 1, 0);
  private readonly one = new THREE.Vector3(1, 1, 1);
  /** People on the road / waiting in the last update. */
  crossingNow = 0;
  waitingNow = 0;
  private readonly queued = new Int32Array(64); // crossing·side → groups already waiting

  constructor(
    rows: PedestrianRow[],
    private readonly crossings: CrossingInfo[],
    private readonly frame: RoadFrame,
    private readonly layout: RoadLayout,
  ) {
    this.rows = [...rows].sort((a, b) => a[1] - b[1]);
    this.arrive = Float64Array.from(this.rows.map((r) => r[1]));
    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.7 });
    this.mesh = new THREE.InstancedMesh(person(), mat, MAX_PEOPLE);
    this.mesh.name = 'pedestrians';
    this.mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.mesh.frustumCulled = false;
    this.mesh.count = 0;
    this.colors = PED_COLORS.map((c) => new THREE.Color(c));
    this.mesh.setColorAt(0, this.colors[0]);
  }

  private lowerBound(x: number): number {
    let lo = 0;
    let hi = this.arrive.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.arrive[mid] < x) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  update(time: number): void {
    let n = 0;
    this.crossingNow = 0;
    this.waitingNow = 0;
    const from = this.lowerBound(time - LOOKBACK_S);
    const to = this.lowerBound(time + 1e-6);
    const queued = this.queued;
    queued.fill(0);
    for (let k = from; k < to && n < MAX_PEOPLE; k++) {
      const [ci, , tStart, tEnd, size, dir, source] = this.rows[k];
      if (time >= tEnd) continue;
      const c = this.crossings[ci];
      if (!c) continue;
      const s0 = c.s_m;
      const startLat = dir > 0 ? this.layout.right(s0) + 1.1 : this.layout.left(s0) - 1.1;
      const endLat = dir > 0 ? this.layout.left(s0) - 1.1 : this.layout.right(s0) + 1.1;
      let lat: number;
      let ds = 0;
      const walking = time >= tStart;
      if (walking && c.kind === 'underpass') {
        // to the portal on our side, under the road (hidden), out on the far side
        const pr = (time - tStart) / Math.max(0.1, tEnd - tStart);
        this.crossingNow += size;
        if (pr > 0.3 && pr < 0.7) continue;
        // along the kerb line of the portal (edge + 3.2 m) to / from its open end (s ± 2.2 m)
        const near = pr <= 0.3;
        const side = near ? startLat : endLat;
        lat = side + Math.sign(side) * 2.1;
        ds = near ? 2.4 + 6 * (1 - pr / 0.3) : -(2.4 + 6 * ((pr - 0.7) / 0.3));
      } else if (walking) {
        const pr = Math.min(1, (time - tStart) / Math.max(0.1, tEnd - tStart));
        lat = startLat + (endLat - startLat) * pr;
        this.crossingNow += size;
      } else {
        const key = Math.min(63, ci * 2 + (dir > 0 ? 1 : 0));
        const slot = queued[key]++;
        lat = startLat + Math.sign(startLat - endLat) * 0.7 * (slot % 3);
        ds = 1.6 * Math.floor(slot / 3);
        this.waitingNow += size;
      }
      // walking direction (for the facing of the figures)
      this.frame.position(s0, endLat, this.t, 0);
      this.frame.position(s0, startLat, this.p, 0);
      this.t.sub(this.p).setY(0).normalize();
      this.q.setFromAxisAngle(this.up, Math.atan2(this.t.x, this.t.z));
      for (let mbr = 0; mbr < size && n < MAX_PEOPLE; mbr++) {
        const along = (mbr - (size - 1) / 2) * 0.65 + ds + (walking ? 0 : -0.8);
        this.frame.position(s0 + along, lat, this.p, 0.12);
        this.m.compose(this.p, this.q, this.one);
        this.mesh.setMatrixAt(n, this.m);
        this.mesh.setColorAt(n, this.colors[source] ?? this.colors[0]);
        n++;
      }
    }
    this.mesh.count = n;
    this.mesh.instanceMatrix.needsUpdate = true;
    if (this.mesh.instanceColor) this.mesh.instanceColor.needsUpdate = true;
  }
}
