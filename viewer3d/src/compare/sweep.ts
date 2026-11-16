import * as Plot from '@observablehq/plot';
import { BAD, GOOD } from './analysis';
import {
  diffLabel,
  fmt,
  GRID,
  INK,
  INK_DIM,
  scenarioColor,
  scenarioLabel,
  signed,
  style,
  SURFACE,
  TIP,
} from './charts';
import type { ExperimentData, SweepRow } from './types';

/**
 * Break point by intensity (`i43 sweep`): every scenario at a constant demand from 600 to
 * 1 800 veh/h with the same seeds. The break point is the intensity at which the mean
 * delay first reaches the threshold (2 min), linearly interpolated between the levels.
 */

export const SWEEP_METRICS = [
  'mean_delay_s',
  'travel_time_p95_s',
  'max_queue_length_m',
  'max_entry_queue_veh',
  'throughput_vph',
  'bus_travel_time_s',
] as const;

export interface SweepPoint {
  scenario: string;
  vph: number;
  mean: number;
  low: number;
  high: number;
  diff: number | null;
  dlow: number | null;
  dhigh: number | null;
}

/** One metric of a sweep in the unit of the page (× metrics[metric].scale). */
export function sweepPoints(data: ExperimentData, metric: string): SweepPoint[] {
  const k = data.metrics[metric]?.scale ?? 1;
  return (data.sweep ?? [])
    .filter((r: SweepRow) => r.metric === metric && r.mean !== null)
    .map((r) => ({
      scenario: r.scenario,
      vph: r.vph,
      mean: (r.mean as number) * k,
      low: (r.ci_low ?? r.mean ?? 0) * k,
      high: (r.ci_high ?? r.mean ?? 0) * k,
      diff: r.diff === null ? null : r.diff * k,
      dlow: r.diff_low === null ? null : r.diff_low * k,
      dhigh: r.diff_high === null ? null : r.diff_high * k,
    }))
    .sort((a, b) => a.vph - b.vph);
}

export interface BreakPoint {
  scenario: string;
  /** interpolated intensity [veh/h], null = not reached in the range */
  vph: number | null;
  /** highest level tested */
  max: number;
}

/** First intensity with mean delay ≥ `thresholdMin`, interpolated between the levels. */
export function breakPoints(data: ExperimentData, thresholdMin = 2): BreakPoint[] {
  const pts = sweepPoints(data, 'mean_delay_s');
  const out: BreakPoint[] = [];
  for (const sc of [...new Set(pts.map((p) => p.scenario))]) {
    const own = pts.filter((p) => p.scenario === sc);
    let vph: number | null = null;
    for (let i = 0; i < own.length; i++) {
      if (own[i].mean < thresholdMin) continue;
      if (i === 0) vph = own[0].vph;
      else {
        const a = own[i - 1];
        const b = own[i];
        vph = a.vph + ((thresholdMin - a.mean) / (b.mean - a.mean)) * (b.vph - a.vph);
      }
      break;
    }
    out.push({ scenario: sc, vph, max: Math.max(...own.map((p) => p.vph)) });
  }
  return out;
}

export function breakText(data: ExperimentData, thresholdMin = 2): string {
  const bps = breakPoints(data, thresholdMin);
  return bps
    .map(
      (b) =>
        `${scenarioLabel(b.scenario)}: ${
          b.vph === null
            ? `ani při ${fmt(b.max, 0)} voz/h zdržení nepřesáhne ${fmt(thresholdMin)} min`
            : `zdržení přesáhne ${fmt(thresholdMin)} min při ≈ ${fmt(Math.round(b.vph / 10) * 10, 0)} voz/h`
        }`,
    )
    .join('; ');
}

/**
 * Metric × intensity per scenario with its 95 % CI band; for the delay the threshold and
 * the break points, for the throughput the line "throughput = demand" (capacity reached
 * where the curve falls below it).
 */
