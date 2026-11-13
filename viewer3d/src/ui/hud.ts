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

/**
 * Head-up display: clock, vehicle counts, signal state, queue lengths, colour legend and a
 * mini space–time diagram (built once per run; a cursor shows the current time, click = seek).
 */
export class Hud {
  private readonly root: HTMLElement;
  private readonly text: HTMLElement;
  private readonly legend: HTMLElement;
  private readonly st: HTMLCanvasElement;
  private image: HTMLCanvasElement | null = null;
  private run: RunData | null = null;
  private lastText = '';
  private lastLegend: ColorMode | null = null;
  onSeek: (t: number) => void = () => {};

  constructor(root: HTMLElement) {
    this.root = root;
    root.innerHTML = `
      <div class="hud-card">
        <div class="hud-text"></div>
        <div class="hud-legend"></div>
      </div>
      <div class="hud-card hud-st">
        <div class="hud-st-title">Časoprostorový diagram (rychlost, oba pruhy) — klik = skok v čase</div>
        <canvas width="1040" height="300"></canvas>
      </div>`;
    this.text = root.querySelector('.hud-text')!;
    this.legend = root.querySelector('.hud-legend')!;
    this.st = root.querySelector('canvas')!;
    this.st.addEventListener('click', (e) => {
      if (!this.run) return;
      const r = this.st.getBoundingClientRect();
      const fx = (e.clientX - r.left) / r.width;
      const { x0, x1 } = this.plotBox();
      const f = ((fx * this.st.width - x0) / (x1 - x0)) * (this.run.frames.count - 1);
      this.onSeek(
        this.run.frames.t0 +
          Math.min(this.run.frames.count - 1, Math.max(0, f)) * this.run.frames.dt,
      );
    });
  }

  private plotBox() {
    return { x0: 70, x1: this.st.width - 10, y0: 10, y1: this.st.height - 34 };
  }

  setRun(run: RunData, clock: PlaybackClock): void {
    this.run = run;
    this.lastText = '';
    this.lastLegend = null;
    this.image = this.buildImage(run, clock);
  }

  private buildImage(run: RunData, clock: PlaybackClock): HTMLCanvasElement {
    const W = this.st.width;
    const H = this.st.height;
    const c = document.createElement('canvas');
    c.width = W;
    c.height = H;
    const ctx = c.getContext('2d')!;
    ctx.fillStyle = '#fcfcfb';
    ctx.fillRect(0, 0, W, H);
    const { x0, x1, y0, y1 } = this.plotBox();
    const pw = x1 - x0;
    const ph = y1 - y0;
    const img = ctx.getImageData(x0, y0, pw, ph);
    const ramp = rampRgb();
    const F = run.frames;
    const L = run.manifest.run.road_length_m;
    // one recorded tick per pixel column: trajectories stay readable as dotted lines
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
    // axes and key stations
    ctx.strokeStyle = '#c3c2b7';
    ctx.lineWidth = 1;
    ctx.strokeRect(x0 - 0.5, y0 - 0.5, pw + 1, ph + 1);
    ctx.font = '20px system-ui, sans-serif';
    ctx.fillStyle = '#52514e';
    ctx.textBaseline = 'middle';
    const marks = run.manifest.points.filter((p) =>
      ['lane_start', 'lane_end', 'signalized_crossing'].includes(p.kind),
    );
    for (const p of marks) {
      const y = y0 + ph - 1 - (p.s_m / L) * (ph - 1);
      ctx.strokeStyle = 'rgba(82,81,78,0.35)';
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(x0, y);
      ctx.lineTo(x1, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillText(p.code, 8, y);
    }
    ctx.textBaseline = 'top';
    const t0 = F.t0;
    const t1 = F.t0 + (F.count - 1) * F.dt;
    const span = t1 - t0;
    const stepS = span > 5400 ? 1800 : span > 1800 ? 900 : span > 600 ? 300 : 60;
    const first = Math.ceil((clock.startClockS + t0) / stepS) * stepS - clock.startClockS;
    for (let t = first; t <= t1; t += stepS) {
      const x = x0 + ((t - t0) / span) * pw;
      ctx.fillText(clock.clockOf(t, false), Math.min(x1 - 46, Math.max(x0, x - 22)), y1 + 8);
    }
    return c;
  }

  update(clock: PlaybackClock, signal: SignalTimeline, mode: ColorMode, drawn: number): void {
    const run = this.run;
    if (!run) return;
    const t = clock.t;
    const onRoad = seriesAt(run.series, 'on_road', t);
    const entry = seriesAt(run.series, 'entry_queue', t);
    const qMerge = seriesAt(run.series, 'queue_spojeni_m', t);
    const qSignal = seriesAt(run.series, 'queue_semafor_m', t);
    const hasSignal = run.manifest.signal !== null;
    const red = hasSignal && signal.isRed(t);
    const remaining = signal.redRemaining(t);
    const fmt = (x: number) => (Number.isFinite(x) ? `${Math.round(x)}` : '–');
    const warm = t < run.manifest.run.warmup_s ? ' <span class="muted">(zahřívání)</span>' : '';
    const html = `
      <div class="hud-run">${run.manifest.run.label} · seed ${run.manifest.run.seed} · buňka ${run.manifest.run.cell_length_m} m</div>
      <div class="hud-clock">${clock.clock()}${warm}</div>
      <div>Ve vozovce: <b>${fmt(onRoad)}</b> voz <span class="muted">(vykresleno ${drawn})</span> · fronta před vstupem: <b>${fmt(entry)}</b></div>
      <div>${
        hasSignal
          ? `Semafor: <span class="dot ${red ? 'red' : 'green'}"></span><b>${red ? `červená (${Math.ceil(remaining)} s)` : 'zelená'}</b>`
          : 'Semafor: vypnutý'
      }</div>
      <div>Kolona před spojením: <b>${fmt(qMerge)} m</b> · před semaforem: <b>${fmt(qSignal)} m</b></div>
      <div class="muted">${clock.playing ? '▶' : '❚❚'} ${clock.speed}×</div>`;
    if (html !== this.lastText) {
      this.text.innerHTML = html;
      this.lastText = html;
    }
    if (mode !== this.lastLegend) {
      this.legend.innerHTML =
        mode === 'kind'
          ? Object.entries(KIND_COLORS)
              .map(
                ([k, c]) =>
                  `<span class="key"><i style="background:${hex(c)}"></i>${KIND_LABELS[k]}</span>`,
              )
              .join('')
          : `<span class="key">0</span><span class="ramp" style="background:linear-gradient(90deg,${SPEED_RAMP.map(hex).join(',')})"></span><span class="key">${Math.round(SPEED_MAX_MS * 3.6)} km/h</span>`;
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
    ctx.strokeStyle = '#e34948';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x, y0);
    ctx.lineTo(x, y1);
    ctx.stroke();
  }

  set visible(v: boolean) {
    this.root.hidden = !v;
  }
}
