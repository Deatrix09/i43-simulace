import type { BayInterval, SignalInfo } from '../data/types';

/** Index of the last interval with start <= t (binary search), or -1. */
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

/** Signal state for vehicles at time t: red in [start, end), plus 2 s yellow / red-yellow. */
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

  /** Full Czech 4-aspect state at time t (green → yellow → red → red+yellow → green). */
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

  /** Seconds of red remaining at t (0 when green / yellow). */
  redRemaining(t: number): number {
    const i = lastStartingBefore(this.starts, t);
    return i >= 0 && t < this.ends[i] ? this.ends[i] - t : 0;
  }
}

/** Buses dwelling in bays, by time. */
export class BayTimeline {
  readonly items: BayInterval[];

  constructor(bays: BayInterval[]) {
    this.items = [...bays].sort((a, b) => a.t_in_s - b.t_in_s);
  }

  /** Calls `fn` for every bus that is in a bay at time t. */
  forEachActive(t: number, fn: (b: BayInterval) => void): void {
    for (const b of this.items) {
      if (b.t_in_s > t) break;
      if (t < b.t_out_s) fn(b);
    }
  }

  /** True if vehicle `id` enters a bay in (tA, tB]. */
  entersBetween(id: number, tA: number, tB: number): boolean {
    for (const b of this.items) {
      if (b.t_in_s > tB) break;
      if (b.vehicle_id === id && b.t_in_s > tA) return true;
    }
    return false;
  }

  /** True if vehicle `id` leaves a bay in [tA, tB]. */
  leavesBetween(id: number, tA: number, tB: number): boolean {
    for (const b of this.items) {
      if (b.t_in_s > tB) break;
      if (b.vehicle_id === id && b.t_out_s >= tA && b.t_out_s <= tB) return true;
    }
    return false;
  }
}
