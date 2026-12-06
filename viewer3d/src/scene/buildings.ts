import * as THREE from 'three';
import type { RoadFrame } from './road';

/**
 * Buildings and built-up areas along the section from OpenStreetMap
 * (public/map/buildings.json, made by scripts/fetch_buildings.py; © OpenStreetMap
 * contributors, ODbL). They only orient the viewer – where Lažany and Lipůvka are – and play
 * no part in the simulation.
 *
 * * Footprints are the OSM rings (in Czechia mostly cadastre / RÚIAN imports), projected with
 *   the same local projection as the road axis (RoadFrame.fromLatLon).
 * * Heights: `building:levels` × 3 m or `height` when mapped, else by kind (house: one storey
 *   with an attic, garage / shed: 2.5 m, barn: 5 m, …). Houses and barns with a near-
 *   rectangular footprint get a gable roof along their long side, the rest a flat roof.
 * * The ground under a building is the road height at its stationing (the terrain beside the
 *   road is flat across, see terrain.ts), so buildings follow the vertical exaggeration.
 * * Cars stay visible: walls and roofs between the camera and the point it looks at are cut
 *   away with a screen-door (dither) pattern in the fragment shader – one draw call, no
 *   sorting of transparent faces.
 */

export interface MapBuilding {
  id: string;
  name: string;
  kind: string;
  levels: number | null;
  height: number | null;
  s_m: number;
  lat_m: number;
  ring: [number, number][];
}

export interface MapArea {
  id: string;
  name: string;
  kind: string;
  s_m: number;
  lat_m: number;
  ring: [number, number][];
}

export interface MapData {
  format: string;
  attribution: string;
  buildings: MapBuilding[];
  areas: MapArea[];
}

export type RoofKind = 'gable' | 'flat';

export interface BuildingShape {
  /** Wall height above the ground [m]. */
  wall: number;
  roof: RoofKind;
  /** Roof pitch for a gable roof [deg]. */
  pitch: number;
  wallColor: number;
  roofColor: number;
}

const HOUSE = new Set([
  'house',
  'detached',
  'residential',
  'semidetached_house',
  'terrace',
  'bungalow',
  'farm',
]);
const SMALL = new Set(['garage', 'garages', 'carport', 'shed', 'roof', 'hut', 'kiosk']);
const FARM = new Set([
  'barn',
  'farm_auxiliary',
  'warehouse',
  'industrial',
  'agricultural',
  'stable',
]);
const CIVIC = new Set(['civic', 'commercial', 'retail', 'school', 'public', 'office', 'hotel']);
const CHURCH = new Set(['chapel', 'church']);

const PLASTER = [0xe8e1d2, 0xddd4c3, 0xefe9dc, 0xd9cfbd, 0xe4dccb];
const TILES = [0x9a5a48, 0x8b4f3f, 0xa66a52, 0x5a5f66, 0x7a4a3c];

/** Small deterministic hash of the OSM id (stable colours between reloads). */
function hash(id: string): number {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  return h >>> 0;
}

/** Signed area of a ring in the (x, z) plane [m²]. */
export function ringArea(pts: [number, number][]): number {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x1, z1] = pts[i];
    const [x2, z2] = pts[(i + 1) % pts.length];
    a += x1 * z2 - x2 * z1;
  }
  return a / 2;
}

