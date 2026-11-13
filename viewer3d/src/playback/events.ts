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

/** Signal state for vehicles at time t: red in [start, end), exactly as exported. */
export class SignalTimeline {
  private readonly starts: Float64Array;
  private readonly ends: Float64Array;

  constructor(signal: SignalInfo | null) {
    const red = signal?.red ?? [];
    this.starts = Float64Array.from(red.map((r) => r[0]));
    this.ends = Float64Array.from(red.map((r) => r[1]));
  }

  isRed(t: number): boolean {
    const i = lastStartingBefore(this.starts, t);
    return i >= 0 && t < this.ends[i];
  }

  /** Seconds of red remaining at t (0 when green). */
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
