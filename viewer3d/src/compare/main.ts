import '@fontsource-variable/overpass';
import * as Plot from '@observablehq/plot';
import './compare.css';
import { busTripRows, timeParts } from './helpers';
import type { ExperimentData, ExperimentIndexEntry, ProfileSeries, SummaryRow } from './types';

/**
 * Přehledný tmavý srovnávací dashboard pro mikrosimulaci I/43 Lažany → Lipůvka.
 * Vždy ukotvuje porovnání S0 (výchozí semafor) vs. S9 (podchod) v prezentační
 * barevné paletě (břidlicová #7E8FA6 vs. terakotová #E05A22), se samostatnými
 * záložkami pro varianty řízení semaforu, příčiny kolon a citlivostní analýzu.
 */

const BASE = './experiments/';
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;

const INK = '#f3f4f6';
const INK_DIM = '#9ca3af';
const GRID = '#262f3d';
const TIP_STYLE = { fill: '#161b22', stroke: '#374151', color: INK };

const PLOT_STYLE = {
  background: 'transparent',
  color: INK,
  fontFamily: "'Overpass Variable', 'Overpass', system-ui, sans-serif",
  fontSize: '12px',
  overflow: 'visible',
};

/** Prezentační barevná paleta upravená pro tmavý režim: S0 = břidlicová, S9 = terakotová všude. */
const COLORS: Record<string, string> = {
  S0: '#7e8fa6',
  S9: '#e05a22',
  S12: '#2ea077',
  'S11:10': '#e59a1a',
  'S11:13': '#f59e0b',
  'S4:60': '#5ba4e5',
  'S4:90': '#60a5fa',
  S2: '#a78bfa',
  S10: '#38bdf8',
  'S3:early': '#f472b6',
};

const SHORT_NAMES: Record<string, string> = {
  S0: 'Semafor dnes (17 s / 30 s)',
  S9: 'Podchod (bez semaforu)',
  S12: 'Optimalizovaný semafor (12 s / 60 s)',
  'S11:10': 'Kratší červená (10 s / 30 s)',
  'S11:13': 'Kratší červená (13 s / 30 s)',
  'S4:60': 'Delší odstup zelených (17 s / 60 s)',
  'S4:90': 'Delší odstup zelených (17 s / 90 s)',
  S2: 'Dva pruhy až k semaforu (S2)',
  S10: 'Poctivý zip 1:1 (S10)',
  'S3:early': 'Předčasné řazení (S3)',
};

const TINY_NAMES: Record<string, string> = {
  S0: 'S0 · dnes',
  S9: 'S9 · podchod',
  S12: 'S12 · 12s/60s',
  'S11:10': 'S11 · 10s červ.',
  'S4:60': 'S4 · 60s odstup',
  S2: 'S2 · 2 pruhy',
  S10: 'S10 · zip 1:1',
  'S3:early': 'S3 · brzké řazení',
};

const colorOf = (id: string) => COLORS[id] ?? '#94a3b8';
const nameOf = (id: string) => SHORT_NAMES[id] ?? id;
const tinyOf = (id: string) => TINY_NAMES[id] ?? id;

const fmt = (x: number | null | undefined, digits = 1) =>
  x === null || x === undefined || !Number.isFinite(x)
    ? '–'
    : x.toLocaleString('cs-CZ', { maximumFractionDigits: digits, minimumFractionDigits: digits });

const fmtInt = (x: number | null | undefined) =>
  x === null || x === undefined || !Number.isFinite(x)
    ? '–'
    : Math.round(x).toLocaleString('cs-CZ');

const signedMin = (x: number) => `${x > 0 ? '+' : '−'}${fmt(Math.abs(x), 1)} min`;

const minutes = (clock: string) => {
  const [h, m] = clock.split(':').map(Number);
  return h * 60 + m;
};

const clockLabel = (min: number) =>
  `${Math.floor(min / 60)}:${String(Math.round(min % 60)).padStart(2, '0')}`;

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls?: string,
  html?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (html !== undefined) node.innerHTML = html;
  return node;
}

const esc = (s: string) =>
  s.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] ?? c,
  );

const cache = new Map<string, ExperimentData>();

async function loadExperiment(file: string): Promise<ExperimentData> {
  const hit = cache.get(file);
  if (hit) return hit;
  const res = await fetch(`${BASE}${file}`, { cache: 'no-cache' });
  if (!res.ok) throw new Error(`Nepodařilo se načíst ${file} (HTTP ${res.status})`);
  const data = (await res.json()) as ExperimentData;
  cache.set(file, data);
  return data;
}

function getSummary(data: ExperimentData, variant: string, metric: string): SummaryRow | undefined {
  return data.summary.find((r) => r.variant === variant && r.metric === metric);
}

function getPaired(data: ExperimentData, other: string, metric: string) {
  return data.paired.find((r) => r.other === other && r.metric === metric);
}

// ------------------------------------------------------------------ tabs & state

interface ViewTab {
  id: string;
  label: string;
  expName: string;
}

const WANTED_TABS: ViewTab[] = [
  { id: 'main', label: 'Semafor vs. Podchod', expName: 'compare_S0_S9' },
  { id: 'signals', label: 'Typy semaforu', expName: 'compare_semafor_opt' },
  { id: 'causes', label: 'Příčiny kolon', expName: 'compare_priciny_kolon' },
  { id: 'sensitivity', label: 'Citlivost modelu', expName: 'sensitivity_S0_S9' },
];

