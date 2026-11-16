/**
 * Dev-server API for running simulations from the viewer (only `npm run dev`; the static
 * build stays a pure player).
 *
 *   GET  /api/scenarios   → `uv run i43 scenarios --json` (scenarios, variants, editable params)
 *   POST /api/run         → `uv run i43 export --scenario … --variant … --seed … --set k=v …`
 *                           body {scenario, variant, seed, params}; answers {ok, id, label, log}
 *   POST /api/experiment  → background job `uv run i43 compare | validate-delay | sensitivity
 *                           | sweep`
 *                           body {kind, scenarios, runs, set?}; answers {ok, id}
 *   GET  /api/jobs/<id>   → {state: running|done|failed, progress, log, name}
 *   GET  /api/presets     → {presets: [...]}: saved configurations, config/presets/*.json
 *   POST /api/presets     → save one (body = preset, see src/presets.ts); answers {ok, preset}
 *   DELETE /api/presets/<id>
 *
 * Safety: the process is spawned without a shell, the scenario / variant must exist in the
 * catalogue and only parameters listed there (src/i43sim/catalog.py) with values of the
 * declared type and range are forwarded. One simulation runs at a time. Presets are checked
 * the same way before they are written; the file name is a slug ([a-z0-9-]), never a path.
 */
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdir, readdir, readFile, unlink, writeFile } from 'node:fs/promises';
import type { IncomingMessage, ServerResponse } from 'node:http';
import { join, resolve } from 'node:path';
import type { Plugin } from 'vite';
import { parsePreset, PRESET_ID_RE, setArg, type Preset } from './src/presets';

type Value = number | string | boolean | null;

interface Param {
  key: string;
  label: string;
  kind: 'number' | 'bool' | 'select';
  min?: number;
  max?: number;
  step?: number;
  nullable?: boolean;
  options?: Value[];
}

interface Catalog {
  params: Param[];
  scenarios: { id: string; variants: { label: string; params: Record<string, Value> }[] }[];
}

const RUN_TIMEOUT_MS = 15 * 60 * 1000;

function runI43(repo: string, args: string[]): Promise<{ code: number; out: string }> {
  return new Promise((done) => {
    const p = spawn('uv', ['run', 'i43', ...args], {
      cwd: repo,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
      windowsHide: true,
    });
    let out = '';
    p.stdout.on('data', (d: Buffer) => (out += d.toString('utf8')));
    p.stderr.on('data', (d: Buffer) => (out += d.toString('utf8')));
    const timer = setTimeout(() => p.kill(), RUN_TIMEOUT_MS);
    p.on('error', (e) => {
      clearTimeout(timer);
      done({ code: -1, out: `${out}\n${String(e)}` });
    });
    p.on('close', (code) => {
      clearTimeout(timer);
      done({ code: code ?? -1, out });
    });
  });
}

function send(res: ServerResponse, status: number, body: unknown): void {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.end(JSON.stringify(body));
}

async function readBody(req: IncomingMessage): Promise<unknown> {
  let raw = '';
  for await (const chunk of req) {
    raw += String(chunk);
    if (raw.length > 64_000) throw new Error('příliš velký požadavek');
  }
  return JSON.parse(raw);
}

/** Checks one value against its parameter description; returns an error or null. */
export function checkValue(p: Param, v: unknown): string | null {
  if (p.kind === 'bool') return typeof v === 'boolean' ? null : `${p.key}: čekám true/false`;
  if (p.kind === 'select') {
    return (p.options ?? []).some((o) => o === v) ? null : `${p.key}: hodnota mimo nabídku`;
  }
  if (v === null && p.nullable) return null;
  if (typeof v !== 'number' || !Number.isFinite(v)) return `${p.key}: čekám číslo`;
  if ((p.min !== undefined && v < p.min) || (p.max !== undefined && v > p.max)) {
    return `${p.key}: mimo rozsah ${p.min}–${p.max}`;
  }
  return null;
}