/** Height, roof and colours of a building from its OSM tags and footprint area. */
export function buildingShape(
  b: Pick<MapBuilding, 'id' | 'kind' | 'levels' | 'height'>,
  area: number,
): BuildingShape {
  const h = hash(b.id);
  const plaster = PLASTER[h % PLASTER.length];
  const tiles = TILES[(h >>> 8) % TILES.length];
  let kind = b.kind;
  if (kind === 'yes') kind = area < 35 ? 'shed' : area < 70 ? 'garage-ish' : 'house';
  let shape: BuildingShape;
  if (SMALL.has(kind))
    shape = { wall: 2.5, roof: 'flat', pitch: 0, wallColor: 0xc9c4b8, roofColor: 0x7d8084 };
  else if (kind === 'garage-ish')
    shape = { wall: 2.8, roof: 'gable', pitch: 25, wallColor: plaster, roofColor: tiles };
  else if (FARM.has(kind))
    shape = { wall: 5, roof: 'gable', pitch: 25, wallColor: 0xcdbf9f, roofColor: 0x6f6a63 };
  else if (CIVIC.has(kind))
    shape = { wall: 6.5, roof: 'flat', pitch: 0, wallColor: 0xe9e4d8, roofColor: 0x84878a };
  else if (CHURCH.has(kind))
    shape = { wall: 6, roof: 'gable', pitch: 50, wallColor: 0xf1ece0, roofColor: 0x5e6268 };
  else if (kind === 'construction')
    shape = { wall: 2, roof: 'flat', pitch: 0, wallColor: 0xb9b2a5, roofColor: 0xa29b8e };
  else shape = { wall: 3.4, roof: 'gable', pitch: 38, wallColor: plaster, roofColor: tiles };
  if (HOUSE.has(b.kind)) shape.roof = 'gable';
  if (b.levels !== null && b.levels > 0) shape.wall = Math.max(2.5, b.levels * 3 + 0.3);
  else if (b.height !== null && b.height > 0)
    shape.wall = shape.roof === 'gable' ? Math.max(2.5, b.height * 0.65) : b.height;
  return shape;
}

export interface OrientedBox {
  cx: number;
  cz: number;
  /** Unit vector of the long side. */
  ux: number;
  uz: number;
  /** Half lengths along the long and the short side [m]. */
  halfLong: number;
  halfShort: number;
  /** Footprint area / box area (1 = rectangle). */
  fill: number;
}

/** Oriented bounding box from the principal axes of the vertices (long side first). */
export function orientedBox(pts: [number, number][]): OrientedBox {
  const n = pts.length;
  let cx = 0;
  let cz = 0;
  for (const [x, z] of pts) {
    cx += x / n;
    cz += z / n;
  }
  let sxx = 0;
  let szz = 0;
  let sxz = 0;
  for (const [x, z] of pts) {
    sxx += (x - cx) ** 2;
    szz += (z - cz) ** 2;
    sxz += (x - cx) * (z - cz);
  }
  const th = 0.5 * Math.atan2(2 * sxz, sxx - szz);
  let ux = Math.cos(th);
  let uz = Math.sin(th);
  const ext = (vx: number, vz: number) => {
    let lo = Infinity;
    let hi = -Infinity;
    for (const [x, z] of pts) {
      const a = (x - cx) * vx + (z - cz) * vz;
      lo = Math.min(lo, a);
      hi = Math.max(hi, a);
    }
    return [lo, hi];
  };
  let [a0, a1] = ext(ux, uz);
  let [b0, b1] = ext(-uz, ux);
  if (a1 - a0 < b1 - b0) {
    [ux, uz] = [-uz, ux];
    [a0, a1, b0, b1] = [b0, b1, -a1, -a0];
  }
  // centre of the box (not of the vertices)
  const ma = (a0 + a1) / 2;
  const mb = (b0 + b1) / 2;
  const box = (a1 - a0) * (b1 - b0);
  return {
    cx: cx + ux * ma - uz * mb,
    cz: cz + uz * ma + ux * mb,
    ux,
    uz,
    halfLong: (a1 - a0) / 2,
    halfShort: (b1 - b0) / 2,
    fill: box > 0 ? Math.abs(ringArea(pts)) / box : 0,
  };
}

/** Collects flat-shaded triangles with per-vertex colours. */
class TriBatch {
  readonly pos: number[] = [];
  readonly col: number[] = [];
  private readonly c = new THREE.Color();

  tri(a: THREE.Vector3, b: THREE.Vector3, c: THREE.Vector3, color: number, shade = 1): void {
    this.c.setHex(color).multiplyScalar(shade);
    for (const v of [a, b, c]) {
      this.pos.push(v.x, v.y, v.z);
      this.col.push(this.c.r, this.c.g, this.c.b);
    }
  }

  quad(
    a: THREE.Vector3,
    b: THREE.Vector3,
    c: THREE.Vector3,
    d: THREE.Vector3,
    color: number,
    shade = 1,
  ): void {
    this.tri(a, b, c, color, shade);
    this.tri(a, c, d, color, shade);
  }

