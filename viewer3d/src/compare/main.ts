import '@fontsource-variable/overpass';
import './compare.css';
import {
  clockLabel,
  distributionChart,
  fmt,
  profileChart,
  scenarioColor,
  tornadoChart,
} from './charts';
import type { ExperimentData, ExperimentIndexEntry, PairedRow } from './types';

/**
 * Comparison page: experiments from public/experiments (built by `i43 report build`).
 * Sections: headline numbers, course of the morning (+ observed reference), validation,
 * congestion, spread of the runs, sensitivity (tornado), full table, links to the 3D viewer.
 * In `npm run dev` new experiments can be started here (dev-server jobs → `uv run i43 …`).
 */

const BASE = './experiments/';
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;

const KEY_METRICS = [
  'mean_travel_time_s',
  'max_queue_length_m',
  'max_entry_queue_veh',
  'bus_travel_time_s',
  'queue_zone_mean_m.spojeni',
  'throughput_vph',
];

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

function el(tag: string, cls?: string, html?: string): HTMLElement {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
}

function section(title: string, lead: string): { root: HTMLElement; body: HTMLElement } {
  const root = el('section', 'card');
  root.append(el('h2', '', title));
  if (lead) root.append(el('p', 'lead', lead));
  const body = el('div', 'body');
  root.append(body);
  return { root, body };
}

const chartWidth = (node: HTMLElement) => Math.max(320, Math.min(1100, node.clientWidth - 8));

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

// ------------------------------------------------------------------ rendering

function headline(data: ExperimentData): HTMLElement | null {
  const base = data.meta.baseline;
  const wrap = el('div', 'kpis');
  if (base && data.paired.length) {
    const other = data.paired[0].other;
    for (const key of KEY_METRICS) {
      const r = data.paired.find((p) => p.metric === key && p.other === other) as
        PairedRow | undefined;
      const info = data.metrics[key];
      if (!r || !info || r.base === null || r.other_value === null) continue;
      const k = info.scale;
      const d = (r.diff ?? 0) * k;
      const better = info.lower_better ? d < 0 : d > 0;
      const sig = r.diff_low !== null && r.diff_high !== null && r.diff_low * r.diff_high > 0;
      const tile = el('div', 'kpi');
      tile.innerHTML = `
        <div class="kpi-label">${info.label}</div>
        <div class="kpi-values">
          <span class="v" style="--c:${scenarioColor(base)}"><small>${base}</small>${fmt(r.base * k)}</span>
          <span class="arrow" aria-hidden="true">›</span>
          <span class="v" style="--c:${scenarioColor(other)}"><small>${other}</small>${fmt(r.other_value * k)}</span>
          <span class="unit">${info.unit}</span>
        </div>
        <div class="kpi-diff ${sig ? (better ? 'better' : 'worse') : 'same'}">
          ${sig ? (better ? 'lepší' : 'horší') : 'bez průkazného rozdílu'}: ${d > 0 ? '+' : ''}${fmt(d)} ${info.unit}
          <span class="ci">95% IS [${fmt((r.diff_low ?? 0) * k)}; ${fmt((r.diff_high ?? 0) * k)}]</span>
        </div>`;
      wrap.append(tile);
    }
    return wrap;
  }
  const st = data.validation_stats[0];
  if (!st) return null;
  const tiles: [string, string, string][] = [
    [
      'Začátek kolony (zdržení ≥ 2 min)',
      `${st.onset_model || '–'}`,
      `Londin ${st.onset_ref || '–'}`,
    ],
    [
      'Vrchol',
      `${st.peak_model} · ${fmt(st.peak_model_min)} min`,
      `Londin ${st.peak_ref} · ${fmt(st.peak_ref_min)} min`,
    ],
    ['Konec kolony', `${st.end_model || '–'}`, `Londin ${st.end_ref || '–'}`],
    [
      'Průměrná odchylka',
      `${(st.bias_min ?? 0) > 0 ? '+' : ''}${fmt(st.bias_min)} min`,
      `RMSE ${fmt(st.rmse_min)} min, korelace ${fmt(st.corr, 2)}`,
    ],
  ];
  for (const [label, value, sub] of tiles) {
    const t = el('div', 'kpi');
    t.innerHTML = `<div class="kpi-label">${label}</div><div class="kpi-big">${value}</div><div class="kpi-sub">${sub}</div>`;
    wrap.append(t);
  }
  return wrap;
}