/** `--set` arguments and a stable run id for a validated request. */
export function buildRun(
  cat: Catalog,
  body: unknown,
): { id: string; args: string[]; sets: string[] } | { error: string } {
  if (typeof body !== 'object' || body === null) return { error: 'chybí tělo požadavku' };
  const b = body as { scenario?: unknown; variant?: unknown; seed?: unknown; params?: unknown };
  const sc = cat.scenarios.find((s) => s.id === b.scenario);
  if (!sc) return { error: 'neznámý scénář' };
  const vi = sc.variants.findIndex((v) => v.label === b.variant);
  if (vi < 0) return { error: 'neznámá varianta' };
  const seed = b.seed;
  if (typeof seed !== 'number' || !Number.isInteger(seed) || seed < 0 || seed > 2 ** 31 - 1) {
    return { error: 'seed musí být celé číslo 0–2147483647' };
  }
  const params = (b.params ?? {}) as Record<string, unknown>;
  const sets: string[] = [];
  for (const [key, value] of Object.entries(params)) {
    const p = cat.params.find((x) => x.key === key);
    if (!p) return { error: `parametr ${key} nelze měnit` };
    const err = checkValue(p, value);
    if (err) return { error: err };
    if (value === sc.variants[vi].params[key]) continue; // unchanged → no --set
    sets.push(`${key}=${value === null ? 'null' : String(value)}`);
  }
  const hash = sets.length
    ? '_' + createHash('sha1').update(sets.join('&')).digest('hex').slice(0, 8)
    : '';
  const id = `${sc.id}${sc.variants.length > 1 ? `v${vi + 1}` : ''}_seed${seed}${hash}`;
  const args = [
    'export',
    '--scenario',
    sc.id,
    '--variant',
    sc.variants[vi].label,
    '--seed',
    String(seed),
    '--out',
    `viewer3d/public/runs/${id}`,
    '--name',
    id,
    ...sets.flatMap((s) => ['--set', s]),
  ];
  return { id, args, sets };
}

export interface ExperimentRequest {
  kind: 'compare' | 'validation' | 'sensitivity' | 'sweep';
  scenarios: string[];
  runs: number;
  /** parameter changes for all scenarios → `--set key=value` */
  set?: Record<string, unknown>;
}

/** `--set` arguments for explicit changes (experiments); validated against the catalogue. */
export function buildSets(cat: Catalog, set: unknown): string[] | { error: string } {
  if (set === undefined || set === null) return [];
  if (typeof set !== 'object' || Array.isArray(set)) return { error: 'set musí být objekt' };
  const out: string[] = [];
  for (const [key, value] of Object.entries(set)) {
    const p = cat.params.find((x) => x.key === key);
    if (!p) return { error: `parametr ${key} nelze měnit` };
    const err = checkValue(p, value);
    if (err) return { error: err };
    out.push(setArg(key, value as Value));
  }
  return out;
}

/** CLI arguments for an experiment request, or an error (only catalogue scenarios). */
export function buildExperiment(
  cat: Catalog,
  body: unknown,
): { args: string[] } | { error: string } {
  if (typeof body !== 'object' || body === null) return { error: 'chybí tělo požadavku' };
  const b = body as Partial<ExperimentRequest>;
  const single = new Set(cat.scenarios.filter((s) => s.variants.length === 1).map((s) => s.id));
  // `S3:early` = the one variant of S3 whose label contains "early" (as `i43 compare`)
  const pickOk = (s: string) => {
    const [id, pick] = s.split(':');
    const sc = cat.scenarios.find((x) => x.id === id);
    return (
      !!sc &&
      !!pick &&
      /^[a-z0-9_.=]+$/i.test(pick) &&
      sc.variants.filter((v) => v.label.includes(pick)).length === 1
    );
  };
  const scenarios = Array.isArray(b.scenarios) ? b.scenarios.map(String) : [];
  if (scenarios.some((s) => !single.has(s) && !pickOk(s)))
    return { error: 'neznámý scénář nebo scénář s více variantami (vyber např. S3:early)' };
  const runs = Number(b.runs);
  if (!Number.isInteger(runs) || runs < 2 || runs > 30)
    return { error: 'počet běhů musí být 2–30' };
  const sets = buildSets(cat, b.set);
  if ('error' in sets) return sets;
  const extra = sets.flatMap((s) => ['--set', s]);
  if (b.kind === 'compare') {
    if (scenarios.length < 2) return { error: 'porovnání potřebuje aspoň dva scénáře' };
    return {
      args: ['compare', ...scenarios.flatMap((s) => ['-s', s]), '-n', String(runs), ...extra],
    };
  }
  if (b.kind === 'validation') {
    return { args: ['validate-delay', '-s', scenarios[0] ?? 'S0', '-n', String(runs), ...extra] };
  }
  if (b.kind === 'sweep') {
    if (scenarios.length < 1) return { error: 'bod zlomu potřebuje aspoň jeden scénář' };
    return {
      args: ['sweep', ...scenarios.flatMap((s) => ['-s', s]), '-n', String(runs), ...extra],
    };
  }
  if (b.kind === 'sensitivity') {
    const base = scenarios[0] ?? 'S0';
    const alt = scenarios[1] ?? 'S9';
    return {
      args: ['sensitivity', '--base', base, '--alt', alt, '-n', String(runs), ...extra],
    };
  }
  return { error: 'neznámý druh experimentu' };
}