  geometry(): THREE.BufferGeometry {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.pos, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(this.col, 3));
    g.computeVertexNormals(); // non-indexed: one normal per face (flat shading)
    return g;
  }
}

const OVERHANG = 0.35;
const MAX_RIDGE = 5;

function addBuilding(batch: TriBatch, pts: [number, number][], y0: number, s: BuildingShape): void {
  const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
  const top = y0 + s.wall;
  const base = y0 - 0.4; // a little into the ground (flat terrain across, sloping along s)
  for (let i = 0; i < pts.length; i++) {
    const [x1, z1] = pts[i];
    const [x2, z2] = pts[(i + 1) % pts.length];
    // facades facing the sun a bit lighter (fixed light from the north-west)
    const shade = 0.9 + 0.1 * Math.sign(z1 - z2 + (x2 - x1) * 0.3);
    batch.quad(
      V(x1, base, z1),
      V(x2, base, z2),
      V(x2, top, z2),
      V(x1, top, z1),
      s.wallColor,
      shade,
    );
  }
  const box = orientedBox(pts);
  if (s.roof === 'gable' && box.fill > 0.72 && box.halfShort > 1.2) {
    const { cx, cz, ux, uz } = box;
    const vx = -uz;
    const vz = ux;
    const L = box.halfLong + OVERHANG;
    const W = box.halfShort + OVERHANG;
    const ridge = Math.min(MAX_RIDGE, box.halfShort * Math.tan((s.pitch * Math.PI) / 180));
    const at = (a: number, b: number, y: number) =>
      V(cx + ux * a + vx * b, y, cz + uz * a + vz * b);
    const eave = top - OVERHANG * Math.tan((s.pitch * Math.PI) / 180);
    // two slopes
    batch.quad(
      at(-L, -W, eave),
      at(L, -W, eave),
      at(L, 0, top + ridge),
      at(-L, 0, top + ridge),
      s.roofColor,
      0.95,
    );
    batch.quad(
      at(L, W, eave),
      at(-L, W, eave),
      at(-L, 0, top + ridge),
      at(L, 0, top + ridge),
      s.roofColor,
      0.82,
    );
    // gable ends (walls above the eaves)
    const g = box.halfShort;
    batch.tri(
      at(-box.halfLong, -g, top),
      at(-box.halfLong, g, top),
      at(-box.halfLong, 0, top + ridge),
      s.wallColor,
    );
    batch.tri(
      at(box.halfLong, g, top),
      at(box.halfLong, -g, top),
      at(box.halfLong, 0, top + ridge),
      s.wallColor,
    );
    return;
  }
  // flat roof: triangulate the footprint
  const contour = pts.map(([x, z]) => new THREE.Vector2(x, z));
  for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(contour, [])) {
    batch.tri(
      V(pts[a][0], top, pts[a][1]),
      V(pts[b][0], top, pts[b][1]),
      V(pts[c][0], top, pts[c][1]),
      s.roofColor,
    );
  }
}

/** Uniforms of the see-through cut (camera, the point it looks at, cone radius). */
export interface SeeThrough {
  camera: { value: THREE.Vector3 };
  target: { value: THREE.Vector3 };
  radius: { value: number };
}

/**
 * Material whose fragments inside a cone from the camera to its target are dithered away,
 * so that buildings between the camera and the road never hide the vehicles there.
 */
