import * as Plot from '@observablehq/plot';
import {
  clockLabel,
  fmt,
  GRID,
  INK,
  INK_DIM,
  minutes,
  profileView,
  scenarioColor,
  scenarioLabel,
  signed,
  style,
  SURFACE,
  TIP,
  type ViewOptions,
} from './charts';
import type { ExperimentData, ProfileSeries } from './types';

/**
 * Analytical comparison charts of the overview (semafor × podchod and any other pair):
 *
 * - effect overview (forest plot): % change of every metric with its 95 % CI + a verdict,
 * - where the time goes: travel time split into free flow, delay on the road, waiting,
 * - when is the congestion: period with delay ≥ 2 min, its length and peak (+ observation),
 * - difference heat map: paired difference per indicator × 10-min bin (when it helps),
 * - paired runs (slope chart): every seed from the baseline to the other scenario.
 *
 * Better / worse use the reserved status colours, always with ▼ ▲ and words; the heat map
 * uses the diverging pair blue ↔ red with a neutral grey midpoint (dataviz palette).
 */

export const GOOD = '#0ca30c';
export const BAD = '#ec835a';
const DIV_BETTER = '#5598e7';
const DIV_MID = '#383835';
const DIV_WORSE = '#e66767';

/** CSS gradient of the heat-map scale (for the HTML legend). */
export const heatLegendGradient = `linear-gradient(90deg, ${DIV_BETTER}, ${DIV_MID}, ${DIV_WORSE})`;

// ------------------------------------------------------------------ effect overview

export interface EffectRow {
  metric: string;
  label: string;
  unit: string;
  other: string;
  base: number;
  value: number;
  diff: number;
  low: number;
  high: number;
  pct: number;
  pctLow: number;
  pctHigh: number;
  sig: boolean;
  better: boolean;
}

/**
 * Paired effect of every metric (other − baseline) in the shown unit and in % of the
 * baseline mean, with its 95 % CI. Metrics with a zero baseline have no % and are left out.
 */
export function effectRows(data: ExperimentData): EffectRow[] {
  const out: EffectRow[] = [];
  for (const p of data.paired) {
    const info = data.metrics[p.metric];
    if (!info || p.base === null || p.other_value === null || p.diff === null) continue;
    if (Math.abs(p.base) < 1e-9) continue;
    if (p.metric.startsWith('zip_')) continue; // how cars merge, not how well (own section)
    const k = info.scale;
    const low = p.diff_low ?? p.diff;
    const high = p.diff_high ?? p.diff;
    out.push({
      metric: p.metric,
      label: info.label,
      unit: info.unit,
      other: p.other,
      base: p.base * k,
      value: p.other_value * k,
      diff: p.diff * k,
      low: low * k,
      high: high * k,
      pct: (p.diff / Math.abs(p.base)) * 100,
      pctLow: (low / Math.abs(p.base)) * 100,
      pctHigh: (high / Math.abs(p.base)) * 100,
      sig: low * high > 0,
      better: info.lower_better ? p.diff < 0 : p.diff > 0,
    });
  }
  return out;
}

/** " min" or nothing for unit-less metrics. */
const u = (r: EffectRow) => (r.unit ? ` ${r.unit}` : '');

/** „2 párové běhy“, „10 párových běhů“. */
const pairedRuns = (n: number) =>
  `${n} ${n === 1 ? 'párový běh' : n <= 4 ? 'párové běhy' : 'párových běhů'}`;

const effectColor = (r: EffectRow) => (!r.sig ? INK_DIM : r.better ? GOOD : BAD);
const effectText = (r: EffectRow) =>
  `${r.sig ? (r.better ? '▼ ' : '▲ ') : '≈ '}${signed(r.pct, 0)} %  (${signed(r.diff)}${u(r)})`;

/**
 * Forest plot: relative change of every metric (other vs baseline) with its 95 % CI, sorted
 * by the size of the effect; the right-hand column states the value (no tooltip needed).
 */
