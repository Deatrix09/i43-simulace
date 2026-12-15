import type {
  ColumnSpec,
  Frames,
  Manifest,
  RunData,
  RunIndexEntry,
  Series,
  VehicleTable,
} from './types';

/** Záložní položka, pokud chybí nebo je prázdný soubor public/runs/index.json (existuje jen verzovaná ukázka). */
export const SAMPLE_ENTRY: RunIndexEntry = {
  id: 'sample_S0',
  label: 'S0 (ukázka)',
  scenario_id: 'S0',
  seed: 43,
  cell_length_m: 7.5,
  from: '',
  to: '',
  manifest: 'sample_S0/manifest.json',
};

type Typed = Uint32Array | Int32Array | Float32Array | Uint8Array;

/** Pohled typovaného pole na jeden sloupec little-endian bloku (offsety jsou zarovnány na 4 bajty). */
export function column(buf: ArrayBuffer, spec: ColumnSpec): Typed {
  switch (spec.type) {
    case 'u32':
      return new Uint32Array(buf, spec.offset, spec.length);
    case 'i32':
      return new Int32Array(buf, spec.offset, spec.length);
    case 'f32':
      return new Float32Array(buf, spec.offset, spec.length);
    case 'u8':
      return new Uint8Array(buf, spec.offset, spec.length);
  }
}

export type Fetcher = (path: string) => Promise<ArrayBuffer>;

/** Prohlížečový fetcher relativní vůči cestě `base` (např. "./runs/"). */
export function httpFetcher(base: string): Fetcher {
  return async (path) => {
    const res = await fetch(base + path, { cache: 'no-cache' }); // runs can be re-exported
    if (!res.ok) throw new Error(`${base + path}: HTTP ${res.status}`);
    return res.arrayBuffer();
  };
}

export async function loadIndex(fetcher: Fetcher): Promise<RunIndexEntry[]> {
  try {
    const text = new TextDecoder().decode(await fetcher('index.json'));
    const runs = (JSON.parse(text) as { runs: RunIndexEntry[] }).runs;
    // the sample is only a fallback: exported runs replace it in the list
    if (runs.length > 0) return runs;
  } catch {
    // no index.json: the static sample is always available
  }
  return [SAMPLE_ENTRY];
}

/** Načte manifest a všechny binární soubory jednoho běhu do plochých typovaných polí. */
export async function loadRun(
  entry: RunIndexEntry,
  fetcher: Fetcher,
  onProgress?: (done: number, total: number) => void,
): Promise<RunData> {
  const dir = entry.manifest.slice(0, entry.manifest.lastIndexOf('/') + 1);
  const manifest = JSON.parse(new TextDecoder().decode(await fetcher(entry.manifest))) as Manifest;
  if (manifest.format !== 'i43sim-viewer') throw new Error(`${entry.manifest}: neznámý formát`);
  const files = [
    ...manifest.chunks.map((c) => c.file),
    manifest.vehicles.file,
    manifest.series.file,
  ];
  let done = 0;
  const buffers = await Promise.all(
    files.map(async (f) => {
      const b = await fetcher(dir + f);
      onProgress?.(++done, files.length);
      return b;
    }),
  );
  const frames = buildFrames(manifest, buffers.slice(0, manifest.chunks.length));
  const vehicles = buildVehicles(manifest, buffers[manifest.chunks.length]);
  const series = buildSeries(manifest, buffers[manifest.chunks.length + 1]);
  return { entry, manifest, frames, vehicles, series };
}

export function buildFrames(m: Manifest, chunks: ArrayBuffer[]): Frames {
  const n = m.frames.rows;
  const f: Frames = {
    t0: m.frames.t0_s,
    dt: m.frames.dt_s,
    count: m.frames.count,
    maxRows: m.frames.max_rows,
    offsets: new Uint32Array(m.frames.count + 1),
    id: new Int32Array(n),
    s: new Float32Array(n),
    v: new Float32Array(n),
    kind: new Uint8Array(n),
    lane: new Uint8Array(n),
  };
  let row = 0;
  m.chunks.forEach((ch, i) => {
    const buf = chunks[i];
    const off = column(buf, ch.layout.offsets) as Uint32Array;
    for (let k = 0; k <= ch.frame_count; k++) f.offsets[ch.frame_start + k] = row + off[k];
    f.id.set(column(buf, ch.layout.id) as Int32Array, row);
    f.s.set(column(buf, ch.layout.s) as Float32Array, row);
    f.v.set(column(buf, ch.layout.v) as Float32Array, row);
    f.kind.set(column(buf, ch.layout.kind) as Uint8Array, row);
    f.lane.set(column(buf, ch.layout.lane) as Uint8Array, row);
    row += ch.row_count;
  });
  if (row !== n) throw new Error(`frames: ${row} řádků místo ${n}`);
  return f;
}

export function buildVehicles(m: Manifest, buf: ArrayBuffer): VehicleTable {
  const L = m.vehicles.layout;
  const ids = column(buf, L.id) as Int32Array;
  let maxId = 0;
  for (const id of ids) maxId = Math.max(maxId, id);
  const t: VehicleTable = {
    maxId,
    kind: new Int8Array(maxId + 1).fill(-1),
    tArrival: new Float32Array(maxId + 1).fill(NaN),
    tEnter: new Float32Array(maxId + 1).fill(NaN),
    tExit: new Float32Array(maxId + 1).fill(NaN),
    trait: new Uint8Array(maxId + 1),
    origin: new Int8Array(maxId + 1).fill(-1),
    exit: new Int8Array(maxId + 1).fill(-1),
    trip: new Map(Object.entries(m.vehicles.bus_trips).map(([k, v]) => [Number(k), v])),
  };
  const kind = column(buf, L.kind);
  const ta = column(buf, L.t_arrival);
  const te = column(buf, L.t_enter);
  const tx = column(buf, L.t_exit);
  const tr = L.trait ? column(buf, L.trait) : null;
  const og = L.origin ? column(buf, L.origin) : null;
  const ex = L.exit ? column(buf, L.exit) : null;
  ids.forEach((id, i) => {
    t.kind[id] = kind[i];
    if (tr) t.trait[id] = tr[i];
    if (og) t.origin[id] = og[i] - 1;
    if (ex) t.exit[id] = ex[i] - 1;
    t.tArrival[id] = ta[i];
    t.tEnter[id] = te[i];
    t.tExit[id] = tx[i];
  });
  return t;
}

export function buildSeries(m: Manifest, buf: ArrayBuffer): Series {
  const columns: Record<string, Float32Array> = {};
  for (const [name, spec] of Object.entries(m.series.layout)) {
    columns[name] = column(buf, spec) as Float32Array;
  }
  const t = columns.t_s;
  const dt = t.length > 1 ? t[1] - t[0] : 1;
  return { t0: t.length ? t[0] : 0, dt, count: t.length, columns };
}

/** Hodnota sloupce časové řady v čase `t` (nejbližší dřívější vzorek). */
export function seriesAt(series: Series, name: string, t: number): number {
  const col = series.columns[name];
  if (!col || series.count === 0) return NaN;
  const i = Math.min(series.count - 1, Math.max(0, Math.floor((t - series.t0) / series.dt + 1e-6)));
  return col[i];
}
