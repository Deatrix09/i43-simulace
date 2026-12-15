import * as THREE from 'three';
import type { AccessInfo, AxisInfo, Manifest } from '../data/types';

/**
 * Geometrie silnice.
 *
 * RoadFrame mapuje staničení s [m] na světové souřadnice: x = východ, z = −sever (oboje v metrech od
 * P0), y = výška nad nejnižším bodem osy × převýšení. 1 světová jednotka = 1 m.
 * Osa vychází z OSM (data/raw/osa_i43.json → manifest.axis), výšky z DMR 5G.
 * Bez osy se použije 18 bodů z usek.json (hrubá lomená čára).
 *
 * RoadLayout udává příčné posuny (kladný = vpravo od směru jízdy na Brno).
 * Šířky pruhů jsou vizuální předpoklad (nejsou v datech); staničení změn počtu pruhů pochází z dat.
 */

const EARTH_R = 6_371_008.8;
/** Vizuální šířka jízdního pruhu [m] – není v datech, slouží pouze k vykreslení. */
export const LANE_W = 3.5;
/** Vizuální klín před P2, kde se otevírá stoupací pruh [m]. */
export const OPEN_TAPER_M = 20;

/** Přechod 0 → 1 s nulovým sklonem na obou koncích. */
export function smoothstep(t: number): number {
  const x = Math.min(1, Math.max(0, t));
  return x * x * (3 - 2 * x);
}

export interface AxisSamples {
  s: number[];
  lat: number[];
  lon: number[];
  z: number[];
}

export function axisFromManifest(m: Manifest): { axis: AxisSamples; fromOsm: boolean } {
  const a: AxisInfo | null = m.axis;
  if (a && a.s_m.length > 1)
    return { axis: { s: a.s_m, lat: a.lat, lon: a.lon, z: a.z_m }, fromOsm: true };
  const pts = [...m.points].sort((p, q) => p.s_m - q.s_m);
  return {
    axis: {
      s: pts.map((p) => p.s_m),
      lat: pts.map((p) => p.lat),
      lon: pts.map((p) => p.lon),
      z: pts.map((p) => p.z_m),
    },
    fromOsm: false,
  };
}

export class RoadFrame {
  readonly length: number;
  readonly zRef: number;
  private readonly n: number;
  private readonly px: Float64Array;
  private readonly pz: Float64Array;
  private readonly h: Float64Array;
  private readonly tx: Float64Array;
  private readonly tz: Float64Array;
  exaggeration: number;
  private readonly lat0: number;
  private readonly lon0: number;
  private readonly kx: number;
  private readonly ky: number;

  /** Vzorkování po 1 m; výšky vyhlazeny 11m klouzavým průměrem (šum DMR). */
  constructor(axis: AxisSamples, length: number, exaggeration = 1) {
    this.length = length;
    this.exaggeration = exaggeration;
    this.n = Math.ceil(length) + 1;
    const lat0 = axis.lat[0];
    const lon0 = axis.lon[0];
    const ky = (Math.PI / 180) * EARTH_R;
    const kx = ky * Math.cos((lat0 * Math.PI) / 180);
    this.lat0 = lat0;
    this.lon0 = lon0;
    this.kx = kx;
    this.ky = ky;
    this.px = new Float64Array(this.n);
    this.pz = new Float64Array(this.n);
    const raw = new Float64Array(this.n);
    let j = 0;
    for (let i = 0; i < this.n; i++) {
      const s = Math.min(i, length);
      while (j < axis.s.length - 2 && axis.s[j + 1] < s) j++;
      const s0 = axis.s[j];
      const s1 = axis.s[j + 1];
      const f = s1 > s0 ? Math.min(1, Math.max(0, (s - s0) / (s1 - s0))) : 0;
      const lat = axis.lat[j] + f * (axis.lat[j + 1] - axis.lat[j]);
      const lon = axis.lon[j] + f * (axis.lon[j + 1] - axis.lon[j]);
      this.px[i] = (lon - lon0) * kx;
      this.pz[i] = -(lat - lat0) * ky;
      raw[i] = axis.z[j] + f * (axis.z[j + 1] - axis.z[j]);
    }
    this.h = new Float64Array(this.n);
    const W = 5;
    for (let i = 0; i < this.n; i++) {
      let sum = 0;
      let c = 0;
      for (let k = Math.max(0, i - W); k <= Math.min(this.n - 1, i + W); k++) {
        sum += raw[k];
        c++;
      }
      this.h[i] = sum / c;
    }
    let zMin = Infinity;
    for (const z of this.h) zMin = Math.min(zMin, z);
    this.zRef = zMin;
    this.tx = new Float64Array(this.n);
    this.tz = new Float64Array(this.n);
    const D = 4;
    for (let i = 0; i < this.n; i++) {
      const a = Math.max(0, i - D);
      const b = Math.min(this.n - 1, i + D);
      const dx = this.px[b] - this.px[a];
      const dz = this.pz[b] - this.pz[a];
      const len = Math.hypot(dx, dz) || 1;
      this.tx[i] = dx / len;
      this.tz[i] = dz / len;
    }
  }

