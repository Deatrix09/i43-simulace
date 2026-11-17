import '@fontsource-variable/overpass';
import './compare.css';
import {
  type ExperimentConfig,
  type ExperimentKind,
  exportPreset,
  importPresetFiles,
  makePreset,
  type Preset,
  presetCommand,
  presetId,
  PresetStore,
  PRESETS_SHOWN,
  presetSummary,
  type PresetValue,
} from '../presets';
import type { SimCatalog, SimParam } from '../data/types';
import {
  clockLabel,
  diffLabel,
  distributionChart,
  profileExtent,
  fmt,
  profileChart,
  profileRows,
  profileView,
  type ProfileMode,
  scenarioColor,
  scenarioLabel,
  setRoles,
  type Show,
  signed,
  spreadData,
  tornadoChart,
  type ViewOptions,
} from './charts';
import {
  congestionChart,
  congestionWindows,
  effectChart,
  effectRows,
  heatCells,
  heatLegendGradient,
  heatmapChart,
  pairedCount,
  slopeChart,
  TIME_PART_COLOR,
  TIME_PARTS,
  timeParts,
  timePartsChart,
  verdictText,
} from './analysis';
import { downloadCsv, downloadPng, downloadSvg } from './exporting';
import { experimentConfig } from './config';
import { convergenceChart, measureDiffChart, precisionText, TARGET_REL } from './convergence';
import {
  busChart,
  busSummary,
  busTripDiffs,
  busTripRows,
  hasBusTrips,
  hasPercentiles,
  percentileChart,
  percentilePoints,
} from './reliability';
import { breakText, SWEEP_METRICS, sweepChart, sweepDiffChart, sweepPoints } from './sweep';
import type { ExperimentData, ExperimentIndexEntry } from './types';

/**
 * Comparison page as a notebook: every experiment from public/experiments (built by
 * `i43 report build`) is one notebook of cells – text (what and why), the command that
 * computed it (In [n], runnable again with ▶ in `npm run dev`) with its text output, and
 * figures (Out[n]). Sections: effect on all indicators, reliability (P50/P85/P95), where the
 * time goes and when the queue is, course of the morning (+ difference map), buses trip by
 * trip, break point by intensity (linked `i43 sweep` experiment), validation, sensitivity,
 * paired runs, all indicators. The toolbar (scenario switch, time window, contents) scopes
 * the whole notebook; every figure has CSV / PNG / SVG. Configurations can be saved,
 * exported and imported (src/presets.ts).
 */

const BASE = './experiments/';
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;
const store = new PresetStore();

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls?: string,
  html?: string,
): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
}

const esc = (s: string) =>
  s.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] ?? c,
  );

function button(label: string, onClick: () => void, cls = 'btn', title = ''): HTMLButtonElement {
  const b = el('button', cls, label);
  b.type = 'button';
  if (title) b.title = title;
  b.onclick = onClick;
  return b;
}

const runsLabel = (n: number) => `${n} ${n === 1 ? 'běh' : n >= 2 && n <= 4 ? 'běhy' : 'běhů'}`;

function section(
  title: string,
  lead: string,
): {
  root: HTMLElement;
  head: HTMLElement;
  lead: HTMLElement;
  body: HTMLElement;
} {
  const root = el('section', 'card');
  const head = el('div', 'card-head');
  head.append(el('h2', '', title));
  root.append(head);
  const leadEl = el('p', 'lead', lead);
  if (lead) root.append(leadEl);
  const body = el('div', 'body');
  root.append(body);
  return { root, head, lead: leadEl, body };
}

/** Marks a section for the in-page navigation of the view bar. */
function navTag<T extends HTMLElement>(root: T, id: string, label: string): T {
  root.id = id;
  root.dataset.nav = label;
  return root;
}

const chartWidth = (node: HTMLElement) => Math.max(320, Math.min(1100, node.clientWidth - 8));

/** Short-lived message next to a control (saved, copied, error…). */
function flash(target: HTMLElement, text: string, error = false): void {
  target.textContent = text;
  target.classList.toggle('error', error);
  window.setTimeout(() => {
    if (target.textContent === text) target.textContent = '';
  }, 5000);
}

// ------------------------------------------------------------------ view options (one bar)

type RangeKey = 'all' | 'peak' | 'core';
const RANGES: Record<RangeKey, { label: string; from: number | null; to: number | null }> = {
  all: { label: 'celé ráno', from: null, to: null },
  peak: { label: 'špička 6:30–9:00', from: 6 * 60 + 30, to: 9 * 60 },
  core: { label: 'vrchol 7:00–8:30', from: 7 * 60, to: 8 * 60 + 30 },
};

interface ViewState {
  range: RangeKey;
  seeds: boolean;
  band: boolean;
  /** 'all', 'diff' or a scenario id (resolved per experiment by `currentShow`) */
  show: string;
}

const VIEW_KEY = 'i43.compare.view';
const view: ViewState = (() => {
  const d: ViewState = { range: 'all', seeds: false, band: true, show: 'all' };
  try {
    const s = JSON.parse(localStorage.getItem(VIEW_KEY) ?? '{}') as Partial<ViewState>;
    return {
      range: s.range && s.range in RANGES ? s.range : d.range,
      seeds: typeof s.seeds === 'boolean' ? s.seeds : d.seeds,
      band: typeof s.band === 'boolean' ? s.band : d.band,
      show: typeof s.show === 'string' ? s.show : d.show,
    };
  } catch {
    return d;
  }
})();

function saveView(): void {
  try {
    localStorage.setItem(VIEW_KEY, JSON.stringify(view));
  } catch {
    /* storage blocked */
  }
}

/** Can the experiment be switched between its scenarios / their difference? */
const switchable = (data: ExperimentData) =>
  Boolean(data.meta.baseline) && Object.keys(data.profiles).length > 1 && data.paired.length > 0;

/** The stored choice, valid for this experiment (falls back to all scenarios). */
function currentShow(data: ExperimentData): Show {
  if (!switchable(data)) return 'all';
  if (view.show === 'diff') return 'diff';
  if (view.show !== 'all' && view.show in data.profiles) return { scenario: view.show };
  return 'all';
}

const viewOptions = (): ViewOptions => ({
  from: RANGES[view.range].from,
  to: RANGES[view.range].to,
  seeds: view.seeds,
  band: view.band,
});

/** Segmented control; `onPick` gets the key of the pressed button. */
function segmented(
  items: [string, string, string?][],
  active: string,
  onPick: (key: string) => void,
  label: string,
): HTMLElement {
  const seg = el('div', 'seg');
  seg.setAttribute('role', 'group');
  seg.setAttribute('aria-label', label);
  for (const [key, text, color] of items) {
    const b = button(
      text,
      () => {
        seg
          .querySelectorAll('button')
          .forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
        onPick(key);
      },
      'seg-btn',
    );
    if (color) b.style.setProperty('--c', color);
    b.setAttribute('aria-pressed', String(key === active));
    seg.append(b);
  }
  return seg;
}

/**
 * One bar above everything it scopes: which scenarios (semafor / podchod / both / their
 * paired difference) for the numbers, charts and tables, and the options of the time charts.
 */
function viewBar(data: ExperimentData, onChange: () => void, onShow: () => void): HTMLElement {
  const bar = el('div', 'viewbar');
  bar.setAttribute('role', 'toolbar');
  bar.setAttribute('aria-label', 'Zobrazení');
  if (switchable(data)) {
    const ids = Object.keys(data.profiles);
    const base = data.meta.baseline as string;
    const others = ids.filter((x) => x !== base);
    const name = (id: string) => data.meta.scenarios.find((x) => x.id === id)?.name;
    const shown = currentShow(data);
    const active = typeof shown === 'object' ? shown.scenario : shown;
    const row = el('div', 'vb-row');
    row.append(el('span', 'vb-label', 'Scénáře:'));
    row.append(
      segmented(
        [
          ...ids.map((id): [string, string, string] => [
            id,
            scenarioLabel(id, name(id)),
            scenarioColor(id),
          ]),
          ['all', ids.length === 2 ? 'Oba' : 'Všechny'],
          [
            'diff',
            others.length === 1 ? `Rozdíl ${diffLabel(others[0], base)}` : `Rozdíl proti ${base}`,
          ],
        ],
        active,
        (key) => {
          view.show = key;
          saveView();
          onShow();
        },
        'Které scénáře zobrazit',
      ),
    );
    bar.append(row);
  }
  const row = el('div', 'vb-row');
  row.append(el('span', 'vb-label', 'Časové grafy:'));
  const seg = el('div', 'seg');
  for (const [key, r] of Object.entries(RANGES) as [RangeKey, (typeof RANGES)[RangeKey]][]) {
    const b = button(
      r.label,
      () => {
        view.range = key;
        seg
          .querySelectorAll('button')
          .forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
        saveView();
        onChange();
      },
      'seg-btn',
    );
    b.setAttribute('aria-pressed', String(view.range === key));
    seg.append(b);
  }
  row.append(seg);
  bar.append(row);
  const check = (label: string, key: 'seeds' | 'band', title: string) => {
    const l = el('label', 'check');
    l.title = title;
    const i = el('input');
    i.type = 'checkbox';
    i.checked = view[key];
    i.onchange = () => {
      view[key] = i.checked;
      saveView();
      onChange();
    };
    l.append(i, document.createTextNode(label));
    row.append(l);
  };
  check('pásmo 95% IS', 'band', 'Pásmo = 95% interval spolehlivosti průměru');
  check('jednotlivé běhy', 'seeds', 'Tenká čára pro každý běh (seed)');
  return bar;
}

// ------------------------------------------------------------------ 3D links

interface RunsIndex {
  runs: { id: string }[];
}

let runIds: Set<string> | null = null;
async function knownRuns(): Promise<Set<string>> {
  if (runIds) return runIds;
  try {
    runIds = new Set((await getJson<RunsIndex>('./runs/index.json')).runs.map((r) => r.id));
  } catch {
    runIds = new Set();
  }
  return runIds;
}

/** Open run `<scenario>_seed<seed>` at `clock` in the 3D viewer (export it first if needed). */
async function open3d(scenario: string, seed: number, clock: string, status: HTMLElement) {
  const id = `${scenario}_seed${seed}`;
  const url = `./index.html?run=${encodeURIComponent(id)}&t=${clock}`;
  if ((await knownRuns()).has(id)) {
    window.open(url, '_blank');
    return;
  }
  status.textContent = `Běh ${id} ještě není vyexportovaný, počítám ho…`;
  try {
    const res = await fetch('./api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scenario, variant: scenario, seed, params: {} }),
    });
    const j = (await res.json()) as { ok?: boolean; id?: string; error?: string };
    if (!res.ok || !j.ok) throw new Error(j.error ?? res.statusText);
    runIds = null;
    status.textContent = '';
    window.open(`./index.html?run=${encodeURIComponent(j.id ?? id)}&t=${clock}`, '_blank');
  } catch (e) {
    status.textContent = `Běh se nepodařilo připravit (${String(e)}). Spusť: uv run i43 export -s ${scenario} --seed ${seed}`;
  }
}

