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
| Konfigurace | `config`, `config/*.yaml` | výchozí parametry, scénáře S0–S7, sweepy | hotovo |
| Silnice | `road.segment`, `road.loader` | úseky → mapy po buňkách (limit, pruhy, sklon) | stub |
| Vozidla | `vehicles.types`, `vehicles.fleet` | typy vozidel, stav vozidel jako pole NumPy | stub |
| Automat | `ca.nasch`, `ca.lanes`, `ca.grade` | pravidla NaSch, přejíždění a spojení pruhů, vliv sklonu | stub |
| Události | `events.arrivals`, `events.buses`, `events.signal` | procesy SimPy | stub |
| Motor | `engine` | propojení SimPy ↔ automat, jeden běh | stub |
| Měření | `metrics` | doba průjezdu, kolona, propustnost, zastavení | stub |
| Experimenty | `experiments` | 30 replikací, 95% IS, souhrny | stub |
| Výstupy | `export`, `viz.*` | soubory běhu, grafy, MP4; vstup pro 3D přehrávač | rozhraní |
| Rozhraní | `cli` | `i43 run / batch / plot / export / validate` | stub (validate hotovo) |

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
        S["scenarios/S0–S7.yaml"]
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
    CA --> X["export: outputs/&lt;varianta&gt;/run_&lt;seed&gt;/"]
    M --> EXP["experiments: 30 běhů, 95% IS"]
    X --> VIZ["viz: časoprostorový a fundamentální<br/>diagram, MP4"]
    X --> V3D["viewer3d (Three.js + Vite, krok 2)"]
    EXP --> VIZ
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
5. `export` zapíše soubory běhu. Čtou je `viz` (2D) a později `viewer3d` (3D).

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

Formát definuje `src/i43sim/export.py` (`FORMAT_NAME = "i43sim-run"`, `FORMAT_VERSION = 1`).

```
outputs/<label varianty>/run_<seed>/
├── meta.json             ExportMeta: verze formátu, scénář, seed, buňka, Δt, čas začátku,
│                         polyline osy (s_m, lat, lon, z_m), úseky (pruhy, limit),
│                         poloha semaforu a zastávek, typy vozidel, mapa souborů, celá konfigurace
├── trajectories.parquet  dlouhá tabulka, 1 řádek = 1 vozidlo × 1 zaznamenaný tick
├── events.parquet        stisky tlačítka, začátek a konec červené, stání autobusů
├── occupancy.npz         husté pole tick × pruh × buňka pro časoprostorový diagram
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

Pravidla pro 3D přehrávač:

* Poloha ve 3D vznikne z `s_m` lineární interpolací po `meta.polyline`, výška z `z_m`.
  Dnešní polyline obsahuje jen klíčové body P0–P8. Hustší osa z OSM je `TODO doplnit`.
* Plynulý pohyb mezi ticky zajistí lineární interpolace `s_m` mezi dvěma po sobě jdoucími
  řádky téhož `vehicle_id`. Změna `lane` se animuje jako příčný posun.
* Délka modelu vozidla je `meta.vehicle_types[kind].length_m`. Vozidlo se vykreslí od `s_m`
  dozadu.
* Parquet se v prohlížeči čte přes `parquet-wasm` nebo `apache-arrow`, případně ho `i43 export`
  převede do kompaktnějšího binárního formátu ve `viewer3d/public/data/`. To se rozhodne v kroku 2.

## 6. Konfigurace a scénáře

`config/default.yaml` obsahuje oddíly `grid`, `window`, `vehicles`, `lanes`, `merge`, `signal`,
`buses`, `demand`, `speed_limits`, `experiment` a `output` (schéma `SimulationConfig`).

| Scénář | YAML | Varianty |
|---|---|---|
| S0 Výchozí stav | `overrides: {}` | 1 |
| S1 Bez semaforu | `signal.enabled: false` | 1 |
| S2 Bez spojení pruhů | `lanes.second_lane_end_point: P6` | 1 |
| S3 Zip × předčasné | sweep `merge.strategy` ∈ {zip, early} | 2 |
| S4 Odstup zelených | sweep `signal.min_green_gap_s` ∈ {60, 90, 120} | 3 |
| S5 Podíl kamionů | sweep `demand.heavy_share` ∈ {0,05; 0,15; 0,25} | 3 |
| S6 Rychlostní limit | sweep `speed_limits.climb_limit_kmh` ∈ {70, 90} | 2 |
| S7 Rostoucí intenzita | `demand.profile: constant`, rozsah 600–1800 voz/h, **krok TODO** | – |

## 7. Roadmapa (kroky 2–10 ze zadání)

| Krok | Obsah | Moduly | Kontrola (test) |
|---|---|---|---|
| 2 Základní automat | 1 pruh, jedna v_max, uzavřený okruh | `ca.nasch` (`step_ring`), `viz.fundamental` | zachování počtu vozidel; při p = 0 a nízké hustotě q = ρ·v_max; tvar q(ρ) a maximum; časoprostorový diagram ukáže kolony „z ničeho“ |
| 3 Otevřená silnice | Poissonovy příjezdy, výstup, limity po úsecích | `road.*`, `events.arrivals`, `vehicles.fleet`, `engine`, `ca.nasch.step_open` | mapa buněk = referenční `cell_maps` z `usek.json`; průměrný počet příjezdů za 15 min odpovídá profilu (χ²) |
| 4 Dva pruhy a spojení | přejíždění, konec levého pruhu, zip × předčasné | `ca.lanes` | žádné kolize; za P4 nikdo v levém pruhu; symetrie pravidel |
| 5 Kamiony | délka 2–3 buňky (7,5 m), rychlost ve stoupání | `vehicles.types`, `ca.grade` | volná jízda soupravy ≈ profil `heavy_vehicles_on_grade` |
| 6 Semafor | chodci, tlačítko, prodleva, červená, odstup zelených | `events.signal` | při červené nikdo nepřejede buňku P6; dodržený min. odstup |
| 7 Kalibrace a validace | p a rychlosti kamionů podle naměřených dob průjezdu | `notebooks/`, `experiments` | kolona vzniká ve špičce, ne mimo ni, a na správném místě |
| 8 Experimenty | S0–S7, 30 běhů, 95% IS | `experiments`, `cli batch` | reprodukovatelnost: stejný seed dá stejný výsledek |
| 9 Vizualizace | časoprostorový diagram, animace shora, grafy scénářů; 3D přehrávač | `viz.*`, `export`, `viewer3d/` | snapshot testy grafů, validace `meta.json` |
| 10 Zpráva | zpráva a prezentace | `docs/` | – |
