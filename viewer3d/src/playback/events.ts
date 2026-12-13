import type { BayInterval, SignalInfo } from '../data/types';

/** Index posledního intervalu s počátkem <= t (binární vyhledávání), nebo -1. */
function lastStartingBefore(starts: ArrayLike<number>, t: number): number {
  let lo = 0;
  let hi = starts.length - 1;
  let ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (starts[mid] <= t) {
      ans = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return ans;
}

export type SignalAspect = 'green' | 'yellow' | 'red' | 'red_yellow';

/** Stav semaforu pro vozidla v čase t: červená v [start, end), plus 2 s žlutá / červená+žlutá. */
export class SignalTimeline {
  private readonly starts: Float64Array;
  private readonly ends: Float64Array;
  readonly yellowS: number;
  readonly redYellowS: number;

  constructor(signal: SignalInfo | null) {
    const red = signal?.red ?? [];
    this.starts = Float64Array.from(red.map((r) => r[0]));
    this.ends = Float64Array.from(red.map((r) => r[1]));
    this.yellowS = signal?.yellow_s ?? 2.0;
    this.redYellowS = signal?.red_yellow_s ?? 2.0;
  }

  isRed(t: number): boolean {
    const i = lastStartingBefore(this.starts, t);
    return i >= 0 && t < this.ends[i];
  }

  /** Plný český čtyřstavový cyklus v čase t (zelená → žlutá → červená → červená+žlutá → zelená). */
  aspectAt(t: number): SignalAspect {
    const i = lastStartingBefore(this.starts, t);
    if (i >= 0 && t < this.ends[i]) {
      const rem = this.ends[i] - t;
      return this.redYellowS > 0 && rem <= this.redYellowS ? 'red_yellow' : 'red';
    }
    const next = i + 1;
    if (next < this.starts.length && this.yellowS > 0 && t >= this.starts[next] - this.yellowS) {
      return 'yellow';
    }
    return 'green';
  }

  /** Zbývající sekundy červené v čase t (0 při zelené nebo žluté). */
  redRemaining(t: number): number {
    const i = lastStartingBefore(this.starts, t);
    return i >= 0 && t < this.ends[i] ? this.ends[i] - t : 0;
  }
}

/** Autobusy stojící v zastávkových zálivech podle času. */
export class BayTimeline {
  readonly items: BayInterval[];

  constructor(bays: BayInterval[]) {
    this.items = [...bays].sort((a, b) => a.t_in_s - b.t_in_s);
  }

  /** Zavolá `fn` pro každý autobus, který stojí v zálivu v čase t. */
  forEachActive(t: number, fn: (b: BayInterval) => void): void {
    for (const b of this.items) {
      if (b.t_in_s > t) break;
      if (t < b.t_out_s) fn(b);
    }
  }

  /** Vrací true, pokud vozidlo `id` vjede do zálivu v intervalu (tA, tB]. */
  entersBetween(id: number, tA: number, tB: number): boolean {
    for (const b of this.items) {
      if (b.t_in_s > tB) break;
      if (b.vehicle_id === id && b.t_in_s > tA) return true;
    }
    return false;
  }

  /** Vrací true, pokud vozidlo `id` opustí záliv v intervalu [tA, tB]. */
  leavesBetween(id: number, tA: number, tB: number): boolean {
    for (const b of this.items) {
      if (b.t_in_s > tB) break;
      if (b.vehicle_id === id && b.t_out_s >= tA && b.t_out_s <= tB) return true;
    }
    return false;
  }
}