export function effectChart(rows: EffectRow[], width: number): Element {
  const others = [...new Set(rows.map((r) => r.other))];
  const order = [...new Map(rows.map((r) => [r.label, r])).values()]
    .sort((a, b) => a.pct - b.pct)
    .map((r) => r.label);
  const lo = Math.max(-100, Math.min(0, ...rows.map((r) => r.pctLow)));
  const hi = Math.max(0, ...rows.map((r) => r.pctHigh));
  const textCol = Math.min(230, Math.max(170, width * 0.22));
  const longest = Math.max(0, ...order.map((l) => l.length));
  const dyOf = (o: string) =>
    others.length > 1 ? (others.indexOf(o) - (others.length - 1) / 2) * 8 : 0;
  return Plot.plot({
    width,
    height: 50 + order.length * (others.length > 1 ? 34 : 28),
    marginLeft: Math.min(240, longest * 6.6 + 16),
    marginRight: textCol,
    marginTop: 14,
    marginBottom: 40,
    style,
    y: { domain: order, label: null, tickSize: 0 },
    x: {
      domain: [Math.min(lo, -10), Math.max(hi, 10)],
      nice: true,
      label: 'změna proti základu [% jeho průměru]',
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      tickFormat: (v: number) => `${signed(v, 0)} %`,
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleX([0], { stroke: INK, strokeWidth: 1.5 }),
      ...others.flatMap((o) => {
        const own = rows.filter((r) => r.other === o);
        const dy = dyOf(o);
        return [
          Plot.ruleY(own, {
            y: 'label',
            x1: (r: EffectRow) => Math.max(-100, r.pctLow),
            x2: (r: EffectRow) => Math.max(-100, r.pctHigh),
            stroke: effectColor,
            strokeWidth: 2.5,
            dy,
          }),
          Plot.dot(own, {
            y: 'label',
            x: (r: EffectRow) => Math.max(-100, r.pct),
            r: 5,
            fill: others.length > 1 ? scenarioColor(o) : effectColor,
            stroke: SURFACE,
            strokeWidth: 2,
            dy,
          }),
          Plot.text(own, {
            y: 'label',
            frameAnchor: 'right',
            dx: textCol - 6,
            dy,
            textAnchor: 'end',
            text: (r: EffectRow) => `${others.length > 1 ? `${r.other}: ` : ''}${effectText(r)}`,
            fill: effectColor,
            fontWeight: 600,
          }),
        ];
      }),
      Plot.tip(
        rows,
        Plot.pointerY({
          y: 'label',
          x: (r: EffectRow) => Math.max(-100, r.pct),
          ...TIP,
          title: (r: EffectRow) =>
            `${r.label} (${r.other})\n${fmt(r.base)} → ${fmt(r.value)} ${r.unit}\nrozdíl ${signed(r.diff)} ${r.unit} [${fmt(r.low)}; ${fmt(r.high)}]\n${signed(r.pct, 0)} % [${signed(r.pctLow, 0)}; ${signed(r.pctHigh, 0)}]${r.sig ? '' : '\nbez průkazného rozdílu'}`,
        }),
      ),
    ],
  });
}

/** First letter lower-case (labels inside a sentence; keeps „Lažany“, „P6“). */
const lower = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);

/** A few sentences in plain Czech from the paired effects (null without a baseline). */
export function verdictText(data: ExperimentData): string | null {
  const base = data.meta.baseline;
  const rows = effectRows(data);
  if (!base || !rows.length) return null;
  const name = (id: string) =>
    scenarioLabel(id, data.meta.scenarios.find((s) => s.id === id)?.name);
  const describe = (r: EffectRow) =>
    `${lower(r.label)} ${signed(r.diff)}${u(r)} (${signed(r.pct, 0)} %)`;
  const KEY = [
    'mean_travel_time_s',
    'max_queue_length_m',
    'max_entry_queue_veh',
    'bus_travel_time_s',
  ];
  const sentence = (other: string) => {
    const own = rows.filter((r) => r.other === other);
    const key = KEY.map((m) => own.find((r) => r.metric === m)).filter(
      (r): r is EffectRow => r !== undefined,
    );
    const better = own.filter((r) => r.sig && r.better);
    const worse = own.filter((r) => r.sig && !r.better);
    const same = own.filter((r) => !r.sig);
    const keyText = key.map((r) => `${describe(r)}${r.sig ? '' : ' – neprůkazné'}`).join(', ');
    return [
      `${name(other)} proti ${name(base)}, ${pairedRuns(data.meta.runs_per_scenario)}: `,
      keyText ? `${keyText}. ` : '',
      `Průkazně lepší ${better.length} z ${own.length} ukazatelů`,
      worse.length ? `, horší: ${worse.map(describe).join(', ')}.` : ', žádný horší.',
      same.length ? ` Bez průkazné změny: ${same.map((r) => lower(r.label)).join(', ')}.` : '',
    ].join('');
  };
  return [...new Set(rows.map((r) => r.other))].map(sentence).join(' ');
}