export function sweepChart(
  data: ExperimentData,
  metric: string,
  width: number,
  only: string | null = null,
): Element {
  const info = data.metrics[metric];
  const unit = info?.unit ?? '';
  const pts = sweepPoints(data, metric).filter((p) => !only || p.scenario === only);
  const scen = [...new Set(pts.map((p) => p.scenario))];
  const vphs = [...new Set(pts.map((p) => p.vph))];
  const marks: Plot.Markish[] = [
    Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
    Plot.ruleY([0], { stroke: INK_DIM }),
  ];
  if (metric === 'throughput_vph')
    marks.push(
      Plot.line(
        [
          { x: Math.min(...vphs), y: Math.min(...vphs) },
          { x: Math.max(...vphs), y: Math.max(...vphs) },
        ],
        { x: 'x', y: 'y', stroke: INK_DIM, strokeDasharray: '5 4' },
      ),
      Plot.text([{ x: Math.max(...vphs), y: Math.max(...vphs) }], {
        x: 'x',
        y: 'y',
        dy: -10,
        textAnchor: 'end',
        text: () => 'propustnost = poptávka',
        fill: INK_DIM,
      }),
    );
  if (metric === 'mean_delay_s') {
    marks.push(
      Plot.ruleY([2], { stroke: '#f2b705', strokeDasharray: '4 3', strokeWidth: 1.5 }),
      Plot.text([2], {
        y: (d: number) => d,
        frameAnchor: 'left',
        dx: 6,
        dy: -8,
        textAnchor: 'start',
        text: () => 'práh 2 min',
        fill: '#f2b705',
      }),
    );
    for (const b of breakPoints(data).filter((x) => x.vph !== null && scen.includes(x.scenario)))
      marks.push(
        Plot.ruleX([b.vph as number], {
          stroke: scenarioColor(b.scenario),
          strokeWidth: 1.5,
          strokeDasharray: '2 3',
        }),
        Plot.text([b.vph as number], {
          x: (d: number) => d,
          frameAnchor: 'top',
          dy: scen.indexOf(b.scenario) * 15 - 2,
          dx: 4,
          textAnchor: 'start',
          text: () =>
            `${b.scenario}: bod zlomu ≈ ${fmt(Math.round((b.vph as number) / 10) * 10, 0)}`,
          fill: INK,
          stroke: SURFACE,
          strokeWidth: 4,
          paintOrder: 'stroke',
          fontWeight: 600,
        }),
      );
  }
  for (const sc of scen) {
    const own = pts.filter((p) => p.scenario === sc);
    marks.push(
      Plot.areaY(own, {
        x: 'vph',
        y1: 'low',
        y2: 'high',
        fill: scenarioColor(sc),
        fillOpacity: 0.18,
      }),
      Plot.lineY(own, { x: 'vph', y: 'mean', stroke: scenarioColor(sc), strokeWidth: 2 }),
      Plot.dot(own, {
        x: 'vph',
        y: 'mean',
        r: 4,
        fill: scenarioColor(sc),
        stroke: SURFACE,
        strokeWidth: 1.5,
      }),
    );
    const last = own.at(-1);
    if (last)
      marks.push(
        Plot.text([last], {
          x: 'vph',
          y: 'mean',
          dx: 8,
          textAnchor: 'start',
          text: () => sc,
          fill: INK,
          fontWeight: 600,
        }),
      );
  }
  marks.push(
    Plot.ruleX(pts, Plot.pointerX({ x: 'vph', stroke: INK_DIM, strokeDasharray: '2 3' })),
    Plot.tip(
      pts,
      Plot.pointerX({
        x: 'vph',
        y: 'mean',
        ...TIP,
        title: (p: SweepPoint) =>
          [
            `${fmt(p.vph, 0)} voz/h`,
            ...pts
              .filter((q) => q.vph === p.vph)
              .map(
                (q) =>
                  `${scenarioLabel(q.scenario)}: ${fmt(q.mean)} ${unit} [${fmt(q.low)}; ${fmt(q.high)}]${q.diff !== null ? `, rozdíl ${signed(q.diff)}` : ''}`,
              ),
          ].join('\n'),
      }),
    ),
  );
  return Plot.plot({
    width,
    height: 320,
    marginLeft: 56,
    marginRight: 40,
    marginTop: 34,
    marginBottom: 40,
    style,
    x: {
      label: 'stálá intenzita na vstupu [voz/h]',
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      ticks: vphs.length <= 13 ? vphs : undefined,
      tickFormat: (v: number) => fmt(v, 0),
    },
    y: {
      label: `${info?.label ?? metric} [${unit}]`,
      labelArrow: 'none',
      nice: true,
      zero: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks,
  });
}

/** Paired difference other − baseline per intensity with its CI (coloured by significance). */
export function sweepDiffChart(data: ExperimentData, metric: string, width: number): Element {
  const info = data.metrics[metric];
  const unit = info?.unit ?? '';
  const lowerBetter = info?.lower_better !== false;
  const pts = sweepPoints(data, metric).filter((p) => p.diff !== null);
  const sig = (p: SweepPoint) => (p.dlow ?? 0) * (p.dhigh ?? 0) > 0;
  const color = (p: SweepPoint) =>
    !sig(p) ? INK_DIM : (lowerBetter ? (p.diff ?? 0) < 0 : (p.diff ?? 0) > 0) ? GOOD : BAD;
  const base = data.meta.baseline;
  return Plot.plot({
    width,
    height: 240,
    marginLeft: 56,
    marginRight: 20,
    marginBottom: 40,
    marginTop: 30,
    style,
    x: {
      label: 'stálá intenzita na vstupu [voz/h]',
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      tickFormat: (v: number) => fmt(v, 0),
    },
    y: {
      label: `rozdíl ${pts[0] ? diffLabel(pts[0].scenario, base) : ''} [${unit}]`,
      labelArrow: 'none',
      nice: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks: [
      Plot.gridY({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleY([0], { stroke: INK, strokeWidth: 1.5 }),
      Plot.ruleX(pts, { x: 'vph', y1: 'dlow', y2: 'dhigh', stroke: color, strokeWidth: 2.5 }),
      Plot.dot(pts, { x: 'vph', y: 'diff', r: 5, fill: color, stroke: SURFACE, strokeWidth: 2 }),
      Plot.tip(
        pts,
        Plot.pointerX({
          x: 'vph',
          y: 'diff',
          ...TIP,
          title: (p: SweepPoint) =>
            `${fmt(p.vph, 0)} voz/h\n${diffLabel(p.scenario, base)}: ${signed(p.diff ?? 0)} ${unit} [${signed(p.dlow ?? 0)}; ${signed(p.dhigh ?? 0)}]${sig(p) ? '' : '\nbez průkazného rozdílu'}`,
        }),
      ),
    ],
  });
}
