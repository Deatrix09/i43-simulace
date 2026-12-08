/**
 * Types of the viewer export (`i43sim.export_viewer`, format "i43sim-viewer" v1).
 * All times are seconds since `run.start_clock`; all positions are stationing `s` [m]
 * from the Lažany town sign (P0) in the driving direction towards Brno.
 */

export type ColumnType = 'u32' | 'i32' | 'f32' | 'u8';

export interface ColumnSpec {
  offset: number;
  type: ColumnType;
  length: number;
}

export type Layout = Record<string, ColumnSpec>;

export interface ChunkInfo {
  file: string;
  frame_start: number;
  frame_count: number;
  row_count: number;
  bytes: number;
  layout: Layout;
}

export interface RunInfo {
  id: string;
  scenario_id: string;
  label: string;
  seed: number;
  cell_length_m: number;
  time_step_s: number;
  start_clock: string;
  warmup_s: number;
  duration_s: number;
  road_length_m: number;
  n_lanes: number;
  i43sim_version: string;
}

export interface PointInfo {
  code: string;
  kind: string;
  description: string;
  s_m: number;
  lat: number;
  lon: number;
  z_m: number;
}

export interface SegmentInfo {
  code: string;
  s_start_m: number;
  s_end_m: number;
  lanes: number;
  speed_limit_kmh: number;
}

export interface VehicleTypeInfo {
  code: number;
  name: string;
  length_m: number;
  length_cells: number;
}

export interface BusStopInfo {
  name: string;
  s_m: number;
  bay_capacity: number;
}

export interface BayInterval {
  trip: string;
  vehicle_id: number;
  stop_s_m: number;
  /** Front of the bus while it dwells (downstream edge of the stop cell). */
  front_s_m: number;
  t_in_s: number;
  t_out_s: number;
}

export interface SignalInfo {
  s_m: number;
  /** Red for vehicles: [start, end) intervals [s]. */
  red: [number, number][];
  presses_s: number[];
  /** Yellow before red [s] (default 2). */
  yellow_s?: number;
  /** Red + yellow at the end of red [s] (default 2). */
  red_yellow_s?: number;
}

export interface AxisInfo {
  s_m: number[];
  lat: number[];
  lon: number[];
  z_m: number[];
  source: string;
  downloaded_utc: string;
}

export interface AccessInfo {
  name: string;
  label: string;
  side: 'left' | 'right';
  s_m: number;
  parking: boolean;
}

export interface CrossingInfo {
  code: string;
  kind: 'signal' | 'zebra' | 'underpass';
  s_m: number;
  width_m: number;
}

/** [crossing index, t_arrive, t_start, t_end, size, direction (+1 right→left), source] */
export type PedestrianRow = [number, number, number, number, number, number, number];
/** [vehicle id, t, access index] */
export type TurnRow = [number, number, number];
export const PED_SOURCES = ['walk', 'bus', 'parking'] as const;

export interface Manifest {
  format: 'i43sim-viewer';
  format_version: number;
  created_utc: string;
  source_run: string;
  run: RunInfo;
  frames: { t0_s: number; dt_s: number; count: number; max_rows: number; rows: number };
  chunks: ChunkInfo[];
  vehicles: { file: string; count: number; layout: Layout; bus_trips: Record<string, string> };
  series: { file: string; count: number; layout: Layout };
  vehicle_types: VehicleTypeInfo[];
  points: PointInfo[];
  segments: SegmentInfo[];
  bus_stops: BusStopInfo[];
  signal: SignalInfo | null;
  bays: BayInterval[];
  accesses?: AccessInfo[];
  crossings?: CrossingInfo[];
  pedestrians?: PedestrianRow[];
  turns?: TurnRow[];
  queue_zones: Record<string, [string, string]>;
  axis: AxisInfo | null;
  metrics: Record<string, unknown> | null;
}

export interface RunIndexEntry {
  id: string;
  label: string;
  scenario_id: string;
  seed: number;
  cell_length_m: number;
  from: string;
  to: string;
  manifest: string;
}

/** Vehicle states of all frames, concatenated (CSR: rows of frame i = offsets[i]…offsets[i+1]). */
export interface Frames {
  t0: number;
  dt: number;
  count: number;
  maxRows: number;
  offsets: Uint32Array;
  id: Int32Array;
  s: Float32Array;
  v: Float32Array;
  kind: Uint8Array;
  lane: Uint8Array;
}

/** Per-vehicle data indexed by vehicle id (NaN / -1 for unknown ids). */
export interface VehicleTable {
  maxId: number;
  kind: Int8Array;
  tArrival: Float32Array;
  tEnter: Float32Array;
  tExit: Float32Array;
  /** Driver behaviour flags at entry (TRAIT_*), 0 for runs exported before they existed. */
  trait: Uint8Array;
  /** Access index the vehicle joined from / turns into (−1 = none). */
  origin: Int8Array;
  exit: Int8Array;
  trip: Map<number, string>;
}

/** Behaviour flags (src/i43sim/vehicles/fleet.py, TRAIT_*). */
export const TRAIT = {
  cutIn: 1,
  leftHeavy: 2,
  sideRoad: 4,
  courteous: 8,
} as const;

export interface Series {
  t0: number;
  dt: number;
  count: number;
  columns: Record<string, Float32Array>;
}

export interface RunData {
  entry: RunIndexEntry;
  manifest: Manifest;
  frames: Frames;
  vehicles: VehicleTable;
  series: Series;
}

// ------------------------------------------------------------------ simulation catalogue
// (`uv run i43 scenarios --json`, served by the dev server at /api/scenarios)

export type SimValue = number | string | boolean | null;

export interface SimParam {
  key: string;
  label: string;
  kind: 'number' | 'bool' | 'select';
  min?: number;
  max?: number;
  step?: number;
  nullable?: boolean;
  options?: SimValue[];
}

export interface SimVariant {
  label: string;
  params: Record<string, SimValue>;
  seed: number;
}

export interface SimScenario {
  id: string;
  name: string;
  description: string;
  variants: SimVariant[];
  error?: string;
}

export interface SimCatalog {
  params: SimParam[];
  scenarios: SimScenario[];
}
