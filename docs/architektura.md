# Architektura `i43sim`

Simulace ranní dopravy na I/43 Lažany → Lipůvka (směr Brno). Jádro tvoří celulární automat
Nagel–Schreckenberg (NaSch) v NumPy s pevným krokem 1 s, který běží jako proces v diskrétní
simulaci událostí SimPy. SimPy řídí všechno, co se neděje v pevném kroku: Poissonovy příjezdy,
autobusy podle jízdního řádu, chodce a tlačítko semaforu.

## 1. Vrstvy

Model se staví zdola nahoru a každou vrstvu jde otestovat samostatně (zadání, *Postup
vypracování*). Šipka znamená „závisí na“.

| Vrstva | Moduly | Odpovědnost | Stav |
|---|---|---|---|
| Jednotky | `units` | jediné místo s převody m ↔ buňky, km/h ↔ buňky/krok, čas | hotovo |
| Data | `schemas`, `data/*.json`, `scripts/convert_raw.py` | validace naměřených a odhadnutých vstupů, provenience (`overeno`) | hotovo |
| Konfigurace | `config`, `config/*.yaml` | výchozí parametry, scénáře S0–S8, sweepy | hotovo |
| Silnice | `road.segment`, `road.loader` | úseky → mapy po buňkách (limit, pruhy, sklon) | hotovo |
| Vozidla | `vehicles.types`, `vehicles.fleet` | typy vozidel, stav vozidel jako pole NumPy | hotovo |
| Automat | `ca.nasch`, `ca.lanes`, `ca.grade` | pravidla NaSch, přejíždění a spojení pruhů, vliv sklonu | hotovo |
| Ověření automatu | `ring` | krok 2: okruh, fundamentální a časoprostorový diagram | hotovo |
| Události | `events.arrivals`, `events.buses`, `events.signal` | procesy SimPy | hotovo |
| Motor | `engine` | propojení SimPy ↔ automat, jeden běh | vrstva 3 hotovo (1 pruh) |
| Měření | `metrics` | doba průjezdu, kolona, propustnost, zastavení | hotovo |
| Experimenty | `experiments` | 30 replikací, 95% IS, souhrny | stub |
| Výstupy | `export`, `viz.*` | soubory běhu, grafy, MP4; vstup pro 3D přehrávač | export a časoprostorový/fundamentální diagram hotovo; animace stub |
| Rozhraní | `cli` | `i43 run / batch / plot / export / ring / validate` | `run`, `plot` (spacetime), `export` (3D přehrávač), `ring`, `validate` hotovo; `batch` stub |

## 2. Datový tok

```mermaid
flowchart LR
    subgraph RAW["data/raw (zdroje)"]
        PDF["podklady_I43.pdf<br/>zadani.pdf"]
        RJ["usek_data.json<br/>vstupni_data.json"]
    end
    subgraph DATA["data/ (validováno)"]
        U["usek.json<br/>úseky, body, mapy buněk"]
        V["vstupy.json<br/>intenzity, mix, autobusy"]
    end
    subgraph CFG["config/"]
        D["default.yaml"]
        S["scenarios/S0–S8.yaml"]
    end
    RJ -- "scripts/convert_raw.py" --> U & V
    U & V -- "schemas.py (pydantic)" --> L["RoadData / InputsData"]
    D & S -- "config.py: deep merge + sweep" --> VAR["Variant (SimulationConfig)"]

    subgraph MODEL["model (jeden běh, jeden seed)"]
        R["road: Road, CellMaps"]
        VT["vehicles: VehicleType, Fleet"]
        EV["events: arrivals, buses, signal<br/>(SimPy procesy)"]
        CA["ca: nasch, lanes, grade<br/>(NumPy, krok 1 s)"]
        EN["engine: SimulationEngine"]
    end
    L --> R & VT & EV
    VAR --> EN
    R & VT --> CA
    EV -- "sdílený stav: fronta na vstupu,<br/>fáze semaforu, stojící bus" --> EN
    EN -- "tick k" --> CA
    CA --> M["metrics: RunMetrics"]
    CA --> X["export: outputs/&lt;varianta&gt;/run_&lt;seed&gt;/<br/>Parquet + NPZ + JSON"]
    M --> EXP["experiments: 30 běhů, 95% IS"]
    X --> VIZ["viz: časoprostorový a fundamentální<br/>diagram, MP4"]
    EXP --> VIZ

    subgraph WEB["3D přehrávač (statický web, offline)"]
        VB["viewer3d/public/runs/&lt;běh&gt;/<br/>manifest.json + frames_*.bin,<br/>vehicles.bin, series.bin; index.json"]
        V3D["viewer3d: Vite + TypeScript + Three.js<br/>loader → scéna → přehrávání → HUD"]
        CAP["PNG / WebM (MediaRecorder),<br/>npm run record (Playwright)"]
    end
    OSM["OSM API 0.6 + DMR 5G ČÚZK"] -- "scripts/fetch_axis.py (jednorázově)" --> OSA["data/raw/osa_i43.json<br/>osa po 10 m: s, lat, lon, z"]
    X -- "i43 export (export_viewer)" --> VB
    OSA -- "manifest.axis" --> VB
    VB -- "fetch + typed arrays" --> V3D
    V3D --> CAP
```

Postupně: **data → konfigurace → model → výsledky → analýza/vizualizace**.

1. `data/raw/` obsahuje původní podklady. `scripts/convert_raw.py` je deterministicky převede do
   `data/usek.json` a `data/vstupy.json` (anglické klíče s jednotkami a blok `provenance`).
   Test `test_data_files_are_generated_from_raw` hlídá, že soubory nikdo neupravil ručně.
2. `config/default.yaml` drží parametry modelu. Scénář dodá `overrides` (hluboké sloučení)
   a volitelně `sweep` (jeden parametr, seznam hodnot nebo rozsah). Výsledkem je seznam
   `Variant`, každá s plně validovanou `SimulationConfig`.
3. `SimulationEngine(config, road_data, inputs, seed)` provede jeden běh.
4. `experiments` spustí `runs` replikací s nezávislými seedy a spočte intervaly spolehlivosti.
5. `export` zapíše soubory běhu. Čte je `viz` (2D). `i43 export` je převede do binárního
   formátu pro `viewer3d` (3D), viz oddíl 5.2.

## 3. Jednotky a provenience

* Jednotka je vždy součástí názvu pole nebo docstringu: `_m`, `_s`, `_kmh`, `_ms`, `_vph`,
  `_pct`, `_cells`, `cells/step`.
* Převádí se jen v `units.py`: `vmax = round_half_up(v / (buňka/Δt))` a
  `buňka = floor(s / délka buňky)`, přesně podle tabulky „Převod na buňky“ v podkladech.
* Každý záznam v `data/*.json` má `provenance = {stav, overeno, zdroj, neoverene_polozky?, poznamka?}`.
  Schéma vynucuje, že `overeno: true` smí mít jen `stav: zmereno` bez neověřených položek.
* Parametry, které podklady neuvádějí, mají v YAML hodnotu `null` a komentář `TODO doplnit`.
  Vrstva, která je potřebuje, musí s jasnou chybou selhat, dokud nebudou doplněné. Totéž dnes
  dělá S7, protože chybí krok intenzity.

## 4. Rozhraní SimPy ↔ celulární automat

```mermaid
sequenceDiagram
    participant A as arrivals (Poisson)
    participant B as buses (JŘ)
    participant P as pedestrians + signal
    participant Q as sdílený stav
    participant C as ca_process (tick)
    A->>Q: Arrival(t, typ) do fronty na vstupu
    B->>Q: autobus k vložení / blokace zastávky
    P->>Q: stisk → prodleva → RED → GREEN
    loop každý tick k v čase (k + 0,5)·Δt
        C->>Q: přečti frontu, fázi semaforu, blokace
        C->>C: 1 vložení na vstupu, 2 maska blocked,<br/>3 přejíždění + spojení, 4 NaSch po pruzích,<br/>5 odebrání za koncem úseku
        C->>C: metrics.on_tick / on_exit, recorder.record(k, (k+1)·Δt)
    end
```

* **Automat je jediný proces SimPy**, který každý tick zavolá `yield env.timeout(Δt)`.
  Ticky leží na polovinách kroku, `(k + ½)·Δt`. Deterministické události v celých sekundách
  (vjezd autobusu, konec červené) se tak vždy zpracují před dalším tickem a pořadí nezávisí
  na tom, v jakém pořadí SimPy plánuje události ve stejném okamžiku.
* **Události stav jen mění, automat ho čte.** Fronta vozidel na vstupu, `PedestrianSignal.phase`
  a blokace stojících autobusů jsou sdílené objekty. Automat nikdy nevolá SimPy přímo.
* **Blokace** jsou maska `blocked[lane, cell]`, kterou NaSch bere jako překážku s nulovou
  rychlostí: buňka přechodu při červené, stojící autobus a konec levého pruhu.
* **Vstup:** pokud vstupní buňka není volná, vozidlo čeká ve frontě. Čekání se započítá do
  doby průjezdu, aby kolona sahající za začátek úseku neztratila poptávku.
* **Výstup:** vozidla za koncem úseku (P8) se odeberou a zaznamenají v `metrics.on_exit`.
* **Náhoda:** každý běh dostane jeden seed. `RandomStreams.from_seed` z něj přes
  `SeedSequence.spawn` vytvoří nezávislé generátory pro příjezdy, automat, chodce, autobusy a
  kamiony. Globální `random` ani `np.random.*` se nepoužívají a ruff je zakazuje (`TID251`).

## 5. Formát výstupu běhu (pro analýzu i 3D přehrávač)

Formát definuje `src/i43sim/export.py` (`FORMAT_NAME = "i43sim-run"`, `FORMAT_VERSION = 2`).
Verze 2 přidala `vehicles.parquet` a druh bodu (`kind`) v `meta.polyline`.

```
outputs/<label varianty>/run_<seed>/
├── meta.json             ExportMeta: verze formátu, scénář, seed, buňka, Δt, čas začátku,
│                         polyline osy (s_m, lat, lon, z_m), úseky (pruhy, limit),
│                         poloha semaforu a zastávek, typy vozidel, mapa souborů, celá konfigurace
├── trajectories.parquet  dlouhá tabulka, 1 řádek = 1 vozidlo × 1 zaznamenaný tick
├── vehicles.parquet      1 řádek = 1 vozidlo: příjezd ke vstupu, první a poslední tick, spoj autobusu
├── events.parquet        stisky tlačítka, začátek a konec červené, stání autobusů
├── occupancy.npz         husté pole tick × pruh × buňka pro časoprostorový diagram
├── timeseries.parquet    po ticích: vozidel na silnici, fronta před vstupem, nejdelší kolona a její čelo
└── metrics.json          RunMetrics
```

