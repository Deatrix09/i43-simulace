import * as Plot from '@observablehq/plot';
import type { ExperimentData, ProfileSeries, SensitivityRow } from './types';

/**
 * Charts of the comparison page (Observable Plot, SVG). Colours follow the scenario, not its
 * position: the dark-surface steps of the validated reference palette (dataviz skill,
 * `validate_palette.js --mode dark --surface #2d3034`: all checks pass). The observed reference
 * (DP Londin 2022) is neutral ink with markers, never a scenario hue.
 */

const SLOT = ['#3987e5', '#d95926', '#199e70', '#c98500', '#d55181', '#008300', '#9085e9'];
/** Fixed scenario → slot mapping (stable across experiments and filters). */
const ORDER = ['S0', 'S9', 'S1', 'S4', 'S2', 'S3', 'S5', 'S6', 'S7', 'S8'];
export const INK = '#f3f2ee';
export const INK_DIM = '#b9bcc1';
const GRID = '#43474d';

export function scenarioColor(id: string): string {
  const i = ORDER.indexOf(id.split(/[[{]/)[0]);
  return SLOT[(i < 0 ? ORDER.length : i) % SLOT.length];
}

const minutes = (clock: string) => {
  const [h, m] = clock.split(':').map(Number);
  return h * 60 + m;
};
export const clockLabel = (min: number) =>
  `${Math.floor(min / 60)}:${String(Math.round(min % 60)).padStart(2, '0')}`;

export const fmt = (x: number | null | undefined, digits = 1) =>
  x === null || x === undefined || !Number.isFinite(x)
    ? '–'
    : x.toLocaleString('cs-CZ', { maximumFractionDigits: digits, minimumFractionDigits: 0 });

const style = {
  background: 'transparent',
  color: INK,
  fontFamily: "'Overpass Variable', system-ui, sans-serif",
  fontSize: '12px',
  overflow: 'visible',
};

interface ProfilePoint {
  scenario: string;
  t: number;
  clock: string;
  mean: number;
  low: number;
  high: number;
}

function profilePoints(data: ExperimentData, column: string, from: number, to: number) {
  const pts: ProfilePoint[] = [];
  for (const [scenario, p] of Object.entries(data.profiles)) {
    const s = p[column] as ProfileSeries | undefined;
    if (!s) continue;
    p.clock.forEach((clock, i) => {
      const t = minutes(clock);
      if (t < from || t > to || s.mean[i] === null) return;
      pts.push({
        scenario,
        t,
        clock,
        mean: s.mean[i] as number,
        low: (s.low[i] ?? s.mean[i]) as number,
        high: (s.high[i] ?? s.mean[i]) as number,
      });
    });
  }
  return pts;
}

/**
 * Course of the morning: mean per scenario with its 95 % CI band; for the delay also the
 * observed reference. Hover = crosshair + tooltip; click reports the clock (→ 3D link).
 */
export function profileChart(
  data: ExperimentData,
  column: string,
  width: number,
  onPick: (clock: string) => void,
): Element {
  const info = data.profile_columns[column];
  const from = 6 * 60;
  const to = 10 * 60;
  const pts = profilePoints(data, column, from, to);
  const scenarios = [...new Set(pts.map((p) => p.scenario))];
  const ref =
    column === 'delay_s'
      ? data.reference.map((r) => ({ t: minutes(r.clock), clock: r.clock, v: r.delay_min }))
      : [];
  const marks: Plot.Markish[] = [
    Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
    Plot.ruleY([0], { stroke: INK_DIM }),
    ...scenarios.map((sc) =>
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
    ),
    ...scenarios.map((sc) =>
      Plot.lineY(
        pts.filter((p) => p.scenario === sc),
        { x: 't', y: 'mean', stroke: scenarioColor(sc), strokeWidth: 2, curve: 'monotone-x' },
      ),
    ),
  ];
  if (ref.length) {
    marks.push(
      Plot.lineY(ref, { x: 't', y: 'v', stroke: INK, strokeWidth: 1.5, strokeDasharray: '5 4' }),
      Plot.dot(ref, { x: 't', y: 'v', fill: INK, r: 3, stroke: '#2d3034', strokeWidth: 1.5 }),
    );
  }
  // direct labels at the right end of each line (≤ 4 series)
  for (const sc of scenarios) {
    const last = pts.filter((p) => p.scenario === sc).at(-1);
    if (last)
      marks.push(
        Plot.text([last], {
          x: 't',
          y: 'mean',
          text: () => sc,
          dx: 8,
          textAnchor: 'start',
          fill: INK,
          fontWeight: 600,
        }),
      );
  }
  marks.push(
    Plot.ruleX(pts, Plot.pointerX({ x: 't', stroke: INK_DIM, strokeDasharray: '2 3' })),
    Plot.tip(
      pts,
      Plot.pointerX({
        x: 't',
        y: 'mean',
        fill: '#23262a',
        stroke: GRID,
        title: (p: ProfilePoint) => {
          const same = pts.filter((q) => q.t === p.t);
          const lines = same.map(
            (q) => `${q.scenario}: ${fmt(q.mean)} ${info.unit}  [${fmt(q.low)}; ${fmt(q.high)}]`,
          );
          const r = ref.find((x) => x.t === p.t);
          if (r) lines.push(`Londin 2022: ${fmt(r.v)} min`);
          return [`${p.clock}`, ...lines, 'klik = otevřít ve 3D'].join('\n');
        },
      }),
    ),
  );
  const plot = Plot.plot({
    width,
    height: 300,
    marginLeft: 48,
    marginRight: 44,
    style,
    x: { domain: [from, to], ticks: 9, tickFormat: clockLabel, label: null },
    y: { label: `${info.label} [${info.unit}]`, grid: false, nice: true, zero: true },
    marks,
  }) as (HTMLElement | SVGSVGElement) & { value?: ProfilePoint | null };
  plot.style.cursor = 'crosshair';
  plot.addEventListener('click', () => {
    if (plot.value) onPick(plot.value.clock);
  });
  return plot;
}

/** Value of every run (dot) with the mean (tick) and its CI (rule) per scenario. */
export function distributionChart(data: ExperimentData, metric: string, width: number): Element {
  const info = data.metrics[metric];
  const k = info?.scale ?? 1;
  const runs = data.runs
    .filter((r) => typeof r[metric] === 'number')
    .map((r) => ({ scenario: String(r.scenario), seed: r.seed, v: (r[metric] as number) * k }));
  const summary = data.summary
    .filter((s) => s.metric === metric && s.mean !== null && data.profiles[s.variant] !== undefined)
    .map((s) => ({
      scenario: s.variant,
      mean: (s.mean as number) * k,
      low: (s.ci_low ?? s.mean ?? 0) * k,
      high: (s.ci_high ?? s.mean ?? 0) * k,
    }));
  const scenarios = [...new Set(runs.map((r) => r.scenario))];
  return Plot.plot({
    width,
    height: 70 + 46 * scenarios.length,
    marginLeft: 48,
    style,
    y: { domain: scenarios, label: null },
    x: { label: `${info?.label ?? metric} [${info?.unit ?? ''}]`, grid: true, nice: true },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleY(summary, { y: 'scenario', x1: 'low', x2: 'high', stroke: INK, strokeWidth: 3 }),
      Plot.tickX(summary, { y: 'scenario', x: 'mean', stroke: INK, strokeWidth: 2.5 }),
      Plot.dot(runs, {
        y: 'scenario',
        x: 'v',
        r: 5,
        fill: (d: { scenario: string }) => scenarioColor(d.scenario),
        stroke: '#2d3034',
        strokeWidth: 2,
        tip: { fill: '#23262a', stroke: GRID },
        title: (d: { scenario: string; seed: unknown; v: number }) =>
          `${d.scenario}, seed ${d.seed}\n${fmt(d.v)} ${info?.unit ?? ''}`,
      }),
    ],
  });
}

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
 * value, with 95 % CI whiskers; the vertical rule is the default case, 0 = no effect.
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
  return Plot.plot({
    width,
    height: 60 + 38 * data.length,
    marginLeft: 260,
    style,
    y: { domain: order, label: null },
    x: {
      label: `rozdíl ${base ? '' : ''}[${unit}] (záporný = podchod lepší)`,
      grid: true,
      nice: true,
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
            tip: { fill: '#23262a', stroke: GRID },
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
              dy: -8,
              text: () => `výchozí ${fmt(baseV)} ${unit}`,
              fill: '#f2b705',
            }),
          ]
        : []),
    ],
  });
}
