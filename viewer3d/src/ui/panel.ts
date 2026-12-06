import GUI, { type Controller } from 'lil-gui';
import type { RunIndexEntry } from '../data/types';
import { PRESET_LABELS, type CameraPreset } from '../camera/controls';
import type { ColorMode } from '../scene/vehicles';

/** Actions the panel can trigger (implemented by the app). */
export interface PanelActions {
  selectRun(id: string): void;
  togglePlay(): void;
  setSpeed(x: number): void;
  seek(t: number): void;
  seekClock(clock: string): boolean;
  setColorMode(m: ColorMode): void;
  setLabels(v: boolean): void;
  setExaggeration(x: number): void;
  setBuildings(v: boolean): void;
  setCamera(mode: 'orbit' | 'top' | 'follow'): void;
  preset(p: CameraPreset): void;
  snapshot(): void;
  toggleRecording(): void;
}

export interface PanelState {
  run: string;
  speed: number;
  time: number;
  jump: string;
  color: ColorMode;
  labels: boolean;
  buildings: boolean;
  exaggeration: number;
  camera: 'orbit' | 'top' | 'follow';
  view: CameraPreset;
}

/** Default vertical exaggeration of the terrain and road (the climb reads better at 1,5×). */
export const DEFAULT_EXAGGERATION = 1.5;

/**
 * Control panel (lil-gui), from the most used down: run, playback, camera; view settings,
 * simulation (added by SimPanel) and export are folded away.
 */
export class Panel {
  readonly gui: GUI;
  readonly state: PanelState;
  private timeCtrl: Controller;
  private playCtrl: Controller;
  private recCtrl: Controller;
  private runCtrl: Controller;

  constructor(
    runs: RunIndexEntry[],
    current: string,
    private readonly actions: PanelActions,
  ) {
    const a = actions;
    this.gui = new GUI({ title: 'I/43 přehrávač', width: 320 });
    this.state = {
      run: current,
      speed: 10,
      time: 0,
      jump: '7:30',
      color: 'kind',
      labels: true,
      buildings: true,
      exaggeration: DEFAULT_EXAGGERATION,
      camera: 'orbit',
      view: 'overview',
    };
    const s = this.state;
    this.runCtrl = this.gui
      .add(s, 'run', Panel.runOptions(runs))
      .name('běh')
      .onChange((id: string) => a.selectRun(id));

    const fPlay = this.gui.addFolder('Přehrávání');
    this.playCtrl = fPlay.add({ play: () => a.togglePlay() }, 'play').name('▶ přehrát (mezerník)');
    fPlay
      .add(s, 'speed', 1, 60, 1)
      .name('rychlost ×')
      .onChange((x: number) => a.setSpeed(x));
    this.timeCtrl = fPlay
      .add(s, 'time', 0, 1, 1)
      .name('posun [s]')
      .onChange((t: number) => a.seek(t));
    fPlay
      .add(s, 'jump')
      .name('skok na čas (Enter)')
      .onFinishChange((clock: string) => {
        if (!a.seekClock(clock)) alert(`Čas ${clock} je mimo běh.`);
      });

    const fCam = this.gui.addFolder('Kamera');
    fCam
      .add(
        s,
        'view',
        Object.fromEntries(
          (Object.keys(PRESET_LABELS) as CameraPreset[]).map((p) => [PRESET_LABELS[p], p]),
        ),
      )
      .name('pohled')
      .onChange((p: CameraPreset) => a.preset(p));
    fCam
      .add(s, 'camera', { volně: 'orbit', shora: 'top', 'sledovat vybrané': 'follow' })
      .name('režim')
      .onChange((m: PanelState['camera']) => a.setCamera(m))
      .listen();

    const fView = this.gui.addFolder('Zobrazení').close();
    fView
      .add(s, 'color', { 'podle typu': 'kind', 'podle rychlosti': 'speed' })
      .name('barva vozidel')
      .onChange((m: ColorMode) => a.setColorMode(m));
    fView
      .add(s, 'labels')
      .name('popisky a staničení')
      .onChange((v: boolean) => a.setLabels(v));
    fView
      .add(s, 'buildings')
      .name('budovy (OpenStreetMap)')
      .onChange((v: boolean) => a.setBuildings(v));
    fView
      .add(s, 'exaggeration', 1, 5, 0.5)
      .name('převýšení ×')
      .onFinishChange((x: number) => a.setExaggeration(x));

    const fCap = this.gui.addFolder('Export').close();
    const cap = { png: () => a.snapshot(), rec: () => a.toggleRecording() };
    fCap.add(cap, 'png').name('📷 snímek PNG');
    this.recCtrl = fCap.add(cap, 'rec').name('⏺ nahrávat WebM');

    this.gui
      .add({ open: () => window.open('./compare.html', '_blank') }, 'open')
      .name('📊 Porovnání scénářů (grafy)');
  }

  setTimeRange(t0: number, t1: number): void {
    this.timeCtrl.min(t0).max(t1);
  }

  setTime(t: number): void {
    this.state.time = Math.round(t);
    this.timeCtrl.updateDisplay();
  }

  setPlaying(playing: boolean): void {
    this.playCtrl.name(playing ? '❚❚ pauza (mezerník)' : '▶ přehrát (mezerník)');
  }

  setRecording(rec: boolean): void {
    this.recCtrl.name(rec ? '⏹ zastavit nahrávání' : '⏺ nahrávat WebM');
  }

  /** „S0 · seed 43“ (the sample: „ukázka S0 · 7:00–7:30“); the time range is in the HUD. */
  static runOptions(runs: RunIndexEntry[]): Record<string, string> {
    const hm = (c: string) => c.slice(0, 5).replace(/^0/, '');
    return Object.fromEntries(
      runs.map((r) => [
        r.id === 'sample_S0'
          ? `ukázka S0 · ${hm(r.from)}–${hm(r.to)}`
          : `${r.label} · seed ${r.seed}`,
        r.id,
      ]),
    );
  }

  /** Replace the list of runs (after a new simulation) and select `current`. */
  setRuns(runs: RunIndexEntry[], current: string): void {
    this.state.run = current;
    this.runCtrl = this.runCtrl
      .options(Panel.runOptions(runs))
      .name('běh')
      .onChange((id: string) => this.actions.selectRun(id));
  }

  setRun(id: string): void {
    this.state.run = id;
    this.runCtrl.updateDisplay();
  }

  setCameraMode(m: PanelState['camera']): void {
    this.state.camera = m;
  }
}
