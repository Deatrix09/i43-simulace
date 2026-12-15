import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Manifest } from '../data/types';
import type { RoadFrame, RoadLayout } from '../scene/road';

export type CameraMode = 'orbit' | 'top' | 'follow';
export type CameraPreset = 'overview' | 'merge' | 'signal' | 'lazany' | 'climb' | 'parking';

export const PRESET_LABELS: Record<CameraPreset, string> = {
  overview: 'Celý úsek',
  lazany: 'Lažany',
  climb: 'Stoupací pruh',
  merge: 'Spojení pruhů',
  signal: 'Semafor',
  parking: 'Lipůvka: přechody a parkoviště',
};

/** Plynulý přelet kamery mezi dvěma pohledy (polohami a cíli zaměření). */
export interface Flight {
  fromPos: THREE.Vector3;
  fromTarget: THREE.Vector3;
  toPos: THREE.Vector3;
  toTarget: THREE.Vector3;
  t0: number;
  duration: number;
  /** Dodatečné převýšení v polovině dlouhého přeletu [m]. */
  lift: number;
}

/** Kubické zrychlení a zpomalení (ease-in-out): plynulý rozjezd i dojezd. */
export const easeInOutCubic = (p: number): number =>
  p < 0.5 ? 4 * p * p * p : 1 - (-2 * p + 2) ** 3 / 2;

/**
 * Poloha kamery během přeletu při pokroku p (0…1): cílový bod klouže po přímce;
 * kamera si udržuje odstup, ale plynule se natáčí a přibližuje (směr je interpolován
 * lineárně, vzdálenost geometricky pro rovnoměrný zoom) a při delších přesunech se
 * zvedne o `lift`·sin(πp), aby nekopírovala terén příliš nízko.
 */
export function flightPose(f: Flight, p: number, pos: THREE.Vector3, target: THREE.Vector3): void {
  const e = easeInOutCubic(Math.min(1, Math.max(0, p)));
  target.lerpVectors(f.fromTarget, f.toTarget, e);
  const a = f.fromPos.clone().sub(f.fromTarget);
  const b = f.toPos.clone().sub(f.toTarget);
  const da = Math.max(1e-3, a.length());
  const db = Math.max(1e-3, b.length());
  const dir = a.divideScalar(da).lerp(b.divideScalar(db), e);
  if (dir.lengthSq() < 1e-6) dir.set(0, 1, 0); // opposite directions: go over the top
  dir.normalize();
  const dist = da * (db / da) ** e;
  pos.copy(target).addScaledVector(dir, dist);
  pos.y += f.lift * Math.sin(Math.PI * e);
}

const reducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true;

/**
 * Orbitální kamera s předvolbami, pohledem shora a sledováním vybraného vozidla.
 * V režimu sledování se kamera i cílový bod pohybují s vozidlem, takže kolem něj lze
 * dál volně otáčet. Přepínání pohledů kameru plynule přesune (`flightPose`), pokud
 * uživatel nepreferuje omezený pohyb; uchopení myší přelet okamžitě ukončí.
 */
export class CameraRig {
  readonly controls: OrbitControls;
  mode: CameraMode = 'orbit';
  followId = -1;
  private readonly tmp = new THREE.Vector3();
  private readonly tmp2 = new THREE.Vector3();
  private readonly last = new THREE.Vector3();
  private hasLast = false;
  private flight: Flight | null = null;

  constructor(
    readonly camera: THREE.PerspectiveCamera,
    dom: HTMLElement,
    private frame: RoadFrame,
    private layout: RoadLayout,
    private manifest: Manifest,
  ) {
    this.controls = new OrbitControls(camera, dom);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.maxPolarAngle = Math.PI * 0.495;
    this.controls.screenSpacePanning = true;
    // the user takes over: stop a running flight where it is
    this.controls.addEventListener('start', () => (this.flight = null));
  }

  /** Přesune kameru na pozici `pos` se zaměřením na `target`; při `animate` plynulým přeletem. */
  private moveTo(pos: THREE.Vector3, target: THREE.Vector3, animate: boolean): void {
    const span = this.controls.target.distanceTo(target);
    if (!animate || reducedMotion() || (span < 0.5 && this.camera.position.distanceTo(pos) < 0.5)) {
      this.flight = null;
      this.controls.target.copy(target);
      this.camera.position.copy(pos);
      this.controls.update();
      return;
    }
    this.flight = {
      fromPos: this.camera.position.clone(),
      fromTarget: this.controls.target.clone(),
      toPos: pos.clone(),
      toTarget: target.clone(),
      t0: performance.now(),
      duration: THREE.MathUtils.clamp(900 + span * 0.6, 900, 1800),
      lift: Math.min(450, span * 0.3),
    };
  }

