import * as THREE from 'three';
import type { RunData } from '../data/types';
import { BayTimeline } from '../playback/events';
import type { Bay, RoadFrame, RoadLayout } from './road';
import { vehicleGeometry } from './vehicleShapes';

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
  /** Heading relative to the road direction, + = turning left [rad]. */
  yaw: Float32Array;
}

/** Non-clickable cars (queued at accesses, parked): position and heading. */
export interface Decor {
  count: number;
  s: Float32Array;
  lateral: Float32Array;
  yaw: Float32Array;
}

const TURN_ANIM_S = 4;
/** Most decoration cars (queues + parked). */
export const DECOR_MAX = 160;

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
  /** vehicle id → time it turns off (from manifest.turns) */
  private readonly turnSoon: Map<number, number>;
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
      yaw: new Float32Array(cap),
    };
    this.bays = new BayTimeline(run.manifest.bays);
    this.bayLateral = new Map();
    for (const b of run.manifest.bays) {
      const bay = bays.find((x) => Math.abs(x.stopS - b.stop_s_m) < 1);
      this.bayLateral.set(b.stop_s_m, bay ? bay.lateral : layout.right(b.front_s_m) + 1.5);
    }
    this.busKind = run.manifest.vehicle_types.find((t) => t.name === 'autobus')?.code ?? 5;
    this.turnSoon = new Map((run.manifest.turns ?? []).map(([vid, tt]) => [vid, tt]));
  }

  get capacity(): number {
    return this.out.id.length;
  }

  private push(
    id: number,
    s: number,
    lat: number,
    v: number,
    kind: number,
    bay: number,
    yaw = 0,
  ): void {
    const o = this.out;
    if (o.count >= o.id.length) return;
    const i = o.count++;
    o.id[i] = id;
    o.s[i] = s;
    o.lateral[i] = lat;
    o.v[i] = v;
    o.kind[i] = kind;
    o.inBay[i] = bay;
    o.yaw[i] = yaw;
    this.drawn[id] = this.pass;
  }

  /** Vehicles that turned into an access: drive off along the access for a few seconds. */
  private drawTurns(t: number): void {
    const turns = this.run.manifest.turns ?? [];
    const acc = this.run.manifest.accesses ?? [];
    const L = this.layout;
    for (const [vid, tt, ai] of turns) {
      if (tt > t) break;
      if (t >= tt + TURN_ANIM_S || this.drawn[vid] === this.pass) continue;
      const a = acc[ai];
      if (!a) continue;
      const sign = a.side === 'right' ? 1 : -1;
      const p = (t - tt) / TURN_ANIM_S;
      const lane0 = L.laneCentre(a.s_m, 0);
      const edge = sign > 0 ? L.right(a.s_m) : L.left(a.s_m);
      const lat = lane0 + (edge + sign * 14 - lane0) * p;
      const kind = Math.max(0, this.run.vehicles.kind[vid]);
      this.push(
        vid,
        a.s_m + 2.5 * (1 - p),
        lat,
        5,
        kind,
        0,
        (-sign * Math.PI * Math.min(1, p * 1.6)) / 2,
      );
    }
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
        const turning = this.turnSoon.get(id);
        if (turning !== undefined && turning <= tB + F.dt && t >= turning) continue;
        const s = toBay || turning !== undefined ? sA : sA + F.v[r] * alpha * F.dt;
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
    this.drawTurns(t);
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
  souprava: 'kamion s návěsem',
  autobus: 'autobus',
};

/** Sequential single-hue ramp (blue 700 → 250): dark = standing, light = fast. */
export const SPEED_RAMP = [0x0d366b, 0x184f95, 0x256abf, 0x3987e5, 0x6da7ec, 0x86b6ef];
export const SPEED_MAX_MS = 25;

export type ColorMode = 'kind' | 'speed';

/** A drawn vehicle hit by a ray (picking / hover). */
export interface VehicleHit {
  id: number;
  /** Index into the sampler output of this frame. */
  index: number;
}

/**
 * One InstancedMesh per vehicle type (distinct silhouettes). Instances are rebuilt every
 * frame from the sampler output without allocating; a marker floats above the selected
 * vehicle and the hovered one is lightened. Waiting cars on the side road are drawn as
 * extra (non-clickable) car instances on the II/379 stub.
 */
