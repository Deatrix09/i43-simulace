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
  type Show,
  signed,
  style,
  SURFACE,
  TIP,
} from './charts';
import type { ExperimentData } from './types';

/**
 * Reliability of the trip (travel-time percentiles) and the buses trip by trip.
 *
 * Both read `summary` (mean and CI over the runs) and `paired` (difference to the baseline
 * over the same seeds) of an experiment computed with the percentile / per-trip metrics
 * (`travel_time_p50_s`, `…p85_s`, `…p95_s`, `bus_trip_travel_s.<HH:MM line>`,
 * `bus_trip_lost_s.<HH:MM line>`); older experiments do not have them (`has…` = false).
 */

export const STATS = [
  { metric: 'mean_travel_time_s', label: 'průměr' },
  { metric: 'travel_time_p50_s', label: 'medián (P50)' },
  { metric: 'travel_time_p85_s', label: 'P85' },
  { metric: 'travel_time_p95_s', label: 'P95 – nejpomalejších 5 %' },
] as const;

export const hasPercentiles = (data: ExperimentData) =>
  data.summary.some((s) => s.metric === 'travel_time_p95_s' && s.mean !== null);

interface StatPoint {
  stat: string;
  scenario: string;
  v: number;
  low: number;
  high: number;
  sig: boolean;
  better: boolean;
}

/** Travel time statistics per scenario (minutes), or their paired differences. */
export function percentilePoints(data: ExperimentData, show: Show): StatPoint[] {
  const base = data.meta.baseline;
  const out: StatPoint[] = [];
  if (show === 'diff' && base) {
    for (const s of STATS)
      for (const p of data.paired.filter((x) => x.metric === s.metric && x.diff !== null)) {
        const low = (p.diff_low ?? p.diff ?? 0) / 60;
        const high = (p.diff_high ?? p.diff ?? 0) / 60;
        out.push({
          stat: s.label,
          scenario: p.other,
          v: (p.diff as number) / 60,
          low,
          high,
          sig: low * high > 0,
          better: (p.diff as number) < 0,
        });
      }
    return out;
  }
  const only = typeof show === 'object' ? show.scenario : null;
  for (const s of STATS)
    for (const r of data.summary.filter(
      (x) =>
        x.metric === s.metric &&
        x.mean !== null &&
        data.profiles[x.variant] !== undefined &&
        (!only || x.variant === only),
    ))
      out.push({
        stat: s.label,
        scenario: r.variant,
        v: (r.mean as number) / 60,
        low: (r.ci_low ?? r.mean ?? 0) / 60,
        high: (r.ci_high ?? r.mean ?? 0) / 60,
        sig: true,
        better: true,
      });
  return out;
}

/**
 * Dot plot: mean, median, P85 and P95 of the travel time per scenario with 95 % CI
 * (diff mode: their paired differences, coloured by significance). The spread between
 * the median and P95 is what a driver has to plan for.
 */
export function percentileChart(points: StatPoint[], diff: boolean, width: number): Element {
  const scen = [...new Set(points.map((p) => p.scenario))];
  const dyOf = (sc: string) =>
    scen.length > 1 ? (scen.indexOf(sc) - (scen.length - 1) / 2) * 9 : 0;
  const color = (p: StatPoint) =>
    diff ? (!p.sig ? INK_DIM : p.better ? GOOD : BAD) : scenarioColor(p.scenario);
  const textCol = 150;
  const rows = STATS.map((s) => s.label).filter((l) => points.some((p) => p.stat === l));
  const label = (stat: string) =>
    points
      .filter((p) => p.stat === stat)
      .map((p) =>
        diff
          ? `${p.sig ? (p.better ? '▼' : '▲') : '≈'} ${signed(p.v)} min`
          : `${scen.length > 1 ? `${p.scenario} ` : ''}${fmt(p.v)}`,
      )
      .join('   ');
  return Plot.plot({
    width,
    height: 60 + rows.length * (scen.length > 1 ? 44 : 34),
    marginLeft: 170,
    marginRight: textCol,
    marginBottom: 40,
    marginTop: 10,
    style,
    y: { domain: rows, label: null, tickSize: 0 },
    x: {
      label: diff ? 'rozdíl doby průjezdu [min]' : 'doba průjezdu [min]',
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      nice: true,
      zero: true,
      tickFormat: (v: number) => fmt(v, 0),
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleX([0], { stroke: diff ? INK : INK_DIM, strokeWidth: diff ? 1.5 : 1 }),
      ...scen.flatMap((sc) => {
        const own = points.filter((p) => p.scenario === sc);
        const dy = dyOf(sc);
        return [
          Plot.ruleY(own, {
            y: 'stat',
            x1: 'low',
            x2: 'high',
            stroke: color,
            strokeWidth: 2.5,
            dy,
          }),
          Plot.dot(own, {
            y: 'stat',
            x: 'v',
            r: 5,
            fill: color,
            stroke: SURFACE,
            strokeWidth: 2,
            dy,
          }),
        ];
      }),
      Plot.text(rows, {
        y: (d: string) => d,
        frameAnchor: 'right',
        dx: textCol - 6,
        textAnchor: 'end',
        text: label,
        fill: INK,
        fontWeight: 600,
      }),
      Plot.tip(
        points,
        Plot.pointer({
          y: 'stat',
          x: 'v',
          ...TIP,
          title: (p: StatPoint) =>
            `${diff ? diffLabel(p.scenario, null).replace(' − null', ` − základ`) : scenarioLabel(p.scenario)}\n${p.stat}: ${diff ? signed(p.v) : fmt(p.v)} min [${fmt(p.low)}; ${fmt(p.high)}]`,
        }),
      ),
    ],
  });
}

