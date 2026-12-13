import type { RunIndexEntry } from './data/types';

/**
 * Srozumitelné české názvy pro identifikátory scénářů a variant zobrazené
 * v rozbalovacím seznamu 3D prohlížeče, podtitulku HUD a srovnávacích grafech.
 */
const VARIANT_LABELS: Record<string, string> = {
  S0: 'Dnešní stav – semafor (S0)',
  S1: 'Bez semaforu (S1)',
  S2: 'Dva pruhy až k semaforu (S2)',
  'S3:early': 'Předčasné řazení před zúžením (S3)',
  'S3:zip': 'Zipové řazení na konci pruhu (S3)',
  'S4:60': 'Semafor – odstup zelených 60 s (S4)',
  'S4:90': 'Semafor – odstup zelených 90 s (S4)',
  'S4:120': 'Semafor – odstup zelených 120 s (S4)',
  S9: 'Podchod místo semaforu (S9)',
  S10: 'Poctivý zip 1:1 – všichni řidiči (S10)',
  'S11:10': 'Kratší červená 10 s (S11)',
  'S11:13': 'Kratší červená 13 s (S11)',
  'S11:20': 'Delší červená 20 s (S11)',
  S12: 'Optimalizovaný semafor 12 s / 60 s (S12)',
};

const BASE_LABELS: Record<string, string> = {
  S3: 'Styl zařazování u zúžení',
  S4: 'Semafor – odstup zelených',
  S5: 'Podíl kamionů',
  S6: 'Rychlostní limit ve stoupání',
  S7: 'Rostoucí intenzita provozu',
  S8: 'Četnost stisků tlačítka',
  S11: 'Délka červené na semaforu',
};

/** Srozumitelný český popis pro štítek scénáře či varianty (např. `S0`, `S11:10`, `S9`). */
export function describeScenario(id: string, fallbackName?: string): string {
  const exact = VARIANT_LABELS[id];
  if (exact) return exact;
  const [base, variant] = id.split(':');
  if (variant && BASE_LABELS[base]) return `${BASE_LABELS[base]} ${variant} (${base})`;
  if (fallbackName) return `${fallbackName} (${id})`;
  return BASE_LABELS[base] ? `${BASE_LABELS[base]} (${id})` : id;
}

/**
 * Popisek běhu v rozbalovacím seznamu 3D prohlížeče. Skrývá technické číslo seedu,
 * pokud stejný scénář nemá více uložených běhů.
 */
export function describeRun(entry: RunIndexEntry, allRuns: RunIndexEntry[]): string {
  const hm = (c: string) => c.slice(0, 5).replace(/^0/, '');
  if (entry.id === 'sample_S0') {
    return `Ukázka: dnešní stav (${hm(entry.from)}–${hm(entry.to)})`;
  }
  const base = describeScenario(entry.label);
  const duplicates = allRuns.filter((r) => r.id !== 'sample_S0' && r.label === entry.label).length;
  return duplicates > 1 ? `${base} · běh #${entry.seed}` : base;
}