// ------------------------------------------------------------------ where the time goes

export interface TimePart {
  scenario: string;
  part: string;
  from: number;
  to: number;
  value: number;
}

export const TIME_PARTS = ['volná jízda', 'zdržení na úseku', 'čekání před Lažany'] as const;
export const TIME_PART_COLOR: Record<string, string> = {
  'volná jízda': '#6b7078',
  'zdržení na úseku': '#86b6ef',
  'čekání před Lažany': '#e66767',
};

/**
 * Mean travel time split into free-flow driving, delay on the road and waiting before the
 * model, from the run means: free flow = travel − delay; delay on the road = road − free
 * flow; waiting before Lažany = travel − road. Minutes.
 */
export function timeParts(data: ExperimentData, ids: string[]): TimePart[] {
  const get = (sc: string, m: string) =>
    data.summary.find((s) => s.variant === sc && s.metric === m)?.mean ?? null;
  const out: TimePart[] = [];
  for (const sc of ids) {
    const travel = get(sc, 'mean_travel_time_s');
    const road = get(sc, 'mean_travel_time_road_s');
    const delay = get(sc, 'mean_delay_s');
    if (travel === null || road === null || delay === null) continue;
    const free = travel - delay;
    const values = [free, Math.max(0, road - free), Math.max(0, travel - road)].map((v) => v / 60);
    let x = 0;
    TIME_PARTS.forEach((part, i) => {
      out.push({ scenario: sc, part, from: x, to: x + values[i], value: values[i] });
      x += values[i];
    });
  }
  return out;
}

export function timePartsChart(parts: TimePart[], width: number): Element {
  const ids = [...new Set(parts.map((p) => p.scenario))];
  const totals = ids.map((sc) => ({
    scenario: sc,
    total: Math.max(...parts.filter((p) => p.scenario === sc).map((p) => p.to)),
  }));
  const max = Math.max(1, ...totals.map((t) => t.total));
  const pxPerMin = (width - 180) / max;
  return Plot.plot({
    width,
    height: 76 + ids.length * 48,
    marginLeft: 110,
    marginRight: 70,
    marginBottom: 40,
    marginTop: 10,
    style,
    y: { domain: ids, label: null, tickFormat: (id: string) => scenarioLabel(id), padding: 0.3 },
    x: {
      label: 'průměrná doba průjezdu [min]',
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      nice: true,
      tickFormat: (v: number) => fmt(v, 0),
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.barX(parts, {
        y: 'scenario',
        x1: 'from',
        x2: 'to',
        fill: (p: TimePart) => TIME_PART_COLOR[p.part],
        insetRight: 2,
        rx: 2,
      }),
      // values inside a segment only where they fit
      Plot.text(
        parts.filter((p) => p.value * pxPerMin > 34),
        {
          y: 'scenario',
          x: (p: TimePart) => (p.from + p.to) / 2,
          text: (p: TimePart) => fmt(p.value),
          fill: (p: TimePart) => (p.part === 'zdržení na úseku' ? '#0b0b0b' : '#ffffff'),
          fontWeight: 600,
        },
      ),
      Plot.text(totals, {
        y: 'scenario',
        x: 'total',
        dx: 8,
        textAnchor: 'start',
        text: (d: { total: number }) => `${fmt(d.total)} min`,
        fill: INK,
        fontWeight: 700,
      }),
      Plot.tip(
        parts,
        Plot.pointer({
          y: 'scenario',
          x: (p: TimePart) => (p.from + p.to) / 2,
          ...TIP,
          title: (p: TimePart) => `${scenarioLabel(p.scenario)}\n${p.part}: ${fmt(p.value)} min`,
        }),
      ),
    ],
  });
}

// ------------------------------------------------------------------ when is the congestion