// ------------------------------------------------------------------ chart tools

/** Buttons Tabulka / CSV / PNG / SVG for one chart. */
function chartTools(opts: {
  name: () => string;
  chart: () => Element | null;
  rows?: () => { head: string[]; rows: unknown[][] };
  table?: HTMLElement;
}): HTMLElement {
  const t = el('div', 'tools');
  if (opts.rows && opts.table) {
    const tableEl = opts.table;
    const b = button(
      'Tabulka',
      () => {
        tableEl.hidden = !tableEl.hidden;
        b.setAttribute('aria-pressed', String(!tableEl.hidden));
      },
      'tool',
      'Hodnoty grafu jako tabulka',
    );
    b.setAttribute('aria-pressed', 'false');
    t.append(b);
  }
  if (opts.rows) {
    const rows = opts.rows;
    t.append(
      button(
        'CSV',
        () => {
          const r = rows();
          downloadCsv(opts.name(), r.head, r.rows);
        },
        'tool',
        'Data grafu (CSV pro Excel)',
      ),
    );
  }
  t.append(
    button(
      'PNG',
      () => {
        const c = opts.chart();
        if (c) void downloadPng(c, opts.name());
      },
      'tool',
      'Obrázek grafu',
    ),
    button(
      'SVG',
      () => {
        const c = opts.chart();
        if (c) downloadSvg(c, opts.name());
      },
      'tool',
      'Vektorový obrázek grafu',
    ),
  );
  return t;
}

function renderTable(target: HTMLElement, head: string[], rows: unknown[][]): void {
  const cell = (v: unknown) => (typeof v === 'number' ? fmt(v, 2) : esc(String(v ?? '')));
  target.innerHTML = `<div class="table-wrap"><table class="grid compact"><thead><tr>${head
    .map((h) => `<th>${esc(h)}</th>`)
    .join('')}</tr></thead><tbody>${rows
    .map((r) => `<tr>${r.map((v) => `<td>${cell(v)}</td>`).join('')}</tr>`)
    .join('')}</tbody></table></div>`;
}

// ------------------------------------------------------------------ rendering

// ------------------------------------------------------------------ notebook cells

let execCount = 0;

/** Text cell (rendered markdown: headings, paragraphs, lists). */
function mdCell(html: string, nav?: [string, string]): HTMLElement {
  const c = el('div', 'cell md');
  c.append(el('div', 'gutter'), el('div', 'cell-body md-body', html));
  return nav ? navTag(c, nav[0], nav[1]) : c;
}

/** Shell command with light highlighting (`!uv run i43 …`, flags, values). */
function highlight(command: string): string {
  return esc(command)
    .split(' ')
    .map((w, i) =>
      i === 0
        ? `<span class="tk-cmd">${w}</span>`
        : /^--?[a-z]/.test(w)
          ? `<span class="tk-flag">${w}</span>`
          : /^[A-Z]\d+$|^\d/.test(w)
            ? `<span class="tk-val">${w}</span>`
            : w,
    )
    .join(' ');
}

interface CodeCell {
  root: HTMLElement;
  out: HTMLElement;
  tools: HTMLElement;
}

/** Code cell with a real command (In [n]) and its output area (Out[n]). */
function codeCell(command: string): CodeCell {
  const n = ++execCount;
  const root = el('div', 'cell code');
  const input = el(
    'div',
    'input',
    `<pre class="src"><code><span class="tk-bang">!</span>${highlight(command)}</code></pre>`,
  );
  const tools = el('div', 'cell-tools');
  input.append(tools);
  const inRow = el('div', 'row-in');
  inRow.append(el('div', 'gutter in', `In&nbsp;[${n}]:`), input);
  const out = el('div', 'cell-body output-body');
  const outRow = el('div', 'row-out');
  outRow.append(el('div', 'gutter out', `Out[${n}]:`), out);
  root.append(inRow, outRow);
  return { root, out, tools };
}

/**
 * Figure cell: output only (input hidden, as in a notebook exported without code). The
 * comment becomes a one-line caption; pass '' when the figure carries its own title.
 */
function figCell(comment: string, ...children: Node[]): HTMLElement {
  const n = ++execCount;
  const root = el('div', 'cell code fig');
  const out = el('div', 'cell-body output-body');
  if (comment) out.append(el('p', 'fig-cap', esc(comment)));
  out.append(...children);
  const outRow = el('div', 'row-out');
  outRow.append(el('div', 'gutter out', `Out[${n}]:`), out);
  root.append(outRow);
  return root;
}

/** Explanation folded away by default: „Jak číst“ ▸ text. */
function more(html: string, summary = 'Jak číst'): HTMLDetailsElement {
  const d = el('details', 'more');
  d.append(el('summary', '', summary), el('div', 'more-body', html));
  return d;
}

/** Starts an experiment through the dev server and reports its progress into `jobEl`. */
async function launch(cfg: ExperimentConfig, jobEl: HTMLElement): Promise<void> {
  let res: Response;
  let j: { ok?: boolean; id?: string; error?: string };
  try {
    res = await fetch('./api/experiment', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cfg),
    });
    j = (await res.json()) as { ok?: boolean; id?: string; error?: string };
  } catch (e) {
    jobEl.innerHTML = `<p class="error">${problem(e)}</p>`;
    return;
  }
  if (!res.ok || !j.ok || !j.id) {
    jobEl.innerHTML = `<p class="error">Nelze spustit: ${esc(j.error ?? res.statusText)}</p>`;
    return;
  }
  let misses = 0;
  const poll = async () => {
    let job: Job;
    try {
      job = await getJson<Job>(`./api/jobs/${j.id}`);
      misses = 0;
    } catch (e) {
      // the server may be busy for a moment; give up after ~30 s without an answer
      if (++misses < 15) {
        setTimeout(() => void poll(), 2000);
        return;
      }
      jobEl.innerHTML = `<p class="error">${problem(e)} Experiment mohl doběhnout – po obnovení stránky ho najdeš v seznamu.</p>`;
      return;
    }
    jobEl.innerHTML = `<div class="progress">${job.state === 'running' ? '⏳ počítám' : job.state === 'done' ? '✓ hotovo' : '✗ chyba'}: ${esc(job.progress)}</div>${job.state === 'failed' ? `<pre>${esc(job.log)}</pre>` : ''}`;
    if (job.state === 'running') {
      setTimeout(() => void poll(), 2000);
      return;
    }
    if (job.state === 'done') {
      await loadIndex();
      if (job.name) await select(job.name);
    }
  };
  void poll();
}

/** Buttons of a command cell: run again, edit in the form, copy, save, export. */
function commandTools(cfg: ExperimentConfig, title: string, job: HTMLElement): HTMLElement[] {
  const preset = makePreset(title, { experiment: cfg });
  const msg = el('span', 'cfg-msg');
  msg.setAttribute('role', 'status');
  const tools = [
    button('▶', () => void launch(cfg, job), 'cell-btn run', 'Spustit znovu (npm run dev)'),
    button(
      '✎',
      () => {
        if (runner) runner.fill(cfg);
        else flash(msg, 'Formulář je jen v npm run dev.', true);
      },
      'cell-btn',
      'Upravit ve formuláři Nový experiment',
    ),
    button(
      '⧉',
      () =>
        void navigator.clipboard
          ?.writeText(presetCommand(preset))
          .then(() => flash(msg, 'zkopírováno'))
          .catch(() => flash(msg, 'schránka nedostupná', true)),
      'cell-btn',
      'Kopírovat příkaz',
    ),
    button(
      '💾',
      () =>
        askName(job, title, async (name) => {
          try {
            const p = await store.save(makePreset(name, { experiment: cfg }));
            flash(msg, `uloženo „${p.name}“`);
            await runner?.refreshPresets(p.id);
          } catch (e) {
            flash(msg, `uložit nejde: ${String(e)}`, true);
          }
        }),
      'cell-btn',
      'Uložit konfiguraci',
    ),
    button('⤓', () => exportPreset(preset), 'cell-btn', 'Exportovat konfiguraci (JSON)'),
  ];
  return [...tools, msg];
}

/** Text for the reliability cell: median and P95 per scenario. */
function reliabilityText(data: ExperimentData, ids: string[]): string {
  const get = (sc: string, m: string) =>
    data.summary.find((s) => s.variant === sc && s.metric === m)?.mean ?? null;
  return ids
    .map((sc) => {
      const p50 = get(sc, 'travel_time_p50_s');
      const p95 = get(sc, 'travel_time_p95_s');
      if (p50 === null || p95 === null) return '';
      return `<li><b>${esc(scenarioLabel(sc))}</b>: polovina cest do <b>${fmt(p50 / 60)} min</b>, nejpomalejších 5 % cest trvá přes <b>${fmt(p95 / 60)} min</b> (${fmt(p95 / Math.max(1, p50), 1)}× medián).</li>`;
    })
    .join('');
}

/** Inline name prompt (replaces window.prompt): input + OK / zrušit. */
function askName(host: HTMLElement, initial: string, onOk: (name: string) => void): void {
  host.querySelector('.ask')?.remove();
  const f = el('form', 'ask');
  const i = el('input');
  i.value = initial;
  i.maxLength = 80;
  i.required = true;
  i.setAttribute('aria-label', 'Název konfigurace');
  const ok = el('button', 'btn primary-sm', 'Uložit');
  ok.type = 'submit';
  const cancel = button('Zrušit', () => f.remove());
  f.append(i, ok, cancel);
  f.onsubmit = (e) => {
    e.preventDefault();
    const name = i.value.trim();
    if (!name) return;
    f.remove();
    onOk(name);
  };
  host.append(f);
  i.focus();
  i.select();
}

const REFERENCE_LEAD =
  ' Přerušovaná čára je zdržení změřené v DP Londin 2022 (Google Maps, pondělí ráno) v době covidu: časy byly tehdy menší než dnes a dnes je nelze ověřit, slouží proto jen pro srovnání s měřením, ne k ověření modelu.';

/** Strict note wherever the thesis data appear (zadavatel 11/2026); always visible. */
const COVID_NOTE =
  '<p class="note covid"><b>Londin 2022 jen pro srovnání s měřením.</b> Měřeno v době covidu, kdy byla zdržení menší než dnes; dnes to nejde ověřit. Není to ověření ani kalibrace modelu.</p>';

const PROFILE_LEADS: Record<string, string> = {
  delay_s:
    'O kolik déle než při volné silnici trvá cesta autu, které k Lažanům přijede v daný čas (vč. čekání v koloně před nimi).',
  travel_s: 'Celková doba cesty úsekem pro auto, které k Lažanům přijede v daný čas.',
  congested_m:
    'Kolona na modelovaném úseku plus odhad délky kolony před Lažany (auta čekající na vjezd × 7,5 m).',
  queue_m: 'Nejdelší souvislá kolona na modelovaném úseku v daném 10minutovém okně.',
  red_share: 'Jakou část 10minutového okna svítí na semaforu v Lipůvce červená.',
};