let availableTabs: { tab: ViewTab; entry: ExperimentIndexEntry }[] = [];
let activeTabId = 'main';
let activeData: ExperimentData | null = null;
let enabledScenarios = new Set<string>();
// Přepínače metrik v jednotlivých kartách dashboardu:
let morningMode: 'travel_s' | 'congested_m' = 'travel_s'; // profil rána: doba průjezdu vs. kolona [m]
let busMode: 'travel' | 'lost' = 'travel'; // autobusy: celková doba jízdy vs. zpoždění v koloně
let relMode: 'percentiles' | 'parts' = 'percentiles'; // spolehlivost: P50/P85/P95 vs. rozklad času

// ------------------------------------------------------------------ rendering helpers

function makeCard(
  title: string,
  explain: string,
  toggle?: { options: [string, string][]; value: string; onChange: (v: string) => void },
): { card: HTMLElement; body: HTMLElement } {
  const card = el('section', 'card');
  const head = el('div', 'card-head');
  const left = el('div');
  left.append(el('h2', 'card-title', esc(title)));
  left.append(el('p', 'card-explain', esc(explain)));
  head.append(left);
  if (toggle) {
    const seg = el('div', 'seg');
    for (const [val, lbl] of toggle.options) {
      const b = el('button', val === toggle.value ? 'active' : '', esc(lbl));
      b.type = 'button';
      b.onclick = () => {
        if (val !== toggle.value) toggle.onChange(val);
      };
      seg.append(b);
    }
    head.append(seg);
  }
  card.append(head);
  const body = el('div');
  card.append(body);
  return { card, body };
}

function legendRow(ids: string[]): HTMLElement {
  const wrap = el('div', 'legend-inline');
  for (const id of ids) {
    const item = el('span', 'legend-item');
    const sw = el('span', 'legend-swatch');
    sw.style.background = colorOf(id);
    item.append(sw, document.createTextNode(nameOf(id)));
    wrap.append(item);
  }
  return wrap;
}

function mountPlot(host: HTMLElement, fallback: number, render: (width: number) => Element): void {
  requestAnimationFrame(() => {
    const w = host.clientWidth;
    host.replaceChildren(render(w > 260 ? w : fallback));
  });
}

// ------------------------------------------------------------------ KPI row

function renderKpis(data: ExperimentData, ids: string[]): HTMLElement {
  const grid = el('div', 'kpi-grid');
  const base = data.meta.baseline ?? ids[0];
  const target = ids.includes('S9') ? 'S9' : (ids.find((x) => x !== base) ?? base);
  const compareLabel =
    target === 'S9' ? 'podchod proti semaforu' : `${tinyOf(target)} proti ${tinyOf(base)}`;

  // Horní řada 4 hlavních KPI karet (srovnání základního scénáře S0 proti cílovému S9)
  const kpiSpec = [
    {
      label: 'Průměrný průjezd auta',
      metric: 'mean_travel_time_s', // celková doba průjezdu auta vč. čekání před Lažany [s → min]
      scale: 1 / 60,
      unit: 'min',
      digits: 1,
      lowerBetter: true,
      note: `vč. čekání před Lažany · ${compareLabel}`,
    },
    {
      label: 'Průměrný průjezd autobusu',
      metric: 'bus_travel_time_s', // průměrná doba průjezdu autobusů IDS JMK vč. zastávek [s → min]
      scale: 1 / 60,
      unit: 'min',
      digits: 1,
      lowerBetter: true,
      note: 'linky IDS JMK 301, 313, 152 (vč. zastávek)',
    },
    {
      label: 'Propustnost koridoru',
      metric: 'throughput_vph', // kolik vozidel projede celým úsekem za hodinu [voz/h]
      scale: 1,
      unit: 'voz/h',
      digits: 0,
      lowerBetter: false,
      note: 'počet aut projetých úsekem za hodinu',
    },
    {
      label: 'Nejpomalejších 5 % cest (P95)',
      metric: 'travel_time_p95_s', // 95. percentil doby průjezdu – ukazatel spolehlivosti [s → min]
      scale: 1 / 60,
      unit: 'min',
      digits: 1,
      lowerBetter: true,
      note: 'spolehlivost: časová rezerva ve špičce',
    },
  ];

  for (const k of kpiSpec) {
    const a = getSummary(data, base, k.metric);
    const b = getSummary(data, target, k.metric);
    const card = el('div', 'kpi');
    card.append(el('div', 'kpi-label', esc(k.label)));
    if (a && b && a.mean !== null && b.mean !== null) {
      const va = a.mean * k.scale;
      const vb = b.mean * k.scale;
      const pct = va !== 0 ? ((vb - va) / va) * 100 : 0;
      const improved = k.lowerBetter ? vb < va : vb > va;
      const cls = Math.abs(pct) < 1 ? 'neutral' : improved ? 'good' : 'bad';
      const f = (v: number) => (k.digits === 0 ? fmtInt(v) : fmt(v, k.digits));
      const main = el('div', 'kpi-main');
      main.innerHTML =
        `<span class="kpi-value">${f(va)}</span>` +
        `<span class="kpi-arrow">→</span>` +
        `<span class="kpi-value kpi-target">${f(vb)} ${k.unit}</span>` +
        `<span class="badge ${cls}">${pct > 0 ? '+' : ''}${fmt(pct, 0)} %</span>`;
      card.append(main);
    } else if (a && a.mean !== null) {
      const va = a.mean * k.scale;
      const f = (v: number) => (k.digits === 0 ? fmtInt(v) : fmt(v, k.digits));
      card.append(el('div', 'kpi-main', `<span class="kpi-value">${f(va)} ${k.unit}</span>`));
    }
    card.append(el('div', 'kpi-note', esc(k.note)));
    grid.append(card);
  }
  return grid;
}