`trajectories.parquet`:

| sloupec | typ | jednotka / význam |
|---|---|---|
| `step` | int32 | index ticku k |
| `t_s` | float32 | (k + 1)·Δt [s] od `start_clock` (stav po aktualizaci) |
| `vehicle_id` | int32 | unikátní v rámci běhu |
| `kind` | uint8 | `VehicleKind`: 0 auto, 1 dodávka, 2 lehké nákladní, 3 nákladní sólo, 4 souprava, 5 autobus |
| `lane` | int8 | 0 = pravý (hlavní), 1 = levý (stoupací) |
| `head_cell` | int32 | buňka čela vozidla |
| `s_m` | float32 | staničení čela [m] = (head_cell + 1) · délka buňky |
| `speed_cells` | int8 | rychlost [buňky/krok] |
| `v_ms` | float32 | rychlost [m/s] |

`vehicles.parquet`: `vehicle_id`, `kind`, `t_arrival_s` (příjezd ke vstupu, tedy i do fronty
před ním), `t_enter_s` a `t_exit_s` (první a poslední zaznamenaný tick ve vozovce, `NaN` = na
konci běhu ještě jede), `trip` (id spoje GTFS u autobusů). Doba v systému = t − `t_arrival_s`.

`events.parquet`: `t_s`, `event`, `s_m`, `ref` (id spoje). Události jsou `button_press`,
`red_start`, `red_end`, `bus_enter`, `bus_stop_start`, `bus_bay_in`, `bus_bay_out` a
`bus_exit`. **Autobus v zálivu v `trajectories.parquet` chybí** (není ve vozovce), mezi
`bus_bay_in` a `bus_bay_out` ho je třeba kreslit v zálivu.

### 5.2 Formát pro 3D přehrávač (`i43sim.export_viewer`, „i43sim-viewer“ v1)

Prohlížeč Parquet bez velkých knihoven nepřečte. `uv run i43 export` proto převede adresář
běhu do statických souborů, které `viewer3d` načte přes `fetch` jako typová pole:

```
viewer3d/public/runs/
├── index.json               seznam běhů (id, scénář, seed, buňka, od–do, cesta k manifestu)
└── <id běhu>/
    ├── manifest.json        běh, rozvržení binárních souborů, body P0–P8 s popisem, úseky,
    │                        zastávky (kapacita zálivu), červené [od, do), stisky, autobusy v zálivu,
    │                        zóny kolon, osa (manifest.axis) a metriky běhu
    ├── frames_000.bin …     stavy vozidel, 600 ticků na soubor
    ├── vehicles.bin         tabulka vozidel (id, příjezd, vjezd, výjezd, typ)
    └── series.bin           časové řady z timeseries.parquet (on_road, entry_queue, queue_*_m)
```

Binární soubory jsou sloupce v little-endian, každý začíná na offsetu dělitelném 4. Manifest
pro každý sloupec uvádí `{"offset": bajty, "type": "u32|i32|f32|u8", "length": n}`.
Snímek (frame) `i` je v čase `frames.t0_s + i·frames.dt_s`, řádky snímku jsou
`offsets[i] … offsets[i+1]−1` (CSR):

| sloupec | typ | význam |
|---|---|---|
| `offsets` | u32[F+1] | začátky snímků v chunku |
| `id` | i32 | `vehicle_id` |
| `s` | f32 | staničení **čela** vozidla [m] |
| `v` | f32 | rychlost [m/s] |
| `kind` | u8 | typ vozidla (`manifest.vehicle_types`) |
| `lane` | u8 | 0 = pravý, 1 = levý (stoupací) pruh |

Ukázkový běh S0 (seed 43, 06:15–08:30, 8 100 ticků, 258 tis. řádků) má 3,9 MB. Volby
`--from/--to` vyříznou časový úsek.

Pravidla přehrávače (`viewer3d/src/scene/vehicles.ts`):

* Poloha ve 3D: `s` → osa z OSM převzorkovaná po 1 m (`manifest.axis`, `data/raw/osa_i43.json`),
  výška z DMR 5G vyhlazená klouzavým průměrem 11 m. Bez osy se použije 18 bodů z `usek.json`.
* Mezi ticky k a k+1 se `s`, rychlost a příčná poloha (změna pruhu) interpolují lineárně.
  Vozidlo, které v ticku k+1 chybí (výjezd za P8, vjezd do zálivu), se neinterpoluje: jede dál
  svou rychlostí, nebo u zálivu stojí. Vozidlo, které se v k+1 objeví (vjezd, výjezd ze
  zálivu), se kreslí od své první polohy.
* Vozidlo se kreslí od `s` dozadu v délce `vehicle_types[kind].length_m`. Šířka, výška vozidel,
  šířka pruhu (3,5 m) a tvar zálivu jsou jen vizuální, v datech nejsou.
* Semafor svítí červeně přesně v intervalech `signal.red` [od, do).

**Spouštění simulací z přehrávače.** V `npm run dev` má přehrávač panel „Simulace“.
Plugin dev serveru `viewer3d/sim-api.ts` nabízí `GET /api/scenarios`
(`uv run i43 scenarios --json`: scénáře, varianty a hodnoty parametrů) a `POST /api/run`.
Ten spustí `uv run i43 export --scenario … --variant … --seed … --set klíč=hodnota` a
vrátí id běhu, který se pak načte. Měnitelné parametry definuje `src/i43sim/catalog.py`
(`EDITABLE_PARAMS`). Dev server pustí jen tyto klíče s hodnotou deklarovaného typu a rozsahu,
proces spouští bez shellu a nanejvýš jeden najednou. Sloučenou konfiguraci znovu validuje
pydantic a `check_against`. Statický build zůstává čistý přehrávač.

Ověření (`npm run check-page` + `uv run python scripts/check_viewer.py`): vykreslené polohy
promítnuté zpět na osu se v 13 časech liší od `trajectories.parquet` nejvýš o 0,01 m (limit
± 1 buňka). Autobusy v zálivu sedí s intervaly `bus_bay_in/out`. Lampa semaforu v 1 016
časech (všechny hranice červených + 500 náhodných) odpovídá exportu. P2, P3, P4 a P6 leží
na staničení 1247,7, 1781,7, 1939,5 a 2489,9 m. Body z `usek.json` jsou na ose do 0,1 m.

## 6. Konfigurace a scénáře

`config/default.yaml` obsahuje oddíly `grid`, `window`, `vehicles`, `lanes`, `merge`, `signal`,
`buses`, `demand`, `speed_limits`, `experiment`, `metrics` a `output` (schéma `SimulationConfig`).

| Scénář | YAML | Varianty |
|---|---|---|
| S0 Výchozí stav | `overrides: {}` | 1 |
| S1 Bez semaforu | `signal.enabled: false` | 1 |
| S2 Bez spojení pruhů | `lanes.second_lane_end_point: P6` | 1 |
| S3 Zip × předčasné | sweep `merge.strategy` ∈ {zip, early} | 2 |
| S4 Odstup zelených | sweep `signal.min_green_gap_s` ∈ {60, 90, 120} | 3 |
| S5 Podíl kamionů | sweep `demand.heavy_share` ∈ {0,05; 0,15; 0,25} | 3 |
| S6 Rychlostní limit | sweep `speed_limits.climb_limit_kmh` ∈ {70, 90} | 2 |
| S7 Rostoucí intenzita | `demand.profile: constant`, 600–1800 voz/h po 100 (krok = volba rozlišení) | 13 |
| S8 Četnost stisků (rozšíření, otázka 2) | sweep `signal.pedestrian_rate_per_h` ∈ {15, 30, 60, 120} | 4 |
| S9 Podchod místo semaforu (otázky 1, 2) | `signal.enabled: false`, `pedestrians.underpass_point: P6` | 1 |

## 7. Roadmapa (kroky 2–10 ze zadání)

| Krok | Obsah | Moduly | Kontrola (test) |
|---|---|---|---|
| 2 Základní automat ✅ | 1 pruh, jedna v_max, uzavřený okruh | `ca.nasch` (`step_ring`), `ring`, `viz.fundamental`, `viz.spacetime` | hotovo, viz oddíl 8 |
| 3 Otevřená silnice ✅ | Poissonovy příjezdy, výstup, limity po úsecích | `road.*`, `events.arrivals`, `vehicles.*`, `engine`, `metrics`, `export`, `ca.nasch.step_open` | hotovo, viz oddíl 9 |
| 4 Dva pruhy a spojení ✅ | přejíždění, konec levého pruhu, zip × předčasné | `ca.lanes`, `engine` | hotovo, viz oddíl 10 |
| 5 Kamiony ✅ | délka 2–3 buňky (7,5 m), rychlost ve stoupání | `vehicles.types`, `ca.grade` | hotovo, viz oddíl 11 |
| 6 Semafor a autobusy ✅ | chodci, tlačítko, prodleva, červená, odstup zelených; spoje GTFS, zastávky v pruhu | `events.signal`, `events.buses`, `metrics` | hotovo, viz oddíl 12 |
| 7 Kalibrace a validace | p a rychlosti kamionů podle naměřených dob průjezdu | `notebooks/`, `experiments` | kolona vzniká ve špičce, ne mimo ni, a na správném místě |
| 8 Experimenty ✅ | S0–S9, 30 běhů, 95% IS; párové porovnání (`i43 compare`) | `experiments`, `cli batch`, `cli compare` | reprodukovatelnost: stejný seed dá stejný výsledek |
| 9 Vizualizace | časoprostorový diagram, animace shora, grafy scénářů; 3D přehrávač ✅ | `viz.*`, `export`, `export_viewer`, `viewer3d/` | 3D přehrávač hotový (oddíl 5.2, `viewer3d/README.md`); grafy scénářů zbývají |
| 10 Zpráva | zpráva a prezentace | `docs/` | – |

## 8. Výsledky kroku 2: NaSch na okruhu

Spuštění: `uv run i43 ring` (výstupy v `outputs/ring/`: `fundamental.png`, `fundamental.csv`,
`summary.json`, `spacetime_vmax3.png`, `spacetime_vmax3.npz`). Hodnoty v_max se odvozují
z limitů v `usek.json` (50 → 2 buňky/s, 90 → 3 buňky/s při 7,5 m), p = 0,2 pro auta
z `default.yaml`, seed z `experiment.base_seed`.

Nastavení: okruh 1 000 buněk, hustota po 0,01 voz/buňka, 1 000 zahřívacích a 2 000
měřených kroků na hustotu. Časoprostorový diagram: okruh 365 buněk (délka modelu),
rovnoměrný start s v = v_max při ρ = 0,2 (pod kritickou hustotou 1/(v_max+1) = 0,25).

