import { seriesAt } from '../data/loader';
import type { RunData } from '../data/types';
import type { PlaybackClock } from '../playback/clock';
import type { SignalTimeline } from '../playback/events';
import {
  KIND_COLORS,
  KIND_LABELS,
  SPEED_MAX_MS,
  SPEED_RAMP,
  type ColorMode,
} from '../scene/vehicles';
import { PED_COLORS, PED_LABELS } from '../scene/pedestrians';
import { vehicleIcon } from './icons';
import { describeScenario } from '../scenarioLabels';

const hex = (c: number) => `#${c.toString(16).padStart(6, '0')}`;

function rampRgb(): Uint8ClampedArray {
  const n = 64;
  const out = new Uint8ClampedArray(n * 3);
  for (let i = 0; i < n; i++) {
    const x = (i / (n - 1)) * (SPEED_RAMP.length - 1);
    const j = Math.min(SPEED_RAMP.length - 2, Math.floor(x));
    const f = x - j;
    for (let c = 0; c < 3; c++) {
      const a = (SPEED_RAMP[j] >> (16 - 8 * c)) & 255;
      const b = (SPEED_RAMP[j + 1] >> (16 - 8 * c)) & 255;
      out[i * 3 + c] = a + (b - a) * f;
    }
  }
  return out;
}

const fmt = (x: number) => (Number.isFinite(x) ? `${Math.round(x)}` : '–');

/**
 * Informační překryv (HUD): stavový panel (hodiny, semafor, počty vozidel, kolony) vlevo nahoře;
 * legenda se siluetami vozidel a časoprostorový diagram vlevo dole (kliknutí = skok v čase).
 */
export class Hud {
  private readonly status: HTMLElement;
  private readonly legend: HTMLElement;
  private readonly st: HTMLCanvasElement;
  private readonly fields: Record<string, HTMLElement> = {};
  private image: HTMLCanvasElement | null = null;
  private run: RunData | null = null;
  private lastLegend: ColorMode | null = null;
  private lastValues: Record<string, string> = {};
  onSeek: (t: number) => void = () => {};

  constructor(private readonly root: HTMLElement) {
    root.innerHTML = `
      <section class="panel status" aria-label="Stav simulace">
        <div class="clock-row">
          <div class="clock" data-f="clock">–</div>
          <div class="signal" data-f="signal"><span class="lamp"></span><span data-f="signalText">–</span></div>
        </div>
        <div class="run" data-f="run"></div>
        <dl class="stats">
          <div><dt>ve vozovce</dt><dd data-f="onRoad">–</dd></div>
          <div><dt>čeká před Lažany</dt><dd data-f="entry">–</dd></div>
          <div><dt>kolona před spojením</dt><dd><span data-f="qMerge">–</span> m</dd></div>
          <div><dt>kolona před semaforem</dt><dd><span data-f="qSignal">–</span> m</dd></div>
          <div data-f="sideBox"><dt>čeká na II/379</dt><dd data-f="side">–</dd></div>
          <div data-f="pedBox"><dt>lidé na přechodech</dt><dd><span data-f="pedOn">–</span><small> jde, </small><span data-f="pedWait">–</span><small> čeká</small></dd></div>
          <div data-f="parkBox"><dt>zaparkováno</dt><dd data-f="parked">–</dd></div>
        </dl>
      </section>
      <section class="panel bottom" aria-label="Legenda a časoprostorový diagram">
        <div class="legend" data-f="legend"></div>
        <canvas width="1040" height="260" aria-label="Časoprostorový diagram, klik přeskočí na čas"></canvas>
        <p class="caption">Časoprostorový diagram celého běhu, barva = rychlost. Kliknutím přeskočíš na daný čas.</p>
      </section>`;
    root.querySelectorAll<HTMLElement>('[data-f]').forEach((el) => {
      this.fields[el.dataset.f!] = el;
    });
    this.status = root.querySelector('.status')!;
    this.legend = this.fields.legend;
    this.st = root.querySelector('canvas')!;
    this.st.addEventListener('click', (e) => {
      if (!this.run) return;
      const r = this.st.getBoundingClientRect();
      const { x0, x1 } = this.plotBox();
      const fx = ((e.clientX - r.left) / r.width) * this.st.width;
      const F = this.run.frames;
      const k = ((fx - x0) / (x1 - x0)) * (F.count - 1);
      this.onSeek(F.t0 + Math.min(F.count - 1, Math.max(0, k)) * F.dt);
    });
  }

