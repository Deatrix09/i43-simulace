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

/**
 * Orbit camera with presets, a top view and following of one vehicle. In follow mode the
 * camera and its target move with the vehicle, so the user can still orbit around it.
 */
export class CameraRig {
  readonly controls: OrbitControls;
  mode: CameraMode = 'orbit';
  followId = -1;
  private readonly tmp = new THREE.Vector3();
  private readonly tmp2 = new THREE.Vector3();
  private readonly last = new THREE.Vector3();
  private hasLast = false;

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
  }

  rebind(frame: RoadFrame, layout: RoadLayout, manifest: Manifest): void {
    this.frame = frame;
    this.layout = layout;
    this.manifest = manifest;
  }

  private pointS(kind: string, fallback: number): number {
    return this.manifest.points.find((p) => p.kind === kind)?.s_m ?? fallback;
  }

  /** Jump to a fixed view around a stationing. */
  preset(p: CameraPreset): void {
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
    this.look(views[p]);
  }

  /** Camera `back` m behind, `side` m beside (− = left) and `up` m above stationing `s`. */
  look(v: { s: number; back: number; side: number; up: number }): void {
    const target = this.frame.position(v.s, this.layout.right(v.s) - 3, this.tmp, 0);
    const t = this.frame.tangent(v.s, this.tmp2);
    this.controls.target.copy(target);
    this.camera.position.set(
      target.x - t.x * v.back - t.z * v.side,
      target.y + v.up,
      target.z - t.z * v.back + t.x * v.side,
    );
    if (this.mode === 'top') this.top();
    this.controls.update();
  }

  /** Look straight down on the current target. */
  top(): void {
    this.mode = 'top';
    const d = Math.max(150, this.camera.position.distanceTo(this.controls.target));
    this.camera.position.set(
      this.controls.target.x,
      this.controls.target.y + d,
      this.controls.target.z + 0.01,
    );
    this.controls.enableRotate = false;
    this.controls.update();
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

  /** Called every frame with the followed vehicle's front position (or null if gone). */
  update(followPos: THREE.Vector3 | null, followDir: THREE.Vector3 | null): void {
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
