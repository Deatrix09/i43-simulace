/**
 * Saved configurations („presety“): a simulation run from the panel Simulace or an experiment
 * from the comparison page, stored under a name so it can be loaded, exported as JSON,
 * imported again and re-run (also from the command line: `uv run i43 preset run <id>`).
 *
 * Storage: in `npm run dev` the dev server keeps them as files in `config/presets/<id>.json`
 * (durable, versionable); without the server they live in the browser (localStorage).
 * The file format is the same everywhere – an exported file can be dropped into
 * `config/presets/` by hand.
 */

export type PresetValue = number | string | boolean | null;

export const PRESET_FORMAT = 'i43-preset';
export const PRESET_VERSION = 1;

export interface RunConfig {
  scenario: string;
  /** full variant label (e.g. `S3[merge.strategy=zip]`; = scenario id for one-variant ones) */
  variant: string;
  seed: number;
  /** only the parameters that differ from the variant's values */
  set: Record<string, PresetValue>;
}

export type ExperimentKind = 'compare' | 'validation' | 'sensitivity' | 'sweep';

export interface ExperimentConfig {
  kind: ExperimentKind;
  /** first = baseline */
  scenarios: string[];
  runs: number;
  /** parameter changes applied to every scenario (`--set`) */
  set: Record<string, PresetValue>;
}

interface PresetBase {
  format: typeof PRESET_FORMAT;
  version: number;
  id: string;
  name: string;
  note?: string;
  saved_utc: string;
}

export type Preset =
  | (PresetBase & { target: 'run'; run: RunConfig })
  | (PresetBase & { target: 'experiment'; experiment: ExperimentConfig });

export type PresetTarget = Preset['target'];

const KINDS: ExperimentKind[] = ['compare', 'validation', 'sensitivity', 'sweep'];

/** How many saved configurations the lists offer (the newest ones; older files stay). */
export const PRESETS_SHOWN = 3;

/** Newest first (by the time they were last saved). */
export const byNewest = (a: Preset, b: Preset) => b.saved_utc.localeCompare(a.saved_utc);

