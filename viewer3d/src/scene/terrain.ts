import * as THREE from 'three';
import type { RoadFrame } from './road';

/**
 * Simple terrain: a strip ±200 m around the road that follows the road height along s
 * (flat across), extended 300 m beyond both model ends, plus a large base plane.
 * The DMR 5G profile is known only on the axis, so the terrain beside the road is flat.
 */
export function buildTerrain(frame: RoadFrame): THREE.Group {
  const group = new THREE.Group();
  group.name = 'terrain';
  const lats = [-200, -80, -30, -10, 10, 30, 80, 200];
  const shade = [0.82, 0.9, 0.97, 1, 1, 0.97, 0.9, 0.82];
  const base = new THREE.Color(0x7d9a62);
  const s0 = -300;
  const s1 = frame.length + 300;
  const step = 10;
  const n = Math.ceil((s1 - s0) / step) + 1;
  const pos = new Float32Array(n * lats.length * 3);
  const col = new Float32Array(n * lats.length * 3);
  const v = new THREE.Vector3();
  const c = new THREE.Color();
  const idx: number[] = [];
  for (let i = 0; i < n; i++) {
    const s = s0 + i * step;
    for (let j = 0; j < lats.length; j++) {
      frame.position(s, lats[j], v, -0.05);
      v.toArray(pos, (i * lats.length + j) * 3);
      c.copy(base)
        .multiplyScalar(shade[j])
        .toArray(col, (i * lats.length + j) * 3);
      if (i < n - 1 && j < lats.length - 1) {
        const a = i * lats.length + j;
        const b = a + lats.length;
        idx.push(a, a + 1, b, a + 1, b + 1, b);
      }
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  const mat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 1,
    side: THREE.DoubleSide,
  });
  group.add(new THREE.Mesh(g, mat));

  const plane = new THREE.Mesh(
    new THREE.PlaneGeometry(20000, 20000),
    new THREE.MeshStandardMaterial({ color: 0x6f8a57, roughness: 1 }),
  );
  plane.rotation.x = -Math.PI / 2;
  plane.position.set(0, -2, 1300);
  group.add(plane);
  return group;
}