  static fromManifest(m: Manifest, exaggeration = 1): RoadFrame {
    return new RoadFrame(axisFromManifest(m).axis, m.run.road_length_m, exaggeration);
  }

  private idx(s: number): [number, number] {
    const c = Math.min(this.n - 1.000001, Math.max(0, s));
    const i = Math.floor(c);
    return [i, c - i];
  }

  /** Světové (x, z) bodu ve WGS 84 v projekci osy (mapová data, budovy). */
  fromLatLon(lat: number, lon: number): [number, number] {
    return [(lon - this.lon0) * this.kx, -(lat - this.lat0) * this.ky];
  }

  /** Výška povrchu vozovky [m nad zRef] ve staničení s (bez převýšení). */
  height(s: number): number {
    const [i, f] = this.idx(s);
    return this.h[i] + f * (this.h[i + 1] - this.h[i]) - this.zRef;
  }

  /** Nadmořská výška terénu [m] ve staničení s (pro zobrazení). */
  altitude(s: number): number {
    return this.height(s) + this.zRef;
  }

  /** Světová pozice staničení s s příčným posunem (vpravo = +) a výškou nad vozovkou. */
  position(s: number, lateral: number, out: THREE.Vector3, above = 0): THREE.Vector3 {
    const [i, f] = this.idx(s);
    const tx = this.tx[i] + f * (this.tx[i + 1] - this.tx[i]);
    const tz = this.tz[i] + f * (this.tz[i + 1] - this.tz[i]);
    let x = this.px[i] + f * (this.px[i + 1] - this.px[i]);
    let z = this.pz[i] + f * (this.pz[i + 1] - this.pz[i]);
    // beyond the model ends: extend straight along the end tangent
    if (s < 0 || s > this.length) {
      const ds = s < 0 ? s : s - this.length;
      x += tx * ds;
      z += tz * ds;
    }
    const len = Math.hypot(tx, tz) || 1;
    // right vector = tangent × up = (−tz, 0, tx)
    x += (-tz / len) * lateral;
    z += (tx / len) * lateral;
    return out.set(x, this.height(s) * this.exaggeration + above, z);
  }

  /** Jednotkový vodorovný směr jízdy ve staničení s. */
  tangent(s: number, out: THREE.Vector3): THREE.Vector3 {
    const [i, f] = this.idx(s);
    const tx = this.tx[i] + f * (this.tx[i + 1] - this.tx[i]);
    const tz = this.tz[i] + f * (this.tz[i + 1] - this.tz[i]);
    return out.set(tx, 0, tz).normalize();
  }

  /** Jednotkový směr včetně sklonu vozovky (pro naklápění vozidel). */
  direction(s: number, out: THREE.Vector3): THREE.Vector3 {
    this.tangent(s, out);
    const dh = (this.height(s + 2) - this.height(s - 2)) * this.exaggeration;
    return out.set(out.x * 4, dh, out.z * 4).normalize();
  }

  /** Staničení nejbližšího vzorku osy ke světovému bodu (x, z) a jeho příčný posun. */
  project(x: number, z: number): { s: number; lateral: number } {
    let best = Infinity;
    let bi = 0;
    for (let i = 0; i < this.n; i++) {
      const d = (this.px[i] - x) ** 2 + (this.pz[i] - z) ** 2;
      if (d < best) {
        best = d;
        bi = i;
      }
    }
    // refine along the tangent
    const ds = (x - this.px[bi]) * this.tx[bi] + (z - this.pz[bi]) * this.tz[bi];
    const lat = (x - this.px[bi]) * -this.tz[bi] + (z - this.pz[bi]) * this.tx[bi];
    return { s: bi + ds, lateral: lat };
  }
}

/** Pruhy podél úseku: jeden protisměrný pruh, pruh 0 (pravý), pruh 1 (levý stoupací pruh). */
export class RoadLayout {
  readonly p2: number;
  readonly p3: number;
  readonly p4: number;