// ------------------------------------------------------------------ Chart 1: Cars vs Buses

function renderCarBusCard(data: ExperimentData, ids: string[]): HTMLElement {
  const { card, body } = makeCard(
    'Doba průjezdu: auta vs. autobusy',
    'Srovnává průměrný čas projetí celým úsekem (vč. čekání před Lažany) pro osobní auta a autobusy IDS JMK s 95% intervalem spolehlivosti.',
  );
  body.append(legendRow(ids));
  const host = el('div', 'chart-host');
  body.append(host);

  const rows: {
    group: string;
    scenario: string;
    label: string;
    mean: number;
    low: number;
    high: number;
  }[] = [];

  for (const id of ids) {
    const car = getSummary(data, id, 'mean_travel_time_s');
    const bus = getSummary(data, id, 'bus_travel_time_s');
    if (car && car.mean !== null) {
      rows.push({
        group: 'Auta',
        scenario: id,
        label: tinyOf(id),
        mean: car.mean / 60,
        low: (car.ci_low ?? car.mean) / 60,
        high: (car.ci_high ?? car.mean) / 60,
      });
    }
    if (bus && bus.mean !== null) {
      rows.push({
        group: 'Autobusy',
        scenario: id,
        label: tinyOf(id),
        mean: bus.mean / 60,
        low: (bus.ci_low ?? bus.mean) / 60,
        high: (bus.ci_high ?? bus.mean) / 60,
      });
    }
  }

  const maxV = Math.max(...rows.map((r) => r.high), 10);
  mountPlot(host, 560, (width) =>
    Plot.plot({
      width,
      height: Math.max(250, ids.length * 46 + 90),
      marginLeft: 118,
      marginRight: 78,
      marginTop: 18,
      marginBottom: 38,
      style: PLOT_STYLE,
      x: {
        label: 'průměrná doba průjezdu [min]',
        domain: [0, maxV * 1.2],
        grid: true,
      },
      y: { label: null, domain: ids.map(tinyOf) },
      fy: { label: null, domain: ['Auta', 'Autobusy'] },
      color: { domain: ids, range: ids.map(colorOf) },
      marks: [
        Plot.barX(rows, {
          x: 'mean',
          y: 'label',
          fy: 'group',
          fill: 'scenario',
          rx: 4,
          tip: {
            ...TIP_STYLE,
            format: {
              x: (d: number) => `${fmt(d, 1)} min`,
              y: true,
              fill: false,
              fy: true,
            },
          },
        }),
        Plot.ruleY(rows, {
          x1: 'low',
          x2: 'high',
          y: 'label',
          fy: 'group',
          stroke: INK,
          strokeWidth: 1.6,
          strokeOpacity: 0.8,
        }),
        Plot.text(rows, {
          x: 'high',
          y: 'label',
          fy: 'group',
          text: (d) => `${fmt(d.mean, 1)} min`,
          dx: 7,
          textAnchor: 'start',
          fill: INK,
          fontWeight: 600,
          fontSize: 11.5,
        }),
        Plot.ruleX([0], { stroke: GRID }),
      ],
    }),
  );
  return card;
}

// ------------------------------------------------------------------ Chart 2: Morning profile

function renderMorningCard(data: ExperimentData, ids: string[]): HTMLElement {
  const isQueue = morningMode === 'congested_m';
  const explain = isQueue
    ? 'Vývoj odhadované délky kolony (vč. aut čekajících před Lažany) během rána. Šedě je vyznačena ranní špička 6:30–8:15.'
    : 'Jak se během rána mění doba průjezdu podle času příjezdu do Lažan (s 95% pásmem spolehlivosti). Jasně ukazuje nástup i rozpouštění špičky.';

  const { card, body } = makeCard('Průběh ranní špičky (6:00–10:00)', explain, {
    options: [
      ['travel_s', 'Doba průjezdu [min]'],
      ['congested_m', 'Délka kolony [m]'],
    ],
    value: morningMode,
    onChange: (v) => {
      morningMode = v as 'travel_s' | 'congested_m';
      renderDashboard();
    },
  });

  body.append(legendRow(ids));
  const host = el('div', 'chart-host');
  body.append(host);

  const pts: {
    t: number;
    clock: string;
    scenario: string;
    mean: number;
    low: number;
    high: number;
  }[] = [];
  for (const id of ids) {
    const prof = data.profiles[id];
    const ser = prof?.[morningMode] as ProfileSeries | undefined;
    if (!prof || !ser || !Array.isArray(ser.mean)) continue;
    for (let i = 0; i < prof.clock.length; i++) {
      const t = minutes(prof.clock[i]);
      const m = ser.mean[i];
      if (t < 360 || t > 600 || m === null || !Number.isFinite(m)) continue;
      pts.push({
        t,
        clock: prof.clock[i],
        scenario: id,
        mean: m,
        low: ser.low[i] ?? m,
        high: ser.high[i] ?? m,
      });
    }
  }

  const maxY = Math.max(...pts.map((p) => p.high), 5);
  mountPlot(host, 560, (width) =>
    Plot.plot({
      width,
      height: 310,
      marginLeft: 54,
      marginRight: 18,
      marginTop: 14,
      marginBottom: 38,
      style: PLOT_STYLE,
      x: {
        label: 'čas ráno',
        domain: [360, 600],
        ticks: [360, 390, 420, 450, 480, 510, 540, 570, 600],
        tickFormat: clockLabel,
      },
      y: {
        label: isQueue ? 'délka kolony [m]' : 'doba průjezdu [min]',
        domain: [0, maxY * 1.1],
        grid: true,
      },
      color: { domain: ids, range: ids.map(colorOf) },
      marks: [
        Plot.rect([{ x1: 390, x2: 495, y1: 0, y2: maxY * 1.1 }], {
          x1: 'x1',
          x2: 'x2',
          y1: 'y1',
          y2: 'y2',
          fill: '#ffffff',
          fillOpacity: 0.035,
        }),
        ...ids.map((id) =>
          Plot.areaY(
            pts.filter((p) => p.scenario === id),
            {
              x: 't',
              y1: 'low',
              y2: 'high',
              fill: colorOf(id),
              fillOpacity: 0.16,
            },
          ),
        ),
        Plot.lineY(pts, {
          x: 't',
          y: 'mean',
          stroke: 'scenario',
          z: 'scenario',
          strokeWidth: 2.5,
          curve: 'monotone-x',
        }),
        Plot.dot(pts, {
          x: 't',
          y: 'mean',
          fill: 'scenario',
          r: 2.8,
          tip: {
            ...TIP_STYLE,
            format: {
              x: (d: number) => clockLabel(d),
              y: (d: number) => (isQueue ? `${fmtInt(d)} m` : `${fmt(d, 1)} min`),
              fill: (s: string) => nameOf(s),
            },
          },
        }),
        Plot.text([{ x: 492, y: maxY * 1.04, text: 'špička 6:30–8:15' }], {
          x: 'x',
          y: 'y',
          text: 'text',
          textAnchor: 'end',
          fill: INK_DIM,
          fontSize: 10.5,
          fontStyle: 'italic',
        }),
      ],
    }),
  );
  return card;
}

