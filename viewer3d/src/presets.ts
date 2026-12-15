/**
 * Uložené konfigurace běhů („presety“) pro panel Simulace.
 * V `npm run dev` se ukládají jako JSON soubory v `config/presets/<id>.json`;
 * ve statickém buildu se ukládají do localStorage prohlížeče.
 */

import { download } from './capture/record';

export type PresetValue = number | string | boolean | null;

export const PRESET_FORMAT = 'i43-preset';
export const PRESET_VERSION = 1;

export interface RunConfig {
  scenario: string;
  /** celý název varianty (např. `S3[merge.strategy=zip]`; u jednovariantních scénářů shodný s id scénáře) */
  variant: string;
  seed: number;
  /** pouze parametry, které se liší od hodnot varianty */
  set: Record<string, PresetValue>;
}

export interface Preset {
  format: typeof PRESET_FORMAT;
  version: number;
  id: string;
  name: string;
  note?: string;
  saved_utc: string;
  target: 'run';
  run: RunConfig;
}

/** Kolik uložených konfigurací seznam nabízí (nejnovější; starší soubory zůstávají zachovány). */
export const PRESETS_SHOWN = 3;

export const byNewest = (a: Preset, b: Preset) => b.saved_utc.localeCompare(a.saved_utc);

/** Bezpečné id pro název souboru z (českého) názvu: „Červená 20 s“ → `cervena-20-s`. */
export function presetId(name: string): string {
  const slug = name
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60)
    .replace(/-+$/, '');
  return slug || 'konfigurace';
}

export const PRESET_ID_RE = /^[a-z0-9][a-z0-9-]{0,59}$/;

function isValue(v: unknown): v is PresetValue {
  return (
    v === null ||
    typeof v === 'boolean' ||
    typeof v === 'string' ||
    (typeof v === 'number' && Number.isFinite(v))
  );
}

function checkSet(raw: unknown): Record<string, PresetValue> | string {
  if (raw === undefined) return {};
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return 'set: čekám objekt';
  const out: Record<string, PresetValue> = {};
  for (const [k, v] of Object.entries(raw)) {
    if (!/^[a-z_][a-z0-9_.]*$/i.test(k)) return `set: neplatný klíč „${k}“`;
    if (!isValue(v)) return `set: ${k} má neplatnou hodnotu`;
    out[k] = v;
  }
  return out;
}

/** Kontrola struktury importované či přijaté konfigurace; vrátí normalizovanou konfiguraci, nebo text chyby. */
export function parsePreset(raw: unknown): Preset | string {
  if (typeof raw !== 'object' || raw === null) return 'soubor není JSON objekt';
  const r = raw as Record<string, unknown>;
  if (r.format !== PRESET_FORMAT) return `není to konfigurace i43 (format ≠ ${PRESET_FORMAT})`;
  if (typeof r.version !== 'number' || r.version > PRESET_VERSION)
    return `nepodporovaná verze ${String(r.version)}`;
  const name = typeof r.name === 'string' ? r.name.trim().slice(0, 80) : '';
  if (!name) return 'chybí název';
  if (r.target !== 'run') return 'podporovány jsou jen konfigurace běhu (target = „run“)';
  const c = r.run as Record<string, unknown> | undefined;
  if (!c || typeof c !== 'object') return 'chybí část run';
  if (typeof c.scenario !== 'string' || typeof c.variant !== 'string')
    return 'run: chybí scénář nebo varianta';
  if (typeof c.seed !== 'number' || !Number.isInteger(c.seed) || c.seed < 0)
    return 'run: seed musí být celé nezáporné číslo';
  const set = checkSet(c.set);
  if (typeof set === 'string') return `run.${set}`;
  const preset: Preset = {
    format: PRESET_FORMAT,
    version: PRESET_VERSION,
    id: typeof r.id === 'string' && PRESET_ID_RE.test(r.id) ? r.id : presetId(name),
    name,
    saved_utc: typeof r.saved_utc === 'string' ? r.saved_utc : new Date().toISOString(),
    target: 'run',
    run: { scenario: c.scenario, variant: c.variant, seed: c.seed, set },
  };
  if (typeof r.note === 'string' && r.note.trim()) preset.note = r.note.trim().slice(0, 500);
  return preset;
}

export function makePreset(name: string, run: RunConfig, note = ''): Preset {
  const preset: Preset = {
    format: PRESET_FORMAT,
    version: PRESET_VERSION,
    id: presetId(name),
    name: name.trim().slice(0, 80),
    saved_utc: new Date().toISOString(),
    target: 'run',
    run,
  };
  if (note.trim()) preset.note = note.trim();
  return preset;
}

/** Hodnota parametru `--set` ve formátu očekávaném CLI (skalár YAML). */
export const setArg = (key: string, v: PresetValue) => `${key}=${v === null ? 'null' : String(v)}`;

