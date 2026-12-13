/** Datové struktury srovnávací stránky (``i43 report build`` → public/experiments/*.json). */

export interface ExperimentIndexEntry {
  name: string;
  kind: 'compare' | 'validation' | 'sensitivity' | 'sweep' | string;
  title: string;
  created_utc: string;
  scenarios: string[];
  runs: number;
  file: string;
}

/** Metadata jedné metriky z report.py (jednotka, přepočet a směr zlepšení). */
export interface MetricInfo {
  label: string; // český název metriky pro grafy a tabulky
  unit: string; // zobrazovaná jednotka po přepočtu (např. min, m, voz/h)
  scale: number; // násobitel pro převod ze surových SI hodnot (např. 1/60 pro s → min)
  lower_better: boolean; // true = nižší hodnota je lepší (doba průjezdu, kolona)
  note: string; // krátké vysvětlení rozsahu měření
}

/** Souhrn jedné metriky pro jeden scénář přes všechny replikace (seedy). */
export interface SummaryRow {
  variant: string; // kód scénáře / varianty (např. S0, S9, S11:10)
  metric: string; // klíč metriky z RunMetrics (např. mean_travel_time_s)
  mean: number | null; // výběrový průměr v původních jednotkách (s, m, voz/h…)
  ci_low: number | null; // dolní mez 95% intervalu spolehlivosti
  ci_high: number | null; // horní mez 95% intervalu spolehlivosti
  n: number; // počet platných replikací (seedů)
}

/** Párový rozdíl (other − baseline) počítaný nad stejnými seedy (pro zvýraznění v tabulce KPI). */
export interface PairedRow {
  metric: string; // klíč metriky z RunMetrics
  base: number | null; // průměr základního scénáře (typicky S0)
  other_value: number | null; // průměr porovnávaného scénáře (např. S9)
  other: string; // kód porovnávaného scénáře
  diff: number | null; // průměrný párový rozdíl other − base (záporný = úspora času)
  diff_low: number | null; // dolní mez 95% IS rozdílu (pokud < 0 i diff_high < 0 → statisticky významné)
  diff_high: number | null; // horní mez 95% IS rozdílu
  n: number; // počet párovaných běhů
}

/** Časový průběh jedné veličiny po 10min oknech (graf „Průběh ranní špičky“). */
export interface ProfileSeries {
  mean: (number | null)[]; // průměr přes seedy v každém 10min okně
  low: (number | null)[]; // dolní okraj 95% pásu spolehlivosti
  high: (number | null)[]; // horní okraj 95% pásu spolehlivosti
  seeds: Record<string, (number | null)[]>; // průběhy jednotlivých seedů
}

export type ScenarioProfiles = { clock: string[] } & Record<string, ProfileSeries | string[]>;

/** Jeden řádek citlivostní analýzy (tornádový graf na záložce „Citlivost modelu“). */
export interface SensitivityRow {
  key: string; // klíč testovaného parametru (nebo "base" pro výchozí nastavení)
  label: string; // český popis předpokladu zobrazený na ose Y tornádového grafu
  level: 'base' | 'low' | 'high'; // úroveň parametru: výchozí / nízká / vysoká krajní hodnota
  value: string; // konkrétní hodnota parametru v daném případu
  metric: string; // sledovaná metrika (v grafu se používá mean_travel_time_s)
  base: number | null; // průměr se semaforem (S0) při tomto nastavení
  alt: number | null; // průměr s podchodem (S9) při tomto nastavení
  diff: number | null; // rozdíl alt − base [s] (v grafu přepočten na minuty)
  diff_low: number | null; // dolní mez 95% IS rozdílu
  diff_high: number | null; // horní mez 95% IS rozdílu
  n: number; // počet replikací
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
  sensitivity: SensitivityRow[];
}
