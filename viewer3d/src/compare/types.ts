/** Data of the comparison page (``i43 report build`` → public/experiments/*.json). */

export interface ExperimentIndexEntry {
  name: string;
  kind: 'compare' | 'validation' | 'sensitivity' | 'sweep' | string;
  title: string;
  created_utc: string;
  scenarios: string[];
  runs: number;
  file: string;
}

export interface MetricInfo {
  label: string;
  unit: string;
  scale: number;
  lower_better: boolean;
  note: string;
}

export interface SummaryRow {
  variant: string;
  metric: string;
  mean: number | null;
  ci_low: number | null;
  ci_high: number | null;
  n: number;
}

export interface PairedRow {
  metric: string;
  base: number | null;
  other_value: number | null;
  other: string;
  diff: number | null;
  diff_low: number | null;
  diff_high: number | null;
  n: number;
}

export interface ProfileSeries {
  mean: (number | null)[];
  low: (number | null)[];
  high: (number | null)[];
  seeds: Record<string, (number | null)[]>;
}

export type ScenarioProfiles = { clock: string[] } & Record<string, ProfileSeries | string[]>;

export interface ValidationRow {
  clock: string;
  ref_min: number;
  restricted_km: number;
  model_min: number | null;
  model_low: number | null;
  model_high: number | null;
  diff_min: number | null;
}

export interface ValidationStats {
  bins: number;
  bias_min: number | null;
  rmse_min: number | null;
  corr: number | null;
  peak_model: string;
  peak_ref: string;
  peak_model_min: number | null;
  peak_ref_min: number | null;
  onset_model: string;
  onset_ref: string;
  end_model: string;
  end_ref: string;
  threshold_min: number;
}

export interface SensitivityRow {
  key: string;
  label: string;
  level: 'base' | 'low' | 'high';
  value: string;
  metric: string;
  base: number | null;
  alt: number | null;
  diff: number | null;
  diff_low: number | null;
  diff_high: number | null;
  n: number;
}

export interface ExperimentData {
  meta: {
    name: string;
    kind: string;
    title: string;
    created_utc: string;
    commit: string;
    scenarios: { id: string; name: string; description: string; sets: string[] }[];
    baseline: string | null;
    runs_per_scenario: number;
    seeds: number[];
    level: number;
    params: Record<string, unknown>;
  };
  metrics: Record<string, MetricInfo>;
  profile_columns: Record<string, { label: string; unit: string; scale: number }>;
  summary: SummaryRow[];
  paired: PairedRow[];
  runs: Record<string, number | string | null>[];
  profiles: Record<string, ScenarioProfiles>;
  reference: { clock: string; delay_min: number; restricted_km: number }[];
  validation: ValidationRow[];
  validation_stats: ValidationStats[];
  sensitivity: SensitivityRow[];
  /** `i43 sweep`: scenario × intensity × metric (raw units, × metrics[...].scale to show) */
  sweep?: SweepRow[];
}

export interface SweepRow {
  scenario: string;
  vph: number;
  metric: string;
  mean: number | null;
  ci_low: number | null;
  ci_high: number | null;
  n: number;
  diff: number | null;
  diff_low: number | null;
  diff_high: number | null;
}
