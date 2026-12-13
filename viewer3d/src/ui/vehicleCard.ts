import { TRAIT, type RunData } from '../data/types';
import { KIND_COLORS, KIND_LABELS } from '../scene/vehicles';
import { vehicleIcon } from './icons';

const hex = (c: number) => `#${c.toString(16).padStart(6, '0')}`;

const TRAIT_TEXT: [number, string][] = [
  [TRAIT.cutIn, 'vřezává se zprava ještě před zipem'],
  [TRAIT.leftHeavy, 'jede levým stoupacím pruhem, zařadí se až na konci'],
  [TRAIT.sideRoad, 'přijel z II/379 od Tišnova'],
  [TRAIT.courteous, 'pouští auta z vedlejší silnice'],
];

function duration(s: number): string {
  if (!Number.isFinite(s) || s < 0) return '–';
  const m = Math.floor(s / 60);
  const r = Math.floor(s % 60);
  return m ? `${m} min ${r} s` : `${r} s`;
}

export interface CardState {
  id: number;
  t: number;
  /** null = vozidlo se v tomto čase nenachází na silnici */
  speedMs: number | null;
  s: number | null;
  where: string;
  following: boolean;
}

/**
 * Karta vybraného vozidla nahoře uprostřed, stylovaná jako modrá informační dopravní značka.
 * Znovu se vykreslí jen při změně vozidla; číselné údaje se aktualizují přímo každý snímek.
 */
export class VehicleCard {
  private id = -1;
  private following = false;
  private speedEl: HTMLElement | null = null;
  private sysEl: HTMLElement | null = null;
  private whereEl: HTMLElement | null = null;
  onFollow: (follow: boolean) => void = () => {};
  onClose: () => void = () => {};

  constructor(private readonly el: HTMLElement) {
    el.hidden = true;
  }

  hide(): void {
    this.el.hidden = true;
    this.id = -1;
  }

  update(run: RunData, c: CardState): void {
    const V = run.vehicles;
    if (c.id !== this.id || c.following !== this.following) {
      this.id = c.id;
      this.following = c.following;
      const kindName = run.manifest.vehicle_types.find((t) => t.code === V.kind[c.id])?.name ?? '';
      const trip = V.trip.get(c.id);
      const acc = run.manifest.accesses ?? [];
      const origin = V.origin[c.id] >= 0 ? acc[V.origin[c.id]] : undefined;
      const exit = V.exit[c.id] >= 0 ? acc[V.exit[c.id]] : undefined;
      const items = TRAIT_TEXT.filter(
        ([bit]) => (V.trait[c.id] & bit) !== 0 && !(bit === TRAIT.sideRoad && origin),
      ).map(([, text]) => text);
      if (origin) items.unshift(`přijel z: ${origin.label}`);
      if (exit) items.push(`odbočí ${exit.side === 'left' ? 'vlevo' : 'vpravo'}: ${exit.label}`);
      const traits = items.map((text) => `<li>${text}</li>`).join('');
      this.el.innerHTML = `
        <div class="plate">
          <header>
            <span class="icon" style="--kind:${hex(KIND_COLORS[kindName] ?? 0x888888)}">${vehicleIcon(kindName, '#ffffff', 26)}</span>
            <div>
              <h2>${KIND_LABELS[kindName] ?? kindName}</h2>
              <p class="sub">vozidlo ${c.id}${trip ? `, spoj ${trip}` : ''}</p>
            </div>
            <button class="close" type="button" aria-label="Zavřít kartu vozidla">×</button>
          </header>
          <div class="speed"><span data-c="speed">–</span><small>km/h</small></div>
          <dl>
            <div><dt>v systému</dt><dd data-c="sys">–</dd></div>
            <div><dt>poloha</dt><dd data-c="where">–</dd></div>
          </dl>
          ${traits ? `<ul class="traits">${traits}</ul>` : ''}
          <button class="follow" type="button">${c.following ? 'Přestat sledovat' : 'Sledovat kamerou'}</button>
        </div>`;
      this.el.querySelector<HTMLButtonElement>('.close')!.onclick = () => this.onClose();
      this.el.querySelector<HTMLButtonElement>('.follow')!.onclick = () =>
        this.onFollow(!this.following);
      this.speedEl = this.el.querySelector<HTMLElement>('[data-c="speed"]');
      this.sysEl = this.el.querySelector<HTMLElement>('[data-c="sys"]');
      this.whereEl = this.el.querySelector<HTMLElement>('[data-c="where"]');
      this.el.hidden = false;
    }
    const speed = c.speedMs === null ? '–' : `${Math.round(c.speedMs * 3.6)}`;
    if (this.speedEl && this.speedEl.textContent !== speed) this.speedEl.textContent = speed;
    const sys = duration(c.t - V.tArrival[c.id]);
    if (this.sysEl && this.sysEl.textContent !== sys) this.sysEl.textContent = sys;
    if (this.whereEl && this.whereEl.textContent !== c.where) this.whereEl.textContent = c.where;
  }
}