  private plotBox() {
    return { x0: 64, x1: this.st.width - 8, y0: 8, y1: this.st.height - 34 };
  }

  setRun(run: RunData, clock: PlaybackClock): void {
    this.run = run;
    this.lastLegend = null;
    this.lastValues = {};
    this.image = this.buildImage(run, clock);
    const r = run.manifest.run;
    const cell = String(r.cell_length_m).replace('.', ',');
    this.set('run', `${describeScenario(r.label)} · buňka ${cell} m (seed ${r.seed})`);
    this.fields.sideBox.hidden = !run.series.columns.side_queue;
    this.fields.pedBox.hidden = !run.series.columns.pedestrians_on_road;
    this.fields.parkBox.hidden = !run.series.columns.parked;
  }

  private set(key: string, value: string): void {
    if (this.lastValues[key] === value) return;
    this.lastValues[key] = value;
    this.fields[key].textContent = value;
  }

  private buildImage(run: RunData, clock: PlaybackClock): HTMLCanvasElement {
    const W = this.st.width;
    const H = this.st.height;
    const c = document.createElement('canvas');
    c.width = W;
    c.height = H;
    const ctx = c.getContext('2d')!;
    ctx.fillStyle = '#23262a';
    ctx.fillRect(0, 0, W, H);
    const { x0, x1, y0, y1 } = this.plotBox();
    const pw = x1 - x0;
    const ph = y1 - y0;
    const img = ctx.getImageData(x0, y0, pw, ph);
    const ramp = rampRgb();
    const F = run.frames;
    const L = run.manifest.run.road_length_m;
    for (let x = 0; x < pw; x++) {
      const k = Math.round((x / Math.max(1, pw - 1)) * (F.count - 1));
      for (let r = F.offsets[k]; r < F.offsets[k + 1]; r++) {
        const y = ph - 1 - Math.floor((Math.min(L, Math.max(0, F.s[r])) / L) * (ph - 1));
        const ci = Math.round(Math.min(1, F.v[r] / SPEED_MAX_MS) * 63) * 3;
        const p = (y * pw + x) * 4;
        img.data[p] = ramp[ci];
        img.data[p + 1] = ramp[ci + 1];
        img.data[p + 2] = ramp[ci + 2];
        img.data[p + 3] = 255;
      }
    }
    ctx.putImageData(img, x0, y0);
    ctx.font = '500 20px "Overpass Variable", system-ui, sans-serif';
    ctx.textBaseline = 'middle';
    const marks: [string, string][] = [
      ['lane_start', 'P2'],
      ['lane_end', 'P4'],
      ['signalized_crossing', 'P6'],
    ];
    for (const [kind, label] of marks) {
      const p = run.manifest.points.find((q) => q.kind === kind);
      if (!p) continue;
      const y = y0 + ph - 1 - (p.s_m / L) * (ph - 1);
      ctx.strokeStyle = 'rgba(243,242,238,0.28)';
      ctx.setLineDash([5, 5]);
      ctx.beginPath();
      ctx.moveTo(x0, y);
      ctx.lineTo(x1, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = '#c9ccd1';
      ctx.fillText(label, 10, y);
    }
    ctx.textBaseline = 'top';
    const t0 = F.t0;
    const t1 = F.t0 + (F.count - 1) * F.dt;
    const span = Math.max(1, t1 - t0);
    const stepS = span > 5400 ? 1800 : span > 1800 ? 900 : span > 600 ? 300 : 60;
    const first = Math.ceil((clock.startClockS + t0) / stepS) * stepS - clock.startClockS;
    for (let t = first; t <= t1; t += stepS) {
      const x = x0 + ((t - t0) / span) * pw;
      ctx.fillText(clock.clockOf(t, false), Math.min(x1 - 50, Math.max(x0, x - 22)), y1 + 9);
    }
    return c;
  }

  update(clock: PlaybackClock, signal: SignalTimeline, mode: ColorMode): void {
    const run = this.run;
    if (!run) return;
    const t = clock.t;
    this.set('clock', clock.clock());
    this.status.classList.toggle('warmup', t < run.manifest.run.warmup_s);
    const hasSignal = run.manifest.signal !== null;
    const aspect = hasSignal ? signal.aspectAt(t) : null;
    this.fields.signal.dataset.state = aspect ?? 'off';
    this.set(
      'signalText',
      !hasSignal
        ? run.manifest.crossings?.some((c) => c.kind === 'underpass')
          ? 'podchod místo semaforu'
          : 'semafor vypnutý'
        : aspect === 'red'
          ? `červená, ještě ${Math.ceil(signal.redRemaining(t))} s`
          : aspect === 'red_yellow'
            ? `červená + žlutá, ještě ${Math.ceil(signal.redRemaining(t))} s`
            : aspect === 'yellow'
              ? 'žlutá'
              : 'zelená',
    );
    this.set('onRoad', fmt(seriesAt(run.series, 'on_road', t)));
    this.set('entry', fmt(seriesAt(run.series, 'entry_queue', t)));
    this.set('qMerge', fmt(seriesAt(run.series, 'queue_spojeni_m', t)));
    this.set('qSignal', fmt(seriesAt(run.series, 'queue_semafor_m', t)));
    if (run.series.columns.side_queue) this.set('side', fmt(seriesAt(run.series, 'side_queue', t)));
    if (run.series.columns.pedestrians_on_road) {
      this.set('pedOn', fmt(seriesAt(run.series, 'pedestrians_on_road', t)));
      this.set('pedWait', fmt(seriesAt(run.series, 'pedestrians_waiting', t)));
    }
    if (run.series.columns.parked) this.set('parked', fmt(seriesAt(run.series, 'parked', t)));
    if (mode !== this.lastLegend) {
      this.legend.innerHTML =
        mode === 'kind'
          ? Object.entries(KIND_COLORS)
              .map(
                ([k, c]) =>
                  `<span class="key">${vehicleIcon(k, hex(c), 16)}<span>${KIND_LABELS[k]}</span></span>`,
              )
              .join('') +
            PED_COLORS.map(
              (c, i) =>
                `<span class="key"><i class="ped" style="background:${hex(c)}"></i>chodec ${PED_LABELS[i]}</span>`,
            ).join('')
          : `<span class="key">stojí</span><span class="ramp" style="background:linear-gradient(90deg,${SPEED_RAMP.map(hex).join(',')})"></span><span class="key">${Math.round(SPEED_MAX_MS * 3.6)} km/h a víc</span>`;
      this.lastLegend = mode;
    }
    this.drawSpaceTime(t);
  }

  private drawSpaceTime(t: number): void {
    const run = this.run;
    if (!run || !this.image) return;
    const ctx = this.st.getContext('2d')!;
    ctx.drawImage(this.image, 0, 0);
    const { x0, x1, y0, y1 } = this.plotBox();
    const F = run.frames;
    const f = (t - F.t0) / Math.max(1e-9, (F.count - 1) * F.dt);
    const x = x0 + Math.min(1, Math.max(0, f)) * (x1 - x0);
    ctx.strokeStyle = '#f2b705';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(x, y0);
    ctx.lineTo(x, y1);
    ctx.stroke();
  }

  set visible(v: boolean) {
    this.root.hidden = !v;
  }
}