export class VehicleLayer {
  readonly group = new THREE.Group();
  private readonly meshes: THREE.InstancedMesh[] = [];
  /** Per mesh: sampler index of each instance (−1 = decoration, not clickable). */
  private readonly slot: Int32Array[] = [];
  private readonly counts: number[] = [];
  private readonly meshOfKind: number[] = [];
  private readonly kindColor: THREE.Color[] = [];
  private readonly speedLut: THREE.Color[];
  private readonly marker: THREE.Mesh;
  private readonly m = new THREE.Matrix4();
  private readonly p = new THREE.Vector3();
  private readonly f = new THREE.Vector3();
  private readonly l = new THREE.Vector3();
  private readonly u = new THREE.Vector3();
  private readonly c = new THREE.Color();
  private readonly white = new THREE.Color(0xffffff);
  /** World front position of each sampler index from the last update (x, y, z). */
  private pos = new Float32Array(0);
  private ids = new Int32Array(0);
  private n = 0;
  selectedId = -1;
  hoveredId = -1;
  colorMode: ColorMode = 'kind';

  constructor(
    run: RunData,
    private readonly frame: RoadFrame,
    capacity: number,
  ) {
    this.group.name = 'vehicles';
    const mat = new THREE.MeshStandardMaterial({
      vertexColors: true,
      roughness: 0.6,
      metalness: 0.08,
    });
    for (const t of run.manifest.vehicle_types) {
      const extra = t.name === 'auto' ? DECOR_MAX : 0; // queued / parked cars
      const mesh = new THREE.InstancedMesh(
        vehicleGeometry(t.name, t.length_m),
        mat,
        capacity + extra,
      );
      mesh.name = `vehicles:${t.name}`;
      mesh.userData.kind = t.code;
      mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      mesh.frustumCulled = false;
      mesh.count = 0;
      mesh.setColorAt(0, this.white);
      this.meshOfKind[t.code] = this.meshes.length;
      this.meshes.push(mesh);
      this.slot.push(new Int32Array(capacity + extra).fill(-1));
      this.counts.push(0);
      this.kindColor[t.code] = new THREE.Color(KIND_COLORS[t.name] ?? 0x888888);
      this.group.add(mesh);
    }
    const lut: THREE.Color[] = [];
    for (let i = 0; i < 64; i++) {
      const x = (i / 63) * (SPEED_RAMP.length - 1);
      const j = Math.min(SPEED_RAMP.length - 2, Math.floor(x));
      lut.push(new THREE.Color(SPEED_RAMP[j]).lerp(new THREE.Color(SPEED_RAMP[j + 1]), x - j));
    }
    this.speedLut = lut;
    // selection marker: downward pyramid in information-sign blue with a white rim
    const cone = new THREE.ConeGeometry(1.1, 2.2, 4);
    cone.rotateX(Math.PI);
    this.marker = new THREE.Mesh(
      cone,
      new THREE.MeshStandardMaterial({
        color: 0x0a4fa3,
        emissive: 0x0a4fa3,
        emissiveIntensity: 0.6,
      }),
    );
    const rimGeo = new THREE.ConeGeometry(1.3, 2.5, 4);
    rimGeo.rotateX(Math.PI);
    const rim = new THREE.Mesh(
      rimGeo,
      new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.BackSide }),
    );
    this.marker.add(rim);
    this.marker.visible = false;
    this.group.add(this.marker);
  }

  speedColor(v: number): THREE.Color {
    const i = Math.round(Math.min(1, Math.max(0, v / SPEED_MAX_MS)) * 63);
    return this.speedLut[i];
  }

  private place(mi: number, slotIndex: number, color: THREE.Color): void {
    const k = this.counts[mi]++;
    const mesh = this.meshes[mi];
    mesh.setMatrixAt(k, this.m);
    mesh.setColorAt(k, color);
    this.slot[mi][k] = slotIndex;
  }

  /** Matrix from the direction (forward, possibly tilted, turned by yaw) and this.p. */
  private basis(dirX: number, dirY: number, dirZ: number, yaw = 0): void {
    this.f.set(dirX, dirY, dirZ).normalize();
    if (yaw !== 0) {
      // rotate towards the left vector (f.z, 0, −f.x) by yaw
      const c = Math.cos(yaw);
      const sn = Math.sin(yaw);
      const fx = this.f.x;
      const fz = this.f.z;
      this.f.set(fx * c + fz * sn, this.f.y * c, fz * c - fx * sn).normalize();
    }
    this.l.set(this.f.z, 0, -this.f.x).normalize();
    this.u.crossVectors(this.f, this.l).normalize();
    this.m.set(
      this.l.x, this.u.x, this.f.x, this.p.x,
      this.l.y, this.u.y, this.f.y, this.p.y,
      this.l.z, this.u.z, this.f.z, this.p.z,
      0, 0, 0, 1,
    ); // prettier-ignore
  }

  update(st: VehicleStates, kindLength: Float32Array, decor: Decor | null = null, time = 0): void {
    this.counts.fill(0);
    if (this.ids.length < st.id.length) {
      this.pos = new Float32Array(st.id.length * 3);
      this.ids = new Int32Array(st.id.length);
    }
    this.n = st.count;
    let selected = -1;
    for (let i = 0; i < st.count; i++) {
      const kind = st.kind[i];
      const mi = this.meshOfKind[kind];
      if (mi === undefined) continue;
      const s = st.s[i];
      this.frame.position(s, st.lateral[i], this.p, 0.06);
      this.frame.direction(s - kindLength[kind] / 2, this.f);
      this.basis(this.f.x, this.f.y, this.f.z, st.yaw[i]);
      const id = st.id[i];
      this.ids[i] = id;
      this.pos[i * 3] = this.p.x;
      this.pos[i * 3 + 1] = this.p.y;
      this.pos[i * 3 + 2] = this.p.z;
      const base = this.colorMode === 'kind' ? this.kindColor[kind] : this.speedColor(st.v[i]);
      this.c.copy(base);
      if (id === this.hoveredId || id === this.selectedId) this.c.lerp(this.white, 0.45);
      if (id === this.selectedId) selected = i;
      this.place(mi, i, this.c);
    }
    // queued cars at the accesses and parked cars (not clickable)
    const carMesh = this.meshOfKind[0];
    if (decor && carMesh !== undefined) {
      const color = this.colorMode === 'kind' ? this.kindColor[0] : this.speedColor(0);
      for (let k = 0; k < Math.min(decor.count, DECOR_MAX); k++) {
        const s = decor.s[k];
        this.frame.position(s, decor.lateral[k], this.p, 0.06);
        this.frame.tangent(s, this.f);
        this.basis(this.f.x, 0, this.f.z, decor.yaw[k]);
        this.place(carMesh, -1, color);
      }
    }
    this.meshes.forEach((mesh, mi) => {
      mesh.count = this.counts[mi];
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    });
    this.marker.visible = selected >= 0;
    if (selected >= 0) {
      const h = kindLength[st.kind[selected]] > 9 ? 6.2 : 4.6;
      this.marker.position.set(
        this.pos[selected * 3],
        this.pos[selected * 3 + 1] + h + Math.sin(time * 3) * 0.25,
        this.pos[selected * 3 + 2],
      );
      this.marker.rotation.y = time * 1.5;
    }
  }

  /** Front position of vehicle `id` from the last update, or null if it is not drawn. */
  frontOf(id: number, out: THREE.Vector3): THREE.Vector3 | null {
    const i = this.indexOf(id);
    return i < 0 ? null : out.set(this.pos[i * 3], this.pos[i * 3 + 1], this.pos[i * 3 + 2]);
  }

  /** Sampler index of `id` in the last update (−1 if not drawn). */
  indexOf(id: number): number {
    for (let i = 0; i < this.n; i++) if (this.ids[i] === id) return i;
    return -1;
  }

  /** Nearest clickable vehicle under the ray. */
  pick(ray: THREE.Raycaster): VehicleHit | null {
    let best: VehicleHit | null = null;
    let bestD = Infinity;
    this.meshes.forEach((mesh, mi) => {
      if (mesh.count === 0) return;
      mesh.computeBoundingSphere();
      for (const hit of ray.intersectObject(mesh, false)) {
        if (hit.instanceId === undefined || hit.distance >= bestD) continue;
        const index = this.slot[mi][hit.instanceId];
        if (index < 0) continue;
        bestD = hit.distance;
        best = { id: this.ids[index], index };
      }
    });
    return best;
  }

  /** All drawn vehicles with their world front position (verification against the export). */
  drawn(): { id: number; x: number; z: number; index: number }[] {
    const out = [];
    for (let i = 0; i < this.n; i++) {
      out.push({ id: this.ids[i], x: this.pos[i * 3], z: this.pos[i * 3 + 2], index: i });
    }
    return out;
  }
}