/** File-name safe id from a (Czech) name: „Červená 20 s“ → `cervena-20-s`. */
export function presetId(name: string): string {
  const slug = name
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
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

/**
 * Shape check of an imported / received preset (types only; whether the scenario and the
 * parameter values exist is checked against the catalogue by the dev server).
 * Returns the normalised preset or an error text.
 */
export function parsePreset(raw: unknown): Preset | string {
  if (typeof raw !== 'object' || raw === null) return 'soubor není JSON objekt';
  const r = raw as Record<string, unknown>;
  if (r.format !== PRESET_FORMAT) return `není to konfigurace i43 (format ≠ ${PRESET_FORMAT})`;
  if (typeof r.version !== 'number' || r.version > PRESET_VERSION)
    return `nepodporovaná verze ${String(r.version)}`;
  const name = typeof r.name === 'string' ? r.name.trim().slice(0, 80) : '';
  if (!name) return 'chybí název';
  const base: PresetBase = {
    format: PRESET_FORMAT,
    version: PRESET_VERSION,
    id: typeof r.id === 'string' && PRESET_ID_RE.test(r.id) ? r.id : presetId(name),
    name,
    saved_utc: typeof r.saved_utc === 'string' ? r.saved_utc : new Date().toISOString(),
  };
  if (typeof r.note === 'string' && r.note.trim()) base.note = r.note.trim().slice(0, 500);
  if (r.target === 'run') {
    const c = r.run as Record<string, unknown> | undefined;
    if (!c || typeof c !== 'object') return 'chybí část run';
    if (typeof c.scenario !== 'string' || typeof c.variant !== 'string')
      return 'run: chybí scénář nebo varianta';
    if (typeof c.seed !== 'number' || !Number.isInteger(c.seed) || c.seed < 0)
      return 'run: seed musí být celé nezáporné číslo';
    const set = checkSet(c.set);
    if (typeof set === 'string') return `run.${set}`;
    return {
      ...base,
      target: 'run',
      run: { scenario: c.scenario, variant: c.variant, seed: c.seed, set },
    };
  }
  if (r.target === 'experiment') {
    const c = r.experiment as Record<string, unknown> | undefined;
    if (!c || typeof c !== 'object') return 'chybí část experiment';
    if (!KINDS.includes(c.kind as ExperimentKind)) return 'experiment: neznámý druh';
    if (!Array.isArray(c.scenarios) || c.scenarios.some((s) => typeof s !== 'string'))
      return 'experiment: scenarios musí být seznam';
    if (typeof c.runs !== 'number' || !Number.isInteger(c.runs))
      return 'experiment: runs musí být celé číslo';
    const set = checkSet(c.set);
    if (typeof set === 'string') return `experiment.${set}`;
    return {
      ...base,
      target: 'experiment',
      experiment: {
        kind: c.kind as ExperimentKind,
        scenarios: c.scenarios as string[],
        runs: c.runs,
        set,
      },
    };
  }
  return 'target musí být „run“ nebo „experiment“';
}

export function makePreset(
  name: string,
  config: { run: RunConfig } | { experiment: ExperimentConfig },
  note = '',
): Preset {
  const base: PresetBase = {
    format: PRESET_FORMAT,
    version: PRESET_VERSION,
    id: presetId(name),
    name: name.trim().slice(0, 80),
    saved_utc: new Date().toISOString(),
  };
  if (note.trim()) base.note = note.trim();
  return 'run' in config
    ? { ...base, target: 'run', run: config.run }
    : { ...base, target: 'experiment', experiment: config.experiment };
}

/** `--set` value as the CLI expects it (YAML scalar). */
export const setArg = (key: string, v: PresetValue) => `${key}=${v === null ? 'null' : String(v)}`;

/** `key=value` strings (experiment metadata, CLI) → typed values. */
export function parseSetStrings(sets: string[]): Record<string, PresetValue> {
  const out: Record<string, PresetValue> = {};
  for (const s of sets) {
    const i = s.indexOf('=');
    if (i <= 0) continue;
    const raw = s.slice(i + 1).trim();
    let v: PresetValue = raw;
    if (raw === 'null' || raw === '~' || raw === '') v = null;
    else if (raw === 'true') v = true;
    else if (raw === 'false') v = false;
    else if (/^-?\d+(\.\d+)?(e-?\d+)?$/i.test(raw)) v = Number(raw);
    out[s.slice(0, i).trim()] = v;
  }
  return out;
}

/** Equivalent command line (shown in the UI, copied into notes). */
export function presetCommand(p: Preset): string {
  const sets = (set: Record<string, PresetValue>) =>
    Object.entries(set)
      .map(([k, v]) => ` --set ${setArg(k, v)}`)
      .join('');
  if (p.target === 'run') {
    const r = p.run;
    const variant = r.variant !== r.scenario ? ` --variant "${r.variant}"` : '';
    return `uv run i43 export -s ${r.scenario}${variant} --seed ${r.seed}${sets(r.set)}`;
  }
  const e = p.experiment;
  if (e.kind === 'compare')
    return `uv run i43 compare ${e.scenarios.map((s) => `-s ${s}`).join(' ')} -n ${e.runs}${sets(e.set)}`;
  if (e.kind === 'validation')
    return `uv run i43 validate-delay -s ${e.scenarios[0] ?? 'S0'} -n ${e.runs}${sets(e.set)}`;
  if (e.kind === 'sweep')
    return `uv run i43 sweep ${e.scenarios.map((s) => `-s ${s}`).join(' ')} -n ${e.runs}${sets(e.set)}`;
  return `uv run i43 sensitivity --base ${e.scenarios[0] ?? 'S0'} --alt ${e.scenarios[1] ?? 'S9'} -n ${e.runs}${sets(e.set)}`;
}

export const KIND_NAME: Record<ExperimentKind, string> = {
  compare: 'porovnání',
  validation: 'srovnání s měřením',
  sensitivity: 'citlivost',
  sweep: 'bod zlomu',
};

/** One-line human summary for lists. */
export function presetSummary(p: Preset): string {
  const n = Object.keys(p.target === 'run' ? p.run.set : p.experiment.set).length;
  const changes = n ? `, ${n} ${n === 1 ? 'změna' : n < 5 ? 'změny' : 'změn'}` : '';
  if (p.target === 'run') return `${p.run.variant}, seed ${p.run.seed}${changes}`;
  const e = p.experiment;
  return `${KIND_NAME[e.kind]} ${e.scenarios.join(' × ')}, ${e.runs} běhů${changes}`;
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

/**
 * Preset storage: the dev server (`/api/presets` → config/presets/*.json) when it answers,
 * otherwise the browser. `where` tells the UI which one is used.
 */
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

  async list(target?: PresetTarget): Promise<Preset[]> {
    let all: Preset[];
    if (await this.useServer()) {
      const res = await fetch('./api/presets', { cache: 'no-cache' });
      const j = (await res.json()) as { presets?: unknown[] };
      all = (j.presets ?? []).map(parsePreset).filter((p): p is Preset => typeof p !== 'string');
    } else {
      all = this.memory ?? readLocal();
    }
    all.sort(byNewest);
    return target ? all.filter((p) => p.target === target) : all;
  }

  /** Saves (overwrites a preset with the same id) stamped with the current time. */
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

/** Offers `data` as a file download. */
export function downloadFile(name: string, data: BlobPart, type: string): void {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function exportPreset(p: Preset): void {
  downloadFile(`i43-${p.id}.json`, JSON.stringify(p, null, 2) + '\n', 'application/json');
}

/** Lets the user pick JSON file(s); resolves with parsed presets and per-file errors. */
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