// ------------------------------------------------------------------ Chart 3: Bus trips & delays

function renderBusCard(data: ExperimentData, ids: string[]): HTMLElement {
  const isLost = busMode === 'lost';
  const explain = isLost
    ? 'Čisté zpoždění autobusů IDS JMK – čas, který každý spoj ztratí stáním v koloně mimo zastávky (linka 301 plná čára, linka 313 kosočtverce).'
    : 'Celková doba průjezdu jednotlivých ranních spojů linek 301 (celý úsek 2,7 km) a 313 (vjezd v Lažanech) včetně zastávek a 95% IS.';

  const { card, body } = makeCard(
    'Autobusové linky IDS JMK: doba jízdy a zpoždění po spojích',
    explain,
    {
      options: [
        ['travel', 'Celková doba jízdy [min]'],
        ['lost', 'Zpoždění v koloně [min]'],
      ],
      value: busMode,
      onChange: (v) => {
        busMode = v as 'travel' | 'lost';
        renderDashboard();
      },
    },
  );

  body.append(legendRow(ids));
  const split = el('div', 'bus-layout');
  const host = el('div', 'chart-host');
  const tblWrap = el('div', 'tbl-wrap');
  split.append(host, tblWrap);
  body.append(split);

  const all = busTripRows(data)
    .map((r) => ({ ...r, t: minutes(r.clock) }))
    .filter(
      (r) =>
        r.measure === busMode &&
        ids.includes(r.scenario) &&
        (r.line === '301' || r.line === '313') &&
        r.t >= 360 &&
        r.t <= 505,
    );
  const line301 = all.filter((r) => r.line === '301');
  const line313 = all.filter((r) => r.line === '313');
  const maxY = Math.max(...all.map((r) => r.high), 5);

  mountPlot(host, 680, (width) =>
    Plot.plot({
      width,
      height: 330,
      marginLeft: 50,
      marginRight: 18,
      marginTop: 14,
      marginBottom: 38,
      style: PLOT_STYLE,
      x: {
        label: 'čas vjezdu autobusu do úseku (GTFS IDS JMK)',
        domain: [358, 502],
        ticks: [360, 390, 420, 450, 480, 500],
        tickFormat: clockLabel,
      },
      y: {
        label: isLost ? 'zpoždění v koloně [min]' : 'doba průjezdu úsekem [min]',
        domain: [0, maxY * 1.12],
        grid: true,
      },
      color: { domain: ids, range: ids.map(colorOf) },
      marks: [
        Plot.rect([{ x1: 390, x2: 495, y1: 0, y2: maxY * 1.12 }], {
          x1: 'x1',
          x2: 'x2',
          y1: 'y1',
          y2: 'y2',
          fill: '#ffffff',
          fillOpacity: 0.035,
        }),
        ...ids.map((id) =>
          Plot.areaY(
            line301.filter((p) => p.scenario === id),
            {
              x: 't',
              y1: 'low',
              y2: 'high',
              fill: colorOf(id),
              fillOpacity: 0.16,
            },
          ),
        ),
        Plot.lineY(line301, {
          x: 't',
          y: 'mean',
          stroke: 'scenario',
          z: 'scenario',
          strokeWidth: 2.5,
          curve: 'monotone-x',
        }),
        Plot.dot(line301, {
          x: 't',
          y: 'mean',
          fill: 'scenario',
          stroke: '#161b22',
          strokeWidth: 1.2,
          r: 4.2,
          tip: {
            ...TIP_STYLE,
            format: {
              x: (d: number) => `linka 301 · ${clockLabel(d)}`,
              y: (d: number) => `${fmt(d, 1)} min`,
              fill: (s: string) => nameOf(s),
            },
          },
        }),
        Plot.dot(line313, {
          x: 't',
          y: 'mean',
          fill: 'scenario',
          stroke: '#161b22',
          strokeWidth: 1.2,
          symbol: 'diamond',
          r: 5.2,
          tip: {
            ...TIP_STYLE,
            format: {
              x: (d: number) => `linka 313 · ${clockLabel(d)}`,
              y: (d: number) => `${fmt(d, 1)} min`,
              fill: (s: string) => nameOf(s),
            },
          },
        }),
        Plot.text([{ x: 492, y: maxY * 1.05, text: '● linka 301   ◆ linka 313' }], {
          x: 'x',
          y: 'y',
          text: 'text',
          textAnchor: 'end',
          fill: INK_DIM,
          fontSize: 11,
        }),
      ],
    }),
  );

  // Compact table of key morning trips of line 301
  const keyClocks = ['06:23', '06:53', '07:13', '07:18', '07:43', '08:13'];
  const base = ids[0];
  const mid = ids.includes('S12') ? 'S12' : ids.includes('S11:10') ? 'S11:10' : null;
  const target = ids.includes('S9') ? 'S9' : (ids.at(-1) ?? base);
  const cols = [
    base,
    ...(mid && mid !== base && mid !== target ? [mid] : []),
    ...(target !== base ? [target] : []),
  ];

  const lookup = new Map<string, number>();
  for (const r of line301) lookup.set(`${r.clock}|${r.scenario}`, r.mean);

  const tbl = el('table', 'clean');
  tbl.innerHTML =
    `<thead><tr><th>Spoj 301</th>` +
    cols.map((c) => `<th class="num">${esc(tinyOf(c))}</th>`).join('') +
    (target !== base ? `<th class="num">Úspora</th>` : '') +
    `</tr></thead><tbody>` +
    keyClocks
      .map((ck) => {
        const vBase = lookup.get(`${ck}|${base}`);
        const vTarget = lookup.get(`${ck}|${target}`);
        const diff = vBase !== undefined && vTarget !== undefined ? vTarget - vBase : null;
        const hi = ck === '07:18' || ck === '07:13' ? ' class="hi"' : '';
        return (
          `<tr${hi}><td><strong>${ck}</strong></td>` +
          cols
            .map((c) => {
              const v = lookup.get(`${ck}|${c}`);
              const cls = c === 'S9' ? 'num val-accent' : 'num';
              return `<td class="${cls}">${v !== undefined ? `${fmt(v, 1)} min` : '–'}</td>`;
            })
            .join('') +
          (target !== base
            ? `<td class="num ${diff !== null && diff < -0.5 ? 'val-good' : 'val-dim'}">${
                diff !== null ? signedMin(diff) : '–'
              }</td>`
            : '') +
          `</tr>`
        );
      })
      .join('') +
    `</tbody>`;
  tblWrap.append(tbl);

  return card;
}

