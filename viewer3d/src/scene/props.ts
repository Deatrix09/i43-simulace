import * as THREE from 'three';
import type { Manifest } from '../data/types';
import type { SignalAspect } from '../playback/events';
import { textSprite } from './labels';
import { type Bay, type RoadFrame, type RoadLayout } from './road';

/**
 * Static props along the road: town signs (P0, P1, P5), the pedestrian signal at P6,
 * bus stops, chainage posts every 100 m and labels of key points.
 * Positions come from manifest.points / bus_stops; shapes and sizes are visual only.
 */

export interface Props {
  group: THREE.Group;
  labels: THREE.Group;
  /** Set the signal head: green, yellow, red, or red+yellow for vehicles. */
  setSignal(aspect: SignalAspect): void;
  /** World position of the signal head (verification). */
  signalHead: THREE.Object3D | null;
  /** State shown by the lamps right now (true = red lamp lit), for verification. */
  signalShowsRed(): boolean;
}

const POLE_MAT = () => new THREE.MeshStandardMaterial({ color: 0x8b8d90, roughness: 0.5 });

/** "Začátek obce Lažany (IS12a) …" → { name: "Lažany", end: false } */
export function townSign(description: string): { name: string; end: boolean } | null {
  const m = /(Začátek|Konec) obce ([^\s(,]+)/.exec(description);
  return m ? { name: m[2], end: m[1] === 'Konec' } : null;
}

function signPlate(name: string, end: boolean): THREE.Sprite {
  const s = textSprite(end ? `${name}` : name, {
    height: 1.4,
    background: '#ffffff',
    border: '#111111',
    color: '#111111',
    font: '700 48px system-ui, sans-serif',
  });
  if (end) {
    // red diagonal of IS12b drawn onto the same canvas texture
    const tex = (s.material as THREE.SpriteMaterial).map as THREE.CanvasTexture;
    const canvas = tex.image as HTMLCanvasElement;
    const ctx = canvas.getContext('2d')!;
    ctx.strokeStyle = '#d03b3b';
    ctx.lineWidth = 9;
    ctx.beginPath();
    ctx.moveTo(8, canvas.height - 8);
    ctx.lineTo(canvas.width - 8, 8);
    ctx.stroke();
    tex.needsUpdate = true;
  }
  return s;
}

/**
 * IP 19 "uspořádání jízdních pruhů": blue plate, the left lane bends into the right one.
 * A plane facing the approaching traffic (local −z) with a grey back.
 */
function laneEndSign(poleMat: THREE.Material): THREE.Group {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const ctx = c.getContext('2d')!;
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, 128, 128);
  ctx.fillStyle = '#0b5cad';
  ctx.fillRect(5, 5, 118, 118);
  ctx.strokeStyle = '#ffffff';
  ctx.fillStyle = '#ffffff';
  ctx.lineWidth = 11;
  ctx.lineCap = 'butt';
  // right lane: straight arrow
  ctx.beginPath();
  ctx.moveTo(82, 116);
  ctx.lineTo(82, 40);
  ctx.stroke();
  const head = (x: number, y: number) => {
    ctx.beginPath();
    ctx.moveTo(x - 15, y + 2);
    ctx.lineTo(x, y - 22);
    ctx.lineTo(x + 15, y + 2);
    ctx.closePath();
    ctx.fill();
  };
  head(82, 38);
  // left lane: ends, bends into the right one
  ctx.beginPath();
  ctx.moveTo(44, 116);
  ctx.lineTo(44, 84);
  ctx.bezierCurveTo(44, 64, 76, 66, 77, 50);
  ctx.stroke();
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const g = new THREE.Group();
  g.add(pole(2.7, poleMat));
  const face = new THREE.Mesh(
    new THREE.PlaneGeometry(1.0, 1.0),
    new THREE.MeshBasicMaterial({ map: tex }),
  );
  face.rotation.y = Math.PI;
  face.position.set(0, 2.2, -0.08);
  g.add(face);
  const back = new THREE.Mesh(new THREE.PlaneGeometry(1.0, 1.0), poleMat);
  back.position.set(0, 2.2, -0.07);
  g.add(back);
  return g;
}

function pole(height: number, mat: THREE.Material): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, height, 8), mat);
  m.position.y = height / 2;
  return m;
}

