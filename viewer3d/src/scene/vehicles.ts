import * as THREE from 'three';
import type { RunData } from '../data/types';
import { BayTimeline } from '../playback/events';
import type { Bay, RoadFrame, RoadLayout } from './road';

/**
 * Vehicles: VehicleSampler computes the state of every vehicle at any time t (pure, no
 * allocation per call); VehicleLayer draws it with one InstancedMesh.
 *
 * Interpolation between recorded ticks k and k+1:
 *  - vehicle in both ticks: s, speed and lateral position (lane change) are interpolated;
 *  - only in tick k (leaves the road or drives into a bay): moves on with its speed, or stays
 *    put if it enters a bay – it is never pulled towards a position it does not have;
 *  - only in tick k+1 (enters at s = 0 / from a side road / leaves a bay): drawn at its first
 *    position (backed off along its speed), never interpolated from somewhere else;
 *  - buses dwelling in a bay are not in the frames: drawn in the bay from manifest.bays.
 */

export interface VehicleStates {
  count: number;
  id: Int32Array;
  /** Stationing of the vehicle front [m]. */
  s: Float32Array;
  lateral: Float32Array;
  v: Float32Array;
  kind: Uint8Array;
  inBay: Uint8Array;
}

export class VehicleSampler {
  readonly out: VehicleStates;
  readonly bays: BayTimeline;
  private readonly markA: Int32Array;
  private readonly markB: Int32Array;
  private readonly drawn: Int32Array;
  private readonly rowB: Int32Array;
  private readonly bayLateral: Map<number, number>;
  private readonly busKind: number;
  private pass = 0;
  /** Performance test only (?stress=N): pad the drawn vehicles with copies up to N. */
  stressTarget = 0;

  constructor(
    private readonly run: RunData,
    private readonly layout: RoadLayout,
    bays: Bay[],
  ) {
    const n = run.vehicles.maxId + 1;
    this.markA = new Int32Array(n);
    this.markB = new Int32Array(n);
    this.drawn = new Int32Array(n);
    this.rowB = new Int32Array(n);
    const cap = Math.max(run.frames.maxRows * 2 + 16, 1024);
    this.out = {
      count: 0,
      id: new Int32Array(cap),
      s: new Float32Array(cap),
      lateral: new Float32Array(cap),
      v: new Float32Array(cap),
      kind: new Uint8Array(cap),
      inBay: new Uint8Array(cap),
    };
    this.bays = new BayTimeline(run.manifest.bays);
    this.bayLateral = new Map();
    for (const b of run.manifest.bays) {
      const bay = bays.find((x) => Math.abs(x.stopS - b.stop_s_m) < 1);
      this.bayLateral.set(b.stop_s_m, bay ? bay.lateral : layout.right(b.front_s_m) + 1.5);
    }
    this.busKind = run.manifest.vehicle_types.find((t) => t.name === 'autobus')?.code ?? 5;
  }

  get capacity(): number {
    return this.out.id.length;
  }

  private push(id: number, s: number, lat: number, v: number, kind: number, bay: number): void {
    const o = this.out;
    if (o.count >= o.id.length) return;
    const i = o.count++;
    o.id[i] = id;
    o.s[i] = s;
    o.lateral[i] = lat;
    o.v[i] = v;
    o.kind[i] = kind;
    o.inBay[i] = bay;
    this.drawn[id] = this.pass;
  }

