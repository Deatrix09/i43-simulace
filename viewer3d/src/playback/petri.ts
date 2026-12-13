import { seriesAt } from '../data/loader';
import type { Manifest, Series } from '../data/types';
import type { SignalAspect, SignalTimeline } from './events';

/** Aktuální značkování a stav Petriho sítě chodeckého semaforu P6 v čase t. */
export interface PetriState {
  /** False pro scénář s podchodem (např. S9), kde semafor P6 neexistuje. */
  hasSignal: boolean;
  /** Typ přechodu v P6 ('signal' | 'underpass' | 'zebra'). */
  crossingKind: 'signal' | 'underpass' | 'zebra';
  /** Aktuální stav světel semaforu pro vozidla. */
  aspect: SignalAspect;
  /** Zda je registrován aktivní požadavek chodce (fáze REQUESTED před červenou). */
  requested: boolean;
  /** Značkování míst M(t) = (P1, P2, P3, P4, P5). */
  tokens: {
    p1: number; // P1: Zelená pro auta (klid) [0 | 1]
    p2: number; // P2: Ochranný odstup zelené splněn [0 | 1]
    p3: number; // P3: Čekající chodci u přechodu P6 [0..N]
    p4: number; // P4: Aktivní požadavek na přechod (stisknuté tlačítko) [0 | 1]
    p5: number; // P5: Červená pro auta / chodci přecházejí [0 | 1]
  };
  /** Aktivní (právě pálící / povolené) přechody pro vizuální zvýraznění. */
  firing: {
    t1: boolean; // T1: Příchod chodce k P6
    t2: boolean; // T2: Stisk tlačítka
    t3: boolean; // T3: Přepnutí na červenou (synchronizace P4 + P2)
    t4: boolean; // T4: Přechod chodců přes vozovku / podchodem
    t5: boolean; // T5: Konec červené fáze
  };
  /** Chodci právě přecházející P6 (nebo procházející podchodem). */
  crossingNow: number;
  /** Délka červené fáze z dat běhu [s] (výchozí 17 s). */
  redDurationS: number;
  /** Minimální ochranný odstup mezi červenými z dat běhu [s] (výchozí 30 s). */
  minGreenGapS: number;
  /** Zbývající čas aktuální červené [s] (0 mimo červenou). */
  redRemainingS: number;
  /** Zbývající čas ochranného odstupu zelené [s] (0, když už je P2 obsazeno). */
  cooldownRemainingS: number;
  /** Počet červených fází spuštěných od začátku běhu do času t. */
  redCount: number;
  /** Počet stisků tlačítka od začátku běhu do času t. */
  pressCount: number;
  /** Aktuální délka kolony aut před semaforem P6 [m] (NaN, pokud není k dispozici). */
  queueP6M: number;
}