| v_max | p | max. intenzita (simulace) | při hustotě | p = 0 analyticky |
|---|---|---|---|---|
| 2 buňky/s (54 km/h) | 0,2 | 1 505 voz/h | 41 voz/km | 2 400 voz/h |
| 3 buňky/s (81 km/h) | 0,2 | 1 778 voz/h | 28 voz/km | 2 700 voz/h |

Ověřeno testy (`tests/test_nasch.py`, `tests/test_ring_experiment.py`):

* jednotlivá pravidla (zrychlení, mezera, přibrzdění s četností p, pohyb),
* invarianty okruhu: stálý počet vozidel, žádné kolize, rychlost ≤ mezera, nikdo nepředjíždí,
* reprodukovatelnost: stejný seed dá stejný výsledek,
* p = 0: tok přesně q = min(ρ·v_max, 1 − ρ),
* v_max = 1: shoda s přesným řešením q = ½[1 − √(1 − 4(1 − p)ρ(1 − ρ))]
  (Schadschneider & Schreckenberg 1993) na ±0,005 voz/krok,
* p > 0: tvar diagramu (volná a kongestní větev, jediné maximum, pokles kapacity proti p = 0),
* kolony „z ničeho“: homogenní volný tok pod kritickou hustotou se při p = 0,2 rozpadne
  na zastavující vlny, při p = 0 ne.

Srovnání s kapacitou jednoho pruhu: hodnotu z literatury či TP pro I/43 je třeba **doplnit
se zdrojem** (TODO doplnit). Kapacita okruhu závisí na p, které se kalibruje v kroku 7
podle naměřených dob průjezdu, takže dnešní čísla jsou ověřením automatu, ne kalibrací.

## 9. Výsledky kroku 3: otevřená silnice

Spuštění: `uv run i43 run --scenario S0` (jemná mřížka: `--cell-length 2.5`). Výstupy
v `outputs/<varianta>/run_<seed>/` včetně `spacetime.png` (dlouhé běhy se agregují do
časových oken a ukazují průměrnou rychlost v buňce). Překreslení: `uv run i43 plot --run-dir …`.

Co vrstva 3 modeluje: jeden pruh v celé délce, limit po buňkách z úseků U1–U7 (buňka patří
úseku, který obsahuje její střed – shodně s referenčními mapami v `usek.json`, ověřeno
testem pro 7,5 i 2,5 m), délky vozidel v buňkách a zákonné 80 km/h pro nákladní a autobusy
z `vstupy.json`, Poissonovy příjezdy s intenzitou a mixem typů po čtvrthodinách (thinning),
frontu před vstupem (čekání se počítá do doby průjezdu) a výjezd za P8. Druhý pruh, sklon,
semafor a autobusy se zatím **nemodelují** – běh je vypíše a zapíše do `meta.json`
(`features_not_modelled`). Proto scénáře S1–S4 dávají ve vrstvě 3 totéž co S0.

Definice kolony pro metriky (`config/default.yaml` → `metrics`): vozidla jedoucí nejvýš
10 km/h s mezerami nejvýš 15 m. Je to volba modelu, ne měření – upřesnit při kalibraci.

| běh (seed 43, 06:30–08:30) | propustnost | průměrná doba průjezdu | zastavení / voz |
|---|---|---|---|
| S0, buňka 7,5 m | 586 voz/h | 188 s | 1,21 |
| S0, buňka 2,5 m | 586 voz/h | 171 s | 0,01 |
| S6 70 km/h, buňka 7,5 m | 586 voz/h | 188 s | 1,21 |
| S6 70 km/h, buňka 2,5 m | 586 voz/h | 177 s | 0,01 |

Zjištění:

* **Bez úzkého hrdla kolona nevzniká** – propustnost se rovná poptávce (~590 voz/h),
  doba průjezdu odpovídá volné jízdě. Kolony čekáme až od vrstvy 4 (spojení pruhů) a 6 (semafor).
* **Buňka 7,5 m nerozliší 70 a 90 km/h** – obě se zaokrouhlí na 3 buňky/s (81 km/h). Scénář S6
  proto musí běžet na buňce 2,5 m (70 → 8 buněk/s = 72 km/h, 90 → 10 = 90 km/h).
* **Počet zastavení silně závisí na mřížce**: při 7,5 m znamená každé náhodné přibrzdění
  −27 km/h a vozidla v hustším proudu často zastaví (1,21 zastavení na vozidlo i bez kolony);
  při 2,5 m je přibrzdění −9 km/h. Pro metriky „zastavení“ a scénář S6 doporučuji jemnou mřížku.

### Oprava jednotek ve vstupních datech

Ve `vstupni_data.json` (a tabulce na str. 8 podkladů) jsou čtvrthodinové hodnoty
`ctvrthodiny_voz_h` / „ekv. voz/h“ ve skutečnosti **počty vozidel za 15 minut**: součet čtyř
čtvrthodin dává přesně hodinovou intenzitu (7–8 h: 148,6 + 154,7 + 157,9 + 158,3 = 619,5 voz/h,
shodně pro všechny hodiny a typy vozidel). Pole „vozidel/15 min“ (39,5) je jejich čtvrtina.
`scripts/convert_raw.py` proto ukládá `total_vph = 4 × hodnota` (7:30 → 631,6 voz/h) a schéma
kontroluje, že čtvrthodiny dávají hodinové součty. Hodinové intenzity ani závěr podkladů
(7–8 h ≈ 620 voz/h) se tím nemění.

## 10. Výsledky kroku 4: dva pruhy a spojení

**Parametry z literatury** (`config/default.yaml` → `lanes`, `merge`; zdroje v `docs/zdroje.md`):

| parametr | hodnota | zdroj |
|---|---|---|
| pravidla přejíždění | T1 gap < l, T2 gap_o > l_o, T3 gap_o,back > l_o,back, T4 rand < p_change | Rickert et al. 1996 |
| varianta | asymetrická: návrat vpravo, kdykoli je bezpečný (bez T1) – platí pro kamiony a autobusy; osobní auta a dodávky zůstávají v levém (průběžném) pruhu a doprava jdou jen s podnětem T1 (`lanes.light_keep_right: false`) | Rickert 1996; jízda vpravo dle zákona 361/2000; vlastní pozorování 11/2026 |
| vjezd do stoupacího pruhu (P2) | jediný pruh z Lažan pokračuje rovně jako **levý** pruh (IP 20); pomalá vozidla (kamiony, autobusy) odbočí doprava, ostatní jedou rovně; jiný pruh vezme vozidlo jen tehdy, je-li jeho pruh hned za P2 plný a druhý volný (`lanes.entry_by_type`) | vlastní pozorování 11/2026: „při koloně nebo kamionech vpravo jedou auta vždy vlevo“ |
| l = l_o | v + 1 buňka | Rickert 1996 |
| l_o,back | v_max nejrychlejšího typu v buňce | Rickert 1996 (l_o,back = v_max) |
| p_change | 0,5 | Rickert 1996 testují 1 a 0,5; 0,5 tlumí „ping-pong“ ~5×, tok téměř beze změny |
| kamiony | nepřejíždějí doleva | zadání („kamiony se drží vpravo“) |
| zóna zipu | posledních 157,8 m před koncem pruhu: do levého pruhu se už nevjíždí | vyznačené spojení P3–P4 v `usek.json` |
| místo zipu | posledních 30 m před koncem pruhu (P4): tady se auta zleva zařazují, do té doby jedou oba pruhy (`merge.zip_merge_m`) | pravidlo zipu („bezprostředně před koncem pruhu“), zákon 361/2000 Sb.; volba modelu 4 buňky |
| zip 1:1 | 85 % řidičů v pravém pruhu pustí jedno auto zleva a pak mezeru zavře, 15 % nepustí nikoho (`merge.zip_compliance: 0.85`) | vlastní pozorování 11/2026 |
| předčasné zařazení | zákaz vjezdu + povinné zařazení posledních 402 m | InTrans 2015, s. 29 (¼ míle) |
| povinné zařazení | bez T1/T4; cílové buňky volné a gap_o,back ≥ v následníka | volba modelu – následník v NaSch v tomtéž kroku přibrzdí, kolize nehrozí |

Jediný pruh před P2 se v NaSch krokuje zvlášť (ne jako pravý pruh): čelní vozidlo jednopruhu
jede za vozidlem v pruhu, do kterého míří (nebo za tím, kdo ještě zadkem stojí v jednopruhu),
a po projetí P2 je v tom pruhu. Kolona kamionů v pravém pruhu proto neblokuje auta za nimi
(dřívější model je nechal stát v jednopruhu, dokud se pravý pruh neuvolnil).

Změna pruhu je samostatný dílčí krok před NaSch ve dvou průchodech (vlevo → vpravo včetně
povinných zařazení, pak vpravo → vlevo), aby se protisměrné přesuny nemohly srazit. Konec
levého pruhu je pro levý pruh blokovaná buňka.

**Výsledky** (seed 43, 06:30–08:30, buňka 7,5 m; `i43 run -s S3 [--demand-scale 1.57]`):

| běh | propustnost | doba průjezdu | změny pruhu / voz | povinná zařazení | max. kolona |
|---|---|---|---|---|---|
| S0 = zip, poptávka × 1 | 586 voz/h | 188 s | 0,40 | 140 | 38 m |
| S3 early, × 1 | 586 voz/h | 188 s | 0,25 | 102 | 45 m |
| S3 zip, × 1,57 (I50) | 943 voz/h | 194 s | 0,64 | 358 | 52 m |
| S3 early, × 1,57 | 944 voz/h | 194 s | 0,45 | 282 | 60 m |

**Zjištění:** ani při vysoké poptávce (×1,57 = návrhová 50. hodina TP 189) spojení pruhů
kolonu nevytvoří. Jednopruhová kapacita z fundamentálního diagramu je ~1 500 voz/h v obci
(54 km/h) a ~1 780 voz/h za spojením (81 km/h); poptávka je pod oběma a průjezd Lažany před
stoupáním je užší hrdlo než samotné spojení. Spojení se stane úzkým hrdlem, až když za ním
pojedou pomalé kamiony do kopce (vrstva 5: rychlost souprav 37–45 km/h → kapacita pruhu
klesne) nebo když ho zpětně zahltí kolona od semaforu (vrstva 6). Rickert et al. upozorňují,
že asymetrický model mění pruhy asi 10× častěji než skuteční řidiči – p_change se proto
kalibruje v kroku 7.

## 11. Výsledky kroku 5: kamiony ve stoupání

**Model** (`ca.grade`, `config/default.yaml` → `grade`): každé sólo nákladní vozidlo,
souprava a autobus si při vjezdu vylosuje jednu udržitelnou rychlost do kopce. Ta platí jako
horní mez v_max, dokud má vozidlo čelo ve stoupacím pruhu P2–P4 (průměrný sklon 5,54 %).