export interface CongestionWindow {
  row: string;
  scenario: string | null;
  onset: number | null;
  end: number | null;
  peakT: number | null;
  peak: number;
  minutes: number;
}

/** Period with mean delay ≥ `threshold` min per scenario (+ the observed reference). */
export function congestionWindows(
  data: ExperimentData,
  ids: string[],
  threshold = 2,
): CongestionWindow[] {
  const out: CongestionWindow[] = [];
  const add = (row: string, scenario: string | null, ts: number[], vs: number[]) => {
    const over = ts.filter((_, i) => vs[i] >= threshold);
    const peak = vs.length ? Math.max(...vs) : 0;
    const i = vs.indexOf(peak);
    out.push({
      row,
      scenario,
      onset: over.length ? over[0] : null,
      end: over.length ? over[over.length - 1] + 10 : null,
      peakT: i >= 0 ? ts[i] : null,
      peak,
      minutes: over.length * 10,
    });
  };
  for (const sc of ids) {
    const p = data.profiles[sc];
    const s = p?.delay_s as ProfileSeries | undefined;
    if (!p || !s) continue;
    const ts: number[] = [];
    const vs: number[] = [];
    p.clock.forEach((c, i) => {
      if (s.mean[i] === null) return;
      ts.push(minutes(c));
      vs.push(s.mean[i] as number);
    });
    add(scenarioLabel(sc), sc, ts, vs);
  }
  if (data.reference.length)
    add(
      'Londin 2022 (měření, covid)',
      null,
      data.reference.map((r) => minutes(r.clock)),
      data.reference.map((r) => r.delay_min),
    );
  return out;
}

export const duration = (min: number) =>
  min >= 60 ? `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, '0')} min` : `${min} min`;

/** Gantt-like rows: when the delay is at least `threshold` min, peak as a diamond. */
export function congestionChart(
  rows: CongestionWindow[],
  extent: [number, number],
  width: number,
  threshold = 2,
): Element {
  const order = rows.map((r) => r.row);
  const longest = Math.max(0, ...order.map((l) => l.length));
  const withWindow = rows.filter((r) => r.onset !== null);
  return Plot.plot({
    width,
    height: 64 + rows.length * 54,
    marginLeft: Math.min(190, longest * 6.6 + 14),
    marginRight: 16,
    marginBottom: 40,
    marginTop: 20,
    style,
    y: { domain: order, label: null, padding: 0.4, tickSize: 0 },
    x: {
      domain: extent,
      label: `čas příjezdu k Lažanům (zdržení ≥ ${fmt(threshold)} min)`,
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      tickFormat: (m: number) => clockLabel(m),
      ticks: Math.max(4, Math.round(width / 110)),
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.barX(
        withWindow.filter((r) => r.scenario),
        {
          y: 'row',
          x1: 'onset',
          x2: 'end',
          fill: (r: CongestionWindow) => scenarioColor(r.scenario ?? ''),
          fillOpacity: 0.8,
          insetTop: 9,
          insetBottom: 9,
          rx: 3,
        },
      ),
      Plot.barX(
        withWindow.filter((r) => !r.scenario),
        {
          y: 'row',
          x1: 'onset',
          x2: 'end',
          fill: 'none',
          stroke: INK,
          strokeDasharray: '5 4',
          strokeWidth: 1.5,
          insetTop: 9,
          insetBottom: 9,
          rx: 3,
        },
      ),
      Plot.dot(
        rows.filter((r) => r.peakT !== null && r.peak > 0),
        {
          y: 'row',
          x: (r: CongestionWindow) => (r.peakT ?? 0) + 5,
          r: 6,
          fill: INK,
          stroke: SURFACE,
          strokeWidth: 2,
          symbol: 'diamond',
        },
      ),
      Plot.text(rows, {
        y: 'row',
        frameAnchor: 'left',
        dx: 4,
        dy: -19,
        textAnchor: 'start',
        text: (r: CongestionWindow) =>
          r.onset === null
            ? `zdržení nikdy ≥ ${fmt(threshold)} min · nejvýš ${fmt(r.peak)} min`
            : `${clockLabel(r.onset)}–${clockLabel(r.end ?? r.onset)} · ${duration(r.minutes)} · vrchol ${fmt(r.peak)} min v ${clockLabel(r.peakT ?? r.onset)}`,
        fill: INK_DIM,
        fontSize: 11,
      }),
    ],
  });
}

