import * as Plot from '@observablehq/plot';
import {
  clockLabel,
  diffLabel,
  fmt,
  GRID,
  INK,
  INK_DIM,
  meanCi,
  minutes,
  scenarioColor,
  scenarioLabel,
  signed,
  style,
  tQuantile,
  TIP,
} from './charts';
import type { ExperimentData, ValidationRow } from './types';

/**
 * How many runs are enough (best practice for terminating simulations: independent
 * replications, common random numbers, number of runs from the required relative precision
 * – FHWA Traffic Analysis Toolbox III, App. B; Hoad, Robinson & Davies 2010) and the
 * difference of the model to the thesis measurement (comparison only).
 */

/** Target: CI half-width at most this share of the mean. */
export const TARGET_REL = 0.05;

export interface ConvPoint {
  series: string;
  scenario: string;
  n: number;
  mean: number;
  low: number;
  high: number;
}

export interface Precision {
  series: string;
  scenario: string;
  runs: number;
  relHalf: number;
  required: number;
}

/** Values of one metric per scenario in run order (shown unit), and paired differences. */
function samples(data: ExperimentData, metric: string): Map<string, number[]> {
  const k = data.metrics[metric]?.scale ?? 1;
  const out = new Map<string, number[]>();
  for (const r of data.runs) {
    const v = r[metric];
    if (typeof v !== 'number') continue;
    const sc = String(r.scenario);
    out.set(sc, [...(out.get(sc) ?? []), v * k]);
  }
  const base = data.meta.baseline;
  if (base && out.has(base)) {
    const bySeed = (sc: string) =>
      new Map(
        data.runs
          .filter((r) => String(r.scenario) === sc && typeof r[metric] === 'number')
          .map((r) => [String(r.seed), (r[metric] as number) * k]),
      );
    const b = bySeed(base);
    for (const sc of [...out.keys()].filter((x) => x !== base)) {
      const o = bySeed(sc);
      const d = [...o.entries()].filter(([s]) => b.has(s)).map(([s, v]) => v - (b.get(s) ?? 0));
      if (d.length) out.set(`Δ ${sc}`, d);
    }
  }
  return out;
}

/** Running mean with its 95 % CI after 2, 3, … runs (for each scenario and difference). */
export function convergence(data: ExperimentData, metric: string): ConvPoint[] {
  const pts: ConvPoint[] = [];
  for (const [series, xs] of samples(data, metric)) {
    const scenario = series.startsWith('Δ ') ? series.slice(2) : series;
    for (let n = 2; n <= xs.length; n++) {
      const ci = meanCi(xs.slice(0, n));
      if (ci) pts.push({ series, scenario, n, ...ci });
    }
  }
  return pts;
}

/** Achieved relative precision and the runs needed for {@link TARGET_REL} (FHWA formula). */
export function precision(data: ExperimentData, metric: string): Precision[] {
  const out: Precision[] = [];
  for (const [series, xs] of samples(data, metric)) {
    const n = xs.length;
    const ci = meanCi(xs);
    if (!ci || n < 2) continue;
    const mean = Math.abs(ci.mean);
    const sd = Math.sqrt(xs.reduce((a, x) => a + (x - ci.mean) ** 2, 0) / (n - 1));
    const required =
      mean < 1e-12
        ? 0
        : Math.max(n, Math.ceil(((tQuantile(n - 1) * sd) / (TARGET_REL * mean)) ** 2));
    out.push({
      series,
      scenario: series.startsWith('Δ ') ? series.slice(2) : series,
      runs: n,
      relHalf: mean < 1e-12 ? NaN : (ci.high - ci.mean) / mean,
      required,
    });
  }
  return out;
}

export function precisionText(data: ExperimentData, metric: string): string {
  const base = data.meta.baseline;
  return precision(data, metric)
    .map(
      (p) =>
        `${p.series.startsWith('Δ ') ? `rozdíl ${diffLabel(p.scenario, base)}` : scenarioLabel(p.scenario)}: ${p.runs} běhů, ±${fmt(p.relHalf * 100)} % → ${p.required <= p.runs ? 'stačí' : `potřeba ${p.required} běhů`}`,
    )
    .join('\n');
}

/**
 * Small multiples (one panel per scenario / paired difference, each with its own y scale):
 * the running mean of a metric with its 95 % CI band as runs are added, and the ±5 % band
 * around the final mean (amber). Once the CI band stays inside the amber band, more runs do
 * not change the result.
 */