  rebind(frame: RoadFrame, layout: RoadLayout, manifest: Manifest): void {
    this.frame = frame;
    this.layout = layout;
    this.manifest = manifest;
  }

  private pointS(kind: string, fallback: number): number {
    return this.manifest.points.find((p) => p.kind === kind)?.s_m ?? fallback;
  }

  /** Přejde na pevný pohled u daného staničení (při `animate` plynulým přeletem). */
  preset(p: CameraPreset, animate = true): void {
    this.mode = this.mode === 'follow' ? 'orbit' : this.mode;
    const L = this.manifest.run.road_length_m;
    const views: Record<CameraPreset, { s: number; back: number; side: number; up: number }> = {
      overview: { s: L / 2, back: 250, side: -1150, up: 1500 },
      lazany: { s: 600, back: 350, side: -260, up: 170 },
      climb: { s: (this.layout.p2 + this.layout.p3) / 2, back: 330, side: -220, up: 150 },
      merge: { s: (this.layout.p3 + this.layout.p4) / 2, back: 105, side: -45, up: 38 },
      signal: {
        s: this.manifest.signal?.s_m ?? this.pointS('signalized_crossing', L - 250),
        back: 90,
        side: -45,
        up: 35,
      },
      parking: {
        s: this.manifest.signal?.s_m ?? L - 250,
        back: 150,
        side: 75,
        up: 95,
      },
    };
    this.look(views[p], animate);
  }

  /** Umístí kameru `back` m za, `side` m vedle (− = vlevo) a `up` m nad staničením `s`. */
  look(v: { s: number; back: number; side: number; up: number }, animate = false): void {
    const target = this.frame.position(v.s, this.layout.right(v.s) - 3, new THREE.Vector3(), 0);
    const t = this.frame.tangent(v.s, this.tmp2);
    const pos = new THREE.Vector3(
      target.x - t.x * v.back - t.z * v.side,
      target.y + v.up,
      target.z - t.z * v.back + t.x * v.side,
    );
    if (this.mode === 'top') {
      const d = Math.max(150, pos.distanceTo(target));
      pos.set(target.x, target.y + d, target.z + 0.01);
    }
    this.moveTo(pos, target, animate);
  }

  /** Pohled kolmo shora na aktuální cíl (při `animate` plynulým přeletem). */
  top(animate = false): void {
    this.mode = 'top';
    const target = (this.flight?.toTarget ?? this.controls.target).clone();
    const from = this.flight?.toPos ?? this.camera.position;
    const d = Math.max(150, from.distanceTo(target));
    this.controls.enableRotate = false;
    this.moveTo(new THREE.Vector3(target.x, target.y + d, target.z + 0.01), target, animate);
  }

  orbit(): void {
    this.mode = 'orbit';
    this.controls.enableRotate = true;
  }

  follow(id: number): void {
    this.mode = 'follow';
    this.followId = id;
    this.hasLast = false;
    this.controls.enableRotate = true;
  }

  /** Voláno každý snímek s polohou čela sledovaného vozidla (nebo null, pokud už úsek opustilo). */
  update(followPos: THREE.Vector3 | null, followDir: THREE.Vector3 | null): void {
    if (this.flight && this.mode !== 'follow') {
      const p = (performance.now() - this.flight.t0) / this.flight.duration;
      flightPose(this.flight, p, this.camera.position, this.controls.target);
      if (p >= 1) this.flight = null;
      this.controls.update();
      return;
    }
    this.flight = null;
    if (this.mode === 'follow' && followPos) {
      if (!this.hasLast) {
        // start behind and above the vehicle
        const dir = followDir ?? this.tmp2.set(0, 0, 1);
        this.controls.target.copy(followPos);
        this.camera.position.set(
          followPos.x - dir.x * 40 + dir.z * 10,
          followPos.y + 16,
          followPos.z - dir.z * 40 - dir.x * 10,
        );
        this.hasLast = true;
      } else {
        this.tmp.subVectors(followPos, this.last);
        this.controls.target.add(this.tmp);
        this.camera.position.add(this.tmp);
      }
      this.last.copy(followPos);
    }
    this.controls.update();
  }
}