interface ProfileCard {
  root: HTMLElement;
  draw: () => void;
}

/** One course-of-the-morning chart with its own metric / mode choice, legend and tools. */
function profileCard(
  data: ExperimentData,
  title: string,
  initial: string,
  onPick: (clock: string) => void,
  show: Show,
  extra?: HTMLElement[],
): ProfileCard {
  const base = data.meta.baseline;
  const ids = Object.keys(data.profiles);
  const others = ids.filter((x) => x !== base);
  const mode: ProfileMode = show === 'diff' ? 'diff' : 'value';
  const only = typeof show === 'object' ? show.scenario : null;
  const s = section(
    mode === 'diff'
      ? `${title}: rozdíl ${others.length === 1 ? diffLabel(others[0], base) : `proti ${base}`}`
      : only
        ? `${title}: ${scenarioLabel(only)}`
        : title,
    '',
  );
  const explain = more('', 'Co graf ukazuje');
  const leadP = explain.querySelector('.more-body') as HTMLElement;
  s.root.insertBefore(explain, s.body);
  const state: { column: string; mode: ProfileMode } = { column: initial, mode };
  const controls = el('div', 'chart-controls');
  const metric = el('select', 'metric');
  metric.setAttribute('aria-label', 'Ukazatel');
  for (const [key, info] of Object.entries(data.profile_columns)) {
    const o = el('option');
    o.value = key;
    o.textContent = `${info.label} [${info.unit}]`;
    metric.append(o);
  }
  metric.value = initial in data.profile_columns ? initial : Object.keys(data.profile_columns)[0];
  state.column = metric.value;
  controls.append(metric);
  const legendEl = el('div', 'legend');
  const chart = el('div', 'chart');
  const table = el('div', 'chart-table');
  table.hidden = true;
  let current = profileView(data, state.column, state.mode, viewOptions(), only);
  const tools = chartTools({
    name: () => `${data.meta.name}_${state.column}${state.mode === 'diff' ? '_rozdil' : ''}`,
    chart: () => chart.firstElementChild,
    rows: () => profileRows(current),
    table,
  });
  controls.append(tools);
  s.body.append(controls, legendEl, chart, table, ...(extra ?? []));

  const draw = () => {
    current = profileView(data, state.column, state.mode, viewOptions(), only);
    leadP.textContent =
      (PROFILE_LEADS[state.column] ?? '') +
      (current.reference.length ? REFERENCE_LEAD : '') +
      (current.mode === 'diff'
        ? ` Zobrazen párový rozdíl ${others.map((o) => `${o} − ${base}`).join(', ')}: pro každý seed (stejné příjezdy aut i chodců) se odečte ${base} a průměruje se; pod nulou = méně než ${scenarioLabel(base ?? '')}.`
        : '') +
      ' Klikni do grafu a otevři daný čas ve 3D.';
    legendEl.replaceChildren(...legendKeys(data, current.mode, current.reference.length > 0, only));
    chart.replaceChildren(profileChart(current, viewOptions(), chartWidth(chart), onPick));
    const r = profileRows(current);
    if (!table.hidden || table.childElementCount) renderTable(table, r.head, r.rows);
  };
  metric.onchange = () => {
    state.column = metric.value;
    draw();
  };
  // table content follows the chart; render it lazily on first open
  tools.querySelector('button')?.addEventListener('click', () => {
    const r = profileRows(current);
    renderTable(table, r.head, r.rows);
  });
  return { root: s.root, draw };
}

function legendKeys(
  data: ExperimentData,
  mode: ProfileMode,
  withRef: boolean,
  only: string | null = null,
): HTMLElement[] {
  const keys: HTMLElement[] = [];
  const base = data.meta.baseline;
  for (const sc of Object.keys(data.profiles)) {
    if (mode === 'diff' && sc === base) continue;
    if (only && sc !== only) continue;
    const meta = data.meta.scenarios.find((s) => s.id === sc);
    const name = mode === 'diff' ? `${sc} − ${base} (${diffLabel(sc, base)})` : sc;
    keys.push(
      el(
        'span',
        'key',
        `<i style="background:${scenarioColor(sc)}"></i>${esc(name)}${meta ? ` – ${esc(meta.name)}` : ''}`,
      ),
    );
  }
  if (withRef)
    keys.push(
      el('span', 'key', '<i class="ref"></i>Londin 2022: měření z doby covidu (jen pro srovnání)'),
    );
  const notes = [
    view.band ? 'pásmo = 95% IS průměru' : '',
    view.seeds ? 'tenké čáry = jednotlivé běhy' : '',
  ].filter(Boolean);
  if (notes.length) keys.push(el('span', 'key muted', notes.join(' · ')));
  return keys;
}

/** Metric picker for a figure (options = metrics present in `keys`). */
function metricSelect(
  data: ExperimentData,
  keys: readonly string[],
  value: string,
): HTMLSelectElement {
  const s = el('select', 'metric');
  s.setAttribute('aria-label', 'Ukazatel');
  for (const k of keys) {
    const info = data.metrics[k];
    if (!info) continue;
    const o = el('option');
    o.value = k;
    o.textContent = `${info.label} [${info.unit || '–'}]`;
    s.append(o);
  }
  s.value = keys.includes(value) ? value : (keys[0] ?? '');
  return s;
}

/** Cells of a sweep experiment (break point by intensity), into `host`. */
function sweepCells(
  sw: ExperimentData,
  host: HTMLElement,
  draws: (() => void)[],
  only: string | null,
) {
  const meta = sw.meta;
  const name = meta.name;
  // delay with the threshold and the break points
  const cDelay = el('div', 'chart');
  host.append(
    figCell(
      '',
      el('h3', 'fig-title', 'Průměrné zdržení podle intenzity'),
      more(
        'Každý bod je průměr běhů při stálé intenzitě, pásmo = 95% IS. Bod zlomu je intenzita, při které zdržení poprvé dosáhne 2 min (lineárně mezi úrovněmi).',
      ),
      cDelay,
      chartTools({
        name: () => `${name}_zdrzeni`,
        chart: () => cDelay.firstElementChild,
        rows: () => ({
          head: ['scénář', 'intenzita [voz/h]', 'zdržení [min]', 'IS dolní', 'IS horní'],
          rows: sweepPoints(sw, 'mean_delay_s').map((p) => [
            p.scenario,
            p.vph,
            p.mean,
            p.low,
            p.high,
          ]),
        }),
      }),
    ),
  );
  draws.push(() =>
    cDelay.replaceChildren(sweepChart(sw, 'mean_delay_s', chartWidth(cDelay), only)),
  );
  // paired difference
  if (meta.baseline && !only && (sw.sweep ?? []).some((r) => r.diff !== null)) {
    const cDiff = el('div', 'chart');
    const other = meta.scenarios.find((s) => s.id !== meta.baseline)?.id ?? '';
    host.append(
      figCell(
        '',
        el('h3', 'fig-title', `Kolik zdržení ušetří ${scenarioLabel(other)} při jaké intenzitě`),
        cDiff,
      ),
    );
    draws.push(() => cDiff.replaceChildren(sweepDiffChart(sw, 'mean_delay_s', chartWidth(cDiff))));
  }
  // any metric
  const sel = metricSelect(sw, SWEEP_METRICS, 'travel_time_p95_s');
  const cAny = el('div', 'chart');
  const controls = el('div', 'chart-controls');
  controls.append(
    sel,
    chartTools({
      name: () => `${name}_${sel.value}`,
      chart: () => cAny.firstElementChild,
      rows: () => ({
        head: ['scénář', 'intenzita [voz/h]', 'průměr', 'IS dolní', 'IS horní', 'rozdíl'],
        rows: sweepPoints(sw, sel.value).map((p) => [
          p.scenario,
          p.vph,
          p.mean,
          p.low,
          p.high,
          p.diff ?? '',
        ]),
      }),
    }),
  );
  host.append(
    figCell(
      '',
      el('h3', 'fig-title', 'Další ukazatele podle intenzity'),
      more(
        'U propustnosti je přerušovaná čára „propustnost = poptávka“: kde křivka klesne pod ni, úsek nestačí a auta se hromadí před Lažany.',
      ),
      controls,
      cAny,
    ),
  );
  const drawAny = () => cAny.replaceChildren(sweepChart(sw, sel.value, chartWidth(cAny), only));
  sel.onchange = drawAny;
  draws.push(drawAny);
}

const BOARD_KEYS = [
  'mean_travel_time_s',
  'max_queue_length_m',
  'max_entry_queue_veh',
  'bus_travel_time_s',
];

/**
 * Key results at a glance, one board per compared scenario: base → other for the headline
 * metrics with the paired change in %, and how many indicators improved. A single-scenario
 * experiment (validation) shows the values only.
 */
function resultBoard(data: ExperimentData): HTMLElement[] {
  const base = data.meta.baseline ?? Object.keys(data.profiles)[0] ?? '';
  const effects = effectRows(data);
  const others = [...new Set(effects.map((r) => r.other))];
  const digits = (v: number) => (Math.abs(v) >= 100 ? 0 : 1);
  const keys = BOARD_KEYS.filter((k) => data.metrics[k]);
  const unit = (k: string) =>
    data.metrics[k].unit ? ` <small>${esc(data.metrics[k].unit)}</small>` : '';
  const col = (label: string, value: string, delta = '') =>
    `<div class="board-col"><div class="board-label">${esc(label)}</div><div class="board-value">${value}</div>${delta ? `<div class="board-delta">${delta}</div>` : ''}</div>`;

  if (!others.length) {
    const cols = keys
      .map((k) => {
        const s = data.summary.find((x) => x.variant === base && x.metric === k);
        if (!s || s.mean === null) return '';
        const v = s.mean * data.metrics[k].scale;
        return col(data.metrics[k].label, `${fmt(v, digits(v))}${unit(k)}`);
      })
      .join('');
    return cols ? [el('div', 'board', cols)] : [];
  }
  return others.map((other) => {
    const own = effects.filter((r) => r.other === other);
    const cols = keys
      .map((k) => {
        const r = own.find((x) => x.metric === k);
        if (!r) return '';
        const cls = !r.sig ? 'muted' : r.better ? 'good' : 'bad';
        const mark = !r.sig ? '≈' : r.diff < 0 ? '▼' : '▲';
        return col(
          r.label,
          `<span class="from">${fmt(r.base, digits(r.base))}</span><span class="arrow" aria-label="na">→</span>${fmt(r.value, digits(r.value))}${unit(k)}`,
          `<span class="${cls}">${mark} ${signed(r.pct, 0)} %</span>${r.sig ? '' : ' <span class="muted">neprůkazné</span>'}`,
        );
      })
      .join('');
    const better = own.filter((r) => r.sig && r.better).length;
    const worse = own.filter((r) => r.sig && !r.better).length;
    const box = el('div', 'board');
    box.innerHTML = `<div class="board-head"><b style="color:${scenarioColor(other)}">${esc(scenarioLabel(other))}</b> proti <b style="color:${scenarioColor(base)}">${esc(scenarioLabel(base))}</b></div>${cols}<div class="board-foot"><span class="good">${better} z ${own.length}</span> ukazatelů průkazně lépe, <span class="${worse ? 'bad' : 'muted'}">${worse ? `${worse} hůře` : 'žádný hůře'}</span></div>`;
    return box;
  });
}