// ------------------------------------------------------------------ Chart 4: Reliability & Time parts

function renderReliabilityCard(data: ExperimentData, ids: string[]): HTMLElement {
  const isParts = relMode === 'parts';
  const explain = isParts
    ? 'Rozklad celkové doby jízdy na volnou jízdu (prázdná silnice), zdržení přímo v úseku a čekání ve frontě před Lažany.'
    : 'P50 je typická (mediánová) jízda, P85 a P95 ukazují čas, se kterým musí počítat řidič v nejhorších 15 % a 5 % jízd.';

  const { card, body } = makeCard(
    isParts ? 'Kde řidiči ztrácejí čas' : 'Spolehlivost dojezdu (P50 / P85 / P95)',
    explain,
    {
      options: [
        ['percentiles', 'Percentily P50–P95'],
        ['parts', 'Rozklad času'],
      ],
      value: relMode,
      onChange: (v) => {
        relMode = v as 'percentiles' | 'parts';
        renderDashboard();
      },
    },
  );

  const host = el('div', 'chart-host');
  body.append(host);

  if (isParts) {
    const parts = timeParts(data, ids).map((p) => ({ ...p, label: tinyOf(p.scenario) }));
    const partColors = ['#3b82f6', '#e59a1a', '#e05a22'];
    const partOrder = ['volná jízda', 'zdržení na úseku', 'čekání před Lažany'];
    const leg = el('div', 'legend-inline');
    partOrder.forEach((p, idx) => {
      const it = el('span', 'legend-item');
      const sw = el('span', 'legend-swatch');
      sw.style.background = partColors[idx];
      it.append(sw, document.createTextNode(p));
      leg.append(it);
    });
    body.insertBefore(leg, host);

    const maxX = Math.max(...parts.map((p) => p.to), 10);
    mountPlot(host, 540, (width) =>
      Plot.plot({
        width,
        height: Math.max(220, ids.length * 46 + 64),
        marginLeft: 118,
        marginRight: 20,
        marginTop: 12,
        marginBottom: 38,
        style: PLOT_STYLE,
        x: { label: 'průměrná doba průjezdu [min]', domain: [0, maxX * 1.08], grid: true },
        y: { label: null, domain: ids.map(tinyOf) },
        color: { domain: partOrder, range: partColors },
        marks: [
          Plot.barX(parts, {
            x1: 'from',
            x2: 'to',
            y: 'label',
            fill: 'part',
            tip: {
              ...TIP_STYLE,
              format: {
                x1: false,
                x2: false,
                fill: true,
                y: true,
              },
              channels: { doba: (d) => `${fmt(d.value, 1)} min` },
            },
          }),
          Plot.ruleX([0], { stroke: GRID }),
        ],
      }),
    );
    return card;
  }

  body.insertBefore(legendRow(ids), host);
  // Percentily spolehlivosti doby průjezdu pro bodový graf (karta Spolehlivost)
  const statsDef: [string, string][] = [
    ['travel_time_p50_s', 'Medián (P50)'], // 50 % jízd je kratších než tato doba
    ['travel_time_p85_s', '85 % cest (P85)'], // 85 % jízd je kratších
    ['travel_time_p95_s', 'Nejhorších 5 % (P95)'], // časová rezerva pro špičkové zpoždění
  ];
  const pts: { stat: string; scenario: string; mean: number; low: number; high: number }[] = [];
  for (const [m, label] of statsDef) {
    for (const id of ids) {
      const r = getSummary(data, id, m);
      if (r && r.mean !== null) {
        pts.push({
          stat: label,
          scenario: id,
          mean: r.mean / 60,
          low: (r.ci_low ?? r.mean) / 60,
          high: (r.ci_high ?? r.mean) / 60,
        });
      }
    }
  }
  const maxX = Math.max(...pts.map((p) => p.high), 10);
  mountPlot(host, 540, (width) =>
    Plot.plot({
      width,
      height: 270,
      marginLeft: 132,
      marginRight: 52,
      marginTop: 12,
      marginBottom: 38,
      style: PLOT_STYLE,
      x: { label: 'doba průjezdu [min]', domain: [0, maxX * 1.14], grid: true },
      y: { label: null, domain: statsDef.map(([, l]) => l) },
      color: { domain: ids, range: ids.map(colorOf) },
      marks: [
        Plot.link(
          statsDef.map(([, stat]) => {
            const vs = pts.filter((p) => p.stat === stat).map((p) => p.mean);
            return { stat, min: Math.min(...vs), max: Math.max(...vs) };
          }),
          { x1: 'min', x2: 'max', y1: 'stat', y2: 'stat', stroke: GRID, strokeWidth: 3 },
        ),
        Plot.ruleY(pts, { x1: 'low', x2: 'high', y: 'stat', stroke: 'scenario', strokeWidth: 2 }),
        Plot.dot(pts, {
          x: 'mean',
          y: 'stat',
          fill: 'scenario',
          stroke: '#161b22',
          strokeWidth: 1.5,
          r: 6.5,
          tip: {
            ...TIP_STYLE,
            format: {
              x: (d: number) => `${fmt(d, 1)} min`,
              y: true,
              fill: (s: string) => nameOf(s),
            },
          },
        }),
        Plot.text(
          pts.filter((p) => p.scenario === 'S0' || p.scenario === 'S9'),
          {
            x: 'mean',
            y: 'stat',
            text: (d) => `${fmt(d.mean, 1)}`,
            dy: -12,
            fill: 'scenario',
            fontWeight: 700,
            fontSize: 11,
          },
        ),
      ],
    }),
  );
  return card;
}