/**
 * Checks a preset against the catalogue (scenario, variant, parameter keys and values)
 * exactly like a run / experiment request would be; returns the normalised preset.
 */
export function checkPreset(cat: Catalog, body: unknown): Preset | { error: string } {
  const p = parsePreset(body);
  if (typeof p === 'string') return { error: p };
  if (p.target === 'run') {
    const sc = cat.scenarios.find((s) => s.id === p.run.scenario);
    const v = sc?.variants.find((x) => x.label === p.run.variant);
    const plan = buildRun(cat, { ...p.run, params: { ...v?.params, ...p.run.set } });
    if ('error' in plan) return plan;
    // keep only real changes against the variant
    const set = Object.fromEntries(
      Object.entries(p.run.set).filter(([k, val]) => v?.params[k] !== val),
    );
    return { ...p, run: { ...p.run, set } };
  }
  const plan = buildExperiment(cat, p.experiment);
  if ('error' in plan) return plan;
  return p;
}

interface Job {
  id: string;
  state: 'running' | 'done' | 'failed';
  progress: string;
  log: string;
  name?: string;
}

function startJob(repo: string, args: string[], id: string): Job {
  const job: Job = { id, state: 'running', progress: 'spouštím…', log: '' };
  const p = spawn('uv', ['run', 'i43', ...args], {
    cwd: repo,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    windowsHide: true,
  });
  const onData = (d: Buffer) => {
    job.log = (job.log + d.toString('utf8')).slice(-20_000);
    const runs = [...job.log.matchAll(/běh (\d+)\/(\d+)/g)].at(-1);
    if (runs) job.progress = `běh ${runs[1]} z ${runs[2]}`;
    const exp = /Experiment: .*[\\/]([^\\/\r\n]+)\s*$/m.exec(job.log);
    if (exp) job.name = exp[1].trim();
  };
  p.stdout.on('data', onData);
  p.stderr.on('data', onData);
  p.on('error', (e) => {
    job.state = 'failed';
    job.log += `\n${String(e)}`;
  });
  p.on('close', (code) => {
    job.state = code === 0 ? 'done' : 'failed';
    if (code === 0) job.progress = 'hotovo';
  });
  return job;
}

/** Saved presets in `dir` (invalid files are skipped, not fatal). */
async function listPresets(dir: string): Promise<Preset[]> {
  let names: string[];
  try {
    names = (await readdir(dir)).filter((n) => n.endsWith('.json'));
  } catch {
    return [];
  }
  const out: Preset[] = [];
  for (const n of names) {
    try {
      const p = parsePreset(JSON.parse(await readFile(join(dir, n), 'utf8')));
      if (typeof p !== 'string') out.push({ ...p, id: n.slice(0, -5) });
    } catch {
      /* broken file – ignore */
    }
  }
  return out;
}