function render(data: ExperimentData): void {
  setRoles([...Object.keys(data.profiles), ...data.meta.scenarios.map((s) => s.id)]);
  const main = $('#content');
  main.innerHTML = '';
  main.classList.add('nb');
  execCount = 0;
  const meta = data.meta;
  const isSweep = meta.kind === 'sweep';
  const show = currentShow(data);
  const only = typeof show === 'object' ? show.scenario : null;
  const ids = Object.keys(data.profiles);
  const shownIds = (isSweep ? meta.scenarios.map((s) => s.id) : ids).filter(
    (x) => !only || x === only,
  );
  const base = meta.baseline;
  const other = ids.find((x) => x !== base) ?? meta.scenarios.find((s) => s.id !== base)?.id;
  const draws: (() => void)[] = [];
  const rerender = () => {
    const y = window.scrollY;
    render(data);
    window.scrollTo(0, y);
  };

  // ---- file bar + toolbar (scenario switch, time options, contents)
  main.append(
    el(
      'div',
      'nb-file',
      `<span class="nb-icon" aria-hidden="true">◧</span><b>${esc(meta.name)}</b><span class="nb-ext">.ipynb</span><span class="nb-meta">${esc(KIND_LABEL[meta.kind] ?? meta.kind)} · ${new Date(meta.created_utc).toLocaleString('cs-CZ')}${meta.commit ? ` · verze ${esc(meta.commit)}` : ''}</span>`,
    ),
  );
  const nav = el('nav', 'vb-nav');
  nav.setAttribute('aria-label', 'Obsah notebooku');
  const bar = isSweep
    ? el('div', 'viewbar')
    : viewBar(data, () => draws.forEach((d) => d()), rerender);
  bar.append(nav);
  main.append(bar);

  // ---- [md] title, key results, what was compared (folded)
  const runs = meta.runs_per_scenario || Number(meta.params.runs) || 0;
  const verdict = isSweep ? breakText(data) : verdictText(data);
  const intro = mdCell(
    `<h1>${esc(meta.title)}</h1>
    <p class="hero-sub">${meta.scenarios
      .map(
        (s) =>
          `<span class="swatch-key"><i style="background:${scenarioColor(s.id)}"></i>${esc(scenarioLabel(s.id, s.name))}${s.id === base ? ' <span class="muted">základ</span>' : ''}</span>`,
      )
      .join(
        '',
      )}<span class="muted">${runsLabel(runs)} ${meta.scenarios.length > 1 ? `na ${isSweep ? 'intenzitu' : 'scénář'}, stejné seedy` : ''}</span></p>`,
    ['uvod', 'Úvod'],
  );
  const introBody = intro.querySelector('.md-body') as HTMLElement;
  if (!isSweep) introBody.append(...resultBoard(data));
  else if (verdict) introBody.append(el('p', 'verdict', esc(verdict)));
  if (data.reference.length) introBody.insertAdjacentHTML('beforeend', COVID_NOTE);
  introBody.append(
    more(
      `<ul>${meta.scenarios
        .map(
          (s) =>
            `<li><b style="color:${scenarioColor(s.id)}">${esc(scenarioLabel(s.id, s.name))}</b>${s.description ? ` – ${esc(s.description)}` : ''}${s.sets.length ? ` <span class="muted">změny: ${esc(s.sets.join(', '))}</span>` : ''}</li>`,
        )
        .join(
          '',
        )}</ul><p>Stejné seedy = stejné příjezdy aut, chodců a autobusů ve všech scénářích, rozdíly se proto počítají párově (běh proti běhu).</p>${!isSweep && verdict ? `<p>${esc(verdict)}</p>` : ''}`,
      'Scénáře a celý závěr',
    ),
  );
  main.append(intro);

  // ---- [code] the command that computed it + its text output
  const cfg = experimentConfig(data);
  const cmd = codeCell(presetCommand(makePreset(meta.title, { experiment: cfg })));
  const job = el('div', 'job');
  cmd.tools.append(...commandTools(cfg, meta.title, job));
  const text = isSweep ? '' : precisionText(data, 'mean_travel_time_s');
  cmd.out.append(job);
  if (text) {
    const enough = !text.includes('potřeba');
    cmd.out.append(
      el(
        'pre',
        'stdout',
        `<span class="${enough ? 'good' : 'bad'}">${enough ? '✓' : '✗'}</span> ${esc(
          enough
            ? `${runsLabel(meta.runs_per_scenario)} stačí: 95% IS průměrné doby průjezdu je všude do ±${TARGET_REL * 100} %`
            : `${runsLabel(meta.runs_per_scenario)} nestačí na přesnost ±${TARGET_REL * 100} % – viz Kolik běhů stačí`,
        )}`,
      ),
      more(
        `<pre class="stdout">${esc(`seedy ze SeedSequence(${meta.seeds.length ? 'základ 43' : '–'}), stejné pro všechny scénáře\n${text}`)}</pre>`,
        'Výpis přesnosti',
      ),
    );
  } else if (isSweep)
    cmd.out.append(
      el(
        'pre',
        'stdout',
        esc(
          `${(meta.params.levels as number[] | undefined)?.join(', ') ?? ''} voz/h\n${breakText(data).replaceAll('; ', '\n')}`,
        ),
      ),
    );
  main.append(cmd.root);

  if (isSweep) {
    main.append(
      mdCell(
        `<h2>Bod zlomu podle intenzity</h2><p>Od jaké intenzity vzniká kolona? Každý scénář běží se <b>stálou</b> intenzitou na vstupu (jako S7) a pro každou úroveň se počítají stejné ukazatele jako při porovnání.</p><p>Bod zlomu je intenzita, při které průměrné zdržení poprvé dosáhne 2 minut. Rozdíl mezi scénáři ukazuje, o kolik víc aut za hodinu úsek unese bez kolony.</p>`,
        ['zlom', 'Bod zlomu'],
      ),
    );
    sweepCells(data, main, draws, only);
    finish(main, nav, draws);
    return;
  }

  let sec = 0;
  /** Section heading: title, one short visible line, the rest folded under „Jak číst“. */
  const h2 = (title: string, lede: string, id: string, label: string, explain = '') => {
    const c = mdCell(
      `<h2><span class="sec-n">${++sec}</span>${title}</h2>${lede ? `<p class="lede">${lede}</p>` : ''}`,
      [id, label],
    );
    if (explain) c.querySelector('.md-body')?.append(more(explain));
    main.append(c);
    return c;
  };

  // ---- effect overview
  const effects = effectRows(data);
  if (!only && effects.length) {
    h2(
      `Efekt ${diffLabel(other ?? '', base)} na všechny ukazatele`,
      `Změna v % proti ${esc(scenarioLabel(base ?? ''))}, úsečka = 95% IS párového rozdílu.`,
      'efekt',
      'Efekt',
      'Pro každý seed se spočte rozdíl obou scénářů a z rozdílů průměr s 95% intervalem spolehlivosti. Průkazné je to, kde interval nezasahuje přes nulu.',
    );
    const ce = el('div', 'chart');
    main.append(
      figCell(
        '',
        el(
          'div',
          'legend',
          '<span class="key"><b class="sym good">▼</b>průkazně lépe</span><span class="key"><b class="sym bad">▲</b>průkazně hůře</span><span class="key muted">≈ neprůkazné</span>',
        ),
        ce,
        chartTools({
          name: () => `${meta.name}_efekt`,
          chart: () => ce.firstElementChild,
          rows: () => ({
            head: [
              'ukazatel',
              'jednotka',
              'scénář',
              'základ',
              'hodnota',
              'rozdíl',
              'IS dolní',
              'IS horní',
              'změna [%]',
              'průkazné',
            ],
            rows: effects.map((r) => [
              r.label,
              r.unit,
              r.other,
              r.base,
              r.value,
              r.diff,
              r.low,
              r.high,
              r.pct,
              r.sig ? 'ano' : 'ne',
            ]),
          }),
        }),
      ),
    );
    draws.push(() => ce.replaceChildren(effectChart(effects, chartWidth(ce))));
  }

  // ---- reliability (percentiles)
  h2(
    'Spolehlivost cesty',
    hasPercentiles(data)
      ? 'S čím musí řidič počítat: typická cesta (P50) a ty pomalé (P85, P95).'
      : '<span class="note">Spočteno před přidáním percentilů – spusť znovu ▶ v buňce <code>In [1]</code>.</span>',
    'spolehlivost',
    'Spolehlivost',
    hasPercentiles(data)
      ? `<p><b>Medián (P50)</b> je typická cesta, <b>P85</b> a <b>P95</b> jsou pomalé cesty: nejpomalejších 15 % a 5 % aut jede déle. Čím víc se P95 vzdaluje od mediánu, tím méně je cesta předvídatelná.</p><ul>${reliabilityText(data, shownIds)}</ul>`
      : '',
  );
  if (hasPercentiles(data)) {
    const cp = el('div', 'chart');
    const pts = () => percentilePoints(data, show);
    main.append(
      figCell(
        show === 'diff' ? 'párové rozdíly, min' : 'doba průjezdu, min, s 95% IS',
        cp,
        chartTools({
          name: () => `${meta.name}_percentily`,
          chart: () => cp.firstElementChild,
          rows: () => ({
            head: ['statistika', 'scénář', 'min', 'IS dolní', 'IS horní'],
            rows: pts().map((p) => [p.stat, p.scenario, p.v, p.low, p.high]),
          }),
        }),
      ),
    );
    draws.push(() => cp.replaceChildren(percentileChart(pts(), show === 'diff', chartWidth(cp))));
    if (Object.values(data.profiles).some((p) => p.travel_p95_s)) {
      const pc = profileCard(
        data,
        'Nejpomalejších 5 % cest během rána',
        'travel_p95_s',
        () => {},
        show,
      );
      main.append(figCell('', pc.root));
      draws.push(pc.draw);
    }
  }

  // ---- where the time goes | when is the congestion
  const parts = timeParts(data, shownIds);
  const windows = congestionWindows(data, shownIds);
  if (parts.length || windows.length) {
    h2(
      'Kde se ztrácí čas a kdy je kolona',
      'Z čeho se skládá doba průjezdu a kdy auto ztrácí aspoň 2 minuty.',
      'cas',
      'Čas a kolona',
      '<p>Volná jízda = auto samo na silnici; zdržení na modelovaném úseku; čekání v koloně před Lažany. Vpravo období se zdržením ≥ 2 min, ◆ = vrchol. Přerušovaně měření Londin 2022 z doby covidu – jen pro srovnání, ne ověření.</p>',
    );
    const duo = el('div', 'grid2');
    if (parts.length) {
      const ct = el('div', 'chart');
      const box = el('div', 'fig');
      box.append(
        el('h3', 'fig-title', 'Kde se ztrácí čas'),
        el(
          'div',
          'legend',
          TIME_PARTS.map(
            (part) =>
              `<span class="key"><i style="background:${TIME_PART_COLOR[part]};height:10px"></i>${part}</span>`,
          ).join(''),
        ),
        ct,
      );
      duo.append(box);
      draws.push(() => ct.replaceChildren(timePartsChart(parts, chartWidth(ct))));
    }
    if (windows.length) {
      const cw = el('div', 'chart');
      const box = el('div', 'fig');
      box.append(el('h3', 'fig-title', 'Kdy je kolona (zdržení ≥ 2 min)'), cw);
      duo.append(box);
      draws.push(() =>
        cw.replaceChildren(congestionChart(windows, profileExtent(data), chartWidth(cw))),
      );
    }
    main.append(figCell('', duo));
  }

  // ---- course of the morning
  const seed = meta.seeds[0] ?? 43;
  const status = el('p', 'status');
  const links = el('div', 'open3d');
  const pick = (clock: string) => {
    links.innerHTML = `<span>Otevřít <b>${clock}</b> ve 3D přehrávači:</span>`;
    for (const sc of shownIds) {
      const b = button(
        `${scenarioLabel(sc)} (seed ${seed})`,
        () => void open3d(sc, seed, clock, status),
      );
      b.style.setProperty('--c', scenarioColor(sc));
      links.append(b);
    }
  };
  h2(
    'Průběh rána',
    'Po 10 minutách podle příjezdu k Lažanům. Klik do grafu otevře ten čas ve 3D.',
    'prubeh',
    'Průběh rána',
  );
  const p1 = profileCard(data, 'Zdržení', 'delay_s', pick, show, [links, status]);
  main.append(figCell('', p1.root));
  draws.push(p1.draw);
  pick(clockLabel(7 * 60 + 40));
  if (!only && base && ids.length > 1 && other) {
    const chh = el('div', 'chart');
    main.append(
      figCell(
        '',
        el('h3', 'fig-title', `Kdy a v čem se liší: ${diffLabel(other, base)}`),
        el(
          'div',
          'legend heat-legend',
          `<span class="key">lépe (méně)</span><i class="ramp" style="background:${heatLegendGradient}"></i><span class="key">hůře (více)</span><span class="key muted">v % ranního vrcholu ${esc(base)}; bledé = neprůkazné</span>`,
        ),
        chh,
        chartTools({
          name: () => `${meta.name}_mapa_rozdilu`,
          chart: () => chh.firstElementChild,
          rows: () => ({
            head: [
              'ukazatel',
              'čas',
              'rozdíl',
              'IS dolní',
              'IS horní',
              'jednotka',
              '% vrcholu',
              'průkazné',
            ],
            rows: heatCells(data, viewOptions(), other).map((c) => [
              c.label,
              c.clock,
              c.diff,
              c.low,
              c.high,
              c.unit,
              c.rel,
              c.sig ? 'ano' : 'ne',
            ]),
          }),
        }),
      ),
    );
    draws.push(() =>
      chh.replaceChildren(heatmapChart(heatCells(data, viewOptions(), other), chartWidth(chh))),
    );
  }
  const p3 = profileCard(data, 'Délka kolony', 'congested_m', pick, show);
  main.append(figCell('', p3.root));
  draws.push(p3.draw);

  // ---- buses trip by trip
  h2(
    'Autobusy po spojích',
    hasBusTrips(data)
      ? 'Jak dlouho stojí každý spoj v koloně nebo na semaforu.'
      : '<span class="note">Spočteno před přidáním spojů – spusť znovu ▶ v buňce <code>In [1]</code>.</span>',
    'autobusy',
    'Autobusy',
    hasBusTrips(data)
      ? `<p>Čas = plánovaný vjezd do modelu, linka. <b>Stání mimo zastávky</b> je čas, kdy autobus stojí v koloně nebo na semaforu – zdržení proti jízdnímu řádu.</p><p>${esc(busSummary(data) ?? '')}</p>`
      : '',
  );
  if (hasBusTrips(data)) {
    const measure = el('select', 'metric');
    measure.setAttribute('aria-label', 'Veličina');
    measure.innerHTML =
      '<option value="lost">stání mimo zastávky (v koloně)</option><option value="travel">doba průjezdu</option>';
    const cb = el('div', 'chart');
    const controls = el('div', 'chart-controls');
    controls.append(
      measure,
      chartTools({
        name: () => `${meta.name}_autobusy_${measure.value}`,
        chart: () => cb.firstElementChild,
        rows: () => {
          const m = measure.value as 'lost' | 'travel';
          const diffs = busTripDiffs(data).filter((d) => d.measure === m);
          return {
            head: [
              'spoj',
              'linka',
              'scénář',
              'min',
              'IS dolní',
              'IS horní',
              'rozdíl proti základu',
            ],
            rows: busTripRows(data)
              .filter((r) => r.measure === m)
              .map((r) => [
                r.clock,
                r.line,
                r.scenario,
                r.mean,
                r.low,
                r.high,
                r.scenario === base ? '' : (diffs.find((d) => d.key === r.key)?.diff ?? ''),
              ]),
          };
        },
      }),
    );
    main.append(
      figCell(
        '',
        el(
          'div',
          'legend',
          show === 'diff'
            ? `<span class="key"><b class="sym good">●</b>průkazně méně</span><span class="key"><b class="sym bad">●</b>průkazně více</span><span class="key muted">šedá = neprůkazné, úsečka = 95% IS</span>`
            : shownIds
                .map(
                  (sc) =>
                    `<span class="key"><i style="background:${scenarioColor(sc)}"></i>${esc(scenarioLabel(sc))}</span>`,
                )
                .join(''),
        ),
        controls,
        cb,
      ),
    );
    const drawBus = () =>
      cb.replaceChildren(busChart(data, show, measure.value as 'lost' | 'travel', chartWidth(cb)));
    measure.onchange = drawBus;
    draws.push(drawBus);
  }

  // ---- zip: how the cars merge at the end of the climbing lane
  const ZIP_KEYS = [
    'zip_left_share',
    'zip_switch_share',
    'zip_left_run_mean',
    'zip_right_run_mean',
  ];
  // only where the merging itself is compared (strict zip S10, zip / early S3)
  if (
    ids.some((x) => x === 'S10' || x.startsWith('S3')) &&
    data.summary.some((s) => s.metric === 'zip_left_run_mean' && s.mean !== null)
  ) {
    h2(
      'Zip: jak se auta řadí na konci stoupacího pruhu',
      'Zip 1:1 = střídání 100 %, jedno auto zleva a jedno zprava.',
      'zip',
      'Zip',
      '<p>Pořadí aut, která projedou konec spojení (P4): přijela z levého pruhu, nebo jela vpravo? Počítá se v hustém provozu (odstup ≤ 6 s). Při zipu 1:1 je <b>aut zleva za sebou = 1</b> a <b>aut zprava mezi nimi = 1</b>. Delší série zleva znamenají, že levý pruh má fakticky přednost.</p>',
    );
    const t = el('table', 'grid');
    const zipIds = shownIds;
    t.innerHTML = `<thead><tr><th>ukazatel</th>${zipIds.map((s) => `<th>${esc(scenarioLabel(s, meta.scenarios.find((x) => x.id === s)?.name))}</th>`).join('')}<th class="muted">zip 1:1</th></tr></thead><tbody>${ZIP_KEYS.filter(
      (k) => data.metrics[k],
    )
      .map((k) => {
        const info = data.metrics[k];
        const ideal = k === 'zip_switch_share' ? '100 %' : k === 'zip_left_share' ? '≈ 50 %' : '1';
        return `<tr><td>${esc(info.label)} <span class="muted">${esc(info.unit)}</span></td>${zipIds
          .map((s) => {
            const r = data.summary.find((x) => x.variant === s && x.metric === k);
            if (!r || r.mean === null) return '<td class="muted">–</td>';
            const sc = info.scale;
            return `<td>${fmt(r.mean * sc)} <span class="muted">[${fmt((r.ci_low ?? r.mean) * sc)}; ${fmt((r.ci_high ?? r.mean) * sc)}]</span></td>`;
          })
          .join('')}<td class="muted">${ideal}</td></tr>`;
      })
      .join('')}</tbody>`;
    const wrap = el('div', 'table-wrap');
    wrap.append(t);
    const keyRows = [
      'queue_zone_mean_m.spojeni',
      'max_queue_length_m',
      'max_entry_queue_veh',
      'mean_travel_time_s',
    ];
    const q = el('table', 'grid');
    q.innerHTML = `<thead><tr><th>dopad na kolony</th>${zipIds.map((s) => `<th>${esc(s)}</th>`).join('')}</tr></thead><tbody>${keyRows
      .filter((k) => data.metrics[k])
      .map((k) => {
        const info = data.metrics[k];
        return `<tr><td>${esc(info.label)} <span class="muted">${esc(info.unit)}</span></td>${zipIds
          .map((s) => {
            const r = data.summary.find((x) => x.variant === s && x.metric === k);
            const p = data.paired.find((x) => x.metric === k && x.other === s);
            if (!r || r.mean === null) return '<td class="muted">–</td>';
            const sc = info.scale;
            const sig =
              p && p.diff_low !== null && p.diff_high !== null && p.diff_low * p.diff_high > 0;
            const d =
              p && p.diff !== null
                ? ` <span class="${sig ? (p.diff < 0 ? 'good' : 'bad') : 'muted'}">(${p.diff > 0 ? '+' : ''}${fmt(p.diff * sc)}${sig ? '' : ' ≈'})</span>`
                : '';
            return `<td>${fmt(r.mean * sc)}${d}</td>`;
          })
          .join('')}</tr>`;
      })
      .join('')}</tbody>`;
    const wrapQ = el('div', 'table-wrap');
    wrapQ.append(q);
    main.append(
      figCell(
        'průměr [95% IS]; v závorce párový rozdíl proti základu',
        wrap,
        el('div', 'spacer'),
        wrapQ,
      ),
    );
  }

  // ---- break point by intensity (linked sweep experiment)
  const sweepEntry =
    ids.length < 2
      ? undefined
      : index.find((e) => e.kind === 'sweep' && ids.every((x) => e.scenarios.includes(x)));
  if (ids.length > 1) {
    h2(
      'Bod zlomu podle intenzity',
      `Od kolika aut za hodinu vzniká kolona (zdržení ≥ 2 min).${sweepEntry ? '' : ' Zatím nespočteno – spusť buňku níže.'}`,
      'zlom',
      'Bod zlomu',
      '<p>Počítá se zvláštním experimentem: každý scénář běží se <b>stálou</b> intenzitou na vstupu a pro každou úroveň se počítají stejné ukazatele jako při porovnání. Bod zlomu je intenzita, při které průměrné zdržení poprvé dosáhne 2 minut.</p>',
    );
    const sweepVerdict = el('p', 'verdict sweep-verdict');
    sweepVerdict.hidden = true;
    main.lastElementChild?.querySelector('.md-body')?.append(sweepVerdict);
    const swCfg: ExperimentConfig = { kind: 'sweep', scenarios: ids, runs: 5, set: cfg.set };
    const swCmd = codeCell(presetCommand(makePreset('Bod zlomu', { experiment: swCfg })));
    const swJob = el('div', 'job');
    swCmd.tools.append(...commandTools(swCfg, `Bod zlomu ${ids.join(' × ')}`, swJob));
    swCmd.out.append(swJob);
    main.append(swCmd.root);
    if (sweepEntry) {
      const host = el('div', 'sweep-host');
      swCmd.out.append(el('pre', 'stdout', 'načítám…'));
      main.append(host);
      void getJson<ExperimentData>(BASE + sweepEntry.file)
        .then((sw) => {
          swCmd.out.querySelector('pre')!.textContent =
            `${sweepEntry.name}: ${(sw.meta.params.levels as number[] | undefined)?.join(', ') ?? ''} voz/h\n${breakText(sw).replaceAll('; ', '\n')}`;
          const v = main.querySelector<HTMLElement>('.sweep-verdict');
          if (v) {
            v.hidden = false;
            v.textContent = breakText(sw);
          }
          const own: (() => void)[] = [];
          sweepCells(sw, host, own, only);
          own.forEach((d) => d());
          draws.push(...own);
          renumber(main);
        })
        .catch((e: unknown) => {
          swCmd.out.querySelector('pre')!.textContent = `nejde načíst: ${String(e)}`;
        });
    }
  }

  // ---- validation (concerns the baseline only)
  if (data.validation.length && (show === 'all' || only === (base ?? only))) {
    h2(
      `Srovnání ${esc(base ?? meta.scenarios[0]?.id ?? '')} s měřením Londin 2022`,
      'O kolik má model víc nebo míň zdržení než tehdejší měření.',
      'overeni',
      'Srovnání s měřením',
      '<p>Model (průměr a 95% IS) a změřené zdržení (Londin 2022, pondělí ráno, Google Maps) po 10 minutách. Kladný rozdíl = model má větší zdržení než tehdejší měření; z rozdílu se nevyvozuje chyba modelu.</p>',
    )
      .querySelector('.md-body > .lede')
      ?.insertAdjacentHTML('afterend', COVID_NOTE);
    const cv = el('div', 'chart');
    main.append(
      figCell(
        'model − měření po 10 minutách, min',
        el(
          'div',
          'legend',
          '<span class="key"><i style="background:#e66767;height:10px"></i>model víc než měření</span><span class="key"><i style="background:#5598e7;height:10px"></i>model méně</span><span class="key muted">svislá čárka = 95% IS modelu</span>',
        ),
        cv,
        csvOnly(
          `${meta.name}_srovnani_mereni`,
          ['čas', 'model [min]', 'IS dolní', 'IS horní', 'Londin [min]', 'rozdíl [min]'],
          data.validation.map((r) => [
            r.clock,
            r.model_min,
            r.model_low,
            r.model_high,
            r.ref_min,
            r.diff_min,
          ]),
        ),
      ),
    );
    draws.push(() => cv.replaceChildren(measureDiffChart(data.validation, chartWidth(cv))));
  }

  // ---- sensitivity
  if (data.sensitivity.length && !only) {
    h2(
      'Citlivost: platí závěr i při jiných předpokladech?',
      'Dokud žádný bod nepřekročí nulu, závěr na předpokladu nezávisí.',
      'citlivost',
      'Citlivost',
      `<p>Rozdíl průměrné doby průjezdu ${esc(other ?? '')} − ${esc(base ?? '')} [min], když se jeden předpoklad nastaví nízko (●) nebo vysoko (■) a ostatní zůstanou výchozí. Nejdelší pruhy ukazují, co je nejvíc potřeba změřit.</p>`,
    );
    const c5 = el('div', 'chart');
    main.append(
      figCell(
        '',
        el(
          'div',
          'legend',
          `<span class="key"><b class="sym" style="color:#86b6ef">●</b>nízká hodnota</span><span class="key"><b class="sym" style="color:#184f95;text-shadow:0 0 1px #fff">■</b>vysoká hodnota</span><span class="key"><i class="dash-amber"></i>výchozí případ</span>`,
        ),
        c5,
        chartTools({
          name: () => `${meta.name}_citlivost`,
          chart: () => c5.firstElementChild,
          rows: () => ({
            head: ['předpoklad', 'úroveň', 'hodnota', 'rozdíl [min]', 'IS dolní', 'IS horní', 'n'],
            rows: data.sensitivity
              .filter((r) => r.metric === 'mean_travel_time_s')
              .map((r) => [
                r.label,
                r.level,
                r.value,
                r.diff === null ? '' : r.diff / 60,
                r.diff_low === null ? '' : r.diff_low / 60,
                r.diff_high === null ? '' : r.diff_high / 60,
                r.n,
              ]),
          }),
        }),
      ),
    );
    draws.push(() =>
      c5.replaceChildren(
        tornadoChart(data.sensitivity, 'mean_travel_time_s', 1 / 60, 'min', chartWidth(c5)),
      ),
    );
  }

  // ---- how many runs are enough
  if (data.runs.length) {
    h2(
      'Kolik běhů stačí',
      `Stačí, když 95% IS zůstane ve žlutém pásu ±${TARGET_REL * 100} % průměru.`,
      'behy-pocet',
      'Počet běhů',
      `<p>Simulace rána je ukončená simulace: každý běh je nezávislá replikace s vlastním seedem, náběh se do výsledků nepočítá a scénáře dostávají <b>stejné seedy</b> (společná náhodná čísla), takže rozdíl se počítá párově. Počet běhů se volí podle požadované přesnosti: polovina 95% IS nejvýš ±${TARGET_REL * 100} % průměru (FHWA Traffic Analysis Toolbox III, příl. B; Hoad, Robinson a Davies 2010). Graf ukazuje průměr s IS po 2, 3, … bězích.</p>`,
    );
    const selC = metricSelect(
      data,
      [
        'mean_travel_time_s',
        'travel_time_p95_s',
        'max_queue_length_m',
        'max_entry_queue_veh',
        'bus_travel_time_s',
      ].filter((k) => data.summary.some((x) => x.metric === k && x.mean !== null)),
      'mean_travel_time_s',
    );
    const cc = el('div', 'chart');
    const controlsC = el('div', 'chart-controls');
    controlsC.append(
      selC,
      chartTools({
        name: () => `${meta.name}_ustaleni_${selC.value}`,
        chart: () => cc.firstElementChild,
      }),
    );
    main.append(figCell('', controlsC, cc));
    const drawC = () => {
      cc.replaceChildren(convergenceChart(data, selC.value, chartWidth(cc)));
    };
    selC.onchange = drawC;
    draws.push(drawC);
  }

  // ---- paired runs
  h2(
    'Párové běhy',
    'Platí změna v každém běhu, nebo jen v průměru?',
    'behy',
    'Běhy',
    '<p>Vlevo každý seed jako čára od základu k druhému scénáři, vpravo rozložení hodnot (svislá čárka = průměr, úsečka = 95% IS).</p>',
  );
  const runKeys = Object.keys(data.metrics).filter((k) =>
    data.summary.some((s) => s.metric === k && s.mean !== null),
  );
  const sel = metricSelect(data, runKeys, 'mean_travel_time_s');
  const c4 = el('div', 'chart');
  const cs = el('div', 'chart');
  const note = el('p', 'muted slope-note');
  const slope = !only && base && ids.length > 1;
  const controls4 = el('div', 'chart-controls');
  controls4.append(
    sel,
    chartTools({
      name: () => `${meta.name}_behy_${sel.value}`,
      chart: () => c4.firstElementChild,
      rows: () => {
        const { points, diff } = spreadData(data, sel.value, show);
        return {
          head: [diff ? 'rozdíl' : 'scénář', 'seed', sel.value],
          rows: points.map((r) => [r.row, r.seed, r.v]),
        };
      },
    }),
  );
  const pair = el('div', 'pair');
  if (slope) {
    const left = el('div', 'pair-cell');
    left.append(el('h3', 'fig-title', 'Každý seed: základ → druhý scénář'), note, cs);
    pair.append(left);
  }
  const right = el('div', 'pair-cell');
  right.append(
    el('h3', 'fig-title', show === 'diff' ? 'Rozdíly po seedech' : 'Rozložení hodnot'),
    c4,
  );
  pair.append(right);
  main.append(figCell('', controls4, pair));
  const drawRuns = () => {
    c4.replaceChildren(distributionChart(data, sel.value, chartWidth(c4), show));
    if (slope) {
      cs.replaceChildren(slopeChart(data, sel.value, chartWidth(cs)));
      note.textContent = pairedCount(data, sel.value) ?? '';
    }
  };
  sel.onchange = drawRuns;
  draws.push(drawRuns);

  // ---- all metrics
  h2('Data', '', 'metriky', 'Data');
  const details = el('details', 'more data-table');
  details.append(
    el('summary', '', 'Tabulka všech ukazatelů a CSV'),
    el(
      'p',
      'fig-cap',
      `Průměr a 95% IS${base && data.paired.length ? `; rozdíl párově proti ${esc(base)}, barevně jen průkazný` : ''}.`,
    ),
    ...metricsTable(data, show),
  );
  main.append(figCell('', details));

  finish(main, nav, draws);
}

