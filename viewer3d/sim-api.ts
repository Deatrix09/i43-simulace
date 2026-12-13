/**
 * Vývojové API pro spouštění simulací z prohlížeče (pouze v `npm run dev`; statický
 * build zůstává čistým přehrávačem).
 *
 *   GET    /api/scenarios     → `uv run i43 scenarios --json`
 *   POST   /api/run           → `uv run i43 export --scenario … --variant … --seed … --set k=v …`
 *   GET    /api/presets       → uložené konfigurace v config/presets/*.json
 *   POST   /api/presets       → ověření a uložení jedné konfigurace
 *   DELETE /api/presets/<id>  → smazání jedné konfigurace
 *
 * Bezpečnost: proces se spouští bez shellu, scénář a varianta musí existovat v katalogu
 * a předávají se pouze deklarované parametry v rámci povolených mezí.
 */
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdir, readdir, readFile, unlink, writeFile } from 'node:fs/promises';
import type { IncomingMessage, ServerResponse } from 'node:http';
import { join, resolve } from 'node:path';
import type { Plugin } from 'vite';
import type { SimParam, SimValue } from './src/data/types';
import { parsePreset, PRESET_ID_RE, type Preset } from './src/presets';

export interface ApiCatalog {
  params: SimParam[];
  scenarios: { id: string; variants: { label: string; params: Record<string, SimValue> }[] }[];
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

/** Ověří jednu hodnotu oproti popisu parametru; vrátí chybovou zprávu, nebo null. */
export function checkValue(p: SimParam, v: unknown): string | null {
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

/** Sestaví argumenty `--set` a stabilní identifikátor běhu pro ověřený požadavek. */
export function buildRun(
  cat: ApiCatalog,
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

/** Ověří konfiguraci oproti katalogu; vrátí normalizovanou konfiguraci, nebo chybu. */
export function checkPreset(cat: ApiCatalog, body: unknown): Preset | { error: string } {
  const p = parsePreset(body);
  if (typeof p === 'string') return { error: p };
  const sc = cat.scenarios.find((s) => s.id === p.run.scenario);
  const v = sc?.variants.find((x) => x.label === p.run.variant);
  const plan = buildRun(cat, { ...p.run, params: { ...v?.params, ...p.run.set } });
  if ('error' in plan) return plan;
  const set = Object.fromEntries(
    Object.entries(p.run.set).filter(([k, val]) => v?.params[k] !== val),
  );
  return { ...p, run: { ...p.run, set } };
}

/** Načte uložené konfigurace v adresáři `dir` (neplatné soubory přeskočí bez selhání). */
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
  let catalog: ApiCatalog | null = null;
  let busy = false;
  return {
    name: 'i43-sim-api',
    apply: 'serve',
    configureServer(server) {
      const repo = resolve(server.config.root, '..');
      const loadCatalog = async (): Promise<ApiCatalog> => {
        if (catalog) return catalog;
        const r = await runI43(repo, ['scenarios', '--json']);
        if (r.code !== 0) throw new Error(r.out.slice(-2000));
        catalog = JSON.parse(r.out.slice(r.out.indexOf('{'))) as ApiCatalog;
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
    },
  };
}
