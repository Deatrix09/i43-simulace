# `i43sim` – přehled architektury a souborů

Tento balíček implementuje mikroskopickou dopravní simulaci ranního provozu na silnici **I/43 v úseku Lažany → Lipůvka** (~2,74 km). Modeluje průjezd obcí Lažany, stoupání s dvoupruhovým úsekem (P2–P4) a jeho zúžením (zip / brzké řazení), vjezd do Lipůvky s chodeckým semaforem na tlačítko (P6), autobusové linky IDS JMK, chodce na přechodech/v podchodu, vedlejší silnici II/379 (P7) a místní napojení včetně P+R parkoviště.

---

## Jak simulace funguje (CA + SimPy)

Simulace je **hybridní** – kombinuje dva přístupy podle toho, jaký typ děje modeluje:

### 1. Celulární automat (CA – Nagel–Schreckenberg) v `NumPy`
Používá se pro **pohyb vozidel po komunikaci v pevném časovém kroku** (`Δt = 1 s`):
* Silnice je rozdělena na diskrétní buňky (výchozí `7,5 m`, jemnější varianta `2,5 m`).
* Každý krok se nad všemi vozidly na silnici (uloženými vektorově v `Fleet`) provedou pravidla NaSch: **zrychlení** → **brzdění podle mezery a překážek** → **náhodné zpomalení** → **posun**.
* Navazuje dvoupruhové rozšíření (pravidla změny pruhu dle Rickerta et al., povinné řazení v zóně zipu, střídání 1:1, „vřezávači“, kamiony v pravém pruhu) a omezení rychlosti těžkých vozidel ve stoupání.

### 2. Diskrétní události v `SimPy`
Používají se pro **události nastávající ve spojitém čase mimo pevný krok CA**:
* **Příjezdy vozidel**: nehomogenní Poissonův proces (metoda ředění Lewis–Shedler) pro hlavní trasu i vedlejší vjezdy / II/379.
* **Chodecký semafor (P6)**: stavový automat (`GREEN` → `REQUESTED` → prodleva → `RED` → min. odstup zelené).
* **Autobusy (GTFS)**: vypravování spojů přesně v časech dle jízdního řádu.
* **Chodci a doprovodné pochůzky**: náhodné příchody skupin chodců k přechodům a zpožděný příchod cestujících z autobusu nebo parkoviště k tlačítku semaforu.

### 3. Jak se CA a SimPy propojují
Vše řídí `SimulationEngine` v `engine.py`. V rámci jednoho `simpy.Environment` běží současně událostní procesy (plní vstupní fronty, přepínají semafor, generují chodce a autobusy) a periodický proces `ca_process`, který každé půlkroky `(k + 0,5)·Δt` provede jeden krok `tick()`:

1. **Vjezdy na komunikaci** – výjezd autobusů ze zálivů, napojení z vedlejších silnic/vjezdů, vjezd čekajících autobusů a hlavní fronty před Lažany.
2. **Změny pruhů** – průchod levý → pravý (návrat, zip, vřezání), pak pravý → levý (předjíždění).
3. **Pohyb vozidel (CA)** – výpočet limitů `v_max` (rychlostní limit, stoupání, zastávky autobusů, odbočení), sběr blokovaných buněk (červená na semaforu, chodci na zebře, ohleduplné pouštění, zip) a synchronní posun po pruzích.
4. **Zpracování po pohybu** – přepočet zastavení, sběr rychlostí ve stoupání, zajetí autobusů do zálivů, odbočení do vjezdů a výjezdy z úseku.
5. **Záznam kroku** – aktualizace metrik (`MetricsCollector`) a případně trajektorií (`TrajectoryRecorder`).

Reprodukovatelnost a párové porovnávání scénářů (Common Random Numbers) zajišťuje 9 oddělených generátorů náhodných čísel v `RandomStreams` odvozených z jediného seedu.

### Použité knihovny
* **NumPy** – vektorová reprezentace vozového parku (`Fleet`) a výpočty kroků CA.
* **SimPy** – běh diskrétních událostí ve spojitém simulačním čase.
* **Pydantic** – validace vstupních JSON dat a YAML konfigurací scénářů.
* **Pandas + PyArrow** – tabulky metrik, trajektorií, událostí a ukládání do Parquet.
* **SciPy** – Studentovo *t*-rozdělení pro intervaly spolehlivosti napříč replikacemi.
* **Typer + PyYAML** – příkazová řádka `i43` a načítání konfigurací.

---

## Jádro simulace (`src/i43sim/`)

Soubory v této složce tvoří samotný simulační model:

| Soubor | Zaměření a hlavní obsah |
| --- | --- |
| `engine.py` | **Orchestrátor simulace.** Třída `SimulationEngine` propojuje procesy SimPy, subsystémy a kroky CA v pořadí životního cyklu (`setup` → `run` → `tick`: vjezdy → pruhy → pohyb → post-processing → záznam). Obsahuje také `RandomStreams`. |
| `ca.py` | **Pravidla celulárního automatu.** Základní krok NaSch (`accelerate`, `brake_to_gap`, `randomize`, `move`, `step_open`), výpočty mezer (`gaps_open`, `other_lane_gaps`), výběr pruhu při vjezdu do dvoupruhu (`entry_lane`), dvoufázová změna pruhů (`lane_change_step`), řízení zipu 1:1 (`ZipController`) a zpomalování ve stoupání (`apply_climb_cap`, `round_cap`). |
| `events.py` | **Procesy SimPy a stavové objekty událostí.** Profil poptávky a generátor příjezdů (`DemandProfile`, `arrival_process`), semafor (`PedestrianSignal`, `signal_controller`, `pedestrian_process`), autobusy (`BusTrip`, `BusState`, `bus_dispatcher`), přechody a chodci (`Crossing`, `PedGroup`, `zebra_safe`), vedlejší napojení a virtuální protisměr (`Access`, `OncomingStream`). |
| `subsystems.py` | **Doménové subsystémy simulace.** `PedestrianController` (příchody chodců, chodecká zelená, zebry/podchod), `BusController` (stanicování, autobusové zálivy, stisk semaforu po výstupu) a `AccessController` (vedlejší silnice II/379, ohleduplné pouštění, odbočování a P+R parkoviště). |
| `road.py` | **Geometrie komunikace.** Třídy `Segment`, `CellMaps` a `Road` převádějí spojité staničení [m] na indexy buněk a staví pole rychlostních limitů, počtu pruhů a sklonu pro zvolenou délku buňky. |
| `vehicles.py` | **Vozidla a flotila.** Výčet typů (`VehicleKind`), jejich parametry (`VehicleType`, `vmax_map_for`), časově proměnná skladba dopravy (`VehicleMix`), bitové příznaky chování řidičů (`TRAIT_*`) a struktura polí všech vozidel na silnici (`Fleet`). |
| `metrics.py` | **Sběr a vyhodnocení metrik.** `MetricsCollector` po krocích sleduje kolony (celkové i po zónách vzniku), jízdní doby (průměr + P50/P85/P95), propustnost, zastavení, zpoždění autobusů, čekání chodců i kvalitu řazení na zip (`zip_order`). Výstupem je `RunMetrics`. |
| `units.py` | **Převody jednotek.** Čisté funkce pro převod fyzikálních a modelových jednotek (`km/h` ↔ `m/s` ↔ `buňky/krok`, `m` ↔ index buňky, `voz/h` ↔ `voz/s`, `"HH:MM"` ↔ sekundy). |

---

## Podpůrné moduly (`src/i43sim/support/`)

Soubory ve složce `support/` neřeší vlastní fyziku simulace – starají se o načítání dat, konfiguraci, hromadné spouštění, exporty a rozhraní pro uživatele:

| Soubor | Zaměření a hlavní obsah |
| --- | --- |
| `schemas.py` | **Validace vstupních dat.** Pydantic schémata a načítání souborů `data/usek.json` (`RoadData`) a `data/vstupy.json` (`InputsData`) včetně kontrol návaznosti úseků a součtů intenzit. |
| `config.py` | **Konfigurace a scénáře.** Pydantic schémata pro `config/default.yaml` (`SimulationConfig`) a scénáře `config/scenarios/S*.yaml` (`ScenarioConfig`, `Sweep`, `Variant`), rekurzivní slučování přepisů (`deep_merge`, `set_dotted`) a cesty v projektu (`PROJECT_ROOT`, `DATA_DIR`, `OUTPUT_DIR`). |
| `catalog.py` | **Katalog parametrů a `--set`.** Definice upravitelných parametrů (`EDITABLE_PARAMS`) pro 3D přehrávač a CLI, parsování a aplikace přepisů (`parse_sets`, `apply_sets`) a export seznamu scénářů (`scenario_catalog`). |
| `export.py` | **Export jednoho běhu a data pro 3D přehrávač.** `TrajectoryRecorder` zaznamenává trajektorie, obsazenost a souhrn vozidel; `write_run` / `read_*` pracují s Parquet/NPZ/JSON (s fallbackem na pickle); `export_for_viewer` převádí běh do binárních bloků (`frames_*.bin`, `vehicles.bin`, `series.bin`, `manifest.json`) pro `viewer3d/`. |
| `experiments.py` | **Statistické experimenty a validace.** Paralelní spouštění replikací (`run_jobs`, `run_variant`), Studentovy intervaly spolehlivosti (`confidence_interval`, `required_runs`), párové porovnání (`compare_paired`), intenzitní sweep a bod zlomu (`sweep_table`, `break_point`), citlivostní analýza (`run_sensitivity`) a porovnání s měřením Londin 2022 (`compare_to_reference`). |
| `report.py` | **Úložiště experimentů a webové reporty.** Ukládání a načítání experimentů v `outputs/experiments/` (`save_experiment`, `load_experiment`) a generování JSON podkladů (`build`, `experiment_json`) pro porovnávací stránku `viewer3d/compare.html`. |
| `cli.py` | **Rozhraní příkazové řádky `i43` (Typer).** Příkazy `run`, `compare`, `validate-delay`, `sensitivity`, `sweep`, `export`, `scenarios`, `validate` a `report build`. |

---

## Rychlý přehled příkazů

```bash
i43 validate                        # zkontroluje data/*.json a všechny scénáře S0–S12
i43 run -s S0 --no-export           # jeden rychlý běh scénáře S0 s výpisem metrik
i43 compare -s S0 -s S9 -n 10       # párové porovnání S0 vs. S9 (10 seedů)
i43 validate-delay -s S0 -n 10      # srovnání s referenčním měřením Londin 2022
i43 sensitivity --base S0 --alt S9  # citlivostní analýza rozdílu S9 − S0
i43 sweep -s S0 -s S9               # intenzitní sweep a bod zlomu
i43 export -s S0 --seed 43          # spustí běh a exportuje data pro viewer3d/
```