/** CSV button alone (tables). */
function csvOnly(name: string, head: string[], rows: unknown[][]): HTMLElement {
  const t = chartTools({ name: () => name, chart: () => null, rows: () => ({ head, rows }) });
  t.querySelectorAll('.tool').forEach((b) => {
    if (b.textContent === 'PNG' || b.textContent === 'SVG') b.remove();
  });
  return t;
}

/** Table of every metric: one scenario, all of them, or only the difference. */
function metricsTable(data: ExperimentData, show: Show): HTMLElement[] {
  const meta = data.meta;
  const only = typeof show === 'object' ? show.scenario : null;
  const scen = Object.keys(data.profiles).filter((x) =>
    show === 'diff' ? false : !only || x === only,
  );
  const others =
    meta.baseline && (show === 'all' || show === 'diff')
      ? Object.keys(data.profiles).filter(
          (s) => s !== meta.baseline && data.paired.some((p) => p.other === s),
        )
      : [];
  const csvHead = [
    'metrika',
    'jednotka',
    ...scen.flatMap((s) => [s, `${s} IS dolní`, `${s} IS horní`]),
    ...others.flatMap((o) => [`${o} − ${meta.baseline}`, 'IS dolní', 'IS horní']),
  ];
  const csvRows: unknown[][] = [];
  const tbl = el('table', 'grid');
  tbl.innerHTML = `<thead><tr><th>ukazatel</th>${scen.map((s) => `<th>${esc(scenarioLabel(s))}</th>`).join('')}${others.map((o) => `<th>${o} − ${meta.baseline} <span class="muted">(${esc(diffLabel(o, meta.baseline))})</span></th>`).join('')}</tr></thead><tbody>${Object.entries(
    data.metrics,
  )
    .filter(([key]) => data.summary.some((s) => s.metric === key))
    .map(([key, info]) => {
      const k = info.scale;
      const csv: unknown[] = [info.label, info.unit];
      const cells = scen.map((s) => {
        const r = data.summary.find((x) => x.variant === s && x.metric === key);
        if (!r || r.mean === null) {
          csv.push('', '', '');
          return '<td class="muted">–</td>';
        }
        csv.push(r.mean * k, (r.ci_low ?? r.mean) * k, (r.ci_high ?? r.mean) * k);
        return `<td>${fmt(r.mean * k)} <span class="muted">[${fmt((r.ci_low ?? r.mean) * k)}; ${fmt((r.ci_high ?? r.mean) * k)}]</span></td>`;
      });
      const diffs = others.map((o) => {
        const p = data.paired.find((x) => x.metric === key && x.other === o);
        if (!p || p.diff === null) {
          csv.push('', '', '');
          return '<td class="muted">–</td>';
        }
        const d = p.diff * k;
        csv.push(d, (p.diff_low ?? p.diff) * k, (p.diff_high ?? p.diff) * k);
        const sig = p.diff_low !== null && p.diff_high !== null && p.diff_low * p.diff_high > 0;
        const better = info.lower_better ? d < 0 : d > 0;
        return `<td class="${sig ? (better ? 'better' : 'worse') : ''}">${d > 0 ? '+' : ''}${fmt(d)} <span class="muted">[${fmt((p.diff_low ?? p.diff) * k)}; ${fmt((p.diff_high ?? p.diff) * k)}]</span></td>`;
      });
      csvRows.push(csv);
      return `<tr><td>${info.label} <span class="muted">${info.unit}</span></td>${cells.join('')}${diffs.join('')}</tr>`;
    })
    .join('')}</tbody>`;
  const wrap = el('div', 'table-wrap');
  wrap.append(tbl);
  return [wrap, csvOnly(`${meta.name}_ukazatele`, csvHead, csvRows)];
}