// ------------------------------------------------------------------ Card 5: Standard traffic KPI table

function renderMetricsTableCard(data: ExperimentData, ids: string[]): HTMLElement {
  const { card, body } = makeCard(
    'Klíčové provozní ukazatele simulace',
    'Standardní metriky hodnocení dopravních mikrosimulací – průměr z párových běhů (zvýrazněné rozdíly jsou statisticky průkazné na hladině 95 %).',
  );

  const base = data.meta.baseline ?? ids[0];
  // Řádky přehledové tabulky provozních ukazatelů (klíče odpovídají RunMetrics v metrics.py)
  const rowsSpec = [
    {
      key: 'mean_travel_time_s', // celková průměrná doba průjezdu vč. fronty před Lažany
      label: 'Průměrný průjezd (celkem)',
      sub: 'vč. čekání před Lažany',
      scale: 1 / 60,
      unit: 'min',
      digits: 1,
      lowerBetter: true,
    },
    {
      key: 'mean_travel_time_road_s', // čistá doba jízdy na modelovaném úseku P0–P8
      label: 'Doba jízdy na silnici',
      sub: 'jen úsek Lažany–Lipůvka',
      scale: 1 / 60,
      unit: 'min',
      digits: 1,
      lowerBetter: true,
    },
    {
      key: 'bus_travel_time_s', // průměrný průjezd spojů IDS JMK vč. zastávek
      label: 'Průměrný průjezd autobusu',
      sub: 'linky IDS JMK',
      scale: 1 / 60,
      unit: 'min',
      digits: 1,
      lowerBetter: true,
    },
    {
      key: 'throughput_vph', // propustnost koridoru [voz/h]
      label: 'Propustnost koridoru',
      sub: 'vozidel za hodinu',
      scale: 1,
      unit: 'voz/h',
      digits: 0,
      lowerBetter: false,
    },
    {
      key: 'max_queue_length_m', // nejdelší zaznamenaná kolona na úseku [m]
      label: 'Nejdelší kolona v úseku',
      sub: 'špičkové maximum',
      scale: 1,
      unit: 'm',
      digits: 0,
      lowerBetter: true,
    },
    {
      key: 'stops_per_vehicle', // průměrný počet zastavení (v == 0) na 1 vozidlo
      label: 'Zastavení na vozidlo',
      sub: 'průměrný počet stop-and-go',
      scale: 1,
      unit: '×',
      digits: 0,
      lowerBetter: true,
    },
    {
      key: 'ped_wait_mean_s.P6', // průměrné čekání chodců před přechodem / podchodem P6 [s]
      label: 'Čekání chodců u P6',
      sub: 'průměr u semaforu / podchodu',
      scale: 1,
      unit: 's',
      digits: 1,
      lowerBetter: true,
    },
  ];

  const wrap = el('div', 'tbl-wrap');
  const tbl = el('table', 'clean');
  tbl.innerHTML =
    `<thead><tr><th>Ukazatel</th>` +
    ids
      .map(
        (id) =>
          `<th class="num"><span class="chip-dot" style="display:inline-block;background:${colorOf(id)};margin-right:6px;vertical-align:middle"></span>${esc(tinyOf(id))}</th>`,
      )
      .join('') +
    `</tr></thead><tbody>` +
    rowsSpec
      .map((m) => {
        const f = (v: number) => (m.digits === 0 ? fmtInt(v) : fmt(v, m.digits));
        return (
          `<tr><td><strong>${esc(m.label)}</strong><span class="sub-label">${esc(m.sub)}</span></td>` +
          ids
            .map((id) => {
              const s = getSummary(data, id, m.key);
              if (!s || s.mean === null) return '<td class="num val-dim">–</td>';
              const val = s.mean * m.scale;
              let cls = 'num';
              if (id !== base) {
                const p = getPaired(data, id, m.key);
                if (
                  p &&
                  p.diff !== null &&
                  p.diff_low !== null &&
                  p.diff_high !== null &&
                  (p.diff_low > 0 || p.diff_high < 0)
                ) {
                  const good = m.lowerBetter ? p.diff < 0 : p.diff > 0;
                  cls = good ? 'num val-good' : 'num val-bad';
                }
              }
              return `<td class="${cls}">${f(val)} ${m.unit}</td>`;
            })
            .join('') +
          `</tr>`
        );
      })
      .join('') +
    `</tbody>`;
  wrap.append(tbl);
  body.append(wrap);
  return card;
}