export function convergenceChart(data: ExperimentData, metric: string, width: number): Element {
  const info = data.metrics[metric];
  const unit = info?.unit ?? '';
  const pts = convergence(data, metric);
  const series = [...new Set(pts.map((p) => p.series))];
  const base = data.meta.baseline;
  const title = (s: string) =>
    s.startsWith('Δ ') ? `rozdíl ${diffLabel(s.slice(2), base)}` : scenarioLabel(s);
  const prec = new Map(precision(data, metric).map((p) => [p.series, p]));
  const cols = Math.max(1, Math.min(series.length, Math.floor(width / 330)));
  const w = Math.floor((width - (cols - 1) * 16) / cols);
  const grid = document.createElement('div');
  grid.className = 'conv-grid';
  grid.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;
  const nMax = Math.max(...pts.map((p) => p.n));
  for (const s of series) {
    const own = pts.filter((p) => p.series === s);
    const last = own[own.length - 1];
    const band = TARGET_REL * Math.abs(last.mean);
    const p = prec.get(s);
    const ok = p ? p.required <= p.runs : true;
    const box = document.createElement('div');
    const h = document.createElement('div');
    h.className = 'conv-title';
    h.innerHTML = `<b>${title(s)}</b> <span class="${ok ? 'good' : 'bad'}">${ok ? '✓' : '✗'} ±${fmt((p?.relHalf ?? NaN) * 100)} % po ${p?.runs ?? '–'} bězích${ok ? '' : `, potřeba ${p?.required}`}</span>`;
    box.append(
      h,
      Plot.plot({
        width: w,
        height: 210,
        marginLeft: 46,
        marginRight: 12,
        marginTop: 8,
        marginBottom: 36,
        style,
        x: {
          label: 'počet běhů',
          labelAnchor: 'center',
          labelArrow: 'none',
          labelOffset: 30,
          domain: [2, nMax],
          tickFormat: (v: number) => fmt(v, 0),
        },
        y: {
          label: unit,
          labelArrow: 'none',
          nice: true,
          domain: [
            Math.min(...own.map((q) => q.low), last.mean - band),
            Math.max(...own.map((q) => q.high), last.mean + band),
          ],
          tickFormat: (v: number) => fmt(v, 1),
        },
        marks: [
          Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
          Plot.rect([0], {
            x1: 2,
            x2: nMax,
            y1: last.mean - band,
            y2: last.mean + band,
            fill: '#f2b705',
            fillOpacity: 0.14,
          }),
          Plot.ruleY([last.mean], { stroke: '#f2b705', strokeDasharray: '4 3' }),
          Plot.areaY(own, {
            x: 'n',
            y1: 'low',
            y2: 'high',
            fill: scenarioColor(last.scenario),
            fillOpacity: 0.25,
          }),
          Plot.lineY(own, {
            x: 'n',
            y: 'mean',
            stroke: scenarioColor(last.scenario),
            strokeWidth: 2,
          }),
          Plot.tip(
            own,
            Plot.pointerX({
              x: 'n',
              y: 'mean',
              ...TIP,
              title: (q: ConvPoint) =>
                `po ${q.n} bězích\n${fmt(q.mean)} ${unit} [${fmt(q.low)}; ${fmt(q.high)}]`,
            }),
          ),
        ],
      }),
    );
    grid.append(box);
  }
  return grid;
}

/**
 * Model − measurement per 10 minutes (bars) with the model's 95 % CI shifted by the
 * measurement (whiskers). Comparison only: the measurement is from the covid period.
 */
export function measureDiffChart(rows: ValidationRow[], width: number): Element {
  const pts = rows
    .filter((r) => r.diff_min !== null && r.model_min !== null)
    .map((r) => ({
      t: minutes(r.clock),
      clock: r.clock,
      d: r.diff_min as number,
      lo: (r.model_low ?? r.model_min ?? 0) - r.ref_min,
      hi: (r.model_high ?? r.model_min ?? 0) - r.ref_min,
      model: r.model_min as number,
      ref: r.ref_min,
    }));
  return Plot.plot({
    width,
    height: 260,
    marginLeft: 52,
    marginRight: 16,
    marginTop: 14,
    marginBottom: 40,
    style,
    x: {
      label: 'čas příjezdu k Lažanům',
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      tickFormat: (t: number) => clockLabel(t),
    },
    y: {
      label: 'model − měření [min]',
      labelArrow: 'none',
      nice: true,
      tickFormat: (v: number) => fmt(v, 0),
    },
    marks: [
      Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
      Plot.rectY(pts, {
        x1: (p: { t: number }) => p.t + 1,
        x2: (p: { t: number }) => p.t + 9,
        y: 'd',
        fill: (p: { d: number }) => (p.d >= 0 ? '#e66767' : '#5598e7'),
        fillOpacity: 0.85,
        rx: 2,
      }),
      Plot.ruleX(pts, {
        x: (p: { t: number }) => p.t + 5,
        y1: 'lo',
        y2: 'hi',
        stroke: INK_DIM,
        strokeWidth: 1.5,
      }),
      Plot.ruleY([0], { stroke: INK, strokeWidth: 1.5 }),
      Plot.tip(
        pts,
        Plot.pointerX({
          x: (p: { t: number }) => p.t + 5,
          y: 'd',
          ...TIP,
          title: (p: {
            clock: string;
            d: number;
            model: number;
            ref: number;
            lo: number;
            hi: number;
          }) =>
            `${p.clock}\nmodel ${fmt(p.model)} min, měření ${fmt(p.ref)} min\nrozdíl ${signed(p.d)} min (IS modelu ${signed(p.lo)} až ${signed(p.hi)})`,
        }),
      ),
    ],
  });
}