/** Execution counters in document order (cells added asynchronously are renumbered). */
function renumber(main: HTMLElement): void {
  let n = 0;
  main.querySelectorAll('.cell.code').forEach((c) => {
    n++;
    const gi = c.querySelector('.gutter.in');
    const go = c.querySelector('.gutter.out');
    if (gi) gi.innerHTML = `In&nbsp;[${n}]:`;
    if (go) go.innerHTML = `Out[${n}]:`;
  });
}

/** Contents in the toolbar, first draw, redraw on resize. */
function finish(main: HTMLElement, nav: HTMLElement, draws: (() => void)[]): void {
  for (const sec of main.querySelectorAll<HTMLElement>('[data-nav]')) {
    const a = el('a', '', esc(sec.dataset.nav ?? ''));
    a.href = `#${sec.id}`;
    a.onclick = (e) => {
      e.preventDefault();
      sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };
    nav.append(a);
  }
  const draw = () => draws.forEach((d) => d());
  draw();
  relayout = draw;
  let t: number | undefined;
  let lastW = window.innerWidth;
  window.onresize = () => {
    if (window.innerWidth === lastW) return;
    lastW = window.innerWidth;
    clearTimeout(t);
    t = window.setTimeout(draw, 150);
  };
}

// ------------------------------------------------------------------ experiment list + runner

