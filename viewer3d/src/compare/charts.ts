import * as Plot from '@observablehq/plot';
import type { ExperimentData, ProfileSeries, SensitivityRow } from './types';

/**
 * Charts of the comparison page (Observable Plot, SVG). Colours follow the scenario, not its
 * position: the dark-surface steps of the validated reference palette (dataviz skill,
 * `validate_palette.js --mode dark --surface #2d3034`: all checks pass). The observed reference
 * (DP Londin 2022) is neutral ink with markers, never a scenario hue.
 *
 * Every chart also has a tabular form (`profileTable`, the CSV export) so no value is
 * reachable only through a tooltip.
 */

const SLOT = ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#008300', '#9085e9'];
/** Fixed scenario → slot mapping (stable across experiments and filters). */
const ORDER = ['S0', 'S9', 'S1', 'S4', 'S2', 'S3', 'S5', 'S6', 'S7', 'S8', 'S10', 'S11', 'S12'];
export const INK = '#f3f2ee';
export const INK_DIM = '#b9bcc1';
export const SURFACE = '#2d3034';
export const GRID = '#43474d';
export const TIP = { fill: '#23262a', stroke: GRID };

/**
 * What the page shows: every scenario, one scenario, or the paired difference of the others
 * against the baseline (S9 − S0 = podchod − semafor).
 */
export type Show = 'all' | 'diff' | { scenario: string };

/** Plain-language role of the scenarios that the semafor × podchod question is about. */
const SIGNAL_VS_UNDERPASS: Record<string, string> = { S0: 'semafor', S9: 'podchod' };
let ROLE: Record<string, string> = SIGNAL_VS_UNDERPASS;

/** Plain-language roles only when the page compares the signal with the underpass (S9). */
export function setRoles(ids: string[]): void {
  ROLE = ids.includes('S9') ? SIGNAL_VS_UNDERPASS : {};
}

/** „Semafor (S0)“, „Podchod (S9)“, otherwise „S4 – Odstup zelených“. */
export function scenarioLabel(id: string, name?: string): string {
  const r = ROLE[id];
  if (r) return `${r[0].toUpperCase()}${r.slice(1)} (${id})`;
  return name ? `${id} – ${name}` : id;
}

/** „podchod − semafor“ for S9 − S0, otherwise „S4 − S0“. */
export const diffLabel = (other: string, base: string | null) =>
  base && ROLE[other] && ROLE[base] ? `${ROLE[other]} − ${ROLE[base]}` : `${other} − ${base}`;