// ------------------------------------------------------------------ buses trip by trip

export interface BusTripRow {
  key: string;
  clock: string;
  line: string;
  scenario: string;
  measure: 'travel' | 'lost';
  mean: number;
  low: number;
  high: number;
  n: number;
}

export interface BusTripDiff {
  key: string;
  clock: string;
  line: string;
  other: string;
  measure: 'travel' | 'lost';
  diff: number;
  low: number;
  high: number;
  sig: boolean;
}

const PREFIX = { travel: 'bus_trip_travel_s.', lost: 'bus_trip_lost_s.' } as const;

export const hasBusTrips = (data: ExperimentData) =>
  data.summary.some((s) => s.metric.startsWith(PREFIX.lost));

const split = (key: string) => {
  const [clock, line] = key.split(' ');
  return { clock: clock ?? key, line: line ?? '' };
};

/** Per trip and scenario: mean travel / lost time [min] with CI over the runs. */
export function busTripRows(data: ExperimentData): BusTripRow[] {
  const out: BusTripRow[] = [];
  for (const measure of ['travel', 'lost'] as const)
    for (const s of data.summary) {
      if (!s.metric.startsWith(PREFIX[measure]) || s.mean === null) continue;
      if (data.profiles[s.variant] === undefined) continue;
      const key = s.metric.slice(PREFIX[measure].length);
      out.push({
        key,
        ...split(key),
        scenario: s.variant,
        measure,
        mean: s.mean / 60,
        low: (s.ci_low ?? s.mean) / 60,
        high: (s.ci_high ?? s.mean) / 60,
        n: s.n,
      });
    }
  return out;
}

/** Per trip: paired difference other − baseline [min] with CI. */
export function busTripDiffs(data: ExperimentData): BusTripDiff[] {
  const out: BusTripDiff[] = [];
  for (const measure of ['travel', 'lost'] as const)
    for (const p of data.paired) {
      if (!p.metric.startsWith(PREFIX[measure]) || p.diff === null) continue;
      const key = p.metric.slice(PREFIX[measure].length);
      const low = (p.diff_low ?? p.diff) / 60;
      const high = (p.diff_high ?? p.diff) / 60;
      out.push({
        key,
        ...split(key),
        other: p.other,
        measure,
        diff: p.diff / 60,
        low,
        high,
        sig: low * high > 0 && Number.isFinite(low),
      });
    }
  return out;
}

const MEASURE_LABEL = {
  travel: 'doba průjezdu autobusu [min]',
  lost: 'stání mimo zastávky (v koloně) [min]',
};

/**
 * Trip by trip (rows sorted by the scheduled time): the scenarios as dots joined by a line
 * (dumbbell), one scenario with its CI, or the paired difference with CI.
 */