let index: ExperimentIndexEntry[] = [];

const KIND_LABEL: Record<string, string> = {
  compare: 'porovnání',
  validation: 'srovnání s měřením',
  sensitivity: 'citlivost',
  sweep: 'bod zlomu',
};

const OFFLINE =
  'Data se nepodařilo načíst – nejspíš neběží server přehrávače. Spusť ve složce viewer3d <code>npm run dev</code> a stránku obnov.';

/** Error text for the page: connection problems get a hint how to start the server. */
function problem(e: unknown): string {
  return e instanceof TypeError ? OFFLINE : `Chyba: ${esc(String(e))}`;
}

async function select(name: string): Promise<void> {
  try {
    await show(name);
  } catch (e) {
    $('#content').innerHTML = `<p class="lead error">${problem(e)}</p>`;
  }
}

async function show(name: string): Promise<void> {
  const e = index.find((x) => x.name === name);
  if (!e) return;
  document
    .querySelectorAll('.exp-list button')
    .forEach((b) => b.classList.toggle('active', (b as HTMLElement).dataset.name === name));
  history.replaceState(null, '', `?exp=${encodeURIComponent(name)}`);
  const content = $('#content');
  // keep the previous render (dimmed) instead of a blank flash
  content.classList.add('loading');
  if (!content.childElementCount) content.innerHTML = '<p class="lead">Načítám…</p>';
  try {
    render(await getJson<ExperimentData>(BASE + e.file));
  } finally {
    content.classList.remove('loading');
  }
}

function renderList(): void {
  const list = $('.exp-list');
  list.innerHTML = '';
  for (const e of index) {
    const b = el(
      'button',
      '',
      `<span class="kind">${KIND_LABEL[e.kind] ?? esc(e.kind)}</span>${esc(e.title)}<span class="sub">${runsLabel(e.runs)} · ${new Date(e.created_utc).toLocaleDateString('cs-CZ')}</span>`,
    );
    b.type = 'button';
    b.dataset.name = e.name;
    b.onclick = () => void select(e.name);
    list.append(b);
  }
}

async function loadIndex(): Promise<void> {
  try {
    index = (await getJson<{ experiments: ExperimentIndexEntry[] }>(BASE + 'index.json'))
      .experiments;
  } catch {
    index = [];
  }
  renderList();
}

interface Job {
  id: string;
  state: 'running' | 'done' | 'failed';
  progress: string;
  log: string;
  name?: string;
}

interface RunnerApi {
  fill: (cfg: ExperimentConfig) => void;
  refreshPresets: (selectId?: string) => Promise<void>;
}

let runner: RunnerApi | null = null;

const optionLabel = (v: PresetValue): string => (v === null ? 'z dat / profilu' : String(v));
const DRAFT_KEY = 'i43.compare.runnerDraft';

/** Value input for one parameter (number, bool or select), calling `onValue` on change. */
function paramInput(
  p: SimParam,
  value: PresetValue,
  onValue: (v: PresetValue) => void,
): HTMLElement {
  if (p.kind === 'bool') {
    const s = el('select');
    s.innerHTML = '<option value="true">ano</option><option value="false">ne</option>';
    s.value = String(value === true);
    s.onchange = () => onValue(s.value === 'true');
    return s;
  }
  if (p.kind === 'select') {
    const s = el('select');
    (p.options ?? []).forEach((o, i) => {
      const opt = el('option');
      opt.value = String(i);
      opt.textContent = optionLabel(o);
      s.append(opt);
    });
    const idx = (p.options ?? []).findIndex((o) => o === value);
    s.value = String(Math.max(0, idx));
    s.onchange = () => onValue((p.options ?? [])[Number(s.value)] ?? null);
    return s;
  }
  const i = el('input');
  i.type = 'number';
  if (p.min !== undefined) i.min = String(p.min);
  if (p.max !== undefined) i.max = String(p.max);
  if (p.step !== undefined) i.step = String(p.step);
  i.value = value === null ? '' : String(value);
  if (p.nullable) i.placeholder = 'z dat';
  i.oninput = () => {
    if (i.value === '' && p.nullable) return onValue(null);
    const n = Number(i.value);
    const bad =
      !Number.isFinite(n) ||
      (p.min !== undefined && n < p.min) ||
      (p.max !== undefined && n > p.max);
    i.classList.toggle('invalid', bad);
    i.title = bad ? `rozsah ${p.min}–${p.max}` : '';
    if (!bad) onValue(n);
  };
  return i;
}