| parametr | hodnota | zdroj |
|---|---|---|
| plně naložená souprava | U(37; 45) km/h | podklady §7: výkonový model 40 t / 330 kW (min. 38,9, průměr ve stoupacím pruhu 43,1 km/h); AASHTO 120 kg/kW: 5–6 % → 43–37 km/h |
| podíl plně naložených souprav | 0,5 | podklady §7 – čistý předpoklad, NEOVĚŘENO |
| ostatní těžká (souprava 25 t, sólo 18 t, autobus 15 t) | U(50; 60) km/h | podklady §7: min. 51,6–52, průměr 56,8–59,3 km/h |
| dodávka, lehké nákladní | bez omezení | výkonový model: dodávka vystoupá na 90 km/h |
| úsek | P2–P4 (s 1 247,7–1 939,5 m) | `vstupy.json`: „rychlost soupravy ve stoupacím pruhu“ |
| převod na buňky | náhodné zaokrouhlení v každém kroku | volba modelu (viz níže) |

Fáze zpomalování a zrychlování z vypočtených profilů se nemodelují. NaSch mění rychlost
po celých buňkách okamžitě a u spojení P3–P4, kde se rozhoduje o koloně, jede souprava podle
profilu už ustálenou minimální rychlostí (39–40 km/h).

**Diskretizace.** Při buňce 7,5 m je 37–45 km/h jen 1,4–1,7 buňky/s. Zaokrouhlení na celé
číslo by dalo 27 nebo 54 km/h, takže se mez `f` v každém kroku zaokrouhlí náhodně:
`⌊f⌋ + 1` s pravděpodobností `f − ⌊f⌋`. Střední mez je pak přesně `f`, což ověřuje test
osamělé soupravy při p = 0 (40 ± 3 % km/h na obou mřížkách). Varianta
`vmax_rounding: nearest` (stejné pravidlo jako u limitů) dá při 7,5 m 27 km/h. Náhodné
přibrzdění NaSch platí i ve stoupání, takže průměrná volná rychlost kamionu je asi `f − p`
buněk/s. To je o ~8 km/h méně při 7,5 m a o ~2,7 km/h při 2,5 m (p = 0,3). Kalibruje se
v kroku 7.

**Výsledky** (seed 43, 06:30–08:30; „těžká“ = průměrná rychlost vozidel s mezí ve stoupání
včetně vzájemného ovlivnění; cíl podle mixu ≈ 50 km/h před přibrzděním):

| běh | buňka | doba průjezdu | max. kolona (čelo) | zastavení / voz | těžká / ostatní ve stoupání |
|---|---|---|---|---|---|
| S0 (zip), × 1 | 7,5 m | 192 s (vrstva 4: 188 s) | 52 m (s = 1 928, u P4) | 2,00 | 37 / 73 km/h |
| S0 (zip), × 1 | 2,5 m | 173 s (vrstva 4: 171 s) | 20 m (vstup) | 0,02 | 45 / 84 km/h |
| S3 early, × 1 | 7,5 m | 197 s | 98 m (s = 1 868) | 3,15 | 36 / 66 km/h |
| S3 zip, × 1,57 | 7,5 m | 200 s | 82 m (s = 1 890) | 4,11 | 37 / 69 km/h |
| S3 early, × 1,57 | 7,5 m | 209 s | 82 m (s = 1 665) | 6,49 | 37 / 59 km/h |
| S3 zip, × 1,57 | 2,5 m | 180 s | 38 m (s = 1 910) | 0,04 | 43 / 81 km/h |
| S3 early, × 1,57 | 2,5 m | 183 s | 38 m (s = 1 780) | 0,05 | 44 / 72 km/h |
| S5 kamiony 5 / 15 / 25 % | 2,5 m | 172 / 176 / 180 s | 20 / 32 / 68 m (u P4 od 15 %) | ≤ 0,04 | 46 / 45 / 44 km/h |
| S6 limit 70 / 90 km/h | 2,5 m | 179 / 173 s | 20 / 20 m | ≤ 0,02 | 44 / 45 km/h |

**Zjištění:**

* Kolona se teď tvoří u konce stoupacího pruhu (čelo 10–30 m před P4). Auta se tam musí
  zařadit za pomalé soupravy. Kolona roste s podílem kamionů i s poptávkou. Na kapacitu
  spojení to ale zatím nestačí: propustnost se rovná poptávce a doba průjezdu vzroste jen
  o 2–12 s.
* Zip vychází lépe než předčasné zařazení: kratší doba průjezdu (200 vs 209 s při ×1,57 na
  7,5 m) a méně zastavení. Předčasné zařazení posouvá kolonu proti směru (čelo u s ≈ 1 665
  až 1 868 m) a auta jedou za kamiony v pravém pruhu delší úsek (rychlost ostatních ve
  stoupání 59 vs 69 km/h).
* **Mřížka 7,5 m je pro kamiony ve stoupání příliš hrubá.** Souprava s mezí 1–2 buňky/s
  a p = 0,3 často na jeden krok zastaví (v = 0). Vzniká umělé „stop-and-go“: 2–6 zastavení
  na vozidlo proti 0,02–0,05 při 2,5 m a delší „kolony“. Při 2,5 m je průměrná rychlost
  těžkých 43–46 km/h, blízko cíli. **Pro vrstvy 5–6 a pro S5/S6 doporučuji buňku 2,5 m.**
  Výchozí 7,5 m zůstává kvůli zadání.

## 12. Výsledky kroku 6: semafor pro chodce a autobusy

### Semafor (`events.signal`, `config/default.yaml` → `signal`)

Řízení odpovídá izolovanému přechodu na výzvu podle TP 81 (MD ČR, III. vydání 2015). Vzorem
je projekt SSZ Psáry PS.02 (DIP Marek 2017): „přechod chodců je pouze na výzvu; pokud na něj
není nárok, svítí pro vozidla trvale zelená“ a „výzva po uplynutí minimální délky hlavní fáze
se může realizovat ihned“.

| parametr | hodnota | zdroj |
|---|---|---|
| červená pro auta | **17 s** | DP Londin 2022, s. 81: „dle dopravního průzkumu délka červeného signálu 17 vteřin“, zelená chodců 7 s (zadání uvádělo cca 10 s) |
| prodleva po stisku | 3 s | žlutá 3 s, SSZ Psáry příl. 3.e (TP 81) – doměřit |
| min. odstup červených (zelená pro auta) | 30 s | SSZ Psáry příl. 3.4: min. délka fáze vozidel před fází chodců N2 = 30 s; S4 zkouší 60/90/120 s |
| průběh stisků v čase | špička 7:00–8:30 | vlastní pozorování (11/2026): cesta na zastávku, děti do školy |
| četnost stisků mimo / ve špičce | 30 / 60 za h | **předpoklad bez podkladu**; S8 zkouší ve špičce 30/60/120/240 /h, kalibrovat |

Stisky tvoří nehomogenní Poissonův proces (thinning). Jeden stisk zastupuje skupinu chodců,
kteří se u přechodu nakupí (Londin 2022, s. 80). Stisk během zelené vyvolá výzvu. Červená
začne v čase `max(stisk + prodleva, konec poslední červené + min. odstup)`. Stisky během výzvy
nebo červené obslouží tatáž fáze. Při červené je buňka přechodu (P6) blokovaná; test ověřuje
na trajektoriích, že nikdo neprojede na červenou, i dodržení odstupu.

### Autobusy (`events.buses`, `buses.bay_capacity`)

Spoje IDS JMK z GTFS vjíždějí podle jízdního řádu: linka 301 na začátku úseku, 313 od Újezdu
(s ≈ 158) a 152 od ZŠ Lipůvka (s ≈ 2 431) z boční silnice, když jsou buňky volné a vozidlo
za nimi nemusí brzdit. Na každé zastávce za vjezdem stojí U(15; 40) s.

* **Všechny tři zastávky (Lažany, rozcestí Újezd; Lažany; Lipůvka) jsou v zálivu** (vlastní
  pozorování 11/2026). Autobus zastaví
  v pruhu u zastávky, zajede do zálivu (zmizí z vozovky) a po stání vyjede zpět. Řidiči ho
  pouštějí (Londin 2022, s. 27), takže mu stačí volné buňky.
* **Záliv v Lipůvce je malý** (u křižovatky hned za semaforem) a vejde se do něj jeden autobus.
  Druhý autobus zastaví v pruhu a blokuje provoz (pozorování; Londin 2022, s. 27 a 48: „druhý
  autobus … zasahuje do vozovky“). Kapacita zálivu v Lažanech (1) je předpoklad.
* „Lažany, rozcestí Újezd“ je zastávka na znamení, také v zálivu (pozorování). Autobus v modelu
  staví vždy, protože počet cestujících neznáme.

### Kde kolona vzniká (metrika)

Kolona (v ≤ 10 km/h, mezery ≤ 15 m) se přiřadí úseku, kde bylo její čelo, *když vznikla*:
Lažany P0–P2, spojení P2–P5, semafor P5–P6, za přechodem P6–P8. Tuto příčinu si nese, dokud
se nerozpustí (sleduje se přes svá vozidla z kroku do kroku). Jinak by se rozjíždějící kolona,
jejíž čelo couvá proti směru, připsala úseku před skutečnou příčinou.

### Výsledky (seed 43, 06:30–08:30, poptávka × 1; průměrná / max. délka kolony podle místa vzniku)

| běh | buňka | doba průjezdu | Lažany | spojení | semafor | za přechodem | červená |
|---|---|---|---|---|---|---|---|
| S0 | 7,5 m | 197 s | 3,4 / 90 m | 2,2 / 60 m | 4,2 / 82 m | 1,0 / 82 m | 17,9 % |
| S1 bez semaforu | 7,5 m | 194 s | 3,3 / 90 m | 2,4 / 60 m | 0,7 / 38 m | 0,7 / 128 m | – |
| S8 špička 30 / 60 / 120 / 240 stisků/h | 7,5 m | 198 / 197 / 198 / 199 s | ~3,4 m | ~2,5 m | 3,8 / 4,2 / 5,5 / 6,3 m | ~1 m | 11 / 18 / 24 / 29 % |
| S0 | 2,5 m | 178 s | 2,3 / 90 m | 0,0 / 18 m | 4,0 / 82 m | 0,5 / 132 m | 17,9 % |
| S1 bez semaforu | 2,5 m | 175 s | 2,2 / 92 m | 0,1 / 30 m | 0,1 / 45 m | 0,4 / 80 m | – |
| S8 špička 240 stisků/h | 2,5 m | 181 s | 2,6 m | 0,1 m | 7,0 / 75 m | 0,6 m | 28,8 % |