// ------------------------------------------------------------------ Tab 4: Sensitivity Tornado

function renderSensitivityView(data: ExperimentData): HTMLElement {
  const wrap = el('div', 'dashboard');
  const rows = data.sensitivity.filter((r) => r.metric === 'mean_travel_time_s');
  const baseRow = rows.find((r) => r.key === 'base');
  const baseDiff = baseRow && baseRow.diff !== null ? baseRow.diff / 60 : -17;

  const byKey = new Map<
    string,
    { label: string; low: number; high: number; min: number; max: number }
  >();
  for (const r of rows) {
    if (r.key === 'base' || r.diff === null) continue;
    const cur = byKey.get(r.key) ?? {
      label: r.label,
      low: baseDiff,
      high: baseDiff,
      min: baseDiff,
      max: baseDiff,
    };
    const v = r.diff / 60;
    if (r.level === 'low') cur.low = v;
    if (r.level === 'high') cur.high = v;
    cur.min = Math.min(cur.low, cur.high);
    cur.max = Math.max(cur.low, cur.high);
    byKey.set(r.key, cur);
  }
  const items = [...byKey.values()].sort((a, b) => b.max - b.min - (a.max - a.min));
  const minVal = Math.min(...items.map((x) => x.min), baseDiff);
  const maxVal = Math.max(...items.map((x) => x.max), 0);

  const { card, body } = makeCard(
    'Citlivost přínosu podchodu na předpoklady modelu (tornádový graf)',
    'Každý odhadovaný parametr modelu jsme zvlášť posunuli na nízkou a vysokou krajní hodnotu. Ani jeden pruh nepřekračuje nulu – závěr, že podchod výrazně zkracuje průjezd, tedy nepadá na žádném jednotlivém odhadu.',
  );

  const leg = el('div', 'legend-inline');
  leg.innerHTML =
    `<span class="legend-item"><span class="legend-swatch" style="background:#5ba4e5"></span>nižší hodnota parametru</span>` +
    `<span class="legend-item"><span class="legend-swatch" style="background:#e05a22"></span>vyšší hodnota parametru</span>` +
    `<span class="legend-item"><span class="legend-swatch" style="background:${INK_DIM}"></span>výchozí rozdíl (${fmt(baseDiff, 1)} min)</span>`;
  body.append(leg);

  const host = el('div', 'chart-host');
  body.append(host);

  const bars = items.flatMap((x) => [
    {
      label: x.label,
      x1: Math.min(x.low, baseDiff),
      x2: Math.max(x.low, baseDiff),
      side: 'low',
      val: x.low,
    },
    {
      label: x.label,
      x1: Math.min(x.high, baseDiff),
      x2: Math.max(x.high, baseDiff),
      side: 'high',
      val: x.high,
    },
  ]);

  mountPlot(host, 960, (width) =>
    Plot.plot({
      width,
      height: Math.max(360, items.length * 42 + 64),
      marginLeft: 260,
      marginRight: 40,
      marginTop: 18,
      marginBottom: 42,
      style: PLOT_STYLE,
      x: {
        label: 'rozdíl průměrné doby průjezdu: Podchod (S9) − Semafor (S0) [min]',
        domain: [minVal - 2, Math.max(1, maxVal + 1.5)],
        grid: true,
      },
      y: { label: null, domain: items.map((x) => x.label) },
      color: { domain: ['low', 'high'], range: ['#5ba4e5', '#e05a22'] },
      marks: [
        Plot.ruleX([0], { stroke: INK, strokeWidth: 1.5, strokeOpacity: 0.7 }),
        Plot.ruleX([baseDiff], { stroke: INK_DIM, strokeDasharray: '4,4', strokeWidth: 1.4 }),
        Plot.barX(bars, {
          x1: 'x1',
          x2: 'x2',
          y: 'label',
          fill: 'side',
          rx: 4,
          tip: {
            ...TIP_STYLE,
            format: { x1: false, x2: false, fill: false, y: true },
            channels: { rozdíl: (d) => `${fmt(d.val, 1)} min` },
          },
        }),
        Plot.dot(
          items.flatMap((x) => [
            { label: x.label, x: x.low, side: 'low' },
            { label: x.label, x: x.high, side: 'high' },
          ]),
          { x: 'x', y: 'label', fill: 'side', stroke: '#161b22', strokeWidth: 1.5, r: 5 },
        ),
      ],
    }),
  );
  wrap.append(card);
  return wrap;
}

