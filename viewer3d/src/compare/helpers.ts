import type { ExperimentData } from './types';

/** Jedna složka skládaného sloupce „Rozklad času“ v compare.html [min]. */
export interface TimePart {
  scenario: string; // kód scénáře (S0, S9…)
  part: string; // název složky (volná jízda / zdržení na úseku / čekání před Lažany)
  from: number; // počáteční souřadnice úseku na ose X [min]
  to: number; // koncová souřadnice úseku na ose X [min]
  value: number; // délka této složky času [min]
}

export const TIME_PARTS = ['volná jízda', 'zdržení na úseku', 'čekání před Lažany'] as const;

/**
 * Rozklad průměrné doby průjezdu na volnou jízdu, zdržení na silnici a čekání před
 * modelem [min]: volná jízda = průjezd − zdržení; zdržení na úseku = silnice − volná jízda; čekání na vjezdu = průjezd − silnice.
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

/** Jeden ranní autobusový spoj v grafu a tabulce autobusů v compare.html [min]. */
export interface BusTripRow {
  key: string; // klíč spoje z bus_trip_* ("HH:MM linka", např. "07:18 301")
  clock: string; // čas vjezdu spoje do úseku podle GTFS (HH:MM)
  line: string; // číslo linky IDS JMK (301, 313, 152)
  scenario: string; // kód scénáře
  measure: 'travel' | 'lost'; // travel = celková doba jízdy, lost = zdržení v koloně mimo zastávky
  mean: number; // průměrná doba přes seedy [min]
  low: number; // dolní mez 95% IS [min]
  high: number; // horní mez 95% IS [min]
  n: number; // počet replikací
}

const BUS_PREFIX = { travel: 'bus_trip_travel_s.', lost: 'bus_trip_lost_s.' } as const;

/** Pro každý spoj a scénář: průměrná doba jízdy / zpoždění [min] s intervalem spolehlivosti přes běhy. */
export function busTripRows(data: ExperimentData): BusTripRow[] {
  const out: BusTripRow[] = [];
  for (const measure of ['travel', 'lost'] as const) {
    for (const s of data.summary) {
      if (!s.metric.startsWith(BUS_PREFIX[measure]) || s.mean === null) continue;
      if (data.profiles[s.variant] === undefined) continue;
      const key = s.metric.slice(BUS_PREFIX[measure].length);
      const [clock, line] = key.split(' ');
      out.push({
        key,
        clock: clock ?? key,
        line: line ?? '',
        scenario: s.variant,
        measure,
        mean: s.mean / 60,
        low: (s.ci_low ?? s.mean) / 60,
        high: (s.ci_high ?? s.mean) / 60,
        n: s.n,
      });
    }
  }
  return out;
}