export function scenarioColor(id: string): string {
  const i = ORDER.indexOf(id.split(/[[{:]/)[0]); // S3:early → S3
  return SLOT[(i < 0 ? ORDER.length : i) % SLOT.length];
}

export const minutes = (clock: string) => {
  const [h, m] = clock.split(':').map(Number);
  return h * 60 + m;
};
export const clockLabel = (min: number) =>
  `${Math.floor(min / 60)}:${String(Math.round(min % 60)).padStart(2, '0')}`;

export const fmt = (x: number | null | undefined, digits = 1) =>
  x === null || x === undefined || !Number.isFinite(x)
    ? '–'
    : x.toLocaleString('cs-CZ', { maximumFractionDigits: digits, minimumFractionDigits: 0 });

export const signed = (x: number, digits = 1) => `${x > 0 ? '+' : ''}${fmt(x, digits)}`;

export const style = {
  background: 'transparent',
  color: INK,
  fontFamily: "'Overpass Variable', system-ui, sans-serif",
  fontSize: '12px',
  overflow: 'visible',
};

/** Two-sided 97.5 % Student t quantiles by degrees of freedom (CI of a mean of n runs). */
const T975 = [
  NaN,
  12.706,
  4.303,
  3.182,
  2.776,
  2.571,
  2.447,
  2.365,
  2.306,
  2.262,
  2.228,
  2.201,
  2.179,
  2.16,
  2.145,
  2.131,
  2.12,
  2.11,
  2.101,
  2.093,
  2.086,
  2.08,
  2.074,
  2.069,
  2.064,
  2.06,
  2.056,
  2.052,
  2.048,
  2.045,
  2.042,
];
export const tQuantile = (df: number) => (df < 1 ? NaN : (T975[df] ?? 1.96));

/** Mean and 95 % CI (t-distribution) of a sample; null for an empty one. */
export function meanCi(xs: number[]): { mean: number; low: number; high: number } | null {
  const n = xs.length;
  if (!n) return null;
  const mean = xs.reduce((a, b) => a + b, 0) / n;
  if (n < 2) return { mean, low: mean, high: mean };
  const sd = Math.sqrt(xs.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1));
  const h = (tQuantile(n - 1) * sd) / Math.sqrt(n);
  return { mean, low: mean - h, high: mean + h };
}

// ------------------------------------------------------------------ course of the morning

export type ProfileMode = 'value' | 'diff';

export interface ViewOptions {
  /** time window [min after midnight]; null = whole data range */
  from: number | null;
  to: number | null;
  /** thin line for every run (seed) */
  seeds: boolean;
  /** 95 % CI band around the mean */
  band: boolean;
}

export interface ProfilePoint {
  /** scenario id, in the diff mode the compared one (`S9` for S9 − S0) */
  scenario: string;
  t: number;
  clock: string;
  mean: number;
  low: number;
  high: number;
  n: number;
}

export interface SeedPoint {
  scenario: string;
  seed: string;
  t: number;
  v: number;
}

export interface ProfileView {
  column: string;
  mode: ProfileMode;
  label: string;
  unit: string;
  baseline: string | null;
  points: ProfilePoint[];
  seeds: SeedPoint[];
  reference: { t: number; clock: string; v: number }[];
  /** [from, to] actually shown */
  domain: [number, number];
}

/** Data range of the profiles (all scenarios) in minutes after midnight. */
export function profileExtent(data: ExperimentData): [number, number] {
  const ts = Object.values(data.profiles).flatMap((p) => p.clock.map(minutes));
  return ts.length ? [Math.min(...ts), Math.max(...ts)] : [6 * 60, 10 * 60];
}

/**
 * Data of one profile chart: per scenario its mean with CI, or (diff mode) the paired
 * difference scenario − baseline over the common seeds with a t-based 95 % CI.
 */
export function profileView(
  data: ExperimentData,
  column: string,
  mode: ProfileMode,
  opts: ViewOptions,
  only: string | null = null,
): ProfileView {
  const info = data.profile_columns[column] ?? { label: column, unit: '', scale: 1 };
  const extent = profileExtent(data);
  const from = Math.max(opts.from ?? extent[0], extent[0]);
  const to = Math.min(opts.to ?? extent[1], extent[1]);
  const inside = (t: number) => t >= from && t <= to;
  const ids = Object.keys(data.profiles);
  const baseline =
    data.meta.baseline && ids.includes(data.meta.baseline) ? data.meta.baseline : null;
  const points: ProfilePoint[] = [];
  const seeds: SeedPoint[] = [];
  const series = (sc: string) => data.profiles[sc]?.[column] as ProfileSeries | undefined;

  if (mode === 'diff' && baseline && ids.length > 1) {
    const base = series(baseline);
    const baseIdx = new Map(data.profiles[baseline].clock.map((c, i) => [c, i]));
    for (const sc of ids.filter((x) => x !== baseline)) {
      const s = series(sc);
      if (!s || !base) continue;
      const common = Object.keys(s.seeds).filter((k) => k in base.seeds);
      data.profiles[sc].clock.forEach((clock, i) => {
        const t = minutes(clock);
        const j = baseIdx.get(clock);
        if (!inside(t) || j === undefined) return;
        const diffs: number[] = [];
        for (const seed of common) {
          const a = s.seeds[seed][i];
          const b = base.seeds[seed][j];
          if (a === null || b === null || a === undefined || b === undefined) continue;
          diffs.push(a - b);
          seeds.push({ scenario: sc, seed, t, v: a - b });
        }
        const ci = meanCi(diffs);
        if (ci) points.push({ scenario: sc, t, clock, ...ci, n: diffs.length });
      });
    }
  } else {
    for (const sc of ids.filter((x) => !only || x === only)) {
      const s = series(sc);
      if (!s) continue;
      data.profiles[sc].clock.forEach((clock, i) => {
        const t = minutes(clock);
        const m = s.mean[i];
        if (!inside(t) || m === null) return;
        points.push({
          scenario: sc,
          t,
          clock,
          mean: m,
          low: s.low[i] ?? m,
          high: s.high[i] ?? m,
          n: Object.values(s.seeds).filter((v) => v[i] !== null).length,
        });
        for (const [seed, vals] of Object.entries(s.seeds)) {
          const v = vals[i];
          if (v !== null && v !== undefined) seeds.push({ scenario: sc, seed, t, v });
        }
      });
    }
  }
  const reference =
    column === 'delay_s' && mode === 'value'
      ? data.reference
          .map((r) => ({ t: minutes(r.clock), clock: r.clock, v: r.delay_min }))
          .filter((r) => inside(r.t))
      : [];
  return {
    column,
    mode: mode === 'diff' && baseline && ids.length > 1 ? 'diff' : 'value',
    label: info.label,
    unit: info.unit,
    baseline,
    points,
    seeds,
    reference,
    domain: [from, to],
  };
}

const PLOT_H = 320;
const MARGIN_TOP = 26;
const MARGIN_BOTTOM = 34;

/**
 * Course of the morning: mean per scenario with its 95 % CI band (or the paired difference
 * against the baseline), optionally every run as a thin line; for the delay also the
 * observed reference. The extreme of each series is labelled directly. Hover = crosshair +
 * tooltip; click reports the clock (→ 3D link).
 */
export function profileChart(
  view: ProfileView,
  opts: ViewOptions,
  width: number,
  onPick: (clock: string) => void,
): Element {
  const { points: pts, seeds, reference: ref, unit } = view;
  const diff = view.mode === 'diff';
  const scenarios = [...new Set(pts.map((p) => p.scenario))];
  const values = [
    ...pts.flatMap((p) => (opts.band ? [p.low, p.high] : [p.mean])),
    ...(opts.seeds ? seeds.map((s) => s.v) : []),
    ...ref.map((r) => r.v),
    0,
  ];
  const yMin = Math.min(...values);
  const yMax = Math.max(...values);
  const pxPerUnit = (PLOT_H - MARGIN_TOP - MARGIN_BOTTOM) / Math.max(1e-9, yMax - yMin);
  const pxPerMin = (width - 100) / Math.max(1, view.domain[1] - view.domain[0]);

  const marks: Plot.Markish[] = [
    Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
    Plot.ruleY([0], { stroke: diff ? INK : INK_DIM, strokeWidth: diff ? 1.5 : 1 }),
  ];
  if (opts.band)
    for (const sc of scenarios)
      marks.push(
        Plot.areaY(
          pts.filter((p) => p.scenario === sc),
          {
            x: 't',
            y1: 'low',
            y2: 'high',
            fill: scenarioColor(sc),
            fillOpacity: 0.18,
            curve: 'monotone-x',
          },
        ),
      );
  if (opts.seeds)
    for (const sc of scenarios)
      marks.push(
        Plot.lineY(
          seeds.filter((p) => p.scenario === sc),
          {
            x: 't',
            y: 'v',
            z: 'seed',
            stroke: scenarioColor(sc),
            strokeWidth: 1,
            strokeOpacity: 0.45,
            curve: 'monotone-x',
          },
        ),
      );
  for (const sc of scenarios)
    marks.push(
      Plot.lineY(
        pts.filter((p) => p.scenario === sc),
        { x: 't', y: 'mean', stroke: scenarioColor(sc), strokeWidth: 2, curve: 'monotone-x' },
      ),
    );
  if (ref.length)
    marks.push(
      Plot.lineY(ref, { x: 't', y: 'v', stroke: INK, strokeWidth: 1.5, strokeDasharray: '5 4' }),
      Plot.dot(ref, { x: 't', y: 'v', fill: INK, r: 3, stroke: SURFACE, strokeWidth: 1.5 }),
    );

  // direct labels: the extreme of every series (peak; in the diff mode the largest |diff|),
  // nudged apart when two would overlap
  const peaks = scenarios
    .map((sc) => {
      const own = pts.filter((p) => p.scenario === sc);
      const best = own.reduce<ProfilePoint | null>(
        (a, p) => (!a || (diff ? Math.abs(p.mean) > Math.abs(a.mean) : p.mean > a.mean) ? p : a),
        null,
      );
      return best && Math.abs(best.mean) > 1e-9 ? best : null;
    })
    .filter((p): p is ProfilePoint => p !== null)
    .map((p) => ({ ...p, dy: p.mean < 0 ? 16 : -12 }));
  peaks.sort((a, b) => b.mean - a.mean);
  for (let i = 1; i < peaks.length; i++) {
    for (let j = 0; j < i; j++) {
      const a = peaks[j];
      const b = peaks[i];
      const dx = Math.abs(a.t - b.t) * pxPerMin;
      const dyPx = (a.mean - b.mean) * pxPerUnit + (b.dy - a.dy);
      if (dx < 130 && Math.abs(dyPx) < 16) b.dy = a.dy + (a.mean - b.mean) * pxPerUnit + 16;
    }
  }
  const peakText = (p: ProfilePoint) =>
    diff
      ? `${diffLabel(p.scenario, view.baseline)}: ${signed(p.mean)} ${unit} (${p.clock})`
      : `${p.scenario}: vrchol ${fmt(p.mean)} ${unit} (${p.clock})`;
  for (const p of peaks)
    marks.push(
      Plot.dot([p], {
        x: 't',
        y: 'mean',
        r: 4,
        fill: scenarioColor(p.scenario),
        stroke: SURFACE,
        strokeWidth: 2,
      }),
      Plot.text([p], {
        x: 't',
        y: 'mean',
        dy: p.dy,
        text: () => peakText(p),
        fill: INK,
        stroke: SURFACE,
        strokeWidth: 4,
        paintOrder: 'stroke',
        fontWeight: 600,
        textAnchor:
          p.t - view.domain[0] < 40 ? 'start' : view.domain[1] - p.t < 40 ? 'end' : 'middle',
      }),
    );

  marks.push(
    Plot.ruleX(pts, Plot.pointerX({ x: 't', stroke: INK_DIM, strokeDasharray: '2 3' })),
    Plot.tip(
      pts,
      Plot.pointerX({
        x: 't',
        y: 'mean',
        ...TIP,
        title: (p: ProfilePoint) => {
          const same = pts.filter((q) => q.t === p.t);
          const lines = same.map((q) =>
            diff
              ? `${diffLabel(q.scenario, view.baseline)}: ${signed(q.mean)} ${unit}  [${signed(q.low)}; ${signed(q.high)}]`
              : `${q.scenario}: ${fmt(q.mean)} ${unit}  [${fmt(q.low)}; ${fmt(q.high)}]`,
          );
          const r = ref.find((x) => x.t === p.t);
          if (r) lines.push(`Londin 2022: ${fmt(r.v)} min`);
          return [`${p.clock}`, ...lines, 'klik = otevřít ve 3D'].join('\n');
        },
      }),
    ),
  );
  const span = view.domain[1] - view.domain[0];
  const plot = Plot.plot({
    width,
    height: PLOT_H,
    marginTop: MARGIN_TOP,
    marginBottom: MARGIN_BOTTOM,
    marginLeft: 52,
    marginRight: 24,
    style,
    x: {
      domain: view.domain,
      ticks: Math.min(12, Math.max(4, Math.round(width / 110))),
      tickFormat: (m: number) => clockLabel(m),
      label: null,
      ...(span <= 120 ? { ticks: Math.max(4, Math.round(span / 10)) } : {}),
    },
    y: {
      label: diff ? `rozdíl proti ${view.baseline} [${unit}]` : `${view.label} [${unit}]`,
      labelArrow: 'none',
      grid: false,
      nice: true,
      zero: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks,
  }) as (HTMLElement | SVGSVGElement) & { value?: ProfilePoint | null };
  plot.style.cursor = 'crosshair';
  plot.setAttribute('role', 'img');
  plot.setAttribute(
    'aria-label',
    `${view.label}: ${peaks.map(peakText).join('; ')}. Tabulka hodnot je pod tlačítkem Tabulka.`,
  );
  plot.addEventListener('click', () => {
    if (plot.value) onPick(plot.value.clock);
  });
  return plot;
}

/** Rows behind a profile chart (table view and CSV). */
export function profileRows(view: ProfileView): { head: string[]; rows: (string | number)[][] } {
  const diff = view.mode === 'diff';
  const scen = [...new Set(view.points.map((p) => p.scenario))];
  const clocks = [...new Map(view.points.map((p) => [p.t, p.clock])).entries()].sort(
    (a, b) => a[0] - b[0],
  );
  const head = [
    'čas',
    ...scen.flatMap((s) => {
      const name = diff ? diffLabel(s, view.baseline) : s;
      return [`${name} [${view.unit}]`, `${name} IS dolní`, `${name} IS horní`];
    }),
    ...(view.reference.length ? ['Londin 2022 [min]'] : []),
  ];
  const rows = clocks.map(([t, clock]): (string | number)[] => [
    clock,
    ...scen.flatMap((s) => {
      const p = view.points.find((q) => q.scenario === s && q.t === t);
      return (p ? [p.mean, p.low, p.high] : ['', '', '']) as (string | number)[];
    }),
    ...(view.reference.length ? [view.reference.find((r) => r.t === t)?.v ?? ''] : []),
  ]);
  return { head, rows };
}

// ------------------------------------------------------------------ spread of the runs

export interface SpreadPoint {
  /** row label of the chart (scenario id, or „podchod − semafor“ in the diff mode) */
  row: string;
  scenario: string;
  seed: string;
  v: number;
}

export interface SpreadSummary {
  row: string;
  scenario: string;
  mean: number;
  low: number;
  high: number;
}

/**
 * Runs of one metric for the spread chart: values per run, or (diff) the paired difference
 * scenario − baseline per seed with the CI of the paired comparison.
 */
export function spreadData(
  data: ExperimentData,
  metric: string,
  show: Show,
): { points: SpreadPoint[]; summary: SpreadSummary[]; diff: boolean } {
  const k = data.metrics[metric]?.scale ?? 1;
  const base = data.meta.baseline;
  const value = (r: Record<string, unknown>) =>
    typeof r[metric] === 'number' ? (r[metric] as number) * k : null;
  if (show === 'diff' && base) {
    const baseRuns = new Map(
      data.runs.filter((r) => String(r.scenario) === base).map((r) => [String(r.seed), value(r)]),
    );
    const points: SpreadPoint[] = [];
    for (const r of data.runs) {
      const sc = String(r.scenario);
      const v = value(r);
      const b = baseRuns.get(String(r.seed));
      if (sc === base || v === null || b === null || b === undefined) continue;
      points.push({ row: diffLabel(sc, base), scenario: sc, seed: String(r.seed), v: v - b });
    }
    const summary = data.paired
      .filter((p) => p.metric === metric && p.diff !== null)
      .map((p) => ({
        row: diffLabel(p.other, base),
        scenario: p.other,
        mean: (p.diff as number) * k,
        low: (p.diff_low ?? p.diff ?? 0) * k,
        high: (p.diff_high ?? p.diff ?? 0) * k,
      }));
    return { points, summary, diff: true };
  }
  const only = typeof show === 'object' ? show.scenario : null;
  const points = data.runs
    .filter((r) => value(r) !== null && (!only || String(r.scenario) === only))
    .map((r) => ({
      row: String(r.scenario),
      scenario: String(r.scenario),
      seed: String(r.seed),
      v: value(r) as number,
    }));
  const summary = data.summary
    .filter(
      (s) =>
        s.metric === metric &&
        s.mean !== null &&
        data.profiles[s.variant] !== undefined &&
        (!only || s.variant === only),
    )
    .map((s) => ({
      row: s.variant,
      scenario: s.variant,
      mean: (s.mean as number) * k,
      low: (s.ci_low ?? s.mean ?? 0) * k,
      high: (s.ci_high ?? s.mean ?? 0) * k,
    }));
  return { points, summary, diff: false };
}

/**
 * Value of every run (dot) with the mean (tick, labelled) and its CI (rule) per scenario;
 * in the diff mode the paired difference per seed with a zero line.
 */
export function distributionChart(
  data: ExperimentData,
  metric: string,
  width: number,
  show: Show = 'all',
): Element {
  const info = data.metrics[metric];
  const unit = info?.unit ?? '';
  const { points, summary, diff } = spreadData(data, metric, show);
  // small vertical jitter (by run order, deterministic) so equal values do not hide each other
  const order = new Map<string, number>();
  const jittered = points.map((r) => {
    const n = order.get(r.row) ?? 0;
    order.set(r.row, n + 1);
    return { ...r, lane: (n % 5) - 2 };
  });
  const rows = [...new Set(points.map((r) => r.row))];
  const longest = Math.max(0, ...rows.map((r) => r.length));
  return Plot.plot({
    width,
    height: 64 + 64 * rows.length,
    marginLeft: Math.max(48, longest * 6.6 + 14),
    marginBottom: 40,
    marginTop: 22,
    style,
    y: { domain: rows, label: null, padding: 0.2 },
    x: {
      label: `${diff ? 'rozdíl – ' : ''}${info?.label ?? metric} [${unit}]`,
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      grid: false,
      nice: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      ...(diff ? [Plot.ruleX([0], { stroke: INK, strokeWidth: 1.5 })] : []),
      Plot.ruleY(summary, { y: 'row', x1: 'low', x2: 'high', stroke: INK, strokeWidth: 3 }),
      Plot.tickX(summary, { y: 'row', x: 'mean', stroke: INK, strokeWidth: 2.5 }),
      Plot.text(summary, {
        y: 'row',
        x: 'mean',
        dy: -22,
        text: (d: SpreadSummary) =>
          `${diff ? 'rozdíl ' : 'průměr '}${diff ? signed(d.mean) : fmt(d.mean)} ${unit}  [${fmt(d.low)}; ${fmt(d.high)}]`,
        fill: INK,
        stroke: SURFACE,
        strokeWidth: 4,
        paintOrder: 'stroke',
      }),
      ...[-2, -1, 0, 1, 2].map((lane) =>
        Plot.dot(
          jittered.filter((r) => r.lane === lane),
          {
            y: 'row',
            x: 'v',
            dy: lane * 4,
            r: 5,
            fill: (d: SpreadPoint) => scenarioColor(d.scenario),
            stroke: SURFACE,
            strokeWidth: 2,
          },
        ),
      ),
      Plot.tip(
        jittered,
        Plot.pointer({
          y: 'row',
          x: 'v',
          ...TIP,
          title: (d: SpreadPoint) =>
            `${d.row}, seed ${d.seed}\n${diff ? signed(d.v) : fmt(d.v)} ${unit}`,
        }),
      ),
    ],
  });
}

// ------------------------------------------------------------------ sensitivity

interface TornadoRow {
  label: string;
  low: number;
  high: number;
  lowCi: [number, number];
  highCi: [number, number];
  lowValue: string;
  highValue: string;
  span: number;
}

/**
 * Tornado: for every assumption the paired difference (alt − base) at its low and high
 * value, with 95 % CI whiskers; the dashed amber rule is the default case, 0 = no effect.
 */
export function tornadoChart(
  rows: SensitivityRow[],
  metric: string,
  unitScale: number,
  unit: string,
  width: number,
): Element {
  const sel = rows.filter((r) => r.metric === metric);
  const base = sel.find((r) => r.level === 'base');
  const by = new Map<string, TornadoRow>();
  for (const r of sel) {
    if (r.level === 'base' || r.diff === null) continue;
    const e =
      by.get(r.key) ??
      ({
        label: r.label,
        low: NaN,
        high: NaN,
        lowCi: [NaN, NaN],
        highCi: [NaN, NaN],
        lowValue: '',
        highValue: '',
        span: 0,
      } as TornadoRow);
    const d = r.diff * unitScale;
    const ci: [number, number] = [
      (r.diff_low ?? r.diff) * unitScale,
      (r.diff_high ?? r.diff) * unitScale,
    ];
    if (r.level === 'low') {
      e.low = d;
      e.lowCi = ci;
      e.lowValue = r.value;
    } else {
      e.high = d;
      e.highCi = ci;
      e.highValue = r.value;
    }
    by.set(r.key, e);
  }
  const data = [...by.values()].map((e) => ({ ...e, span: Math.abs(e.high - e.low) }));
  data.sort((a, b) => b.span - a.span);
  const order = data.map((d) => d.label);
  const points = data.flatMap((d) => [
    { label: d.label, v: d.low, ci: d.lowCi, level: 'nízká', value: d.lowValue },
    { label: d.label, v: d.high, ci: d.highCi, level: 'vysoká', value: d.highValue },
  ]);
  const baseV = base?.diff !== null && base?.diff !== undefined ? base.diff * unitScale : NaN;
  const longest = Math.max(0, ...order.map((l) => l.length));
  return Plot.plot({
    width,
    height: 70 + 40 * data.length,
    marginLeft: Math.min(300, Math.max(120, longest * 6.6 + 16)),
    marginTop: 26,
    marginBottom: 40,
    style,
    y: { domain: order, label: null },
    x: {
      label: `rozdíl [${unit}] (záporný = ${base ? 'porovnávaný scénář' : 'alternativa'} lepší)`,
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      grid: false,
      nice: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleX([0], { stroke: INK, strokeWidth: 1.5 }),
      Plot.barX(data, {
        y: 'label',
        x1: 'low',
        x2: 'high',
        fill: '#5598e7',
        fillOpacity: 0.35,
        insetTop: 6,
        insetBottom: 6,
        rx: 3,
      }),
      ...(['nízká', 'vysoká'] as const).flatMap((level) => {
        const pts = points.filter((p) => p.level === level);
        const dy = level === 'nízká' ? -5 : 5;
        return [
          Plot.ruleY(pts, {
            y: 'label',
            x1: (p: { ci: number[] }) => p.ci[0],
            x2: (p: { ci: number[] }) => p.ci[1],
            stroke: INK_DIM,
            strokeWidth: 1.5,
            dy,
          }),
          Plot.dot(pts, {
            y: 'label',
            x: 'v',
            r: 5,
            dy,
            fill: level === 'nízká' ? '#86b6ef' : '#184f95',
            stroke: INK,
            strokeWidth: 1,
            symbol: level === 'nízká' ? 'circle' : 'square',
            tip: TIP,
            title: (p: { label: string; level: string; value: string; v: number; ci: number[] }) =>
              `${p.label}
${p.level} hodnota${p.value ? ` (${p.value})` : ''}
rozdíl ${fmt(p.v)} ${unit} [${fmt(p.ci[0])}; ${fmt(p.ci[1])}]`,
          }),
        ];
      }),
      ...(Number.isFinite(baseV)
        ? [
            Plot.ruleX([baseV], { stroke: '#f2b705', strokeWidth: 2, strokeDasharray: '4 3' }),
            Plot.text([baseV], {
              x: (d: number) => d,
              frameAnchor: 'top',
              dy: -14,
              text: () => `výchozí ${fmt(baseV)} ${unit}`,
              fill: '#f2b705',
              fontWeight: 600,
            }),
          ]
        : []),
    ],
  });
}