  constructor(m: Manifest) {
    const two = m.segments.filter((g) => g.lanes >= 2);
    const pt = (kind: string) => m.points.find((p) => p.kind === kind)?.s_m;
    this.p2 =
      pt('lane_start') ?? (two.length ? Math.min(...two.map((g) => g.s_start_m)) : Infinity);
    this.p4 = pt('lane_end') ?? (two.length ? Math.max(...two.map((g) => g.s_end_m)) : Infinity);
    this.p3 = pt('merge_start') ?? this.p4;
  }

  /**
   * Podíl šířky přidaného pravého pruhu: 0 (chybí) … 1 (plný). Otevírá se v úseku OPEN_TAPER_M
   * před P2 a zůstává: pravý pruh pokračuje rovně až do konce úseku, končí naopak levý pruh (P3–P4).
   */
  climbFraction(s: number): number {
    if (s >= this.p2) return 1;
    if (s < this.p2 - OPEN_TAPER_M) return 0;
    return (s - (this.p2 - OPEN_TAPER_M)) / OPEN_TAPER_M;
  }

  /** Průběh koncového klínu levého pruhu: 0 až po P3, 1 od P4 dále. */
  taper(s: number): number {
    if (!(this.p4 > this.p3)) return s >= this.p4 ? 1 : 0;
    return Math.min(1, Math.max(0, (s - this.p3) / (this.p4 - this.p3)));
  }

  /** Počet jízdních pruhů ve směru jízdy použitý simulací ve staničení s. */
  lanesAt(s: number): number {
    return s >= this.p2 && s < this.p4 ? 2 : 1;
  }

  /*
   * Cross-section like the real road (Street View, Lažany → Lipůvka):
   *  - P2: the through lane continues straight as the left lane (1), the climbing lane (0) is
   *    added on the right (IP 20) – the right edge moves out, the centre line stays on the axis.
   *  - P3–P4: the LEFT lane ends (IP 19, OSM merge_to_right). Its left edge runs diagonally
   *    from the centre line to the lane line, so its width falls linearly to 0 at P4; between
   *    the centre line and that edge lies the hatched wedge (V 13). The centre line and the
   *    opposite lane shift smoothly right by LANE_W at the same time.
   *  - The right edge and lane 0 run straight from P2 to the end (no S-bend). After P4 the
   *    single lane is lane 0, the centre line is at LANE_W and the opposite lane at 0…LANE_W.
   */

  /** Posun středové čáry: 0 až po P3, LANE_W od P4 dále; plynulý začátek, na okraji klínu v P4
   * navazuje tečně (t·smoothstep² zůstává pod lineární hranou, takže se klín nikdy nepřevrátí). */
  centreLine(s: number): number {
    const t = this.taper(s);
    return LANE_W * t * smoothstep(t) ** 2;
  }

  /** Vnější okraj protisměrného pruhu. */
  left(s: number): number {
    return this.centreLine(s) - LANE_W;
  }

  right(s: number): number {
    return LANE_W * (1 + this.climbFraction(s));
  }

  /** Čára mezi pruhem 1 a pruhem 0 (a levý okraj pruhu 0 za P4): přímá. */
  laneLine(_s: number): number {
    return LANE_W;
  }

  /** Levý okraj levého pruhu: na středové čáře až po P3, pak šikmo k dělicí čáře pruhů. */
  leftLaneEdge(s: number): number {
    return LANE_W * this.taper(s);
  }

  /** Šířka levého pruhu: LANE_W až po P3, 0 v P4. */
  leftLaneWidth(s: number): number {
    return this.laneLine(s) - this.leftLaneEdge(s);
  }

  laneCentre(s: number, lane: number): number {
    // before P2 lane 0 is the single lane: vehicles stay on it (most go straight on to the
    // left lane); one that enters the right lane slides over as it passes P2. From P2 on the
    // right lane runs straight to the end.
    if (lane === 0) return s < this.p2 ? LANE_W / 2 : 1.5 * LANE_W;
    // the left lane narrows in P3–P4: a vehicle still in it there is nosing into lane 0
    return (this.leftLaneEdge(s) + this.laneLine(s)) / 2;
  }
}

