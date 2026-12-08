import '@fontsource-variable/overpass';
import * as THREE from 'three';
import './style.css';
import { CameraRig, type CameraPreset } from './camera/controls';
import { blobToBase64, download, snapshot, WebmRecorder } from './capture/record';
import { httpFetcher, loadIndex, loadRun, seriesAt } from './data/loader';
import type { RunData, RunIndexEntry } from './data/types';
import { PlaybackClock } from './playback/clock';
import { SignalTimeline } from './playback/events';
import { buildMap, type MapData, type MapLayer } from './scene/buildings';
import { textSprite } from './scene/labels';
import { buildProps, type Props } from './scene/props';
import { PedestrianLayer } from './scene/pedestrians';
import { buildRoad, RoadFrame, RoadLayout, type ParkingLot, type Stub } from './scene/road';
import { buildTerrain } from './scene/terrain';
import {
  KIND_COLORS,
  DECOR_MAX,
  KIND_LABELS,
  VehicleLayer,
  type Decor,
  VehicleSampler,
  type ColorMode,
} from './scene/vehicles';
import { Hud } from './ui/hud';
import { vehicleIcon } from './ui/icons';
import { VehicleCard } from './ui/vehicleCard';
import { DEFAULT_EXAGGERATION, Panel } from './ui/panel';
import { fetchCatalog, SimPanel } from './ui/simPanel';
import { describeScenario } from './scenarioLabels';

const RUNS_BASE = './runs/';

interface World {
  run: RunData;
  frame: RoadFrame;
  layout: RoadLayout;
  group: THREE.Group;
  props: Props;
  sampler: VehicleSampler;
  layer: VehicleLayer;
  signal: SignalTimeline;
  clock: PlaybackClock;
  /** Length [m] per vehicle kind code. */
  kindLength: Float32Array;
  peds: PedestrianLayer | null;
  stubs: Stub[];
  lots: ParkingLot[];
  decor: Decor;
  /** Buildings and built-up areas from OSM (null without public/map/buildings.json). */
  map: MapLayer | null;
}

/** Buildings along the section (scripts/fetch_buildings.py); null when missing. */
async function loadMapData(): Promise<MapData | null> {
  try {
    const res = await fetch('./map/buildings.json');
    if (!res.ok) return null;
    const data = (await res.json()) as MapData;
    return data.format === 'i43-buildings' ? data : null;
  } catch {
    return null;
  }
}

/** OSM attribution (ODbL) in the bottom-right corner. */
function showAttribution(text: string): void {
  const el = document.createElement('a');
  el.className = 'map-credit';
  el.href = 'https://www.openstreetmap.org/copyright';
  el.target = '_blank';
  el.rel = 'noopener';
  el.textContent = `Budovy: ${text}`;
  document.body.append(el);
}

function disposeTree(obj: THREE.Object3D): void {
  obj.traverse((o) => {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    const mats = Array.isArray(m.material) ? m.material : m.material ? [m.material] : [];
    for (const mat of mats) {
      const map = (mat as THREE.SpriteMaterial).map;
      map?.dispose();
      mat.dispose();
    }
  });
}