export function busChart(
  data: ExperimentData,
  show: Show,
  measure: 'travel' | 'lost',
  width: number,
): Element {
  const diff = show === 'diff';
  const only = typeof show === 'object' ? show.scenario : null;
  const rows = busTripRows(data).filter(
    (r) => r.measure === measure && (!only || r.scenario === only),
  );
  const diffs = busTripDiffs(data).filter((d) => d.measure === measure);
  const keys = [...new Set((diff ? diffs : rows).map((r) => r.key))].sort();
  const pairs = keys.map((key) => {
    const own = rows.filter((r) => r.key === key);
    return {
      key,
      lo: Math.min(...own.map((r) => r.mean)),
      hi: Math.max(...own.map((r) => r.mean)),
    };
  });
  const color = (d: BusTripDiff) => (!d.sig ? INK_DIM : d.diff < 0 ? GOOD : BAD);
  return Plot.plot({
    width,
    height: 50 + keys.length * 22,
    marginLeft: 82,
    marginRight: 20,
    marginBottom: 40,
    marginTop: 8,
    style,
    y: {
      domain: keys,
      label: null,
      tickSize: 0,
      tickFormat: (k: string) => `${split(k).clock} · ${split(k).line}`,
    },
    x: {
      label: diff ? `rozdíl – ${MEASURE_LABEL[measure]}` : MEASURE_LABEL[measure],
      labelAnchor: 'center',
      labelArrow: 'none',
      labelOffset: 34,
      nice: true,
      zero: true,
      tickFormat: (v: number) => fmt(v, 1),
    },
    marks: [
      Plot.gridX({ stroke: GRID, strokeOpacity: 1 }),
      Plot.ruleX([0], { stroke: diff ? INK : INK_DIM, strokeWidth: diff ? 1.5 : 1 }),
      ...(diff
        ? [
            Plot.ruleY(diffs, { y: 'key', x1: 'low', x2: 'high', stroke: color, strokeWidth: 2 }),
            Plot.dot(diffs, { y: 'key', x: 'diff', r: 4.5, fill: color, stroke: SURFACE }),
            Plot.tip(
              diffs,
              Plot.pointer({
                y: 'key',
                x: 'diff',
                ...TIP,
                title: (d: BusTripDiff) =>
                  `spoj ${d.line} v ${d.clock}\n${diffLabel(d.other, data.meta.baseline)}: ${signed(d.diff)} min [${signed(d.low)}; ${signed(d.high)}]${d.sig ? '' : '\nbez průkazného rozdílu'}`,
              }),
            ),
          ]
        : [
            ...(only
              ? [Plot.ruleY(rows, { y: 'key', x1: 'low', x2: 'high', stroke: INK_DIM })]
              : [
                  Plot.ruleY(pairs, {
                    y: 'key',
                    x1: 'lo',
                    x2: 'hi',
                    stroke: INK_DIM,
                    strokeWidth: 2,
                  }),
                ]),
            Plot.dot(rows, {
              y: 'key',
              x: 'mean',
              r: 4.5,
              fill: (r: BusTripRow) => scenarioColor(r.scenario),
              stroke: SURFACE,
              strokeWidth: 1.5,
            }),
            Plot.tip(
              rows,
              Plot.pointer({
                y: 'key',
                x: 'mean',
                ...TIP,
                title: (r: BusTripRow) =>
                  `spoj ${r.line} v ${r.clock}, ${scenarioLabel(r.scenario)}\n${fmt(r.mean)} min [${fmt(r.low)}; ${fmt(r.high)}], ${r.n} běhů`,
              }),
            ),
          ]),
    ],
  });
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Short text for the notebook: which trips lose the most and how much the change saves. */
export function busSummary(data: ExperimentData): string | null {
  const rows = busTripRows(data).filter((r) => r.measure === 'lost');
  if (!rows.length) return null;
  const base = data.meta.baseline ?? rows[0].scenario;
  const own = rows.filter((r) => r.scenario === base).sort((a, b) => b.mean - a.mean);
  const worst = own.slice(0, 3).map((r) => `${r.line} v ${r.clock} (${fmt(r.mean)} min)`);
  const diffs = busTripDiffs(data).filter((d) => d.measure === 'lost');
  const total = diffs.reduce((a, d) => a + d.diff, 0);
  const sig = diffs.filter((d) => d.sig && d.diff < 0).length;
  return `Nejvíc stojí v koloně (${scenarioLabel(base)}): ${worst.join(', ')}.${
    diffs.length
      ? ` ${cap(diffLabel(diffs[0].other, base))}: průkazně méně stání u ${sig} z ${diffs.length} spojů, celkem ${signed(total)} min za ráno.`
      : ''
  }`;
}