Propustnost se ve všech bězích rovná poptávce (~587 voz/h). Před zavedením zálivů (zastávky
v pruhu) dominovaly kolony za autobusy (Lažany 7,5 m, za přechodem 7,1 m průměrně); se zálivy
klesly na 2–3 m a ~1 m.

**Otázka 2 – kolik propustnosti ubírá semafor** (dřívější běh s červenou 10 s, konstantní
poptávka 2 000 voz/h nad kapacitou, bez autobusů, 3 seedy, 1 h; s červenou 17 s bude úbytek větší):

| stisků/h | 0 | 15 | 30 | 60 | 120 | 240 |
|---|---|---|---|---|---|---|
| červená [% času] | 0 | 3,9 | 7,2 | 12,7 | 18,9 | 23,6 |
| propustnost, buňka 7,5 m [voz/h] | 1 407 | 1 393 | 1 376 | 1 330 | 1 252 | 1 206 |
| průměrná kolona od semaforu / u spojení [m] | 19 / 26 | 30 / 60 | 51 / 174 | 79 / 291 | 117 / 362 | 149 / 394 |
| propustnost, buňka 2,5 m [voz/h] | 1 085 | 1 099 | 1 096 | 1 090 | 1 098 | 1 093 |

**Zjištění:**

* Při dnešní poptávce je v Lipůvce hlavní příčinou kolon **semafor**, ale kolony jsou krátké
  (průměr ~4 m, max. ~80 m) a doba průjezdu roste jen o ~3 s. Spojení pruhů skoro nic.
* Semafor ubírá propustnost, až když je silnice nasycená (buňka 7,5 m: −2 % při 30 stiscích/h,
  −14 % při 240 /h). Kolona od semaforu se pak vzdouvá až ke spojení pruhů.
* Buňka 2,5 m má s p = 0,2 kapacitu jen ~1 090 voz/h; DP Londin 2022 naměřil v Lipůvce
  ~1 300–1 400 voz/h (vlastní fundamentální diagram, s. 60–62, hustota kolony ~76 voz/km).
  Buňka 7,5 m (~1 400 voz/h) tomu odpovídá lépe; **p pro jemnou mřížku je třeba zkalibrovat**.
* **Srovnání s měřením (ne validace).** Data DP Londin 2022 jsou měření z doby covidu: časy zdržení byly tehdy kvůli covidu menší než dnes a v současnosti je nelze ověřit. Bereme je striktně jen jako srovnání s daty z reálného měření, ne jako ověření ani kalibraci modelu.
  Londin 2022 (tab. 3, Google Maps,
  pondělí ráno, směr Svitavy → Brno, uloženo v
  `data/validation/londin2022_zdrzeni_pondeli_rano.csv`) uvádí zdržení 5–7 min mezi 7:00 a 8:00
  a omezený provoz v délce 4,5–5,9 km. Model dává ~5 s a kolony do ~100 m. Při poptávce
  ~630 voz/h a kapacitě s 17 s červenou kolem 1 000–1 250 voz/h kolona nemá z čeho růst.
  Pro krok 7 tedy zbývají hypotézy:
  * pondělní poptávka je výrazně vyšší než průměr Po–Čt ve `vstupy.json`,
  * skutečná četnost stisků a odstup červených dávají mnohem víc červené než model,
  * kapacitu snižuje něco, co model nemá: zpětné vzdutí od Kuřimi a okružní křižovatky
    (zadání ho vylučuje), odbočování a připojování u II/379 (P7) a chodci na neřízené zebře
    v Lipůvce (s = 2 329) a v Lažanech (s = 809).

### Kdy vznikne kolona až do Lažan (S7, otázka 5)

Validační cíl (vlastní pozorování 11/2026): v pondělí, někdy v úterý, začíná kolona v půlce
Lažan, někdy už před nimi, a táhne se až do Lipůvky. Je to proměnlivé podle dne a týdne.
Podle DP Londin 2022 (tab. 3) je v pondělí 7:00–8:00 omezený provoz v délce 4,5–5,9 km
a zdržení 5–7 min. Jde o měření z doby covidu (časy byly menší než dnes, dnes neověřitelné),
proto jen pro srovnání.

S7, konstantní poptávka 600–1 800 voz/h po 100 voz/h (krok je volba rozlišení), seed 43:

| poptávka [voz/h] | 600 | 900 | 1 100 | 1 200 | 1 300 | 1 500 | 1 800 |
|---|---|---|---|---|---|---|---|
| 7,5 m: propustnost [voz/h] | 584 | 889 | 1 083 | 1 177 | 1 212 | 1 220 | 1 211 |
| 7,5 m: doba průjezdu [s] | 196 | 208 | 221 | 251 | 450 | 923 | 1 518 |
| 7,5 m: kolona od semaforu sahá až po s [m] | 1 942 | 1 935 | 1 860 | 1 710 | **352** | 562 | 720 |
| 2,5 m: propustnost [voz/h] | 584 | 891 | 1 076 | 1 072 | 1 083 | 1 074 | 1 083 |
| 2,5 m: doba průjezdu [s] | 179 | 186 | 255 | 616 | 878 | 1 390 | 1 894 |
| 2,5 m: kolona od semaforu sahá až po s [m] | 2 332 | 2 272 | 1 855 | 2 172 | 1 950 | 1 992 | 1 942 |

* **Buňka 7,5 m** má s 17 s červenou kapacitu ~1 215 voz/h, blízko ~1 300 voz/h naměřeným
  v Lipůvce (DP Londin 2022, s. 60–62). Od ~1 300 voz/h se kolona od semaforu vzdouvá přes
  stoupání **až do Lažan**, jak to pozorujeme v pondělí ráno.
* **Buňka 2,5 m** má s p = 0,2 kapacitu jen ~1 075 voz/h, takže kolona vzniká už na
  vstupu a k semaforu se nedostane. To je špatné místo. Pro vrstvy 5–6 jsem dříve doporučoval
  2,5 m kvůli kamionům, ale proti naměřené kapacitě odpovídá lépe **7,5 m (výchozí ze
  zadání)**. 2,5 m by potřebovala kalibraci p.
* Poptávka podle `vstupy.json` (CSD 2025 × TP 189, průměr Po–Čt) je ~620–630 voz/h. Aby
  model vytvořil pozorovanou kolonu, potřebuje ~1 300 voz/h, tedy dvojnásobek, ale blízko
  odhadu zadání (~1 200 voz/h). Možná vysvětlení: profil TP 189 podceňuje ranní špičku na
  dojížďkové trase; sčítání měří průjezd, ne poptávku; podíl směru 60 % je předpoklad;
  pondělí je silnější než průměr. **Pro kalibraci je nejdůležitější vlastní počítání aut
  směrem na Brno po 5 min** (ideálně v pondělí, před Lažany nebo na začátku Lažan, kde je
  ještě volný tok).
* Úsek „Lažany“ ukazuje dosah 0 m vždy. Vozidla tam vjíždějí z fronty před vstupem pomalu,
  takže na samotném vstupu vzniká krátká „kolona“. Pro otázku 1 se proto používají úseky
  spojení a semafor.

## 13. Chování řidičů a přítok z II/379 (vlastní pozorování 11/2026)

Model doplňuje čtyři jevy, které jsme na úseku pozorovali. Podíly a pravděpodobnosti nikdo
neměřil. Jsou to **předpoklady**, v `config/default.yaml` jsou tak označené a jdou měnit
i v panelu „Simulace“ přehrávače.

| jev | implementace | parametr (výchozí) | zdroj |
|---|---|---|---|
| řidiči se „vřezávají“ zprava už před zipem | `ca.lanes`: řidič s `TRAIT_CUT_IN` se od `cut_in_distance_m` před zónou zipu (P3) zařazuje jako při povinném zařazení. Stačí mu volné buňky a vozidlo za ním musí stihnout zabrzdit (`gap ≥ v_back`), takže brzdí to za ním. | `merge.cut_in_share` 0,15; `cut_in_distance_m` 150 m | pozorování; podíl předpoklad |
| kamiony a autobusy jedou levým stoupacím pruhem a zařadí se až na konci | `TRAIT_LEFT_HEAVY`: těžké vozidlo nebo autobus smí přes `trucks_keep_right` vlevo (předjíždí pomalejší kamion) a dobrovolně se nevrací, zařadí se až v zóně zipu | `lanes.heavy_left_share` 0,25 | pozorování; podíl předpoklad |
| semafor je v 6:45–8:00 častější (škola, autobusy) | špička stisků 6:45–8:00 se 120 stisky/h. K tomu cestující, kteří vystoupí z autobusu na zastávce Lipůvka (40 m za přechodem), dojdou zpět a s pravděpodobností 0,7 stisknou tlačítko 15–45 s po zastavení. | `signal.pedestrian_peak_*`, `bus_press_*` | pozorování; četnosti předpoklad |
| auta z vedlejší silnice zprava (II/379 od Tišnova, P7) a ochota je pouštět | samostatný Poissonův proud ve frontě u STOP. Vozidlo vjede, když jsou buňky volné a vozidlo za ním nemusí brzdit (`side_entry_ok`). Nejbližší vozidlo před zaústěním (do 30 m), které může zastavit a má `TRAIT_COURTEOUS`, zastaví a pustí jedno auto i na zelenou. | `side_road.*`: přítok 29 % hlavního proudu, kamion/bus 0,3, ostatní 0,03 | intenzita i ochota předpoklad (CSD dává jen 14,3 %) |

**Intenzita přítoku z II/379: 29 % poptávky hlavního proudu (předpoklad, 11/2026).** Úsek
CSD 2025 6-0360 (mezi zaústěním II/379 od Tišnova a vyústěním II/379) má SV 18 290 voz/den,
úsek 6-0370 (Lažany) 16 007 voz/den. Rozdíl 2 283 voz/den (14,3 % hlavního proudu) je ale
jen čistý rozdíl přijíždějících a odbočujících na II/379, skutečný přítok od Tišnova je
vyšší. Podle vlastního pozorování (11/2026) odtud jezdí podstatně víc aut, proto model
počítá s ~2× (`side_road.demand_share_of_main: 0.29`, ve špičce ~330–375 voz/h; 50 % přetížilo
jednopruh za P7 a kolona rostla přes 5 km i s podchodem; `null` vrátí
hodnotu ze sčítání). Doměřit ranním sčítáním na II/379. Ranní průběh je stejný jako na I/43. Shodný průběh je předpoklad. Podle OSM je zaústění
12,6 m **za** přechodem se semaforem (P6 2 489,9 m, P7 2 502,5 m). Kdyby šlo o jinou
silnici před semaforem, stačí změnit `side_road.point`.