export function buildProps(m: Manifest, frame: RoadFrame, layout: RoadLayout, bays: Bay[]): Props {
  const group = new THREE.Group();
  group.name = 'props';
  const labels = new THREE.Group();
  labels.name = 'labels';
  const v = new THREE.Vector3();
  const poleMat = POLE_MAT();
  const place = (obj: THREE.Object3D, s: number, lateral: number, above = 0) => {
    frame.position(s, lateral, v, above);
    obj.position.copy(v);
    const t = frame.tangent(s, new THREE.Vector3());
    obj.rotation.y = Math.atan2(t.x, t.z);
    return obj;
  };

  // town signs on the right side
  for (const p of m.points) {
    if (p.kind !== 'city_limit' && p.kind !== 'model_start') continue;
    const sign = townSign(p.description);
    if (!sign) continue;
    const g = new THREE.Group();
    g.add(pole(2.2, poleMat));
    const plate = signPlate(sign.name, sign.end);
    plate.position.y = 1.9;
    g.add(plate);
    group.add(place(g, p.s_m, layout.right(p.s_m) + 1.5));
  }

  // IP 19 on both sides ~75 m before the end of the left lane (P4), as on the real road
  if (Number.isFinite(layout.p4) && layout.p4 - 75 > layout.p2) {
    const s = layout.p4 - 75;
    group.add(place(laneEndSign(poleMat), s, layout.right(s) + 1.5));
    group.add(place(laneEndSign(poleMat), s, layout.left(s) - 1.5));
  }

  // pedestrian signal at P6 (head on the right before the crossing)
  let setSignal = (_aspect: SignalAspect) => {};
  let signalHead: THREE.Object3D | null = null;
  let signalShowsRed = () => false;
  if (m.signal) {
    const s = m.signal.s_m - 4;
    const g = new THREE.Group();
    g.add(pole(3.6, poleMat));
    const head = new THREE.Group();
    const box = new THREE.Mesh(
      new THREE.BoxGeometry(0.45, 1.25, 0.35),
      new THREE.MeshStandardMaterial({ color: 0x1b1b1b, roughness: 0.6 }),
    );
    head.add(box);
    const lamp = (color: number, y: number) => {
      const mat = new THREE.MeshStandardMaterial({
        color: 0x222222,
        emissive: color,
        emissiveIntensity: 0,
      });
      const l = new THREE.Mesh(new THREE.SphereGeometry(0.15, 16, 12), mat);
      l.position.set(0, y, -0.2);
      head.add(l);
      return mat;
    };
    const red = lamp(0xff2a1f, 0.38);
    const amber = lamp(0xffb000, 0);
    const green = lamp(0x22e05a, -0.38);
    head.position.y = 3.6;
    g.add(head);
    // big indicator above the road, visible from the overview
    const beacon = new THREE.Mesh(
      new THREE.SphereGeometry(1.1, 20, 14),
      new THREE.MeshBasicMaterial({ color: 0x22e05a }),
    );
    // local +x points to the left of the driving direction
    beacon.position.set(layout.right(s) + 1.2 - (layout.centreLine(s) + layout.right(s)) / 2, 9, 0);
    g.add(beacon);
    group.add(place(g, s, layout.right(s) + 1.2));
    signalHead = head;
    setSignal = (aspect: SignalAspect) => {
      red.emissiveIntensity = aspect === 'red' || aspect === 'red_yellow' ? 3 : 0;
      amber.emissiveIntensity = aspect === 'yellow' || aspect === 'red_yellow' ? 3 : 0;
      green.emissiveIntensity = aspect === 'green' ? 3 : 0;
      const col =
        aspect === 'red'
          ? 0xff2a1f
          : aspect === 'red_yellow'
            ? 0xff7a1a
            : aspect === 'yellow'
              ? 0xffb000
              : 0x22e05a;
      (beacon.material as THREE.MeshBasicMaterial).color.setHex(col);
    };
    setSignal('green');
    signalShowsRed = () => red.emissiveIntensity > 0 && green.emissiveIntensity === 0;
  }

  // bus stops: shelter + name; bays come from road.ts
  const shelterMat = new THREE.MeshStandardMaterial({ color: 0x3987e5, roughness: 0.5 });
  for (const st of m.bus_stops) {
    const bay = bays.find((b) => b.stopName === st.name);
    const lat = (bay ? bay.lateral + 1.5 : layout.right(st.s_m)) + 2.5;
    const g = new THREE.Group();
    const roof = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.12, 4), shelterMat);
    roof.position.y = 2.5;
    g.add(roof);
    const back = new THREE.Mesh(
      new THREE.BoxGeometry(0.08, 2.4, 4),
      new THREE.MeshStandardMaterial({ color: 0xcfe3f7, transparent: true, opacity: 0.6 }),
    );
    back.position.set(-0.75, 1.2, 0); // away from the road (local -x = right)
    g.add(back);
    const label = textSprite(`🚌 ${st.name}${st.bay_capacity ? '\nzáliv' : ''}`, {
      height: 2.2,
      background: 'rgba(255,255,255,0.9)',
      color: '#104281',
    });
    label.position.y = 3;
    g.add(label);
    group.add(place(g, (bay?.frontS ?? st.s_m) - 6, lat));
  }

  // chainage posts every 100 m (label every 100 m, bigger every 500 m)
  const postMat = new THREE.MeshStandardMaterial({ color: 0xf5f5f0 });
  for (let s = 0; s <= m.run.road_length_m; s += 100) {
    const g = new THREE.Group();
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.15, 1.1, 0.15), postMat);
    post.position.y = 0.55;
    g.add(post);
    const big = s % 500 === 0;
    const label = textSprite(`${s} m`, {
      height: big ? 2.4 : 1.4,
      background: 'rgba(255,255,255,0.85)',
      color: '#0b0b0b',
    });
    label.position.y = 1.2;
    g.add(label);
    labels.add(place(g, s, layout.left(s) - 1.2));
  }

  // key point labels above the road
  const keys: Record<string, string> = {
    lane_start: 'P2 začátek stoupacího pruhu',
    merge_start: 'P3 spojení 2→1',
    lane_end: 'P4 konec pruhu',
    signalized_crossing: 'P6 semafor na výzvu',
    junction: 'P7 II/379',
    model_start: 'P0 začátek modelu',
    model_end: 'P8 konec modelu',
  };
  for (const p of m.points) {
    const underpass = (m.crossings ?? []).some((c) => c.kind === 'underpass' && c.code === p.code);
    const text = underpass ? 'P6 podchod (místo semaforu)' : keys[p.kind];
    if (!text) continue;
    const label = textSprite(`${text}\ns = ${p.s_m.toFixed(1)} m`, {
      height: 4,
      background: 'rgba(11,11,11,0.78)',
      color: '#f0efec',
    });
    // stagger heights so labels of nearby points (P6/P7) do not overlap
    labels.add(place(label, p.s_m, 0, p.kind === 'junction' ? 26 : 14));
  }

  // underpass portals (scenario S9) on both sides of the road
  const portalMat = new THREE.MeshStandardMaterial({ color: 0x9a9da3, roughness: 0.8 });
  const holeMat = new THREE.MeshStandardMaterial({ color: 0x15171a, roughness: 1 });
  for (const c of (m.crossings ?? []).filter((x) => x.kind === 'underpass')) {
    for (const sign of [1, -1]) {
      const edge = sign > 0 ? layout.right(c.s_m) : layout.left(c.s_m);
      const g = new THREE.Group();
      const wall = new THREE.Mesh(new THREE.BoxGeometry(3.2, 1.1, 4.2), portalMat);
      wall.position.y = 0.55;
      g.add(wall);
      const hole = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.12, 3.6), holeMat);
      hole.position.y = 1.12;
      g.add(hole);
      group.add(place(g, c.s_m, edge + sign * 3.2));
      const label = textSprite('Podchod', {
        height: 1.8,
        background: 'rgba(10,79,163,0.92)',
        color: '#ffffff',
      });
      label.position.y = 1.4;
      labels.add(place(label, c.s_m, edge + sign * 3.2));
    }
  }

  // access labels (parking lot, local street, II/379)
  for (const a of m.accesses ?? []) {
    const sign = a.side === 'right' ? 1 : -1;
    const edge = sign > 0 ? layout.right(a.s_m) : layout.left(a.s_m);
    const label = textSprite(a.parking ? `🅿 ${a.label}` : a.label, {
      height: 2.0,
      background: 'rgba(10,79,163,0.92)',
      color: '#ffffff',
    });
    const above = a.parking ? 5 : 8.5;
    const latOffset = a.parking ? 22 : 20;
    labels.add(place(label, a.s_m + (a.parking ? 24 : 0), edge + sign * latOffset, above));
  }
  return { group, labels, setSignal, signalHead, signalShowsRed: () => signalShowsRed() };
}