// ------------------------------------------------------------------ main dashboard render

function renderTabs(): void {
  const host = $('#mode-tabs');
  host.replaceChildren();
  for (const { tab } of availableTabs) {
    const btn = el('button', `tab${tab.id === activeTabId ? ' active' : ''}`, esc(tab.label));
    btn.type = 'button';
    btn.role = 'tab';
    btn.ariaSelected = String(tab.id === activeTabId);
    btn.onclick = () => void selectTab(tab.id);
    host.append(btn);
  }
}

function renderChips(data: ExperimentData): void {
  const host = $('#scenario-chips');
  host.replaceChildren();
  if (data.meta.kind === 'sensitivity') return;
  const allIds = data.meta.scenarios.map((s) => s.id);
  if (allIds.length <= 2) return;
  for (const id of allIds) {
    const locked = id === 'S0' || id === 'S9';
    const on = enabledScenarios.has(id);
    const chip = el('button', `chip${on ? '' : ' off'}${locked ? ' locked' : ''}`);
    chip.type = 'button';
    chip.title = locked
      ? `${nameOf(id)} (vždy zobrazeno pro srovnání)`
      : `Kliknutím zobrazíš nebo skryješ ${nameOf(id)}`;
    chip.innerHTML = `<span class="chip-dot" style="background:${colorOf(id)}"></span>${esc(nameOf(id))}`;
    if (!locked) {
      chip.onclick = () => {
        if (enabledScenarios.has(id)) enabledScenarios.delete(id);
        else enabledScenarios.add(id);
        renderChips(data);
        renderDashboard();
      };
    }
    host.append(chip);
  }
}

function renderDashboard(): void {
  const root = $('#content');
  const data = activeData;
  if (!data) return;

  if (data.meta.kind === 'sensitivity') {
    root.replaceChildren(renderSensitivityView(data));
  } else {
    const allIds = data.meta.scenarios.map((s) => s.id);
    const ids = allIds.filter((id) => enabledScenarios.has(id));
    const shown = ids.length >= 1 ? ids : allIds;

    const row2 = el('div', 'grid-2');
    row2.append(renderCarBusCard(data, shown), renderMorningCard(data, shown));

    if (shown.length > 2) {
      root.replaceChildren(
        renderKpis(data, shown),
        row2,
        renderBusCard(data, shown),
        renderReliabilityCard(data, shown),
        renderMetricsTableCard(data, shown),
      );
    } else {
      const row4 = el('div', 'grid-2');
      row4.append(renderReliabilityCard(data, shown), renderMetricsTableCard(data, shown));
      root.replaceChildren(renderKpis(data, shown), row2, renderBusCard(data, shown), row4);
    }
  }

  const foot = $('#foot');
  const n = data.meta.runs_per_scenario || Number(data.meta.params?.runs ?? 0);
  const date = data.meta.created_utc
    ? new Date(data.meta.created_utc).toLocaleDateString('cs-CZ')
    : '';
  foot.innerHTML =
    `<span>Experiment: <strong>${esc(data.meta.name)}</strong> · ${n} párových běhů (95% IS) · měřeno 6:00–10:00</span>` +
    `<span>Aktualizováno ${esc(date)} · Model I/43 Lažany → Lipůvka (NaSch + SimPy)</span>`;
}

async function selectTab(id: string): Promise<void> {
  const found = availableTabs.find((x) => x.tab.id === id) ?? availableTabs[0];
  if (!found) return;
  activeTabId = found.tab.id;
  renderTabs();
  $('#content').innerHTML = '<div class="loading">Načítám data simulace…</div>';
  try {
    activeData = await loadExperiment(found.entry.file);
    enabledScenarios = new Set(activeData.meta.scenarios.map((s) => s.id));
    renderChips(activeData);
    renderDashboard();
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${esc(String(err))}</div>`;
  }
}

async function init(): Promise<void> {
  try {
    const res = await fetch(`${BASE}index.json`, { cache: 'no-cache' });
    if (!res.ok) throw new Error(`Nepodařilo se načíst seznam experimentů (HTTP ${res.status})`);
    const idx = (await res.json()) as { experiments: ExperimentIndexEntry[] };
    const byName = new Map(idx.experiments.map((e) => [e.name, e]));

    availableTabs = WANTED_TABS.flatMap((tab) => {
      const entry = byName.get(tab.expName);
      return entry ? [{ tab, entry }] : [];
    });
    // Fallback if a custom experiment exists
    if (!availableTabs.length && idx.experiments.length) {
      availableTabs = idx.experiments.map((entry) => ({
        tab: { id: entry.name, label: entry.title, expName: entry.name },
        entry,
      }));
    }

    const wanted = new URLSearchParams(location.search).get('tab');
    const start =
      availableTabs.find((x) => x.tab.id === wanted)?.tab.id ?? availableTabs[0]?.tab.id;
    if (start) await selectTab(start);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${esc(String(err))}</div>`;
  }
}

let resizeTimer = 0;
window.addEventListener('resize', () => {
  window.clearTimeout(resizeTimer);
  resizeTimer = window.setTimeout(() => renderDashboard(), 150);
});

void init();