Vozidla z II/379 mají `TRAIT_SIDE_ROAD` a do metrik koridoru (doba průjezdu, propustnost)
se nepočítají. Hlásí se zvlášť: `n_side_vehicles`, čekání u STOP (`side_wait_*`) a počet
pouštění (`n_courtesy`). Vřezávání počítá `n_cut_ins` a stisky od cestujících
`n_bus_presses`. Fronta na II/379 je v `timeseries.side_queue` a přehrávač ji ukazuje.
Chování každého vozidla (`trait`) je ve `vehicles.parquet` a v kartě vozidla v přehrávači.
Náhoda pro chování má vlastní proud `RandomStreams.behavior` a přítok proud `side`. Ostatní
proudy se tím nemění.

**Dopad** (průměr 3 seedů 43–45, buňka 7,5 m; „bez“ = vřezávání 0, kamiony vlevo 0,
bez II/379, špička 60 stisků/h, bez stisků z autobusů):

| běh | doba průjezdu | propustnost koridoru | červená | průměrná kolona semafor / spojení | vřezání | z II/379 (čekání, pouštění) |
|---|---|---|---|---|---|---|
| S0 bez | 197 s | 603 voz/h | 17,2 % | 0,2 / 0,1 m | 0 | – |
| S0 s novým chováním | 199 s | 604 voz/h | 23,1 % | 0,5 / 0,2 m | 52 | 169 (1,8 s; 2) |
| S7 1 200 voz/h bez | 254 s | 1 201 voz/h | 17,2 % | 7,4 / 5,9 m | 0 | – |
| S7 1 200 voz/h s novým chováním | **662 s** | 1 077 voz/h | 23,1 % | 21,2 / 20,5 m | 66 | 318 (4,1 s; 10) |
| S7 1 300 voz/h bez | 483 s | 1 230 voz/h | 17,2 % | 8,1 / 7,8 m | 0 | – |
| S7 1 300 voz/h s novým chováním | **991 s** | 1 066 voz/h | 23,3 % | 22,7 / 22,6 m | 38 | 346 (3,5 s; 10) |

* Při dnešní poptávce (~600 voz/h) se doba průjezdu skoro nemění. Silnice má rezervu
  a mezery na II/379 jsou dost velké.
* U nasycené silnice nové chování posune kapacitu koridoru z ~1 215 na ~1 070 voz/h
  (−12 %). Kolona do Lažan proto vznikne už při ~1 200 voz/h, ne až při 1 300. Pod červenou
  a za ní se navíc zařazuje ~170 voz/h z II/379, které za přechodem soupeří o stejný pruh.
* Pouštění z II/379 je vzácné (~10 za 2 h), protože vozidlo ho nabídne jen, když je
  nejblíž zaústění a fronta na II/379 čeká. Každé pouštění ale znamená zastavení na zelenou.

## 14. Výchozí simulace 6–10 h, chodci, parkoviště a vedlejší silnice (11/2026)

### Výchozí nastavení (S0 a všechny scénáře, které ho nepřepisují)

| parametr | hodnota | zdroj |
|---|---|---|
| okno | zahřívání 5:45–6:00, měří se **6:00–10:00** (4 h) | zadavatel |
| podíl kamionů (`demand.heavy_share`) | ze sčítání (null): ráno ~8 % těžkých (~5,6 % souprav, ~2,3 % sólo), ~82 % osobních aut | CSD 2025 × TP 189; 13 % bylo podle zadavatele moc |
| časový násobek poptávky (`demand.scale_profile`) | 5:45–6:00 ×1,4 (zahřívání); 6:00–6:30 ×1,7 (~825 voz/h); **6:30–8:15 ×2,05** (1 130–1 300 voz/h); 8:15–9:00 ×1,45; 9:00–10:00 ×1,0 | zadavatel 11/2026: v 6:30 už ≥ 1 100 voz/h, 6:00–6:30 ~820 voz/h (vlastní pozorování: kolem 6:25 se stojí u druhé zastávky v Lažanech); dříve 5:45–6:45 ×1,4 a špička od 6:45; ostatní hodnoty předpoklad |
| poptávka po 8:45 | hodinové hodnoty `vstupy.demand.hourly` (TP 189), stejné ve 4 čtvrthodinách | kvartálový profil v datech končí 8:45 |
| stání autobusu na zastávce (`buses.dwell_time_s`) | 30–50 s (rovnoměrně) | zadavatel 11/2026 (dříve 15–40 s z `vstupy.json`); předpoklad, doměřit |

Výsledná poptávka je 641 voz/h v 6:00, 1 123–1 235 voz/h v 6:45–8:15 (průměr ~1 200), ~815 voz/h v 8:15–9:00
a 605 voz/h v 9:00–10:00. Test `test_demand_time_factors_and_extension_to_10` hlídá, že
špička je nejvyšší a 9–10 h nejnižší.

### Vedlejší silnice, parkoviště a odbočení (`events.accesses`)

| vjezd / odbočka | poloha | strana | odbočuje | přijíždí | zdroj polohy |
|---|---|---|---|---|---|
| II/379 od Tišnova | P7 (2 502,5 m) | vpravo | – | 14,3 % hlavního proudu (CSD 2025) | usek.json |
| parkoviště naproti zastávce | P6 − 10 m (2 479,9 m) | vlevo | 3 % aut a dodávek | – | zadavatel („10 m před semaforem“) |
| místní komunikace u přechodu | ZEBRA_LIP (2 329,2 m) | vlevo | 1 % | 1 % hlavního proudu | zadavatel |

Podíly odbočení a přítoku vlevo jsou předpoklady („extrémně malý podíl“ = 1 %).

* **Odbočení vlevo** zastaví vozidlo v buňce odbočky. Odbočí, až v protisměru bude mezera
  aspoň 4,1 s (HCM 6th ed., Exhibit 20-11, levé odbočení z hlavní komunikace). Do té doby
  stojí v jediném pruhu a zdržuje vozidla za sebou. Protisměr se nesimuluje po buňkách. Je to
  virtuální Poissonův proud s intenzitou (1 − 0,6) / 0,6 × poptávka našeho směru (směrové
  podíly ve `vstupy.json`) a vlastním proudem náhody `oncoming`.
* **Vyjíždění zleva** potřebuje mezeru v našem pruhu (`side_entry_ok`) i v protisměru,
  aspoň 7,1 s (HCM, levé odbočení z vedlejší komunikace). Z II/379 vpravo stačí mezera
  v našem pruhu.
* **Pouštění** funguje na všech vjezdech. Nejbližší vozidlo do 45 m před vjezdem, které je
  ochotné (kamion nebo autobus 0,45, ostatní 0,12, předpoklad) a stihne zastavit, zastaví
  a pustí jedno vozidlo, i na zelenou. Proti verzi z oddílu 13 je pouštění častější
  (zadavatel: „auta úplně nepouští“).
* **Parkoviště**: odbočující vozidlo zaparkuje (`parked` v časové řadě). S pravděpodobností
  0,8 jde řidič za 30–90 s k přechodu se semaforem a přejde na zastávku (předpoklad P+R).

### Chodci (`events.pedestrians`)

Chodci jsou skupiny po 1–3 lidech (předpoklad) s rychlostí 1,0–1,5 m/s. Přecházejí vozovku
širokou 7 m. Každá skupina se zaznamená do `pedestrians.parquet` (příchod, začátek a konec
přecházení, směr, původ) a přehrávač ji vykreslí.

* **Přechod se semaforem (P6):** skupina, která přijde na zelenou pro auta, stiskne tlačítko
  a čeká. Na červenou pro auta smí vyjít během zelené chodců (7 s, DP Londin 2022, s. 81).
  Kdo přijde později, počká a stiskne znovu. Četnost: 30 skupin/h, ve špičce 6:45–8:15
  120/h (předpoklad), k tomu cestující z autobusů v Lipůvce a řidiči z parkoviště.
* **Zebra v Lipůvce (ZEBRA_LIP):** auta dávají přednost. Skupina vyjde, když na přechodu
  nestojí vozidlo a nejbližší přijíždějící vozidlo stihne zastavit (mezera ≥ rychlost).
  Dokud jsou lidé na vozovce, buňka přechodu je pro náš pruh blokovaná. Další lidé se
  přidají k těm, kdo už přecházejí. Četnost 15 skupin/h, ve špičce 60/h (předpoklad).
* Test ověřuje, že na semaforu nikdo nevyjde mimo zelenou chodců a přes zebru neprojede
  žádné vozidlo, dokud jsou na ní lidé.

### Výsledek výchozího běhu S0 (průměr seedů 43–45, buňka 7,5 m; při špičce ×1,8 a 13 % kamionů – aktuální hodnoty v oddílu 15)

| veličina | hodnota |
|---|---|
| průměrná doba průjezdu Lažany → vyústění II/379 | **549 s** (≈ 9 min) |
| propustnost koridoru (bez vozidel z vedlejších silnic) | 819 voz/h |
| nejdelší kolona / nejvíc aut před vstupem do modelu | 1 490 m / 163 aut (kolona sahá **před Lažany**) |
| kolona způsobená semaforem dosahuje až po | s ≈ 168 m (začátek Lažan) |
| červená pro auta | 23,5 % času, 199 stisků za 4 h, 13 od cestujících z autobusů |
| chodci P6 / zebra | 694 / 258 lidí; čekání 14,4 s / 3,4 s |
| z II/379 a místní komunikace | 509 vozidel, čekání 3,6 s, pouštění 40× |
| odbočení na parkoviště / do ulice | 92 / 32, čekání na mezeru v protisměru 2,2 s |
| vřezávání před zipem | 153 |

S časovým násobkem poptávky (1,8 ve špičce) už výchozí simulace ukazuje pondělní obraz:
kolona od semaforu přes stoupání do Lažan a fronta před vstupem do modelu. Délka kolony je
citlivá na předpoklady o poptávce a chodcích. Kalibrace podle vlastních počtů (oddíl 12) je
proto dál nejdůležitější další krok.

## 15. Semafor × podchod (S9) – o kolik semafor zhoršuje kolony

**Scénář S9 „Podchod místo semaforu“** vypíná semafor na výzvu v P6
(`signal.enabled: false`). Chodci jdou v P6 podchodem (`pedestrians.underpass_point: P6`):
pěší, cestující z autobusů i řidiči z parkoviště. Podchod neblokuje vozovku, chodci nečekají
a jejich cesta je delší o schodiště nebo rampy (`underpass_extra_m` = 40 m, předpoklad).
Zebra v Lipůvce, parkoviště, vedlejší silnice, autobusy a poptávka zůstávají jako v S0.

**Metoda.** `uv run i43 compare -s S0 -s S9 -n 10` spustí oba scénáře se stejnými 10 seedy
(`experiments.run_seeds`, SeedSequence z `base_seed` 43). Stejné seedy dávají stejné příjezdy
aut, chodců a autobusů, liší se jen semafor a podchod (společná náhodná čísla). Pro každou
metriku se spočte 95% interval spolehlivosti **párového rozdílu** S9 − S0 (Student t,
`experiments.compare_paired`). Úplná tabulka je v `outputs/compare/S0_S9.csv`.