  sample(t: number): VehicleStates {
    const F = this.run.frames;
    const L = this.layout;
    const o = this.out;
    o.count = 0;
    if (F.count === 0) return o;
    this.pass++;
    const pass = this.pass;
    let x = (t - F.t0) / F.dt;
    x = Math.min(F.count - 1, Math.max(0, x));
    let k = Math.floor(x);
    if (k >= F.count - 1) k = Math.max(0, F.count - 2);
    const single = F.count === 1;
    const alpha = single ? 0 : x - k;
    const tA = F.t0 + k * F.dt;
    const tB = tA + F.dt;
    const a0 = F.offsets[k];
    const a1 = F.offsets[k + 1];
    const b0 = single ? a0 : F.offsets[k + 1];
    const b1 = single ? a1 : F.offsets[k + 2];
    for (let r = b0; r < b1; r++) {
      this.markB[F.id[r]] = pass;
      this.rowB[F.id[r]] = r;
    }
    for (let r = a0; r < a1; r++) this.markA[F.id[r]] = pass;

    for (let r = a0; r < a1; r++) {
      const id = F.id[r];
      const sA = F.s[r];
      if (this.markB[id] === pass) {
        const rb = this.rowB[id];
        const s = sA + (F.s[rb] - sA) * alpha;
        const latA = L.laneCentre(s, F.lane[r]);
        const latB = L.laneCentre(s, F.lane[rb]);
        const v = F.v[r] + (F.v[rb] - F.v[r]) * alpha;
        this.push(id, s, latA + (latB - latA) * alpha, v, F.kind[r], 0);
      } else {
        const toBay = this.bays.entersBetween(id, tA - F.dt, tB + F.dt);
        const s = toBay ? sA : sA + F.v[r] * alpha * F.dt;
        this.push(id, s, L.laneCentre(s, F.lane[r]), F.v[r], F.kind[r], 0);
      }
    }
    if (!single) {
      for (let r = b0; r < b1; r++) {
        const id = F.id[r];
        if (this.markA[id] === pass) continue;
        const sB = F.s[r];
        const fromBay = this.bays.leavesBetween(id, tA - F.dt, tB + F.dt);
        const s = fromBay ? sB : sB - F.v[r] * (1 - alpha) * F.dt;
        this.push(id, s, L.laneCentre(s, F.lane[r]), F.v[r], F.kind[r], 0);
      }
    }
    this.bays.forEachActive(t, (b) => {
      if (b.vehicle_id < 0 || this.drawn[b.vehicle_id] === pass) return;
      const lat = this.bayLateral.get(b.stop_s_m) ?? L.right(b.front_s_m) + 1.5;
      this.push(b.vehicle_id, b.front_s_m, lat, 0, this.busKind, 1);
    });
    if (this.stressTarget > o.count && o.count > 0) {
      const n = o.count;
      const len = this.run.manifest.run.road_length_m;
      for (let j = 0; o.count < Math.min(this.stressTarget, o.id.length); j++) {
        const i = j % n;
        const s = (o.s[i] + 37 * (1 + Math.floor(j / n))) % len;
        const lane = L.lanesAt(s) > 1 && j % 2 ? 1 : 0;
        this.push(o.id[i], s, L.laneCentre(s, lane), o.v[i], o.kind[i], 0);
      }
    }
    return o;
  }
}

/** Categorical colours by vehicle type, fixed order (dataviz reference palette, slots 1–6). */
export const KIND_COLORS: Record<string, number> = {
  auto: 0x2a78d6,
  dodavka: 0xeb6834,
  lehke_nakladni: 0x1baf7a,
  nakladni_solo: 0xeda100,
  souprava: 0xe87ba4,
  autobus: 0x008300,
};

export const KIND_LABELS: Record<string, string> = {
  auto: 'osobní auto',
  dodavka: 'dodávka',
  lehke_nakladni: 'lehké nákladní',
  nakladni_solo: 'nákladní sólo',
  souprava: 'souprava',
  autobus: 'autobus',
};

/** Visual width / height [m] per type (not in the data; lengths are from the data). */
const KIND_SHAPE: Record<string, [number, number]> = {
  auto: [1.8, 1.5],
  dodavka: [2.0, 2.3],
  lehke_nakladni: [2.3, 2.9],
  nakladni_solo: [2.5, 3.4],
  souprava: [2.55, 3.8],
  autobus: [2.55, 3.1],
};

/** Sequential single-hue ramp (blue 700 → 250): dark = standing, light = fast. */
export const SPEED_RAMP = [0x0d366b, 0x184f95, 0x256abf, 0x3987e5, 0x6da7ec, 0x86b6ef];
export const SPEED_MAX_MS = 25;

export type ColorMode = 'kind' | 'speed';

export class VehicleLayer {
  readonly mesh: THREE.InstancedMesh;
  /** Vehicle id drawn by each instance (for picking). */
  readonly instanceId: Int32Array;
  private readonly dims: Float32Array; // per kind code: width, height, length
  private readonly kindColor: THREE.Color[];
  private readonly speedLut: THREE.Color[];
  private readonly m = new THREE.Matrix4();
  private readonly p = new THREE.Vector3();
  private readonly f = new THREE.Vector3();
  private readonly l = new THREE.Vector3();
  private readonly u = new THREE.Vector3();
  private readonly white = new THREE.Color(0xffffff);
  selectedId = -1;
  colorMode: ColorMode = 'kind';

