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
  exaggeration: number;
  camera: 'orbit' | 'top' | 'follow';
}

/** Control panel (lil-gui): run, playback, view, camera, capture. */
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
    this.gui = new GUI({ title: 'I/43 přehrávač', width: 340 });
    this.state = {
      run: current,
      speed: 10,
      time: 0,
      jump: '7:30',
      color: 'kind',
      labels: true,
      exaggeration: 1,
      camera: 'orbit',
    };
    const s = this.state;
    const fRun = this.gui.addFolder('Běh');
    this.runCtrl = fRun
      .add(s, 'run', Panel.runOptions(runs))
      .name('běh (public/runs)')
      .onChange((id: string) => a.selectRun(id));

    const fPlay = this.gui.addFolder('Přehrávání');
    const btn = {
      play: () => a.togglePlay(),
      jumpTo: () => {
        if (!a.seekClock(s.jump)) alert(`Čas ${s.jump} je mimo běh.`);
      },
    };
    this.playCtrl = fPlay.add(btn, 'play').name('▶ přehrát / pauza (mezerník)');
    fPlay
      .add(s, 'speed', 1, 60, 1)
      .name('rychlost ×')
      .onChange((x: number) => a.setSpeed(x));
    this.timeCtrl = fPlay
      .add(s, 'time', 0, 1, 1)
      .name('čas [s od startu]')
      .onChange((t: number) => a.seek(t));
    fPlay.add(s, 'jump').name('skok na čas (H:MM)');
    fPlay.add(btn, 'jumpTo').name('⤳ skočit');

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
      .add(s, 'exaggeration', 1, 5, 0.5)
      .name('převýšení ×')
      .onFinishChange((x: number) => a.setExaggeration(x));

    const fCam = this.gui.addFolder('Kamera');
    fCam
      .add(s, 'camera', { orbit: 'orbit', shora: 'top', 'sledovat vybrané': 'follow' })
      .name('režim')
      .onChange((m: PanelState['camera']) => a.setCamera(m))
      .listen();
    const presets = Object.fromEntries(
      (Object.keys(PRESET_LABELS) as CameraPreset[]).map((p) => [p, () => a.preset(p)]),
    );
    for (const p of Object.keys(PRESET_LABELS) as CameraPreset[]) {
      fCam.add(presets, p).name(`◎ ${PRESET_LABELS[p]}`);
    }

    this.gui
      .add({ open: () => window.open('./compare.html', '_blank') }, 'open')
      .name('📊 Porovnání scénářů (grafy)');
    const fCap = this.gui.addFolder('Export').close();
    const cap = { png: () => a.snapshot(), rec: () => a.toggleRecording() };
    fCap.add(cap, 'png').name('📷 snímek PNG');
    this.recCtrl = fCap.add(cap, 'rec').name('⏺ nahrávat WebM');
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

  static runOptions(runs: RunIndexEntry[]): Record<string, string> {
    return Object.fromEntries(
      runs.map((r) => [
        r.id === 'sample_S0' ? `ukázka S0 · seed ${r.seed}` : `${r.label} · seed ${r.seed}`,
        r.id,
      ]),
    );
  }

  /** Replace the list of runs (after a new simulation) and select `current`. */
  setRuns(runs: RunIndexEntry[], current: string): void {
    this.state.run = current;
    this.runCtrl = this.runCtrl
      .options(Panel.runOptions(runs))
      .name('běh (public/runs)')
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