class App {
  readonly canvas = document.getElementById('view') as HTMLCanvasElement;
  readonly renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true });
  readonly scene = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(45, 1, 0.5, 30000);
  readonly fetcher = httpFetcher(RUNS_BASE);
  readonly hud = new Hud(document.getElementById('hud')!);
  readonly card = new VehicleCard(document.getElementById('card')!);
  readonly tip = document.getElementById('tip')!;
  readonly toastEl = document.getElementById('toast')!;
  readonly loading = document.getElementById('loading')!;
  readonly recorder = new WebmRecorder();
  rig!: CameraRig;
  panel!: Panel;
  runs: RunIndexEntry[] = [];
  world: World | null = null;
  colorMode: ColorMode = 'kind';
  labels = true;
  buildings = true;
  mapData: MapData | null = null;
  exaggeration = DEFAULT_EXAGGERATION;
  selectedId = -1;
  hoveredId = -1;
  private hoverAt: [number, number] | null = null;
  private hoverDirty = false;
  private toastTimer = 0;
  private last = performance.now();
  private fpsFrames = 0;
  private fpsT = performance.now();
  fps = 0;
  /** CPU time of the last frame (sampling + matrices + render submit) [ms]. */
  frameMs = 0;
  private readonly tmpV = new THREE.Vector3();
  private readonly tmpD = new THREE.Vector3();
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointer = new THREE.Vector2();
  ready = false;
  error: string | null = null;

  constructor() {
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.scene.background = new THREE.Color(0xbcd3e6);
    this.scene.fog = new THREE.Fog(0xbcd3e6, 2500, 9000);
    this.scene.add(new THREE.HemisphereLight(0xe8f0ff, 0x5c6b4a, 1.6));
    const sun = new THREE.DirectionalLight(0xffffff, 1.6);
    sun.position.set(-800, 1200, -400);
    this.scene.add(sun);
    window.addEventListener('resize', () => this.resize());
    this.resize();
    this.installInput();
  }

  resize(): void {
    const w = window.innerWidth;
    const h = window.innerHeight;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  async init(): Promise<void> {
    this.runs = await loadIndex(this.fetcher);
    this.mapData = await loadMapData();
    if (this.mapData) showAttribution(this.mapData.attribution);
    const params = new URLSearchParams(location.search);
    const wanted = params.get('run');
    const entry =
      this.runs.find((r) => r.id === wanted) ??
      this.runs.find((r) => r.id === 'sample_S0') ??
      this.runs[0];
    this.panel = new Panel(this.runs, entry.id, {
      selectRun: (id) => void this.selectRun(id),
      togglePlay: () => this.togglePlay(),
      setSpeed: (x) => this.world && (this.world.clock.speed = x),
      seek: (t) => this.world?.clock.seek(t),
      seekClock: (c) => this.world?.clock.seekClock(c) ?? false,
      setColorMode: (m) => (this.colorMode = m),
      setLabels: (v) => {
        this.labels = v;
        if (this.world) this.world.props.labels.visible = v;
      },
      setExaggeration: (x) => this.setExaggeration(x),
      setBuildings: (v) => {
        this.buildings = v;
        if (this.world?.map) this.world.map.group.visible = v;
      },
      setCamera: (m) => this.setCameraMode(m),
      preset: (p) => this.rig.preset(p),
      snapshot: () => void this.savePng(),
      toggleRecording: () => void this.toggleRecording(),
    });
    void fetchCatalog().then(
      (cat) => new SimPanel(this.panel.gui, cat, (id) => this.reloadRuns(id), entry.scenario_id),
    );
    if (params.has('nogui')) this.panel.gui.hide();
    if (params.has('nohud')) this.hud.visible = false;
    await this.selectRun(entry.id);
    const clockParam = params.get('t');
    if (clockParam) this.world?.clock.seekClock(clockParam);
    const stress = Number(params.get('stress') ?? 0);
    if (stress > 0 && this.world) this.world.sampler.stressTarget = stress;
    const view = params.get('view') as CameraPreset | null;
    this.rig.preset(view ?? 'overview', false);
    if (view) this.panel.state.view = view;
    this.ready = true;
    requestAnimationFrame((t) => this.loop(t));
  }

  /** Reload index.json (a new run was exported) and show run `id`. */
  async reloadRuns(id: string): Promise<void> {
    this.runs = await loadIndex(this.fetcher);
    this.panel.setRuns(this.runs, id);
    await this.selectRun(id);
  }

  async selectRun(id: string): Promise<void> {
    const entry = this.runs.find((r) => r.id === id);
    if (!entry) throw new Error(`běh ${id} není v index.json`);
    const title = describeScenario(entry.label);
    this.loading.hidden = false;
    this.loading.textContent = `Načítám ${title}…`;
    const run = await loadRun(entry, this.fetcher, (d, n) => {
      this.loading.textContent = `Načítám ${title}… ${d}/${n}`;
    });
    const prevT = this.world?.clock.t;
    this.buildWorld(run);
    const w = this.world!;
    if (prevT !== undefined) w.clock.seek(prevT);
    this.panel.setRun(id);
    this.panel.setTimeRange(w.clock.tMin, w.clock.tMax);
    this.hud.setRun(run, w.clock);
    this.hud.onSeek = (t) => w.clock.seek(t);
    this.loading.hidden = true;
  }

  private buildWorld(run: RunData): void {
    const old = this.world;
    if (old) {
      this.scene.remove(old.group);
      disposeTree(old.group);
    }
    const frame = RoadFrame.fromManifest(run.manifest, this.exaggeration);
    const layout = new RoadLayout(run.manifest);
    const group = new THREE.Group();
    const road = buildRoad(run.manifest, frame, layout);
    const props = buildProps(run.manifest, frame, layout, road.bays);
    props.labels.visible = this.labels;
    group.add(buildTerrain(frame), road.group, props.group, props.labels);
    const map = this.mapData
      ? buildMap(this.mapData, frame, (text) => {
          // village names keep their size on screen (readable from the overview too)
          const l = textSprite(text, {
            height: 0.05,
            color: '#1f2a1a',
            background: 'rgba(255,255,255,0.85)',
            font: '700 52px system-ui, sans-serif',
          });
          const mat = l.material as THREE.SpriteMaterial;
          mat.sizeAttenuation = false;
          mat.depthTest = false;
          l.renderOrder = 10;
          return l;
        })
      : null;
    if (map) {
      map.group.visible = this.buildings;
      group.add(map.group);
    }
    const sampler = new VehicleSampler(run, layout, road.bays);
    const layer = new VehicleLayer(run, frame, sampler.capacity);
    group.add(layer.group);
    const peds =
      run.manifest.pedestrians?.length && run.manifest.crossings
        ? new PedestrianLayer(run.manifest.pedestrians, run.manifest.crossings, frame, layout)
        : null;
    if (peds) group.add(peds.mesh);
    const decor: Decor = {
      count: 0,
      s: new Float32Array(DECOR_MAX),
      lateral: new Float32Array(DECOR_MAX),
      yaw: new Float32Array(DECOR_MAX),
    };
    this.scene.add(group);
    const kindLength = new Float32Array(16);
    for (const t of run.manifest.vehicle_types) kindLength[t.code] = t.length_m;
    const F = run.frames;
    const clock = old?.clock
      ? Object.assign(
          new PlaybackClock(F.t0, F.t0 + (F.count - 1) * F.dt, run.manifest.run.start_clock),
          {
            speed: old.clock.speed,
          },
        )
      : new PlaybackClock(F.t0, F.t0 + (F.count - 1) * F.dt, run.manifest.run.start_clock);
    if (!old) clock.speed = this.panel?.state.speed ?? 10;
    this.world = {
      run,
      frame,
      layout,
      group,
      props,
      sampler,
      layer,
      signal: new SignalTimeline(run.manifest.signal),
      clock,
      kindLength,
      peds,
      stubs: road.stubs,
      lots: road.lots,
      decor,
      map,
    };
    if (this.rig) this.rig.rebind(frame, layout, run.manifest);
    else this.rig = new CameraRig(this.camera, this.canvas, frame, layout, run.manifest);
  }

  /** Rebuild the static scene with a new vertical exaggeration (vehicles follow live). */
  setExaggeration(x: number): void {
    this.exaggeration = x;
    const w = this.world;
    if (!w) return;
    const t = w.clock.t;
    const playing = w.clock.playing;
    this.buildWorld(w.run);
    this.world!.clock.seek(t);
    this.world!.clock.playing = playing;
  }

  setCameraMode(m: 'orbit' | 'top' | 'follow'): void {
    if (m === 'top') this.rig.top(true);
    else if (m === 'orbit') this.rig.orbit();
    else if (this.selectedId >= 0) this.rig.follow(this.selectedId);
    else {
      this.rig.orbit();
      this.panel.setCameraMode('orbit');
      this.toast('Vyber vozidlo kliknutím, pak ho můžeš sledovat kamerou.');
    }
  }

  togglePlay(): void {
    const c = this.world?.clock;
    if (!c) return;
    if (!c.playing && c.t >= c.tMax) c.seek(c.tMin);
    c.playing = !c.playing;
    this.panel.setPlaying(c.playing);
  }

  /** Sample vehicles at the clock time and update all dynamic objects (no allocation). */
  update(): void {
    const w = this.world;
    if (!w) return;
    const t = w.clock.t;
    const st = w.sampler.sample(t);
    w.layer.colorMode = this.colorMode;
    w.layer.selectedId = this.selectedId;
    w.layer.hoveredId = this.hoveredId;
    this.fillDecor(w, t);
    w.layer.update(st, w.kindLength, w.decor, performance.now() / 1000);
    w.peds?.update(t);
    w.props.setSignal(w.signal.aspectAt(t));
    let followPos: THREE.Vector3 | null = null;
    let followDir: THREE.Vector3 | null = null;
    if (this.rig.mode === 'follow') {
      const i = w.layer.indexOf(this.rig.followId);
      if (i >= 0) {
        followPos = w.layer.frontOf(this.rig.followId, this.tmpV);
        followDir = w.frame.tangent(st.s[i], this.tmpD);
      }
    }
    this.rig.update(followPos, followDir);
    w.map?.update(this.camera.position, this.rig.controls.target);
    this.hud.update(w.clock, w.signal, this.colorMode);
    if (this.hoverDirty) this.updateHover();
    if (this.selectedId >= 0) this.updateInfo();
  }

  /** Cars waiting at the accesses (from the queue series) and parked cars (no allocation). */
  private fillDecor(w: World, t: number): void {
    const d = w.decor;
    d.count = 0;
    const put = (s: number, lat: number, yaw: number) => {
      if (d.count >= DECOR_MAX) return;
      d.s[d.count] = s;
      d.lateral[d.count] = lat;
      d.yaw[d.count] = yaw;
      d.count++;
    };
    for (const st of w.stubs) {
      const key = st.name === 'II/379' ? 'side_queue' : `access_queue_${st.name}`;
      const n = seriesAt(w.run.series, key, t);
      for (let k = 0; k < (Number.isFinite(n) ? Math.min(n, 9) : 0); k++) {
        // facing the main road, in the lane of the stub that leads to it
        put(st.s + 1.7 * st.sign, st.edge + st.sign * (2.5 + k * 6.5), (st.sign * Math.PI) / 2);
      }
    }
    const parked = seriesAt(w.run.series, 'parked', t);
    for (const lot of w.lots) {
      const n = Number.isFinite(parked) ? Math.min(parked, lot.slots.length) : 0;
      for (let k = 0; k < n; k++) {
        const slot = lot.slots[k];
        // nose towards the road, body centred on the stall (car 4.5 m)
        put(slot.s, slot.lat - lot.sign * 2.25, (lot.sign * Math.PI) / 2);
      }
    }
  }

  render(): void {
    this.renderer.render(this.scene, this.camera);
  }

  private loop(now: number): void {
    const dt = Math.min(0.1, (now - this.last) / 1000);
    this.last = now;
    const w = this.world;
    if (w) {
      const wasPlaying = w.clock.playing;
      w.clock.tick(dt);
      if (wasPlaying !== w.clock.playing) this.panel.setPlaying(w.clock.playing);
      this.panel.setTime(w.clock.t);
    }
    const c0 = performance.now();
    this.update();
    this.render();
    this.frameMs = performance.now() - c0;
    this.fpsFrames++;
    if (now - this.fpsT >= 1000) {
      this.fps = (this.fpsFrames * 1000) / (now - this.fpsT);
      this.fpsFrames = 0;
      this.fpsT = now;
    }
    requestAnimationFrame((t) => this.loop(t));
  }

  // ------------------------------------------------------------------ picking / info

  private installInput(): void {
    let down: [number, number] | null = null;
    this.canvas.addEventListener('pointerdown', (e) => (down = [e.clientX, e.clientY]));
    this.canvas.addEventListener('pointerup', (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;
      this.pick(e.clientX, e.clientY);
    });
    this.canvas.addEventListener('pointermove', (e) => {
      if (e.buttons) return; // dragging the camera
      this.hoverAt = [e.clientX, e.clientY];
      this.hoverDirty = true;
    });
    this.canvas.addEventListener('pointerleave', () => {
      this.hoverAt = null;
      this.hoverDirty = true;
    });
    window.addEventListener('keydown', (e) => {
      if (e.code === 'Escape' && this.selectedId >= 0) this.deselect();
    });
    window.addEventListener('keydown', (e) => {
      if ((e.target as HTMLElement).tagName === 'INPUT') return;
      const c = this.world?.clock;
      if (!c) return;
      if (e.code === 'Space') {
        e.preventDefault();
        this.togglePlay();
      } else if (e.code === 'ArrowRight') c.seek(c.t + (e.shiftKey ? 60 : 1));
      else if (e.code === 'ArrowLeft') c.seek(c.t - (e.shiftKey ? 60 : 1));
    });
  }

  private hitAt(x: number, y: number) {
    const w = this.world;
    if (!w) return null;
    const r = this.canvas.getBoundingClientRect();
    this.pointer.set(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
    this.raycaster.setFromCamera(this.pointer, this.camera);
    return w.layer.pick(this.raycaster);
  }

  private pick(x: number, y: number): void {
    const hit = this.hitAt(x, y);
    if (!hit) {
      this.deselect();
      return;
    }
    this.selectedId = hit.id;
    this.updateInfo();
  }

  private deselect(): void {
    this.selectedId = -1;
    this.card.hide();
    if (this.rig.mode === 'follow') {
      this.rig.orbit();
      this.panel.setCameraMode('orbit');
    }
  }

  /** Hover: lighten the vehicle under the pointer and show its type next to the cursor. */
  private updateHover(): void {
    this.hoverDirty = false;
    const w = this.world;
    const hit = w && this.hoverAt ? this.hitAt(this.hoverAt[0], this.hoverAt[1]) : null;
    this.hoveredId = hit ? hit.id : -1;
    this.canvas.style.cursor = hit ? 'pointer' : '';
    if (!hit || !w || !this.hoverAt) {
      this.tip.hidden = true;
      return;
    }
    const name =
      w.run.manifest.vehicle_types.find((t) => t.code === w.sampler.out.kind[hit.index])?.name ??
      '';
    const color = `#${(KIND_COLORS[name] ?? 0x888888).toString(16).padStart(6, '0')}`;
    this.tip.innerHTML = `${vehicleIcon(name, color, 14)}<span>${KIND_LABELS[name] ?? name}, ${Math.round(w.sampler.out.v[hit.index] * 3.6)} km/h</span>`;
    this.tip.style.transform = `translate(${this.hoverAt[0] + 14}px, ${this.hoverAt[1] + 16}px)`;
    this.tip.hidden = false;
  }

  private toast(text: string): void {
    this.toastEl.textContent = text;
    this.toastEl.hidden = false;
    clearTimeout(this.toastTimer);
    this.toastTimer = window.setTimeout(() => (this.toastEl.hidden = true), 3000);
  }

  private updateInfo(): void {
    const w = this.world;
    if (!w) return;
    const id = this.selectedId;
    const st = w.sampler.out;
    let i = -1;
    for (let k = 0; k < st.count; k++) if (st.id[k] === id) i = k;
    const s = i >= 0 ? st.s[i] : NaN;
    const lane =
      i >= 0 && w.layout.lanesAt(s) > 1 && Math.abs(st.lateral[i] - w.layout.laneCentre(s, 1)) < 1
        ? 'levý stoupací pruh'
        : 'pravý pruh';
    const where =
      i < 0
        ? 'mimo úsek'
        : st.inBay[i]
          ? `v zálivu zastávky, ${Math.round(s)} m od Lažan`
          : `${Math.round(s)} m od začátku Lažan, ${lane}`;
    this.card.onClose = () => this.deselect();
    this.card.onFollow = (follow) => {
      if (follow) {
        this.rig.follow(id);
        this.panel.setCameraMode('follow');
      } else {
        this.rig.orbit();
        this.panel.setCameraMode('orbit');
      }
    };
    this.card.update(w.run, {
      id,
      t: w.clock.t,
      speedMs: i >= 0 ? st.v[i] : null,
      s: i >= 0 ? s : null,
      where,
      following: this.rig.mode === 'follow' && this.rig.followId === id,
    });
  }

  // ------------------------------------------------------------------ capture

  private fileStem(): string {
    const w = this.world!;
    return `i43_${w.run.manifest.run.id}_${w.clock.clock().replace(/:/g, '-')}`;
  }

  async savePng(): Promise<void> {
    const blob = await snapshot(this.canvas, () => {
      this.update();
      this.render();
    });
    download(blob, `${this.fileStem()}.png`);
  }

  async toggleRecording(): Promise<void> {
    if (this.recorder.recording) {
      const blob = await this.recorder.stop();
      this.panel.setRecording(false);
      download(blob, `${this.fileStem()}.webm`);
    } else {
      this.recorder.start(this.canvas, 60);
      this.panel.setRecording(true);
    }
  }
}

// ---------------------------------------------------------------------- automation API

const app = new App();

/** API for scripts/record.mjs (Playwright): deterministic rendering, capture and checks. */
const api = {
  get ready() {
    return app.ready;
  },
  get error() {
    return app.error;
  },
  runs: () => app.runs.map((r) => r.id),
  loadRun: (id: string) => app.selectRun(id),
  info: () => {
    const w = app.world!;
    return {
      t0: w.clock.tMin,
      t1: w.clock.tMax,
      startClock: w.run.manifest.run.start_clock,
      frames: w.run.frames.count,
    };
  },
  setClock: (clock: string) => app.world!.clock.seekClock(clock),
  setTime: (t: number) => app.world!.clock.seek(t),
  setSpeed: (x: number) => (app.world!.clock.speed = x),
  play: () => {
    if (!app.world!.clock.playing) app.togglePlay();
  },
  pause: () => {
    if (app.world!.clock.playing) app.togglePlay();
  },
  preset: (p: CameraPreset) => app.rig.preset(p, false),
  setColorMode: (m: ColorMode) => (app.colorMode = m),
  /** Render time t now and return the canvas as a PNG data URL. */
  renderAt: (t: number): string => {
    app.world!.clock.playing = false;
    app.world!.clock.seek(t);
    for (let i = 0; i < 3; i++) app.update(); // let orbit damping settle
    app.render();
    return app.canvas.toDataURL('image/png');
  },
  /** Play `seconds` of simulation at `speed` while recording; resolves with base64 WebM. */
  recordWebm: async (fromT: number, seconds: number, speed: number): Promise<string> => {
    const c = app.world!.clock;
    c.seek(fromT);
    c.speed = speed;
    app.recorder.start(app.canvas, 30);
    c.playing = true;
    await new Promise<void>((resolve) => {
      const check = () =>
        c.t >= fromT + seconds || !c.playing ? resolve() : requestAnimationFrame(check);
      requestAnimationFrame(check);
    });
    c.playing = false;
    return blobToBase64(await app.recorder.stop());
  },
  /** Measure rendering fps while playing for `ms` milliseconds. */
  measureFps: async (
    ms: number,
    speed: number,
  ): Promise<{
    fps: number;
    frames: number;
    maxDrawn: number;
    cpuMeanMs: number;
    cpuMaxMs: number;
  }> => {
    const c = app.world!.clock;
    c.speed = speed;
    c.playing = true;
    let frames = 0;
    let maxDrawn = 0;
    let cpuSum = 0;
    let cpuMax = 0;
    const t0 = performance.now();
    await new Promise<void>((resolve) => {
      const step = () => {
        frames++;
        maxDrawn = Math.max(maxDrawn, app.world!.sampler.out.count);
        cpuSum += app.frameMs;
        cpuMax = Math.max(cpuMax, app.frameMs);
        if (performance.now() - t0 < ms) requestAnimationFrame(step);
        else resolve();
      };
      requestAnimationFrame(step);
    });
    c.playing = false;
    return {
      fps: (frames * 1000) / (performance.now() - t0),
      frames,
      maxDrawn,
      cpuMeanMs: cpuSum / frames,
      cpuMaxMs: cpuMax,
    };
  },
  /** Drawn vehicles at time t, projected back from 3D onto the axis (verification). */
  drawnAt: (t: number) => {
    const w = app.world!;
    w.clock.playing = false;
    w.clock.seek(t);
    app.update();
    return w.layer.drawn().map((d) => {
      const p = w.frame.project(d.x, d.z);
      return { id: d.id, s: p.s, lateral: p.lateral, inBay: w.sampler.out.inBay[d.index] };
    });
  },
  /** Lamp state of the rendered signal at each time (true = red). */
  signalAt: (times: number[]) => {
    const w = app.world!;
    w.clock.playing = false;
    return times.map((t) => {
      w.clock.seek(t);
      app.update();
      return w.props.signalShowsRed();
    });
  },
  /** Stationing of drawn infrastructure, recovered from 3D positions. */
  layoutCheck: () => {
    const w = app.world!;
    const L = w.layout;
    const v = new THREE.Vector3();
    const head = w.props.signalHead;
    let signalS = NaN;
    if (head) {
      head.getWorldPosition(v);
      signalS = w.frame.project(v.x, v.z).s;
    }
    const lanesAt = (s: number) => L.lanesAt(s);
    return {
      p2: L.p2,
      p3: L.p3,
      p4: L.p4,
      lanes: { 1240: lanesAt(1240), 1250: lanesAt(1250), 1800: lanesAt(1800), 1945: lanesAt(1945) },
      climbFraction: {
        1247.7: L.climbFraction(1247.7),
        1781.7: L.climbFraction(1781.7),
        1860: L.climbFraction(1860),
        1939.5: L.climbFraction(1939.5),
      },
      signalHeadS: signalS,
      signalS: w.run.manifest.signal?.s_m ?? NaN,
      fromOsm: w.run.manifest.axis !== null,
    };
  },
  fps: () => app.fps,
  /** Select a vehicle (shows its card); `follow` also attaches the camera. */
  select: (id: number, follow = false) => {
    app.selectedId = id;
    if (follow) app.rig.follow(id);
    app.update();
    return app.world!.layer.indexOf(id) >= 0;
  },
  /** Ids of drawn vehicles of a type (data name), nearest to stationing `s` first. */
  vehiclesOfKind: (name: string, s = 0) => {
    const w = app.world!;
    const code = w.run.manifest.vehicle_types.find((t) => t.name === name)?.code ?? -1;
    const st = w.sampler.out;
    const out: { id: number; s: number }[] = [];
    for (let i = 0; i < st.count; i++)
      if (st.kind[i] === code) out.push({ id: st.id[i], s: st.s[i] });
    return out.sort((a, b) => Math.abs(a.s - s) - Math.abs(b.s - s));
  },
  /** Camera at stationing s (screenshots of one place, e.g. the start of the climbing lane). */
  look: (s: number, back = 60, side = -30, up = 45) => app.rig.look({ s, back, side, up }),
  /** Manifest of the run shown now (checks after a simulation from the panel). */
  manifest: () => app.world!.run.manifest,
};

declare global {
  interface Window {
    __i43: typeof api;
  }
}
window.__i43 = api;

app.init().catch((e: unknown) => {
  app.error = String(e);
  app.loading.textContent = `Chyba: ${String(e)}`;
  console.error(e);
});