// ------------------------------------------------------------------ difference heat map

export interface HeatCell {
  column: string;
  label: string;
  t: number;
  clock: string;
  diff: number;
  low: number;
  high: number;
  base: number;
  rel: number;
  sig: boolean;
  unit: string;
}

/**
 * Paired difference (other − baseline) per profile indicator and 10-min bin, relative to the
 * baseline's morning peak of that indicator, so rows with different units share one scale.
 */
export function heatCells(data: ExperimentData, opts: ViewOptions, other?: string): HeatCell[] {
  const base = data.meta.baseline;
  if (!base) return [];
  const cells: HeatCell[] = [];
  for (const [column, info] of Object.entries(data.profile_columns)) {
    const view = profileView(data, column, 'diff', opts);
    const pts = view.points.filter((p) => !other || p.scenario === other);
    const baseSeries = data.profiles[base]?.[column] as ProfileSeries | undefined;
    if (!baseSeries || !pts.length) continue;
    const peak = Math.max(...baseSeries.mean.map((v) => Math.abs(v ?? 0)));
    if (peak < 1e-9) continue;
    const baseAt = new Map(
      data.profiles[base].clock.map((c, i) => [c, baseSeries.mean[i] ?? 0] as const),
    );
    for (const p of pts)
      cells.push({
        column,
        label: info.label,
        t: p.t,
        clock: p.clock,
        diff: p.mean,
        low: p.low,
        high: p.high,
        base: baseAt.get(p.clock) ?? 0,
        rel: (p.mean / peak) * 100,
        sig: p.low * p.high > 0,
        unit: info.unit,
      });
  }
  return cells;
}

export function heatmapChart(cells: HeatCell[], width: number): Element {
  const rows = [...new Set(cells.map((c) => c.label))];
  const m = Math.max(10, ...cells.map((c) => Math.abs(c.rel)));
  const longest = Math.max(0, ...rows.map((l) => l.length));
  const ts = [...new Set(cells.map((c) => c.t))].sort((a, b) => a - b);
  return Plot.plot({
    width,
    height: 50 + rows.length * 40,
    marginLeft: Math.min(260, longest * 6.6 + 14),
    marginBottom: 30,
    marginTop: 6,
    style,
    padding: 0.08,
    x: {
      type: 'band',
      domain: ts,
      label: null,
      tickFormat: (t: number) => (t % 30 === 0 ? clockLabel(t) : ''),
      tickSize: 0,
    },
    y: { domain: rows, label: null, tickSize: 0 },
    color: {
      type: 'linear',
      domain: [-m, 0, m],
      range: [DIV_BETTER, DIV_MID, DIV_WORSE],
      interpolate: 'lab',
      clamp: true,
    },
    marks: [
      Plot.cell(cells, {
        x: 't',
        y: 'label',
        fill: 'rel',
        fillOpacity: (c: HeatCell) => (c.sig ? 1 : 0.3),
        rx: 2,
      }),
      Plot.tip(
        cells,
        Plot.pointer({
          x: 't',
          y: 'label',
          ...TIP,
          title: (c: HeatCell) =>
            `${c.label}, ${c.clock}\nrozdíl ${signed(c.diff)} ${c.unit} [${signed(c.low)}; ${signed(c.high)}]\nzáklad ${fmt(c.base)} ${c.unit} · ${signed(c.rel, 0)} % vrcholu základu${c.sig ? '' : '\nbez průkazného rozdílu'}`,
        }),
      ),
    ],
  });
}

// ------------------------------------------------------------------ paired runs (slope)

interface SlopePoint {
  scenario: string;
  seed: string;
  v: number;
}

/**
 * Slope chart: every seed is a line from the baseline to the other scenario(s), so the
 * pairing is visible (does the change hold for every run?); thick line = mean. A run that
 * gets worse is drawn in the status colour.
 */