/** Index posledního prvku <= t v setříděném poli (binární vyhledávání), nebo -1. */
function lastLE(arr: ArrayLike<number>, t: number): number {
  let lo = 0;
  let hi = arr.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (arr[mid] <= t) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

const FLASH_S = 1.6;

/** Odvodí parametry semaforu a zrychlí dotazy na stav Petriho sítě v každém snímku. */
export class PetriModel {
  private readonly hasSignal: boolean;
  private readonly crossingKind: 'signal' | 'underpass' | 'zebra';
  private readonly p6Idx: number;
  private readonly redStarts: Float64Array;
  private readonly redEnds: Float64Array;
  private readonly presses: Float64Array;
  /** Řádky chodců pouze pro P6, setříděné podle času příchodu. */
  private readonly peds: { arrive: number; start: number; end: number; size: number }[];
  private readonly pedArrives: Float64Array;
  readonly redDurationS: number;
  readonly minGreenGapS: number;

  constructor(manifest: Manifest) {
    const sig = manifest.signal;
    this.hasSignal = sig !== null;
    const red = sig?.red ?? [];
    this.redStarts = Float64Array.from(red.map((r) => r[0]));
    this.redEnds = Float64Array.from(red.map((r) => r[1]));
    const presses = [...(sig?.presses_s ?? [])].sort((a, b) => a - b);
    this.presses = Float64Array.from(presses);

    // Délku červené a minimální odstup zelené odvodíme přímo z dat běhu (funguje i pro S4/S11/S12)
    this.redDurationS = red.length > 0 ? Math.max(1, Math.round(red[0][1] - red[0][0])) : 17;
    let minGap = Infinity;
    for (let i = 1; i < red.length; i++) {
      const gap = red[i][0] - red[i - 1][1];
      if (gap > 0.5 && gap < minGap) minGap = gap;
    }
    this.minGreenGapS = Number.isFinite(minGap) ? Math.round(minGap) : 30;

    const crossings = manifest.crossings ?? [];
    this.p6Idx = crossings.findIndex((c) => c.code === 'P6');
    this.crossingKind =
      this.p6Idx >= 0 ? crossings[this.p6Idx].kind : this.hasSignal ? 'signal' : 'underpass';

    this.peds = (manifest.pedestrians ?? [])
      .filter((r) => this.p6Idx >= 0 && r[0] === this.p6Idx)
      .map((r) => ({ arrive: r[1], start: r[2], end: r[3], size: r[4] }))
      .sort((a, b) => a.arrive - b.arrive);
    this.pedArrives = Float64Array.from(this.peds.map((p) => p.arrive));
  }

  /** Vyhodnotí kompletní značkování Petriho sítě a aktivitu přechodů v čase t [s]. */
  evaluate(t: number, signal: SignalTimeline, series: Series): PetriState {
    // Chodci u P6: procházíme jen okno za posledních 600 s (bez alokací)
    let waiting = 0;
    let crossingNow = 0;
    let recentArrive = false;
    const to = lastLE(this.pedArrives, t);
    const from = Math.max(0, lastLE(this.pedArrives, t - 600));
    for (let k = from; k <= to; k++) {
      const p = this.peds[k];
      if (p.arrive > t) break;
      if (t - p.arrive <= FLASH_S) recentArrive = true;
      if (t >= p.end) continue;
      if (t < p.start) waiting += p.size;
      else crossingNow += p.size;
    }

    const queueP6M = seriesAt(series, 'queue_semafor_m', t);

    if (!this.hasSignal) {
      return {
        hasSignal: false,
        crossingKind: this.crossingKind,
        aspect: 'green',
        requested: false,
        tokens: { p1: 1, p2: 1, p3: waiting, p4: 0, p5: 0 },
        firing: { t1: recentArrive, t2: false, t3: false, t4: crossingNow > 0, t5: false },
        crossingNow,
        redDurationS: 0,
        minGreenGapS: 0,
        redRemainingS: 0,
        cooldownRemainingS: 0,
        redCount: 0,
        pressCount: 0,
        queueP6M,
      };
    }

    const i = lastLE(this.redStarts, t);
    const inRed = i >= 0 && t < this.redEnds[i];
    const aspect = signal.aspectAt(t);
    const redRemainingS = inRed ? Math.max(0, this.redEnds[i] - t) : 0;

    const prevRedEnd = inRed
      ? i > 0
        ? this.redEnds[i - 1]
        : -Infinity
      : i >= 0
        ? this.redEnds[i]
        : -Infinity;
    const nextRedStart = inRed
      ? Infinity
      : i + 1 < this.redStarts.length
        ? this.redStarts[i + 1]
        : Infinity;

    const pi = lastLE(this.presses, t);
    const lastPress = pi >= 0 ? this.presses[pi] : -Infinity;
    const requested =
      !inRed && pi >= 0 && lastPress >= prevRedEnd - 1e-6 && nextRedStart < Infinity;

    const cooldownRemainingS =
      !inRed && Number.isFinite(prevRedEnd) ? Math.max(0, prevRedEnd + this.minGreenGapS - t) : 0;

    const p1 = inRed || requested ? 0 : 1;
    const p2 = !inRed && cooldownRemainingS <= 0 ? 1 : 0;
    const p3 = waiting;
    const p4 = requested ? 1 : 0;
    const p5 = inRed ? 1 : 0;

    const t1 = recentArrive;
    const t2 = pi >= 0 && t - lastPress <= FLASH_S;
    const t3 = aspect === 'yellow' || (inRed && t - this.redStarts[i] <= FLASH_S);
    const t4 = inRed && crossingNow > 0;
    const t5 = aspect === 'red_yellow' || (!inRed && t - prevRedEnd <= FLASH_S);

    return {
      hasSignal: true,
      crossingKind: this.crossingKind,
      aspect,
      requested,
      tokens: { p1, p2, p3, p4, p5 },
      firing: { t1, t2, t3, t4, t5 },
      crossingNow,
      redDurationS: this.redDurationS,
      minGreenGapS: this.minGreenGapS,
      redRemainingS,
      cooldownRemainingS,
      redCount: i + 1,
      pressCount: pi + 1,
      queueP6M,
    };
  }
}