/** Pás mezi dvěma funkcemi příčného posunu, vzorkovaný podél s. */
export function ribbon(
  frame: RoadFrame,
  s0: number,
  s1: number,
  step: number,
  latA: (s: number) => number,
  latB: (s: number) => number,
  above: number,
): THREE.BufferGeometry {
  const n = Math.max(2, Math.ceil((s1 - s0) / step) + 1);
  const pos = new Float32Array(n * 2 * 3);
  const v = new THREE.Vector3();
  const idx: number[] = [];
  for (let i = 0; i < n; i++) {
    const s = Math.min(s1, s0 + i * step);
    frame.position(s, latA(s), v, above).toArray(pos, i * 6);
    frame.position(s, latB(s), v, above).toArray(pos, i * 6 + 3);
    if (i < n - 1) {
      const a = i * 2;
      idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** Mnoho krátkých čtyřúhelníků (přerušované čáry, pruhy přechodu) sloučených do jedné geometrie. */
class QuadBatch {
  private pos: number[] = [];
  private idx: number[] = [];
  private v = new THREE.Vector3();

  constructor(private frame: RoadFrame) {}

  /** Čtyřúhelník od s0 do s1 mezi dvěma příčnými posuny. */
  add(s0: number, s1: number, l0: number, l1: number, above: number): void {
    if (l0 > l1) [l0, l1] = [l1, l0]; // keep the winding (normal up) for either side
    const base = this.pos.length / 3;
    for (const [s, l] of [
      [s0, l0],
      [s0, l1],
      [s1, l0],
      [s1, l1],
    ]) {
      this.frame.position(s, l, this.v, above);
      this.pos.push(this.v.x, this.v.y, this.v.z);
    }
    this.idx.push(base, base + 1, base + 2, base + 1, base + 3, base + 2);
  }

  /** Konvexní mnohoúhelník bodů (s, příčný posun) (vějířová triangulace; oboustranný materiál). */
  poly(points: [number, number][], above: number): void {
    const base = this.pos.length / 3;
    for (const [s, l] of points) {
      this.frame.position(s, l, this.v, above);
      this.pos.push(this.v.x, this.v.y, this.v.z);
    }
    for (let k = 1; k + 1 < points.length; k++) this.idx.push(base, base + k, base + k + 1);
  }

  geometry(): THREE.BufferGeometry {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.pos, 3));
    g.setIndex(this.idx);
    g.computeVertexNormals();
    return g;
  }
}

export interface Bay {
  stopName: string;
  stopS: number;
  /** Předek autobusu stojícího v zálivu. */
  frontS: number;
  /** Příčný posun středu autobusu v zálivu. */
  lateral: number;
}

const BAY_W = 3.0; // visual
const BAY_LEN_EXTRA = 2; // visual margin around the bus
const BAY_TAPER = 12; // visual

export function baysOf(m: Manifest, layout: RoadLayout): Bay[] {
  const cell = m.run.cell_length_m;
  const busLen = m.vehicle_types.find((t) => t.name === 'autobus')?.length_m ?? 12;
  return m.bus_stops
    .filter((b) => b.bay_capacity > 0)
    .map((b) => {
      const frontS = (Math.floor(b.s_m / cell + 1e-9) + 1) * cell;
      return {
        stopName: b.name,
        stopS: b.s_m,
        frontS,
        lateral: layout.right(frontS - busLen / 2) + BAY_W / 2,
      };
    });
}

/** Místo, kde se boční připojení napojuje na silnici (řadí se na něm čekající auta). */
export interface Stub {
  name: string;
  s: number;
  /** Příčný posun okraje vozovky v místě připojení. */
  edge: number;
  /** +1 = vpravo od směru jízdy, −1 = vlevo. */
  sign: number;
}

export interface ParkingLot {
  name: string;
  slots: { s: number; lat: number }[];
  sign: number;
}

export interface RoadMeshes {
  group: THREE.Group;
  bays: Bay[];
  stubs: Stub[];
  lots: ParkingLot[];
}

/**
 * Konec stoupacího pruhu (končí levý pruh): šipky „zařaďte se vpravo“ (V 9b) v levém pruhu
 * před začátkem a na začátku klínu a šrafovaný klín (V 13) v P3–P4 mezi středovou čarou
 * a zužujícím se levým pruhem – plný okraj podél zúžení, šikmé pruhy.
 */
function zipMarkings(frame: RoadFrame, layout: RoadLayout): THREE.BufferGeometry {
  const q = new QuadBatch(frame);
  const above = 0.075;
  // arrow in local (along, across) metres, rotated 18° to the right
  const th = (18 * Math.PI) / 180;
  const rot = (s0: number, l0: number, a: number, b: number): [number, number] => [
    s0 + a * Math.cos(th) - b * Math.sin(th),
    l0 + a * Math.sin(th) + b * Math.cos(th),
  ];
  const zone = layout.p4 - layout.p3;
  if (!Number.isFinite(zone) || zone <= 20) return q.geometry();
  for (const s0 of [layout.p3 - 60, layout.p3 - 20, layout.p3 + 0.15 * zone]) {
    if (s0 < layout.p2 + 10) continue;
    const l0 = layout.laneCentre(s0 + 3, 1) - 0.9; // the arrow is centred in the left lane
    q.poly(
      [rot(s0, l0, 0, -0.18), rot(s0, l0, 4, -0.18), rot(s0, l0, 4, 0.18), rot(s0, l0, 0, 0.18)],
      above,
    );
    q.poly([rot(s0, l0, 4, -0.55), rot(s0, l0, 6, 0), rot(s0, l0, 4, 0.55)], above);
  }
  // solid edge of the wedge along the taper (the centre line is the other side)
  const edge = (s: number) => layout.leftLaneEdge(s);
  for (let s = layout.p3; s < layout.p4; s += 1) {
    const e = Math.min(layout.p4, s + 1);
    q.poly(
      [
        [s, edge(s) - 0.075],
        [e, edge(e) - 0.075],
        [e, edge(e) + 0.075],
        [s, edge(s) + 0.075],
      ],
      above,
    );
  }
  // diagonal stripes inside the wedge, from the centre line forward-right to the taper edge
  const inner = (s: number) => layout.centreLine(s) + 0.2;
  const outer = (s: number) => edge(s) - 0.2;
  for (let s = layout.p3 + 3; s < layout.p4 - 3; s += 3) {
    const d = 1.6; // along-road run of a stripe
    if (outer(s + d) - inner(s) < 0.25) continue;
    q.poly(
      [
        [s, inner(s)],
        [s + 0.45, inner(s + 0.45)],
        [s + d + 0.45, outer(s + d + 0.45)],
        [s + d, outer(s + d)],
      ],
      above,
    );
  }
  return q.geometry();
}

/** Asfalt, vodorovné značení, připojovací úsek, zálivy, přechody a napojení II/379. */
export function buildRoad(m: Manifest, frame: RoadFrame, layout: RoadLayout): RoadMeshes {
  const group = new THREE.Group();
  group.name = 'road';
  const L = m.run.road_length_m;
  const asphalt = new THREE.MeshStandardMaterial({ color: 0x55565a, roughness: 0.95 });
  const white = new THREE.MeshStandardMaterial({
    color: 0xf2f2ee,
    roughness: 0.6,
    side: THREE.DoubleSide, // QuadBatch.poly() does not fix the winding
  });
  const mergeMat = new THREE.MeshStandardMaterial({
    color: 0xeda100,
    roughness: 0.8,
    transparent: true,
    opacity: 0.3,
  });

  const road = ribbon(
    frame,
    0,
    L,
    2,
    (s) => layout.left(s),
    (s) => layout.right(s),
    0.05,
  );
  group.add(new THREE.Mesh(road, asphalt));

  // solid lines: both edges and the centre line (ribbons, so they follow the opening of the
  // climbing lane and the shift of the centre line in P3–P4 smoothly)
  const lines = new QuadBatch(frame);
  const solid = (lat: (s: number) => number) =>
    group.add(
      new THREE.Mesh(
        ribbon(
          frame,
          0,
          L,
          1,
          (s) => lat(s) - 0.075,
          (s) => lat(s) + 0.075,
          0.07,
        ),
        white,
      ),
    );
  solid((s) => layout.left(s) + 0.3);
  solid((s) => layout.right(s) - 0.3);
  solid((s) => layout.centreLine(s));
  // dashed line between lane 1 and lane 0 (3 m dash / 6 m gap)
  for (let s = layout.p2; s < layout.p4 - 3; s += 9) {
    lines.add(s, s + 3, layout.laneLine(s) - 0.075, layout.laneLine(s) + 0.075, 0.07);
  }
  // stop line before the signalised crossing (our lanes)
  const sig = m.signal?.s_m;
  if (sig !== undefined) {
    lines.add(sig - 3.5, sig - 3.0, layout.centreLine(sig), layout.right(sig) - 0.3, 0.07);
  }
  // zebra stripes (crossings with markings; PRECH_NESIG has crossing:markings=no in usek.json)
  const underpasses = new Set(
    (m.crossings ?? []).filter((c) => c.kind === 'underpass').map((c) => c.code),
  );
  for (const p of m.points) {
    if (!['crossing', 'signalized_crossing'].includes(p.kind) || p.code === 'PRECH_NESIG') continue;
    if (underpasses.has(p.code)) continue; // S9: no crossing on the road, people go under it
    for (let l = layout.left(p.s_m) + 0.5; l < layout.right(p.s_m) - 0.5; l += 1.0) {
      lines.add(p.s_m - 2, p.s_m + 2, l, l + 0.5, 0.07);
    }
  }
  group.add(new THREE.Mesh(lines.geometry(), white));

  // merge zone P3–P4: the left lane that ends, highlighted (it narrows to 0 at P4)
  const merge = ribbon(
    frame,
    layout.p3,
    layout.p4,
    1,
    (s) => Math.min(layout.leftLaneEdge(s) + 0.1, layout.laneLine(s)),
    (s) => Math.max(layout.leftLaneEdge(s) + 0.1, layout.laneLine(s) - 0.1),
    0.06,
  );
  group.add(new THREE.Mesh(merge, mergeMat));
  group.add(new THREE.Mesh(zipMarkings(frame, layout), white));

  // bus bays (to the right of lane 0)
  const bays = baysOf(m, layout);
  const busLen = m.vehicle_types.find((t) => t.name === 'autobus')?.length_m ?? 12;
  for (const b of bays) {
    const a = b.frontS - busLen - BAY_LEN_EXTRA;
    const e = b.frontS + BAY_LEN_EXTRA;
    const width = (s: number) => {
      if (s < a) return (BAY_W * (s - (a - BAY_TAPER))) / BAY_TAPER;
      if (s > e) return (BAY_W * (e + BAY_TAPER - s)) / BAY_TAPER;
      return BAY_W;
    };
    const g = ribbon(
      frame,
      a - BAY_TAPER,
      e + BAY_TAPER,
      1,
      (s) => layout.right(s) - 0.01,
      (s) => layout.right(s) + Math.max(0, width(s)),
      0.05,
    );
    group.add(new THREE.Mesh(g, asphalt));
  }

  // side accesses (II/379 right, parking lot and local street left) – schematic geometry,
  // only the stationing is data
  const accesses: AccessInfo[] = m.accesses?.length
    ? m.accesses
    : m.points
        .filter((p) => p.kind === 'junction')
        .map((p) => ({
          name: 'II/379',
          label: 'II/379',
          side: 'right',
          s_m: p.s_m,
          parking: false,
        }));
  const stubs: Stub[] = [];
  const lots: ParkingLot[] = [];
  const marks = new QuadBatch(frame);
  const pave = new QuadBatch(frame);
  for (const a of accesses) {
    const sign = a.side === 'right' ? 1 : -1;
    const edge = (s: number) => (sign > 0 ? layout.right(s) : layout.left(s));
    const e0 = edge(a.s_m);
    const isLocal = !a.parking && a.side === 'left';
    const halfW = isLocal ? 2.4 : 3.5;
    const len = a.parking ? 10 : isLocal ? 46 : 60;
    // stub perpendicular to the road: rectangle s ± halfW, lateral edge … edge ± len
    pave.add(a.s_m - halfW, a.s_m + halfW, e0 - sign * 0.01, e0 + sign * len, 0.05);
    marks.add(a.s_m - halfW - 0.1, a.s_m - halfW + 0.3, e0 + sign * 0.3, e0 + sign * 3.2, 0.07); // give-way line
    stubs.push({ name: a.name, s: a.s_m, edge: e0, sign });
    if (a.parking) {
      // lot opposite the bus stop: inside the open courtyard west of COOP / fire station buildings
      const s0 = a.s_m - 6;
      const s1 = a.s_m + 54;
      const near = e0 + sign * 10;
      const far = e0 + sign * 34;
      pave.add(s0, s1, near, far, 0.05);
      const slots: { s: number; lat: number }[] = [];
      for (const row of [near + sign * 5.5, far - sign * 5.5]) {
        for (let s = s0 + 3; s + 2.5 <= s1; s += 2.7) {
          marks.add(s - 1.3, s - 1.2, row - 2.4, row + 2.4, 0.07);
          slots.push({ s, lat: row });
        }
      }
      lots.push({ name: a.name, slots, sign });
    }
  }
  group.add(new THREE.Mesh(pave.geometry(), asphalt));
  group.add(new THREE.Mesh(marks.geometry(), white));
  return { group, bays, stubs, lots };
}