export function slopeChart(data: ExperimentData, metric: string, width: number): Element {
  const info = data.metrics[metric];
  const k = info?.scale ?? 1;
  const unit = info?.unit ?? '';
  const base = data.meta.baseline;
  const ids = Object.keys(data.profiles);
  const order = base ? [base, ...ids.filter((x) => x !== base)] : ids;
  const pts: SlopePoint[] = data.runs
    .filter((r) => typeof r[metric] === 'number' && order.includes(String(r.scenario)))
    .map((r) => ({
      scenario: String(r.scenario),
      seed: String(r.seed),
      v: (r[metric] as number) * k,
    }));
  const bySeed = new Map<string, Map<string, number>>();
  for (const p of pts) {
    const m = bySeed.get(p.seed) ?? new Map<string, number>();
    m.set(p.scenario, p.v);
    bySeed.set(p.seed, m);
  }
  const lowerBetter = info?.lower_better !== false;
  const improved = (seed: string) => {
    const m = bySeed.get(seed);
    const a = base ? m?.get(base) : undefined;
    const b = m?.get(order[1]);
    if (a === undefined || b === undefined) return true;
    return lowerBetter ? b <= a : b >= a;
  };
  const means = order.map((sc) => {
    const own = pts.filter((p) => p.scenario === sc).map((p) => p.v);
    return { scenario: sc, v: own.reduce((a, b) => a + b, 0) / Math.max(1, own.length) };
  });
  return Plot.plot({
    width,
    height: 320,
    marginLeft: 52,
    marginRight: 96,
    marginTop: 30,
    style,
    x: {
      type: 'point',
      domain: order,
      label: null,
      tickFormat: (id: string) => scenarioLabel(id),
      padding: 0.2,
    },
    y: {
      label: `${info?.label ?? metric} [${unit}]`,
      labelArrow: 'none',
      grid: false,
      nice: true,
      zero: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks: [
      Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
      Plot.line(pts, {
        x: 'scenario',
        y: 'v',
        z: 'seed',
        stroke: (p: SlopePoint) => (improved(p.seed) ? INK_DIM : BAD),
        strokeOpacity: 0.5,
        strokeWidth: 1.2,
      }),
      Plot.dot(pts, {
        x: 'scenario',
        y: 'v',
        r: 4,
        fill: (p: SlopePoint) => scenarioColor(p.scenario),
        stroke: SURFACE,
        strokeWidth: 1.5,
      }),
      Plot.line(means, { x: 'scenario', y: 'v', stroke: INK, strokeWidth: 3 }),
      Plot.text(means, {
        x: 'scenario',
        y: 'v',
        dx: 10,
        textAnchor: 'start',
        text: (d: { v: number }) => `průměr ${fmt(d.v)}`,
        fill: INK,
        stroke: SURFACE,
        strokeWidth: 4,
        paintOrder: 'stroke',
        fontWeight: 600,
      }),
      Plot.tip(
        pts,
        Plot.pointer({
          x: 'scenario',
          y: 'v',
          ...TIP,
          title: (p: SlopePoint) => {
            const a = base ? bySeed.get(p.seed)?.get(base) : undefined;
            return `seed ${p.seed}\n${scenarioLabel(p.scenario)}: ${fmt(p.v)} ${unit}${a !== undefined && p.scenario !== base ? `\nrozdíl ${signed(p.v - a)} ${unit}` : ''}`;
          },
        }),
      ),
    ],
  });
}

/** „10 z 10 běhů je s S9 nižších nebo stejných než s S0“ – how consistent the change is. */
export function pairedCount(data: ExperimentData, metric: string): string | null {
  const base = data.meta.baseline;
  const other = Object.keys(data.profiles).find((x) => x !== base);
  if (!base || !other) return null;
  const lowerBetter = data.metrics[metric]?.lower_better !== false;
  const values = (sc: string) =>
    new Map(
      data.runs
        .filter((r) => String(r.scenario) === sc && typeof r[metric] === 'number')
        .map((r) => [String(r.seed), r[metric] as number]),
    );
  const a = values(base);
  const b = values(other);
  const seeds = [...a.keys()].filter((k) => b.has(k));
  if (!seeds.length) return null;
  const ok = seeds.filter((k) => {
    const x = a.get(k) as number;
    const y = b.get(k) as number;
    return lowerBetter ? y <= x : y >= x;
  }).length;
  return `${ok} z ${seeds.length} běhů je s ${other} ${lowerBetter ? 'nižších nebo stejných' : 'vyšších nebo stejných'} než s ${base}`;
}