function legend(data: ExperimentData, withRef: boolean): HTMLElement {
  const lg = el('div', 'legend');
  for (const sc of Object.keys(data.profiles)) {
    const meta = data.meta.scenarios.find((s) => s.id === sc);
    lg.append(
      el(
        'span',
        'key',
        `<i style="background:${scenarioColor(sc)}"></i>${sc}${meta ? ` – ${meta.name}` : ''}`,
      ),
    );
  }
  if (withRef)
    lg.append(
      el('span', 'key', '<i class="ref"></i>Londin 2022: pondělí ráno, Google Maps (pozorování)'),
    );
  lg.append(el('span', 'key muted', 'pásmo = 95% interval spolehlivosti průměru'));
  return lg;
}

function render(data: ExperimentData): void {
  const main = $('#content');
  main.innerHTML = '';
  const meta = data.meta;
  const head = el('div', 'exp-head');
  const sets = meta.scenarios.flatMap((s) => s.sets);
  head.innerHTML = `
    <h1>${meta.title}</h1>
    <p class="meta">${meta.runs_per_scenario} běhů na scénář se stejnými seedy, spočteno ${new Date(meta.created_utc).toLocaleString('cs-CZ')}${meta.commit ? `, verze ${meta.commit}` : ''}${sets.length ? `. Změněné parametry: ${[...new Set(sets)].join(', ')}` : ''}</p>`;
  main.append(head);
  const kpis = headline(data);
  if (kpis) main.append(kpis);

  const seed = meta.seeds[0] ?? 43;
  const status = el('p', 'status');
  const links = el('div', 'open3d');
  const pick = (clock: string) => {
    links.innerHTML = `<span>Otevřít ${clock} ve 3D přehrávači:</span>`;
    for (const sc of Object.keys(data.profiles)) {
      const b = el('button', 'btn', `${sc} (seed ${seed})`) as HTMLButtonElement;
      b.style.setProperty('--c', scenarioColor(sc));
      b.onclick = () => void open3d(sc, seed, clock, status);
      links.append(b);
    }
  };

  // course of the morning (delay) + observed reference
  const p1 = section(
    'Průběh rána: zdržení podle času příjezdu',
    'O kolik déle než při volné silnici trvá cesta autu, které k Lažanům přijede v daný čas (vč. čekání v koloně před nimi). Přerušovaná čára je pozorované pondělní zdržení (Londin 2022) – jeho úsek je delší a počítá jinak, proto porovnáváme hlavně kdy kolona začíná, vrcholí a končí. Klikni do grafu a otevři daný čas ve 3D.',
  );
  main.append(p1.root);
  p1.body.append(legend(data, data.reference.length > 0));
  const c1 = el('div', 'chart');
  p1.body.append(c1, links, status);

  // validation table
  if (data.validation.length) {
    const p2 = section(
      `Ověření: ${meta.baseline ?? meta.scenarios[0]?.id} × pozorování`,
      'Model (průměr a 95% IS) a pozorované zdržení po 10 minutách. Kladný rozdíl = model kolonu přeceňuje.',
    );
    const t = el('table', 'grid');
    t.innerHTML = `<thead><tr><th>čas</th><th>model [min]</th><th>95% IS</th><th>Londin [min]</th><th>rozdíl</th><th></th></tr></thead><tbody>${data.validation
      .map((r) => {
        const d = r.diff_min ?? 0;
        const w = Math.min(100, Math.abs(d) * 6);
        return `<tr><td>${r.clock}</td><td>${fmt(r.model_min)}</td><td class="muted">${fmt(r.model_low)} – ${fmt(r.model_high)}</td><td>${fmt(r.ref_min)}</td><td>${d > 0 ? '+' : ''}${fmt(d)}</td><td class="barcell"><span class="${d > 0 ? 'pos' : 'neg'}" style="width:${w}px"></span></td></tr>`;
      })
      .join('')}</tbody>`;
    p2.body.append(t);
    main.append(p2.root);
  }

  // congestion length
  const p3 = section(
    'Délka kolony během rána',
    'Kolona na modelovaném úseku plus odhad délky kolony před Lažany (auta čekající na vjezd × 7,5 m).',
  );
  const c3 = el('div', 'chart');
  p3.body.append(legend(data, false), c3);
  main.append(p3.root);

  // sensitivity
  let c5: HTMLElement | null = null;
  if (data.sensitivity.length) {
    const p5 = section(
      'Citlivost: platí závěr i při jiných předpokladech?',
      `Rozdíl průměrné doby průjezdu ${meta.scenarios[1]?.id ?? ''} − ${meta.baseline ?? ''} [min], když se jeden předpoklad nastaví nízko (● kolečko) nebo vysoko (■ čtverec) a ostatní zůstanou výchozí. Úsečky jsou 95% IS. Dokud žádný bod nepřekročí nulu, závěr na předpokladu nezávisí; nejdelší pruhy ukazují, co je nejvíc potřeba změřit.`,
    );
    c5 = el('div', 'chart');
    p5.body.append(c5);
    main.append(p5.root);
  }

  // spread of the runs
  const p4 = section(
    'Rozptyl běhů',
    'Každý bod je jeden běh (seed), svislá čárka průměr, vodorovná úsečka jeho 95% IS.',
  );
  const select = el('select', 'metric') as HTMLSelectElement;
  for (const [key, info] of Object.entries(data.metrics)) {
    if (!data.summary.some((s) => s.metric === key && s.mean !== null)) continue;
    const o = document.createElement('option');
    o.value = key;
    o.textContent = `${info.label} [${info.unit}]`;
    select.append(o);
  }
  select.value = 'mean_travel_time_s';
  const c4 = el('div', 'chart');
  p4.body.append(select, c4);
  main.append(p4.root);

  // full table
  const p6 = section('Všechny metriky', 'Průměr a 95% interval spolehlivosti pro každý scénář.');
  const scen = Object.keys(data.profiles);
  const tbl = el('table', 'grid');
  tbl.innerHTML = `<thead><tr><th>metrika</th>${scen.map((s) => `<th>${s}</th>`).join('')}</tr></thead><tbody>${Object.entries(
    data.metrics,
  )
    .map(([key, info]) => {
      const cells = scen.map((s) => {
        const r = data.summary.find((x) => x.variant === s && x.metric === key);
        if (!r || r.mean === null) return '<td class="muted">–</td>';
        return `<td>${fmt(r.mean * info.scale)} <span class="muted">[${fmt((r.ci_low ?? r.mean) * info.scale)}; ${fmt((r.ci_high ?? r.mean) * info.scale)}]</span></td>`;
      });
      return `<tr><td>${info.label} <span class="muted">${info.unit}</span></td>${cells.join('')}</tr>`;
    })
    .join('')}</tbody>`;
  p6.body.append(tbl);
  main.append(p6.root);

  const draw = () => {
    c1.replaceChildren(profileChart(data, 'delay_s', chartWidth(c1), pick));
    c3.replaceChildren(profileChart(data, 'congested_m', chartWidth(c3), pick));
    c4.replaceChildren(distributionChart(data, select.value, chartWidth(c4)));
    if (c5)
      c5.replaceChildren(
        tornadoChart(data.sensitivity, 'mean_travel_time_s', 1 / 60, 'min', chartWidth(c5)),
      );
  };
  select.onchange = () => c4.replaceChildren(distributionChart(data, select.value, chartWidth(c4)));
  draw();
  let t: number | undefined;
  window.onresize = () => {
    clearTimeout(t);
    t = window.setTimeout(draw, 150);
  };
  pick(clockLabel(7 * 60 + 40));
}