/** Ekvivalentní příkaz do příkazové řádky (zobrazený v rozhraní a kopírovatelný do poznámek). */
export function presetCommand(p: Preset): string {
  const r = p.run;
  const variant = r.variant !== r.scenario ? ` --variant "${r.variant}"` : '';
  const sets = Object.entries(r.set)
    .map(([k, v]) => ` --set ${setArg(k, v)}`)
    .join('');
  return `uv run i43 export -s ${r.scenario}${variant} --seed ${r.seed}${sets}`;
}

/** Jednořádkové přehledové shrnutí pro seznamy. */
export function presetSummary(p: Preset): string {
  const n = Object.keys(p.run.set).length;
  const changes = n ? `, ${n} ${n === 1 ? 'změna' : n < 5 ? 'změny' : 'změn'}` : '';
  return `${p.run.variant}, seed ${p.run.seed}${changes}`;
}

// ------------------------------------------------------------------ storage

const LOCAL_KEY = 'i43.presets.v1';

function readLocal(): Preset[] {
  try {
    const raw = JSON.parse(localStorage.getItem(LOCAL_KEY) ?? '[]') as unknown[];
    return raw.map(parsePreset).filter((p): p is Preset => typeof p !== 'string');
  } catch {
    return [];
  }
}

function writeLocal(list: Preset[]): void {
  try {
    localStorage.setItem(LOCAL_KEY, JSON.stringify(list));
  } catch {
    /* private mode / storage blocked – keep in memory only */
  }
}

/** Úložiště konfigurací: vývojový server (`/api/presets`), pokud je dostupný, jinak localStorage prohlížeče. */
export class PresetStore {
  private server: boolean | null = null;
  private memory: Preset[] | null = null;

  get where(): string {
    return this.server ? 'config/presets/' : 'tomto prohlížeči';
  }

  private async useServer(): Promise<boolean> {
    if (this.server !== null) return this.server;
    try {
      const res = await fetch('./api/presets', { cache: 'no-cache' });
      this.server = res.ok && (res.headers.get('Content-Type') ?? '').includes('json');
    } catch {
      this.server = false;
    }
    return this.server;
  }

  async list(): Promise<Preset[]> {
    let all: Preset[];
    if (await this.useServer()) {
      const res = await fetch('./api/presets', { cache: 'no-cache' });
      const j = (await res.json()) as { presets?: unknown[] };
      all = (j.presets ?? []).map(parsePreset).filter((p): p is Preset => typeof p !== 'string');
    } else {
      all = this.memory ?? readLocal();
    }
    return all.sort(byNewest);
  }

  /** Uloží (nebo přepíše při shodném id) konfiguraci s aktuálním časovým razítkem. */
  async save(preset: Preset): Promise<Preset> {
    const p: Preset = { ...preset, saved_utc: new Date().toISOString() };
    if (await this.useServer()) {
      const res = await fetch('./api/presets', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(p),
      });
      const j = (await res.json()) as { ok?: boolean; preset?: unknown; error?: string };
      if (!res.ok || !j.ok) throw new Error(j.error ?? res.statusText);
      const saved = parsePreset(j.preset);
      if (typeof saved === 'string') throw new Error(saved);
      return saved;
    }
    const list = (this.memory ?? readLocal()).filter((x) => x.id !== p.id);
    list.push(p);
    this.memory = list;
    writeLocal(list);
    return p;
  }

  async remove(id: string): Promise<void> {
    if (await this.useServer()) {
      const res = await fetch(`./api/presets/${encodeURIComponent(id)}`, { method: 'DELETE' });
      if (!res.ok) {
        const j = (await res.json().catch(() => ({}))) as { error?: string };
        throw new Error(j.error ?? res.statusText);
      }
      return;
    }
    const list = (this.memory ?? readLocal()).filter((x) => x.id !== id);
    this.memory = list;
    writeLocal(list);
  }
}

// ------------------------------------------------------------------ file export / import

export function exportPreset(p: Preset): void {
  const blob = new Blob([JSON.stringify(p, null, 2) + '\n'], { type: 'application/json' });
  download(blob, `i43-${p.id}.json`);
}

/** Nechá uživatele vybrat JSON soubor(y); vrátí načtené konfigurace a chyby pro jednotlivé soubory. */
export function importPresetFiles(): Promise<{ presets: Preset[]; errors: string[] }> {
  return new Promise((done) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = '.json,application/json';
    input.multiple = true;
    input.onchange = async () => {
      const presets: Preset[] = [];
      const errors: string[] = [];
      for (const f of input.files ?? []) {
        try {
          if (f.size > 64_000) throw new Error('soubor je příliš velký');
          const p = parsePreset(JSON.parse(await f.text()));
          if (typeof p === 'string') errors.push(`${f.name}: ${p}`);
          else presets.push(p);
        } catch (e) {
          errors.push(`${f.name}: ${e instanceof Error ? e.message : String(e)}`);
        }
      }
      done({ presets, errors });
    };
    input.click();
  });
}