  constructor(
    run: RunData,
    private readonly frame: RoadFrame,
    capacity: number,
  ) {
    const geo = new THREE.BoxGeometry(1, 1, 1);
    geo.translate(0, 0.5, -0.5); // origin = front-bottom-centre, body extends backwards (−z)
    const mat = new THREE.MeshStandardMaterial({ roughness: 0.55, metalness: 0.05 });
    this.mesh = new THREE.InstancedMesh(geo, mat, capacity);
    this.mesh.name = 'vehicles';
    this.mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.mesh.frustumCulled = false;
    this.mesh.count = 0;
    this.instanceId = new Int32Array(capacity).fill(-1);
    const types = run.manifest.vehicle_types;
    const maxCode = Math.max(...types.map((t) => t.code));
    this.dims = new Float32Array((maxCode + 1) * 3);
    this.kindColor = [];
    for (const t of types) {
      const [w, h] = KIND_SHAPE[t.name] ?? [2, 2];
      this.dims.set([w, h, t.length_m], t.code * 3);
      this.kindColor[t.code] = new THREE.Color(KIND_COLORS[t.name] ?? 0x888888);
    }
    const lut: THREE.Color[] = [];
    const n = 64;
    for (let i = 0; i < n; i++) {
      const x = (i / (n - 1)) * (SPEED_RAMP.length - 1);
      const j = Math.min(SPEED_RAMP.length - 2, Math.floor(x));
      lut.push(new THREE.Color(SPEED_RAMP[j]).lerp(new THREE.Color(SPEED_RAMP[j + 1]), x - j));
    }
    this.speedLut = lut;
    this.mesh.setColorAt(0, this.white); // allocate instanceColor
  }

  speedColor(v: number): THREE.Color {
    const i = Math.round(Math.min(1, Math.max(0, v / SPEED_MAX_MS)) * (this.speedLut.length - 1));
    return this.speedLut[i];
  }

  update(st: VehicleStates): void {
    const n = Math.min(st.count, this.instanceId.length);
    for (let i = 0; i < n; i++) {
      const kind = st.kind[i];
      const w = this.dims[kind * 3];
      const h = this.dims[kind * 3 + 1];
      const len = this.dims[kind * 3 + 2];
      const s = st.s[i];
      this.frame.position(s, st.lateral[i], this.p, 0.06);
      this.frame.direction(s - len / 2, this.f);
      this.l.set(this.f.z, 0, -this.f.x).normalize(); // left of the driving direction
      this.u.crossVectors(this.f, this.l).normalize();
      // columns: local x → left·w, y → up·h, z → forward·len (left, up, forward is right-handed)
      this.m.set(
        this.l.x * w, this.u.x * h, this.f.x * len, this.p.x,
        this.l.y * w, this.u.y * h, this.f.y * len, this.p.y,
        this.l.z * w, this.u.z * h, this.f.z * len, this.p.z,
        0, 0, 0, 1,
      ); // prettier-ignore
      this.mesh.setMatrixAt(i, this.m);
      const id = st.id[i];
      this.instanceId[i] = id;
      const c =
        id === this.selectedId
          ? this.white
          : this.colorMode === 'kind'
            ? this.kindColor[kind]
            : this.speedColor(st.v[i]);
      this.mesh.setColorAt(i, c);
    }
    this.mesh.count = n;
    this.mesh.instanceMatrix.needsUpdate = true;
    if (this.mesh.instanceColor) this.mesh.instanceColor.needsUpdate = true;
  }

  /** World position of the front of instance `i` (as last drawn). */
  instanceFront(i: number, out: THREE.Vector3): THREE.Vector3 {
    this.mesh.getMatrixAt(i, this.m);
    return out.setFromMatrixPosition(this.m);
  }

  indexOf(id: number): number {
    for (let i = 0; i < this.mesh.count; i++) if (this.instanceId[i] === id) return i;
    return -1;
  }
}