**Výchozí simulace 6–10 h** (špička ~1 200 voz/h, mix vozidel ze sčítání), 10 párů:

| metrika | S0 semafor | S9 podchod | rozdíl S9 − S0 [95% IS] |
|---|---|---|---|
| průměrná doba průjezdu (vč. čekání před Lažany) | 647 s | **233 s** | −414 s [−470; −357] |
| z toho na silnici | 461 s | 230 s | −231 s [−241; −221] |
| propustnost koridoru | 847 voz/h | 848 voz/h | +1 [−0; +3] |
| nejdelší kolona | 1 822 m | 482 m | −1 340 m [−1 515; −1 164] |
| nejvíc aut před vstupem (kolona za Lažany) | 230 | 14 | −216 [−254; −178] |
| průměrná kolona vzniklá v Lipůvce před P6 | 12,9 m | 4,0 m | −9,0 m [−10,9; −7,0] |
| průměrná kolona u spojení pruhů | 12,2 m | 2,9 m | −9,3 m [−11,3; −7,3] |
| zastavení na vozidlo | 38,6 | 10,7 | −27,8 [−28,9; −26,8] |
| průjezd autobusu | 398 s | 291 s | −107 s [−116; −97] |
| čekání chodců v P6 | 14,5 s | 0 s | −14,5 s |

**Závěry**

* Za daných předpokladů je **semafor hlavní příčinou ranních kolon**. Bez něj klesne doba
  průjezdu na třetinu (~10,8 → ~3,9 min), kolona se zkrátí z ~1,8 km na ~0,5 km a fronta za
  začátkem Lažan prakticky zmizí. Autobusy jedou o ~1,8 min rychleji.
* **Propustnost se nemění** (847 × 848 voz/h). Za 4 h projedou obě varianty stejnou
  poptávku, ale se semaforem ji úsek odbavuje s velkým zpožděním: ve špičce je poptávka
  (~1 200 voz/h) nad kapacitou se semaforem a fronta se rozpouští až po 8:15.
* Bez semaforu zůstávají menší kolony. Vznikají ze zebry v Lipůvce, z odbočování vlevo na
  parkoviště a do ulice, ze spojení pruhů a z přítoku z II/379. Metrika „kolona vzniklá
  v Lipůvce před P6“ v S9 sahá až do Lažan jen krátce (nejdelší kolona 482 m).
* **Citlivost.** Výsledek stojí na předpokladech o četnosti chodců (30 / 120 skupin za h
  ve špičce), době červené 17 s (naměřeno, DP Londin 2022) a poptávce ve špičce. Podchod
  pomáhá tím víc, čím víc lidí přechází. S8 (`signal.pedestrian_peak_rate_per_h`) a parametry
  v panelu přehrávače dovolují ověřit, jak se rozdíl mění. Porovnání jde zopakovat i se
  změnami pro oba scénáře, např.
  `uv run i43 compare -s S0 -s S9 -n 10 --set signal.pedestrian_peak_rate_per_h=60`.

**Přehrávač.** `uv run i43 export -s S9` a `-s S0` vytvoří běhy `S9_seed43` a `S0_seed43`,
mezi kterými jde přepínat v panelu „Běh“. V S9 jsou v P6 místo přechodu dva vchody do
podchodu a chodci mizí pod silnicí. S9 jde spustit i přímo z panelu „Simulace“.

## 16. Grafické porovnání scénářů, ověření a citlivost

### Architektura

```mermaid
flowchart LR
    CLI["i43 compare / validate-delay / sensitivity<br/>(paralelně, --jobs)"] --> ST["outputs/experiments/&lt;název&gt;/<br/>experiment.json, runs, profiles,<br/>summary, paired, reference, validation,<br/>sensitivity (.parquet)"]
    REF["data/validation/<br/>londin2022_zdrzeni_pondeli_rano.csv"] --> CLI
    ST -- "i43 report build" --> WEB["viewer3d/public/experiments/<br/>index.json + &lt;název&gt;.json"]
    WEB --> CMP["viewer3d/compare.html<br/>(Observable Plot)"]
    CMP -- "klik v grafu → ?run=&t=" --> V3D["3D přehrávač"]
    CMP -- "npm run dev: POST /api/experiment" --> CLI
```

* **Výpočet** (`experiments.run_jobs`): replikace běží paralelně v procesech
  (`ProcessPoolExecutor`). Výsledky jsou stejné jako při sériovém běhu, protože každý běh má
  vlastní seed. Každý běh vrací metriky (`RunMetrics`) i **průběh dne**
  (`SimulationEngine.time_profile`, intervaly po 10 min zarovnané na hodiny): doba průjezdu
  a zdržení podle času příjezdu, kolona na úseku i před ním, podíl červené.
* **Úložiště** (`store`): jeden adresář na experiment. Obsahuje scénáře, změněné parametry,
  seedy, commit a datum a tabulky v Parquetu. Stejný formát má porovnání, ověření i citlivost.
* **Data pro web** (`report`): `i43 report build` (spouští se i automaticky po každém
  experimentu) převede experimenty na JSON. Popisy metrik (název, jednotka, zda je menší
  lepší) jsou jen v `report.METRICS`.
* **Stránka Porovnání** (`viewer3d/compare.html`, odkaz z panelu přehrávače):
  * hlavní čísla s 95% IS párového rozdílu,
  * průběh rána s pásmy nejistoty a pozorováním (Londin 2022),
  * tabulka ověření, délka kolony v čase,
  * graf citlivosti (tornádo), rozptyl běhů a úplná tabulka metrik.
  
  Klik do grafu otevře daný čas ve 3D přehrávači. Když běh ještě není vyexportovaný, dev
  server ho spočítá. Barvy jsou svázané se scénářem: S0 modrá, S9 oranžová. Jde o tmavé
  odstíny ověřené palety, `validate_palette.js --mode dark` projde všemi kontrolami.
  Pozorování je neutrální přerušovaná čára s body.
* **Notebook** `notebooks/analyza_scenaru.ipynb` ukazuje stejná data v matplotlibu (obrázky
  jsou uložené v notebooku a jdou použít ve zprávě). Kreslí ho `i43sim.viz.experiments`:
  `plot_paired` (změna metrik S9 proti S0 v % s 95% IS), `plot_profile`, `plot_validation`,
  `plot_spread`, `plot_tornado`, `headline_table` a `metrics_table`. Notebook vytváří
  `scripts/build_notebook.py`. Po novém experimentu stačí *Run All*, nebo
  `uv run jupyter nbconvert --execute --inplace notebooks/analyza_scenaru.ipynb`.
* **Spouštění ze stránky** (jen `npm run dev`): `POST /api/experiment` spustí na pozadí
  `uv run i43 …`. Dev server přijme jen scénáře z katalogu, 2–30 běhů, změny parametrů
  z katalogu (`set` → `--set`) a nanejvýš jednu úlohu najednou. `GET /api/jobs/<id>` vrací
  průběh. Po dokončení se experiment sám načte.
* **Jak spouštět experimenty (doporučené postupy, 11/2026).** Simulace rána je ukončená
  simulace, proto: (1) nezávislé replikace s vlastním seedem (`SeedSequence.spawn`), náběh
  `window.warmup_s` se nepočítá; (2) **společná náhodná čísla** – všechny scénáře mají stejné
  seedy a každý náhodný jev vlastní proud (příjezdy, chodci, autobusy, …), takže se scénáře
  liší jen opatřením; rozdíl se počítá **párovým t-intervalem** po seedech; (3) **počet běhů
  podle přesnosti**: z pilotních běhů `n = (t·s / (0,05·průměr))²` (FHWA Traffic Analysis
  Toolbox III, příl. B; Hoad, Robinson a Davies 2010, JORS 61), cíl polovina 95% IS ≤ 5 %
  průměru; minimum ze zadání 30 běhů. `i43 compare` a `validate-delay` přesnost vypíšou
  (`experiments.required_runs`, `precision_report`) a notebook ukazuje, jak se průměr s IS
  ustaluje s počtem běhů. Výsledek 11/2026 (30 běhů): S0 ±4,8 %, S9 ±2,1 % – 30 běhů stačí.
* **Zip na konci stoupacího pruhu** (11/2026). Model zařazuje do mezer: v zóně P3–P4 se
  auto zleva musí zařadit a vezme každou volnou buňku, kde auto za ním stihne zabrzdit
  (`lanes.lane_change_step`, `squeeze`). Nikdo nepouští, střídání není pravidlo. Měření
  pořadí (`metrics.zip_order`, auta projíždějící koncem pruhu, `TRAIT_ZIP_LEFT` = zařadilo se
  v zóně, hustý provoz = odstup ≤ 6 s): v S0 přijíždí zleva 68 % aut, **5,3 aut zleva za
  sebou**, mezi nimi 2 zprava, střídání 19 %. Levý pruh má tedy fakticky přednost.
  **Striktní zip 1:1** (`merge.zip_compliance`, scénář **S10** = 1,0): řidič v pravém pruhu
  pustí jedno auto zleva (`_zip_blocks`: zastaví za jeho zadkem) a pak mezeru zavře
  (`_zip_admits`: nepustí, pokud sám nebo auto před ním přijelo zleva). Rozhodnutí řidiče se
  losuje jednou z vlastního proudu `zipper`, takže při 0 je model beze změny a ostatní
  proudy zůstávají párové. Výsledek (10 párových běhů, `compare -s S0 -s S10 -s S3:early`):

  | | S0 do mezer | S10 zip 1:1 | S3:early napřed |
  |---|---|---|---|
  | aut zleva za sebou | 5,3 | 1,1 | 4,7 |
  | střídání pruhů | 19 % | 94 % | 22 % |
  | nejdelší kolona [m] | 1 822 | **600** (−1 222) | 1 717 (−105) |
  | aut čekajících před Lažany | 230 | **169** (−61) | 248 (+18 ≈) |
  | průměrná doba průjezdu [min] | 10,8 | 11,1 (+0,3 ≈) | 11,4 (+0,6) |
  | průjezd autobusu [min] | 6,6 | 10,4 (+3,8) | 6,9 (+0,2 ≈) |

  Zip 1:1 zkrátí kolonu na třetinu (auta stojí v obou pruzích až ke konci) a ubere aut před
  Lažany, ale průměrná doba průjezdu se nezlepší – propustnost (847 voz/h) určuje úzké
  místo dál po proudu, ne spojení. Autobusům se jízda prodlouží (v pravém pruhu pouštějí
  a víc zastavují). Předčasné zařazení je o 0,6 min horší. `S3:early` vybere variantu
  scénáře s více variantami (i ve webovém formuláři a dev serveru).