async function setupRunner(): Promise<void> {
  const box = $('#runner');
  let catalog: SimCatalog | null = null;
  try {
    const res = await fetch('./api/scenarios');
    if (res.ok && (res.headers.get('Content-Type') ?? '').includes('json'))
      catalog = (await res.json()) as SimCatalog;
  } catch {
    catalog = null;
  }
  if (!catalog) {
    box.innerHTML =
      '<p class="muted">Nové experimenty jde spouštět v <code>npm run dev</code>, nebo příkazem <code>uv run i43 compare -s S0 -s S9 -n 10</code> a <code>uv run i43 report build</code>. Uloženou konfiguraci spustíš <code>uv run i43 preset run &lt;název&gt;</code>.</p>';
    return;
  }
  const cat = catalog;
  const single = cat.scenarios.filter((s) => s.variants.length === 1);
  const singleIds = new Set(single.map((s) => s.id));

  const state: ExperimentConfig = { kind: 'compare', scenarios: ['S0', 'S9'], runs: 10, set: {} };
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? 'null') as ExperimentConfig | null;
    if (d && Array.isArray(d.scenarios)) Object.assign(state, d);
  } catch {
    /* no draft */
  }
  // the list offers only the newest PRESETS_SHOWN; ids of all of them guard overwriting
  let presets: Preset[] = [];
  let presetIds = new Set<string>();
  let presetTotal = 0;
  let selected = '';

  box.innerHTML = `
    <h3>Nový experiment</h3>
    <div class="presets">
      <label class="stack">uložené konfigurace
        <select class="preset-pick"></select></label>
      <div class="row">
        <button type="button" class="btn small imp">Importovat JSON…</button>
        <button type="button" class="btn small del" disabled>Smazat</button>
      </div>
      <p class="preset-msg muted" role="status"></p>
    </div>
    <div class="form"></div>
    <button class="btn primary run" type="button">▶ Spustit</button>
    <div class="save">
      <label class="stack">uložit jako
        <input class="pname" maxlength="80" placeholder="název konfigurace"></label>
      <div class="row">
        <button type="button" class="btn small sv">Uložit</button>
        <button type="button" class="btn small ex">Export JSON</button>
      </div>
    </div>
    <div class="job"></div>`;
  const pick = box.querySelector('.preset-pick') as HTMLSelectElement;
  const del = box.querySelector('.del') as HTMLButtonElement;
  const pmsg = box.querySelector('.preset-msg') as HTMLElement;
  const form = box.querySelector('.form') as HTMLElement;
  const pname = box.querySelector('.pname') as HTMLInputElement;
  const jobEl = box.querySelector('.job') as HTMLElement;

  const saveDraft = () => {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(state));
    } catch {
      /* storage blocked */
    }
  };
  const current = (name: string) => makePreset(name, { experiment: structuredClone(state) });

  const renderForm = () => {
    saveDraft();
    form.innerHTML = '';
    const kind = el('select');
    kind.innerHTML = `
      <option value="compare">porovnání scénářů</option>
      <option value="validation">srovnání s měřením (Londin 2022)</option>
      <option value="sensitivity">citlivost na předpoklady</option>
      <option value="sweep">bod zlomu podle intenzity</option>`;
    kind.value = state.kind;
    kind.onchange = () => {
      state.kind = kind.value as ExperimentKind;
      state.runs = state.kind === 'sensitivity' || state.kind === 'sweep' ? 5 : 10;
      renderForm();
    };
    const lk = el('label', 'stack', 'druh');
    lk.append(kind);
    form.append(lk);

    const need =
      state.kind === 'validation'
        ? 'scénář (použije se první)'
        : state.kind === 'sensitivity'
          ? 'základ a porovnávaný (první dva)'
          : state.kind === 'sweep'
            ? 'scénáře se stálou intenzitou 600–1 800 voz/h (první = základ)'
            : 'scénáře (první = základ)';
    const fs = el('fieldset', 'scen');
    fs.append(el('legend', '', need));
    for (const s of single) {
      const l = el('label');
      const i = el('input');
      i.type = 'checkbox';
      i.value = s.id;
      i.checked = state.scenarios.includes(s.id);
      i.onchange = () => {
        state.scenarios = i.checked
          ? [...state.scenarios.filter((x) => x !== s.id), s.id]
          : state.scenarios.filter((x) => x !== s.id);
        renderForm();
      };
      l.append(i, document.createTextNode(` ${s.id} – ${s.name}`));
      fs.append(l);
    }
    const order = el(
      'p',
      'muted order',
      state.scenarios.length
        ? `pořadí: <b>${state.scenarios.map(esc).join(' × ')}</b>`
        : 'není vybraný žádný scénář',
    );
    fs.append(order);
    form.append(fs);

    const lr = el('label', 'inline', 'běhů na scénář ');
    const runs = el('input');
    runs.type = 'number';
    runs.min = '2';
    runs.max = '30';
    runs.value = String(state.runs);
    runs.oninput = () => {
      const n = Number(runs.value);
      if (Number.isInteger(n) && n >= 2 && n <= 30) {
        state.runs = n;
        updateCmd();
        saveDraft();
      }
    };
    lr.append(runs);
    form.append(lr);

    // parameter changes for all scenarios
    const ps = el('fieldset', 'sets');
    ps.append(el('legend', '', 'změny parametrů (pro všechny scénáře)'));
    const keys = Object.keys(state.set);
    if (!keys.length) ps.append(el('p', 'muted', 'žádné – výchozí hodnoty scénářů'));
    for (const key of keys) {
      const p = cat.params.find((x) => x.key === key);
      const row = el('div', 'set-row');
      row.append(el('span', 'set-label', esc(p?.label ?? key)));
      if (p) {
        row.append(
          paramInput(p, state.set[key], (v) => {
            state.set[key] = v;
            updateCmd();
            saveDraft();
          }),
        );
      } else {
        row.append(el('span', 'error', `${esc(String(state.set[key]))} (neznámý parametr)`));
      }
      row.append(
        button(
          '×',
          () => {
            delete state.set[key];
            renderForm();
          },
          'x',
          `Odebrat ${p?.label ?? key}`,
        ),
      );
      ps.append(row);
    }
    const add = el('select', 'add');
    add.setAttribute('aria-label', 'Přidat změnu parametru');
    add.innerHTML =
      '<option value="">+ přidat parametr…</option>' +
      cat.params
        .filter((p) => !(p.key in state.set))
        .map((p) => `<option value="${esc(p.key)}">${esc(p.label)}</option>`)
        .join('');
    add.onchange = () => {
      const p = cat.params.find((x) => x.key === add.value);
      if (!p) return;
      const first = cat.scenarios.find((s) => s.id === state.scenarios[0]) ?? single[0];
      let v: PresetValue = first?.variants[0]?.params[p.key] ?? null;
      if (v === null && p.kind === 'number' && !p.nullable) v = p.min ?? 0;
      if (p.kind === 'bool' && typeof v !== 'boolean') v = true;
      state.set[p.key] = v;
      renderForm();
    };
    ps.append(add);
    form.append(ps);
    form.append(el('code', 'cmd'));
    updateCmd();
  };

  const updateCmd = () => {
    const c = form.querySelector('.cmd');
    if (c) c.textContent = presetCommand(current('x'));
  };

  const fill = (cfg: ExperimentConfig, note = '') => {
    setSidebar(true); // the form lives in the sidebar
    state.kind = cfg.kind;
    state.scenarios = cfg.scenarios.filter((s) => singleIds.has(s));
    state.runs = Math.min(30, Math.max(2, cfg.runs));
    state.set = { ...cfg.set };
    renderForm();
    box.scrollIntoView({ behavior: 'smooth', block: 'start' });
    box.classList.remove('flash');
    void box.offsetWidth;
    box.classList.add('flash');
    const dropped = cfg.scenarios.filter((s) => !singleIds.has(s));
    flash(
      pmsg,
      dropped.length
        ? `${note}Vynecháno (víc variant / neznámé): ${dropped.join(', ')}`
        : note || 'Konfigurace načtena do formuláře.',
      dropped.length > 0,
    );
  };

  const refreshPresets = async (selectId?: string) => {
    try {
      const all = await store.list('experiment');
      presets = all.slice(0, PRESETS_SHOWN);
      presetIds = new Set(all.map((p) => p.id));
      presetTotal = all.length;
    } catch {
      presets = [];
      presetTotal = 0;
    }
    if (selectId !== undefined) selected = selectId;
    pick.innerHTML =
      `<option value="">${presets.length ? (presetTotal > PRESETS_SHOWN ? `— ${PRESETS_SHOWN} poslední z ${presetTotal} —` : '— vyber —') : '(zatím žádné)'}</option>` +
      presets
        .map(
          (p) =>
            `<option value="${esc(p.id)}" title="${esc(presetSummary(p))}">${esc(p.name)}</option>`,
        )
        .join('');
    pick.value = presets.some((p) => p.id === selected) ? selected : '';
    del.disabled = !pick.value;
  };

  pick.onchange = () => {
    selected = pick.value;
    del.disabled = !selected;
    const p = presets.find((x) => x.id === selected);
    if (p && p.target === 'experiment') {
      pname.value = p.name;
      fill(p.experiment, `Načteno „${p.name}“. `);
    }
  };
  del.onclick = async () => {
    const p = presets.find((x) => x.id === selected);
    if (!p || !confirm(`Smazat konfiguraci „${p.name}“?`)) return;
    try {
      await store.remove(p.id);
      flash(pmsg, `Smazáno „${p.name}“.`);
      await refreshPresets('');
    } catch (e) {
      flash(pmsg, `Smazat nejde: ${String(e)}`, true);
    }
  };
  (box.querySelector('.imp') as HTMLButtonElement).onclick = async () => {
    const { presets: got, errors } = await importPresetFiles();
    const saved: Preset[] = [];
    for (const p of got) {
      try {
        saved.push(await store.save(p));
      } catch (e) {
        errors.push(`${p.name}: ${String(e)}`);
      }
    }
    const exp = saved.find((p) => p.target === 'experiment');
    const runs = saved.filter((p) => p.target === 'run').length;
    await refreshPresets(exp?.id);
    if (exp && exp.target === 'experiment') {
      pname.value = exp.name;
      fill(exp.experiment, `Importováno „${exp.name}“. `);
    }
    const parts = [
      saved.length ? `Uloženo ${saved.length} (${store.where}).` : '',
      runs ? `${runs} konfigurace běhu najdeš v 3D přehrávači (panel Simulace).` : '',
      errors.length ? `Chyby: ${errors.join('; ')}` : '',
    ].filter(Boolean);
    if (parts.length) flash(pmsg, parts.join(' '), errors.length > 0);
  };
  (box.querySelector('.sv') as HTMLButtonElement).onclick = async () => {
    const name = pname.value.trim();
    if (!name) {
      pname.focus();
      flash(pmsg, 'Zadej název konfigurace.', true);
      return;
    }
    const id = presetId(name);
    if (presetIds.has(id) && !confirm(`Konfigurace „${name}“ už existuje. Přepsat?`)) return;
    try {
      const p = await store.save(current(name));
      await refreshPresets(p.id);
      flash(
        pmsg,
        `Uloženo „${p.name}“ (${store.where}${store.where.startsWith('config') ? `${p.id}.json` : ''}).`,
      );
    } catch (e) {
      flash(pmsg, `Uložit nejde: ${String(e)}`, true);
    }
  };
  (box.querySelector('.ex') as HTMLButtonElement).onclick = () =>
    exportPreset(current(pname.value.trim() || `${state.kind} ${state.scenarios.join(' ')}`));

  (box.querySelector('.run') as HTMLButtonElement).onclick = () =>
    void launch(structuredClone(state), jobEl);

  renderForm();
  await refreshPresets();
  runner = { fill: (cfg) => fill(cfg), refreshPresets };
}

/** Sidebar (experiments + new experiment): collapsed on every load, ☰ toggles it. */
function setSidebar(open: boolean): void {
  document.querySelector('.layout')?.classList.toggle('side-collapsed', !open);
  document.querySelector('.side-toggle')?.setAttribute('aria-expanded', String(open));
  relayout(); // charts measure their container: redraw for the new width
}

/** Redraws the charts of the shown notebook (set by `finish`). */
let relayout: () => void = () => {};

function setupSidebar(): void {
  const btn = document.querySelector<HTMLButtonElement>('.side-toggle');
  if (btn)
    btn.onclick = () =>
      setSidebar(document.querySelector('.layout')?.classList.contains('side-collapsed') ?? true);
}

async function init(): Promise<void> {
  setupSidebar();
  await loadIndex();
  void setupRunner();
  const wanted = new URLSearchParams(location.search).get('exp');
  const first =
    index.find((e) => e.name === wanted) ?? index.find((e) => e.kind === 'compare') ?? index[0];
  if (first) await select(first.name);
  else
    $('#content').innerHTML =
      '<p class="lead">Zatím tu nejsou žádné experimenty. Spusť porovnání vlevo nebo příkazem <code>uv run i43 compare -s S0 -s S9 -n 10</code>.</p>';
  (window as unknown as { __cmp: { ready: boolean } }).__cmp = { ready: true };
}

void init();
