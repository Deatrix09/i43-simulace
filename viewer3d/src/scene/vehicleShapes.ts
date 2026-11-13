import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';

/**
 * Low-poly vehicle bodies, one geometry per type, in metres. Origin = front-bottom-centre,
 * +z = driving direction (the body extends to −length), +x = left, +y = up.
 * Vertex colours are multiplied with the per-instance colour: body parts are white (take the
 * type / speed colour), glass and tyres stay dark so the silhouettes read at any colour.
 * Lengths come from the data; widths, heights and proportions are visual only.
 */

const BODY = 1.0;
const TINT = 0.82; // second body tone (trailer, cargo box) – still coloured
const GLASS = 0.16;
const TYRE = 0.05;

type Part = { x?: number; y0: number; y1: number; z0: number; z1: number; w: number; c: number };

function box(p: Part): THREE.BufferGeometry {
  const g = new THREE.BoxGeometry(p.w, p.y1 - p.y0, p.z1 - p.z0);
  g.translate(p.x ?? 0, (p.y0 + p.y1) / 2, (p.z0 + p.z1) / 2);
  const n = g.getAttribute('position').count;
  const col = new Float32Array(n * 3).fill(p.c);
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  return g;
}

function wheels(zs: number[], track: number, r = 0.42, w = 0.32): THREE.BufferGeometry[] {
  return zs.flatMap((z) =>
    [-1, 1].map((side) =>
      box({ x: (side * track) / 2, y0: 0, y1: 2 * r, z0: z - r, z1: z + r, w, c: TYRE }),
    ),
  );
}

function merge(parts: THREE.BufferGeometry[]): THREE.BufferGeometry {
  const g = mergeGeometries(parts, false);
  if (!g) throw new Error('vehicle geometry merge failed');
  g.computeVertexNormals();
  g.computeBoundingBox();
  g.computeBoundingSphere();
  return g;
}

function car(L: number): THREE.BufferGeometry {
  return merge([
    box({ y0: 0.32, y1: 0.95, z0: -L, z1: 0, w: 1.78, c: BODY }),
    box({ y0: 0.95, y1: 1.42, z0: -L * 0.78, z1: -L * 0.3, w: 1.6, c: GLASS }),
    box({ y0: 1.42, y1: 1.5, z0: -L * 0.76, z1: -L * 0.33, w: 1.58, c: BODY }),
    ...wheels([-0.85, -L + 0.9], 1.55, 0.33, 0.24),
  ]);
}

function van(L: number): THREE.BufferGeometry {
  return merge([
    box({ y0: 0.35, y1: 1.1, z0: -0.9, z1: 0, w: 1.95, c: BODY }),
    box({ y0: 1.1, y1: 1.85, z0: -1.45, z1: -0.7, w: 1.9, c: GLASS }),
    box({ y0: 0.35, y1: 2.45, z0: -L, z1: -0.9, w: 2.0, c: BODY }),
    ...wheels([-0.9, -L + 1.0], 1.7, 0.36, 0.26),
  ]);
}

function boxTruck(L: number, cab: number, h: number, w: number, axles: number[]) {
  return merge([
    box({ y0: 0.5, y1: h - 0.55, z0: -cab, z1: 0, w: w - 0.05, c: BODY }),
    box({ y0: 1.35, y1: h - 0.75, z0: -0.25, z1: 0.02, w: w - 0.25, c: GLASS }),
    box({ y0: 0.6, y1: h, z0: -L, z1: -cab - 0.25, w, c: TINT }),
    box({ y0: 0.45, y1: 0.75, z0: -L + 0.3, z1: -0.4, w: w - 0.5, c: GLASS }), // chassis
    ...wheels(axles, w - 0.35, 0.48, 0.38),
  ]);
}

function semitrailer(L: number): THREE.BufferGeometry {
  const cab = 2.4;
  return merge([
    box({ y0: 0.55, y1: 3.15, z0: -cab, z1: 0, w: 2.5, c: BODY }),
    box({ y0: 1.45, y1: 2.55, z0: -0.25, z1: 0.02, w: 2.25, c: GLASS }),
    box({ y0: 0.5, y1: 1.05, z0: -4.6, z1: -cab, w: 2.2, c: GLASS }), // tractor chassis
    box({ y0: 1.15, y1: 4.0, z0: -L, z1: -cab - 0.7, w: 2.55, c: TINT }),
    ...wheels([-1.4, -3.9, -L + 2.6, -L + 1.6, -L + 0.6], 2.15, 0.5, 0.4),
  ]);
}

function bus(L: number): THREE.BufferGeometry {
  return merge([
    box({ y0: 0.35, y1: 3.05, z0: -L, z1: 0, w: 2.5, c: BODY }),
    box({ y0: 1.25, y1: 2.55, z0: -L + 0.6, z1: -0.5, w: 2.54, c: GLASS }), // window band
    box({ y0: 0.9, y1: 2.7, z0: -0.12, z1: 0.03, w: 2.2, c: GLASS }), // windscreen
    box({ y0: 3.05, y1: 3.25, z0: -L * 0.6, z1: -L * 0.2, w: 1.6, c: TINT }), // roof unit
    ...wheels([-2.6, -L + 3.0], 2.15, 0.5, 0.36),
  ]);
}

/** Geometry for a vehicle type (data name from vstupy.json) of the given length [m]. */
export function vehicleGeometry(name: string, length: number): THREE.BufferGeometry {
  switch (name) {
    case 'auto':
      return car(length);
    case 'dodavka':
      return van(length);
    case 'lehke_nakladni':
      return boxTruck(length, 2.0, 3.0, 2.3, [-1.1, -length + 1.3]);
    case 'nakladni_solo':
      return boxTruck(length, 2.4, 3.5, 2.5, [-1.3, -length + 2.2, -length + 1.0]);
    case 'souprava':
      return semitrailer(length);
    case 'autobus':
      return bus(length);
    default:
      return merge([box({ y0: 0.3, y1: 2, z0: -length, z1: 0, w: 2, c: BODY })]);
  }
}
