/** Simulační hodiny: čas `t` [s od start_clock], násobič rychlosti, přehrát/pauza a posun v čase. */

export function clockToSeconds(clock: string): number {
  const parts = clock.trim().split(':').map(Number);
  if (parts.length < 2 || parts.length > 3 || parts.some((p) => !Number.isFinite(p))) {
    throw new Error(`neplatný čas „${clock}“ (HH:MM nebo HH:MM:SS)`);
  }
  const [h, m, s = 0] = parts;
  return h * 3600 + m * 60 + s;
}

export function secondsToClock(total: number, withSeconds = true): string {
  const t = Math.max(0, Math.round(total));
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const s = t % 60;
  const hm = `${h}:${String(m).padStart(2, '0')}`;
  return withSeconds ? `${hm}:${String(s).padStart(2, '0')}` : hm;
}

export class PlaybackClock {
  t: number;
  speed = 1;
  playing = false;
  readonly startClockS: number;

  constructor(
    readonly tMin: number,
    readonly tMax: number,
    startClock: string,
  ) {
    this.t = tMin;
    this.startClockS = clockToSeconds(startClock);
  }

  /** Posune čas o `realDt` skutečných sekund; na konci běhu se zastaví. */
  tick(realDt: number): void {
    if (!this.playing) return;
    this.t += realDt * this.speed;
    if (this.t >= this.tMax) {
      this.t = this.tMax;
      this.playing = false;
    }
  }

  seek(t: number): void {
    this.t = Math.min(this.tMax, Math.max(this.tMin, t));
  }

  /** Skočí na reálný čas dne, např. „7:30“; vrátí false, pokud leží mimo rozsah běhu. */
  seekClock(clock: string): boolean {
    const t = clockToSeconds(clock) - this.startClockS;
    if (t < this.tMin - 1e-6 || t > this.tMax + 1e-6) return false;
    this.seek(t);
    return true;
  }

  clock(withSeconds = true): string {
    return secondsToClock(this.startClockS + this.t, withSeconds);
  }

  clockOf(t: number, withSeconds = true): string {
    return secondsToClock(this.startClockS + t, withSeconds);
  }
}