export function seeThroughMaterial(u: SeeThrough): THREE.MeshStandardMaterial {
  const mat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.92,
    side: THREE.DoubleSide,
  });
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uCam = u.camera;
    shader.uniforms.uTarget = u.target;
    shader.uniforms.uRadius = u.radius;
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWorldPosSt;')
      .replace(
        '#include <worldpos_vertex>',
        '#include <worldpos_vertex>\nvWorldPosSt = (modelMatrix * vec4(transformed, 1.0)).xyz;',
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        '#include <common>',
        `#include <common>
varying vec3 vWorldPosSt;
uniform vec3 uCam;
uniform vec3 uTarget;
uniform float uRadius;
float bayer4(vec2 p) {
  vec2 q = mod(floor(p), 4.0);
  int i = int(q.x + q.y * 4.0);
  int m[16] = int[16](0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5);
  return (float(m[i]) + 0.5) / 16.0;
}`,
      )
      .replace(
        '#include <clipping_planes_fragment>',
        `#include <clipping_planes_fragment>
{
  vec3 d = uTarget - uCam;
  float L = length(d);
  vec3 dir = d / max(L, 1e-3);
  float t = dot(vWorldPosSt - uCam, dir);
  if (t > 0.0 && t < L + uRadius * 0.5) {
    float dist = length(vWorldPosSt - (uCam + dir * t));
    float r = uRadius * mix(0.35, 1.0, clamp(t / L, 0.0, 1.0));
    float cut = 1.0 - smoothstep(r * 0.75, r, dist);
    if (cut > bayer4(gl_FragCoord.xy)) discard; // core fully open, dithered rim
  }
}`,
      );
  };
  return mat;
}

export interface MapLayer {
  group: THREE.Group;
  uniforms: SeeThrough;
  /** Call every frame with the camera and the point it looks at. */
  update(camera: THREE.Vector3, target: THREE.Vector3): void;
}

/** Buildings, built-up areas and village name labels as one group. */
export function buildMap(
  data: MapData,
  frame: RoadFrame,
  label: (text: string) => THREE.Object3D,
): MapLayer {
  const group = new THREE.Group();
  group.name = 'map';
  const ground = (s: number) =>
    frame.height(Math.min(frame.length, Math.max(0, s))) * frame.exaggeration;

  // built-up areas (OSM landuse=residential): a slightly drier, greyer green on the terrain
  const areaMat = new THREE.MeshStandardMaterial({
    color: 0x9aa47c,
    roughness: 1,
    transparent: true,
    opacity: 0.55,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -1,
  });
  for (const a of data.areas) {
    const pts = a.ring.map(([la, lo]) => frame.fromLatLon(la, lo));
    if (pts.length < 3) continue;
    const contour = pts.map(([x, z]) => new THREE.Vector2(x, z));
    const pos: number[] = [];
    for (const [i, j, k] of THREE.ShapeUtils.triangulateShape(contour, [])) {
      for (const n of [i, j, k]) {
        const [x, z] = pts[n];
        pos.push(x, ground(frame.project(x, z).s) - 0.02, z);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.computeVertexNormals();
    const m = new THREE.Mesh(g, areaMat);
    m.renderOrder = -1;
    group.add(m);
  }

  const uniforms: SeeThrough = {
    camera: { value: new THREE.Vector3() },
    target: { value: new THREE.Vector3() },
    radius: { value: 20 },
  };
  const batch = new TriBatch();
  for (const b of data.buildings) {
    const pts = b.ring.map(([la, lo]) => frame.fromLatLon(la, lo));
    if (pts.length < 3) continue;
    const area = Math.abs(ringArea(pts));
    if (area < 4) continue;
    addBuilding(batch, pts, ground(b.s_m), buildingShape(b, area));
  }
  const mesh = new THREE.Mesh(batch.geometry(), seeThroughMaterial(uniforms));
  mesh.name = 'buildings';
  group.add(mesh);

  // village names over the middle of their buildings (by side of the section)
  for (const [name, s0, s1] of VILLAGES) {
    const inside = data.buildings.filter((b) => b.s_m >= s0 && b.s_m <= s1);
    if (!inside.length) continue;
    const s = inside.reduce((a, b) => a + b.s_m, 0) / inside.length;
    const l = label(name);
    const p = frame.position(s, -110, new THREE.Vector3(), 45);
    l.position.copy(p);
    group.add(l);
  }

  return {
    group,
    uniforms,
    update(camera, target) {
      uniforms.camera.value.copy(camera);
      uniforms.target.value.copy(target);
      uniforms.radius.value = THREE.MathUtils.clamp(camera.distanceTo(target) * 0.12, 10, 45);
    },
  };
}

/** Villages along the section by stationing (Lažany up to the climbing lane, Lipůvka after). */
const VILLAGES: [string, number, number][] = [
  ['Lažany', 0, 1250],
  ['Lipůvka', 1900, 3000],
];