export function simApi(): Plugin {
  let catalog: Catalog | null = null;
  let busy = false;
  const jobs = new Map<string, Job>();
  return {
    name: 'i43-sim-api',
    apply: 'serve',
    configureServer(server) {
      const repo = resolve(server.config.root, '..');
      const loadCatalog = async (): Promise<Catalog> => {
        if (catalog) return catalog;
        const r = await runI43(repo, ['scenarios', '--json']);
        if (r.code !== 0) throw new Error(r.out.slice(-2000));
        catalog = JSON.parse(r.out.slice(r.out.indexOf('{'))) as Catalog;
        return catalog;
      };
      server.middlewares.use('/api/scenarios', (req, res) => {
        if (req.method !== 'GET') return send(res, 405, { error: 'jen GET' });
        loadCatalog()
          .then((c) => send(res, 200, c))
          .catch((e: unknown) => send(res, 500, { error: String(e) }));
      });
      server.middlewares.use('/api/run', (req, res) => {
        if (req.method !== 'POST') return send(res, 405, { error: 'jen POST' });
        if (busy) return send(res, 409, { error: 'simulace už běží, počkej na dokončení' });
        busy = true;
        const t0 = Date.now();
        (async () => {
          const plan = buildRun(await loadCatalog(), await readBody(req));
          if ('error' in plan) return send(res, 400, { ok: false, error: plan.error });
          server.config.logger.info(`[i43] uv run i43 ${plan.args.join(' ')}`);
          const r = await runI43(repo, plan.args);
          const log = r.out.trim().split('\n').slice(-12).join('\n');
          if (r.code !== 0) return send(res, 500, { ok: false, error: 'simulace selhala', log });
          send(res, 200, {
            ok: true,
            id: plan.id,
            sets: plan.sets,
            seconds: (Date.now() - t0) / 1000,
            log,
          });
        })()
          .catch((e: unknown) => send(res, 500, { ok: false, error: String(e) }))
          .finally(() => (busy = false));
      });
      server.middlewares.use('/api/experiment', (req, res) => {
        if (req.method !== 'POST') return send(res, 405, { error: 'jen POST' });
        if ([...jobs.values()].some((j) => j.state === 'running')) {
          return send(res, 409, { ok: false, error: 'jiný experiment ještě běží' });
        }
        (async () => {
          const plan = buildExperiment(await loadCatalog(), await readBody(req));
          if ('error' in plan) return send(res, 400, { ok: false, error: plan.error });
          const id = `job${Date.now()}`;
          server.config.logger.info(`[i43] uv run i43 ${plan.args.join(' ')}`);
          jobs.set(id, startJob(repo, plan.args, id));
          send(res, 200, { ok: true, id });
        })().catch((e: unknown) => send(res, 500, { ok: false, error: String(e) }));
      });
      const presetDir = join(repo, 'config', 'presets');
      server.middlewares.use('/api/presets', (req, res) => {
        const id = decodeURIComponent((req.url ?? '').replace(/^\//, '').split('?')[0]);
        (async () => {
          if (req.method === 'GET' && !id) {
            return send(res, 200, { presets: await listPresets(presetDir) });
          }
          if (req.method === 'POST' && !id) {
            const p = checkPreset(await loadCatalog(), await readBody(req));
            if ('error' in p) return send(res, 400, { ok: false, error: p.error });
            if (!PRESET_ID_RE.test(p.id))
              return send(res, 400, { ok: false, error: 'neplatné id' });
            await mkdir(presetDir, { recursive: true });
            await writeFile(join(presetDir, `${p.id}.json`), JSON.stringify(p, null, 2) + '\n');
            server.config.logger.info(`[i43] konfigurace uložena: config/presets/${p.id}.json`);
            return send(res, 200, { ok: true, preset: p });
          }
          if (req.method === 'DELETE' && id) {
            if (!PRESET_ID_RE.test(id)) return send(res, 400, { ok: false, error: 'neplatné id' });
            try {
              await unlink(join(presetDir, `${id}.json`));
            } catch {
              return send(res, 404, { ok: false, error: 'konfigurace neexistuje' });
            }
            return send(res, 200, { ok: true });
          }
          send(res, 405, { error: 'GET, POST nebo DELETE /api/presets/<id>' });
        })().catch((e: unknown) => send(res, 500, { ok: false, error: String(e) }));
      });
      server.middlewares.use('/api/jobs', (req, res) => {
        const id = (req.url ?? '').replace(/^\//, '').split('?')[0];
        const job = jobs.get(id);
        if (!job) return send(res, 404, { error: 'neznámá úloha' });
        send(res, 200, job);
      });
    },
  };
}