* **Zip jako ve skutečnosti** (11/2026, výchozí model). Podle pravidla zipu se auta jedoucí
  vedle sebe střídavě zařazují **až těsně před koncem pruhu** (BESIP: správný zip zvýší
  propustnost zúžení asi o 20 %). Změny: (1) **místo zipu** – povinné zařazení jen
  v posledních `merge.zip_merge_m` = 30 m před P4, do té doby jedou oba pruhy; v celé zóně
  P3–P4 se do levého pruhu nevjíždí (dříve bylo povinné zařazení v celé 158m zóně a auta se
  „sypala“ doprava kdekoli v ní); (2) **85 % řidičů pustí jedno auto zleva**
  (`merge.zip_compliance: 0.85`, dříve 0) a **neochotný řidič nepustí nikoho** – auto zleva
  se před něj dostane jen do volné mezery, kde nemusí brzdit (dříve „neochotný“ pustil
  kohokoli, takže se zleva řadilo víc aut za sebou). Měření (2 h, 7:00–9:00, 1 400 voz/h,
  `metrics.zip_order` a střídání ve chvílích, kdy čekají auta v obou pruzích):

  | | 0 % (do mezer, dříve) | **85 % (S0)** | 100 % (S10) |
  |---|---|---|---|
  | střídání, když čekají oba pruhy | 16 % | **75 %** | 81 % |
  | aut zleva za sebou (hustý provoz) | 3,8 | 1,6 | 1,5 |
  | nejdelší kolona v testovacím běhu [m] | 885 | 495 | 578 |

  Přehrávač kreslí konec pruhu jako ve skutečnosti (Street View, 8/2026): končí **levý**
  pruh. V P3–P4 se lineárně zužuje k nule a mezi ním a středovou čarou je šrafovaný klín
  (V 13) s plnou čarou po obvodu. Středová čára a protisměrný pruh se ve stejném úseku plynule
  posunou o šířku pruhu doprava. Pravý okraj a pravý pruh jedou od P2 až na konec rovně, bez
  esíčka. Před P3 jsou v levém pruhu šipky „přejeď doprava“ (V 9b), 75 m před P4 stojí po
  obou stranách IP 19. Za P4 je vozovka kreslená o 3,5 m vpravo od osy OSM (jen vizuálně;
  šířky pruhů nejsou v datech). Výpočet simulace se tím nemění.
* **Budovy a přelety kamery v přehrávači** (12/2026). `scripts/fetch_buildings.py` stáhne
  z OSM (Overpass) budovy a obytné zóny do 260 m od osy; přehrávač je postaví
  (`viewer3d/src/scene/buildings.ts`: půdorys z OSM, výška z `building:levels` / `height`
  nebo podle typu, sedlová střecha na podélné ose u téměř obdélníkových domů, jedno volání
  vykreslení). Domy mezi kamerou a cílem pohledu se v kuželu vyřežou v shaderu (dither, bez
  řazení průhledných ploch), aby nezakryly auta. Názvy obcí drží velikost na obrazovce.
  Přepnutí pohledu kamera přeletí (`camera/controls.ts`, `flightPose`: cíl po přímce,
  směr a vzdálenost plynule, nadlet `0,3 × vzdálenost` u dlouhých přesunů, ease-in-out,
  0,9–1,8 s); chycení myší přelet ukončí, `prefers-reduced-motion` ho vypne.
* **Stránka jako notebook** (`viewer3d/src/compare/main.ts`): každý experiment je sled
  buněk – text, příkaz (`In [n]`, ▶ ho přes `POST /api/experiment` spustí znovu) s textovým
  výstupem a grafy (`Out[n]`). Notebook porovnání načte i experiment `sweep` se stejnými
  scénáři a vloží jeho grafy do oddílu Bod zlomu.
* **Spolehlivost cesty**: `RunMetrics.travel_time_p50_s / p85_s / p95_s` (percentily doby
  průjezdu měřeného období) a v `time_profile` sloupec `travel_p95_s` (P95 po 10 min).
* **Autobusy po spojích**: `RunMetrics.bus_trip_travel_s` a `bus_trip_lost_s` – slovník
  `"HH:MM linka" → s` (plánovaný vjezd do modelu; doba průjezdu a stání mimo zastávky).
  `flat_metrics` z nich dělá ukazatele `bus_trip_lost_s.07:10 301`, takže `summary` i
  `paired` mají průměr, IS a párový rozdíl každého spoje bez zvláštní tabulky.
* **Bod zlomu** (`uv run i43 sweep`, `cli.sweep_table`, `cli.break_point`): každý scénář se
  stálou intenzitou (`demand.profile=constant`, `demand.constant_vph` od `--from` do `--to`
  po `--step`, výchozí 600–1 800 po 100) se stejnými seedy; tabulka `sweep` (scénář ×
  intenzita × ukazatel: průměr, IS, párový rozdíl proti základu při téže intenzitě). Bod
  zlomu = intenzita, kde průměrné zdržení poprvé dosáhne 2 min, lineárně mezi úrovněmi
  (web: `sweep.ts → breakPoints`). Výsledek 11/2026 (5 seedů): **semafor ≈ 990 voz/h,
  podchod ≈ 1 210 voz/h**; při 1 300 voz/h je zdržení se semaforem 30 min, s podchodem 7 min.
* **Analytický přehled** (`viewer3d/src/compare/analysis.ts`): závěr v textu, efekt na
  všechny ukazatele (forest plot % změny s 95% IS párového rozdílu), rozklad doby průjezdu
  (volná jízda = průjezd − zdržení, zdržení na úseku = jízda úsekem − volná jízda, čekání
  před Lažany = průjezd − jízda úsekem), období kolony (zdržení ≥ 2 min, i pro Londin 2022),
  mapa párových rozdílů ukazatel × 10 min (v % ranního vrcholu základu, divergentní modrá ↔
  červená, neprůkazné bledě) a svahový graf párových běhů. Vše se počítá z dat, která
  experiment už má (`summary`, `paired`, `runs`, `profiles`, `reference`).
* **Zobrazení grafů**: jedna lišta nad hlavními čísly platí pro celou stránku: scénáře
  (Semafor S0 | Podchod S9 | Oba | Rozdíl podchod − semafor) a časové grafy (výřez času,
  pásmo IS, jednotlivé běhy). Režim „Rozdíl“ počítá párový rozdíl po seedech
  (`profiles.<scénář>.<sloupec>.seeds`) s 95% IS z t-rozdělení. Každý graf má i tabulku
  a export CSV / PNG / SVG.
* **Uložené konfigurace** (presety): JSON `{format: "i43-preset", version: 1, name,
  target: "run" | "experiment", run | experiment}`. Panel Simulace a formulář Nový
  experiment je ukládají přes `GET/POST/DELETE /api/presets` do `config/presets/<id>.json`
  (dev server je předtím ověří proti katalogu jako spuštění; id je slug `[a-z0-9-]`).
  Bez dev serveru zůstávají v prohlížeči. Seznamy nabízejí 3 naposled uložené. Export/import je stejný soubor. Z příkazové řádky
  `uv run i43 preset list | show | run <id nebo soubor>` (`i43sim.presets` převede preset
  na argumenty `export`, `compare`, `validate-delay` nebo `sensitivity`).

### Srovnání průběhu rána s měřením Londin 2022 (úkol 1: `uv run i43 validate-delay -s S0 -n 10`)

> **Jen srovnání, ne ověření.** Data DP Londin 2022 jsou měření z doby covidu: časy zdržení byly tehdy kvůli covidu menší než dnes a v současnosti je nelze ověřit. Bereme je striktně jen jako srovnání s daty z reálného měření, ne jako ověření ani kalibraci modelu. Rozdíl model × měření proto nelze
> číst jako chybu modelu.

Model: zdržení vozidel podle času příjezdu k Lažanům (doba průjezdu včetně čekání před
modelem minus volná jízda 166 s), průměr 10 seedů. Měření: Londin 2022, tab. 3, tj.
pondělí ráno podle Google Maps (doba covidu). Jeho úsek je delší (4,5–5,9 km) a „zdržení“ je doba jízdy
omezeným úsekem při 60 / 45 / 15 km/h. Porovnává se proto hlavně **načasování**.

| | model S0 (výchozí, špička ×1,95) | Londin 2022 |
|---|---|---|
| zdržení ≥ 2 min od – do | 6:50 – 9:00 | 7:00 – 8:40 |
| vrchol | **8:10, 19,3 min** | **7:40, 6,8 min** |
| průměrná odchylka / RMSE / korelace průběhu | +5,1 min / 7,4 min / 0,65 | |

**Srovnání:** začátek kolony je podobný (model 6:50, měření 7:00). V modelu kolona narůstá
déle a víc, vrchol přichází o 30 min později a je asi trojnásobný. Protože měření pochází
z doby covidu s menším provozem a dnes ho nelze ověřit, **z tohoto rozdílu se nevyvozuje,
že je poptávka v modelu příliš vysoká**, a podle Londina se model nekalibruje. Poptávku
ve špičce (×1,95) určí až vlastní aktuální sčítání aut (po 5 min); citlivost ukazuje, že při
×1,6 kolona skoro zmizí.

### Citlivost závěru „podchod × semafor“ (úkol 2: `uv run i43 sensitivity -n 5`)

Každý předpoklad se nastaví nízko a vysoko pro S0 i S9. Ostatní zůstávají výchozí, 5
párových seedů. Rozdíl průměrné doby průjezdu S9 − S0 (výchozí −390 s [−478; −302]):

| předpoklad (nízko / vysoko) | rozdíl nízko | rozdíl vysoko |
|---|---|---|
| poptávka ve špičce ×1,6 / ×2,2 | −37 s [−65; −9] | −672 s [−761; −582] |
| min. odstup červených 20 / 60 s | −552 s | −181 s |
| délka červené 14 / 20 s | −245 s | −588 s |
| chodci u P6 ve špičce 60 / 240 skupin/h | −290 s | −477 s |
| chodci u P6 mimo špičku 15 / 60 skupin/h | −365 s | −433 s |
| kamiony vlevo, vřezávání, ochota pouštět, délka podchodu | −380 až −409 s | |

* **Ve všech případech je podchod průkazně lepší.** Žádný 95% IS nepřekročí nulu.
* Velikost přínosu určuje hlavně **poptávka ve špičce**: kolem kapacity je efekt malý, nad
  ní velký. Pak **délka červené** (naměřena, 17 s) a **odstup červených**, který řídí,
  kolikrát za hodinu může padnout červená. Nejvíc tedy pomůže změřit poptávku a stisky.
* Chování řidičů (vřezávání, levý pruh, pouštění) a délka podchodu závěr nemění. Délka
  podchodu ovlivňuje jen chodce, ne auta.