// ------------------------------------------------------------------ experiment list + runner

let index: ExperimentIndexEntry[] = [];

const KIND_LABEL: Record<string, string> = {
  compare: 'porovnání',
  validation: 'ověření',
  sensitivity: 'citlivost',
};

const OFFLINE =
  'Data se nepodařilo načíst – nejspíš neběží server přehrávače. Spusť ve složce viewer3d <code>npm run dev</code> a stránku obnov.';

/** Error text for the page: connection problems get a hint how to start the server. */
function problem(e: unknown): string {
  return e instanceof TypeError ? OFFLINE : `Chyba: ${String(e)}`;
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
  $('#content').innerHTML = '<p class="lead">Načítám…</p>';
  render(await getJson<ExperimentData>(BASE + e.file));
}

function renderList(): void {
  const list = $('.exp-list');
  list.innerHTML = '';
  for (const e of index) {
    const b = el(
      'button',
      '',
      `<span class="kind">${KIND_LABEL[e.kind] ?? e.kind}</span>${e.title}<span class="sub">${e.runs} běhů · ${new Date(e.created_utc).toLocaleDateString('cs-CZ')}</span>`,
    );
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

async function setupRunner(): Promise<void> {
  const box = $('#runner');
  let catalog: { scenarios: { id: string; name: string; variants: unknown[] }[] } | null = null;
  try {
    const res = await fetch('./api/scenarios');
    if (res.ok && (res.headers.get('Content-Type') ?? '').includes('json'))
      catalog = await res.json();
  } catch {
    catalog = null;
  }
  if (!catalog) {
    box.innerHTML =
      '<p class="muted">Nové experimenty jde spouštět v <code>npm run dev</code>, nebo příkazem <code>uv run i43 compare -s S0 -s S9 -n 10</code> a <code>uv run i43 report build</code>.</p>';
    return;
  }
  const single = catalog.scenarios.filter((s) => s.variants.length === 1);
  box.innerHTML = `
    <h3>Nový experiment</h3>
    <label>druh <select name="kind">
      <option value="compare">porovnání scénářů</option>
      <option value="validation">ověření proti pozorování</option>
      <option value="sensitivity">citlivost S9 × S0</option>
    </select></label>
    <fieldset class="scen"><legend>scénáře (první = základ)</legend>${single
      .map(
        (s) =>
          `<label><input type="checkbox" value="${s.id}" ${['S0', 'S9'].includes(s.id) ? 'checked' : ''}> ${s.id} – ${s.name}</label>`,
      )
      .join('')}</fieldset>
    <label>běhů na scénář <input name="runs" type="number" min="2" max="30" value="10"></label>
    <button class="btn primary" type="button">Spustit</button>
    <div class="job"></div>`;
  const kind = box.querySelector('select[name=kind]') as HTMLSelectElement;
  const runs = box.querySelector('input[name=runs]') as HTMLInputElement;
  const jobEl = box.querySelector('.job') as HTMLElement;
  const scen = box.querySelector('.scen') as HTMLElement;
  kind.onchange = () => {
    scen.hidden = kind.value === 'sensitivity';
    runs.value = kind.value === 'sensitivity' ? '5' : '10';
  };
  (box.querySelector('button') as HTMLButtonElement).onclick = async () => {
    const scenarios = [...box.querySelectorAll<HTMLInputElement>('.scen input:checked')].map(
      (i) => i.value,
    );
    let res: Response;
    let j: { ok?: boolean; id?: string; error?: string };
    try {
      res = await fetch('./api/experiment', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kind: kind.value, scenarios, runs: Number(runs.value) }),
      });
      j = (await res.json()) as { ok?: boolean; id?: string; error?: string };
    } catch (e) {
      jobEl.innerHTML = `<p class="error">${problem(e)}</p>`;
      return;
    }
    if (!res.ok || !j.ok || !j.id) {
      jobEl.textContent = `Nelze spustit: ${j.error ?? res.statusText}`;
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
      jobEl.innerHTML = `<div class="progress">${job.state === 'running' ? 'počítám' : job.state === 'done' ? 'hotovo' : 'chyba'}: ${job.progress}</div>${job.state === 'failed' ? `<pre>${job.log}</pre>` : ''}`;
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
  };
}

async function init(): Promise<void> {
  await loadIndex();
  void setupRunner();
  const wanted = new URLSearchParams(location.search).get('exp');
  const first =
    index.find((e) => e.name === wanted) ?? index.find((e) => e.kind === 'compare') ?? index[0];
  if (first) await select(first.name);
  else
    $('#content').innerHTML =
      '<p class="lead">Zatím tu nejsou žádné experimenty. Spusť porovnání vpravo nebo příkazem <code>uv run i43 compare -s S0 -s S9 -n 10</code>.</p>';
  (window as unknown as { __cmp: { ready: boolean } }).__cmp = { ready: true };
}

void init();
