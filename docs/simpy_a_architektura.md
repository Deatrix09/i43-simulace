# SimPy a celková pipeline simulace (`i43sim`) – podklad před prezentací

Tento dokument shrnuje, **jaké prvky knihovny SimPy aplikace používá**, **jak do sebe zapadá diskrétní událostní simulace (SimPy) a celulární automat (NumPy)** a jak vypadá celý průběh jednoho simulačního běhu.

---

## 1. Hlavní myšlenka (v jedné větě pro prezentaci)

> **SimPy slouží jako „dirigent času a asynchronních událostí“** (příjezdy aut, jízdní řády autobusů, chodecký semafor na tlačítko, příchody chodců), **zatímco celulární automat Nagel–Schreckenberg v NumPy v každém sekundovém tiknutí synchronně počítá fyziku pohybu všech vozidel na silnici.**

Proč tato kombinace?
* Události jako příjezd auta, odjezd autobusu v `07:24:07` nebo stisk tlačítka chodcem nastávají **ve spojitém čase** nezávisle na sekundové mřížce – pro ně je ideální **SimPy** (DES – *Discrete-Event Simulation*).
* Samotný pohyb stovek vozidel na 365 (resp. 1 095) buňkách probíhá **synchronně v pevném kroku `Δt = 1 s`** – vektorový výpočet v **NumPy** je řádově rychlejší a přehlednější než stovky samostatných SimPy procesů.

---

## 2. Vizualizace celé simulační pipeline

```mermaid
flowchart TD
    subgraph INIT["1. Příprava běhu (SimulationEngine.setup)"]
        CFG["YAML konfigurace + data/*.json"] --> ROAD["Road + CellMaps + tabulky v_max"]
        SEED["Jediný seed běhu"] --> RNG["RandomStreams (9 nezávislých RNG proudů)"]
    end

    subgraph SIMPY["2. Prostředí SimPy (simpy.Environment – spojitý čas env.now)"]
        P1["arrival_process (hlavní I/43 + II/379 + vjezdy)"]
        P2["bus_dispatcher (jízdní řád GTFS)"]
        P3["signal_controller (semafor P6: GREEN -> REQUESTED -> RED)"]
        P4["pedestrian / _arrivals_process (příchody chodců)"]
        P5["walk_to_signal (dynamický proces: chůze z busu / P+R k P6)"]
        CA["ca_process (tiká každé půlkroky k + 0.5 s)"]
    end

    subgraph STATE["Sdílený stav mezi SimPy a CA"]
        Q["Fronty čekajících (entry_queue, access.queue, pending_buses)"]
        SIG["Stav semaforu P6 (is_red, red_since_s) + přechody (crossings)"]
        FLEET["Fleet v NumPy (polohy, rychlosti, pruhy, typy, příznaky)"]
    end

    subgraph TICK["3. Jeden krok CA: tick(k) v čase (k + 0.5)·Δt"]
        T1["1) Vjezdy: zálivy busů, vedlejší vjezdy, busy, hlavní fronta"]
        T2["2) Změna pruhů: L->P (zip / vřezání), P->L (předjíždění)"]
        T3["3) Pohyb (NaSch): v_max + stoupání + blokace -> step_open"]
        T4["4) Po pohybu: zastávky/zálivy busů, odbočení, výjezdy"]
        T5["5) Záznam: MetricsCollector + TrajectoryRecorder"]
        T1 --> T2 --> T3 --> T4 --> T5
    end

    ROAD --> SIMPY
    RNG --> SIMPY

    P1 -->|"plní fronty"| Q
    P2 -->|"vypravuje spoje"| Q
    P4 -->|"stisk / čekající chodci"| SIG
    P5 -->|"zpožděný stisk P6"| SIG
    P3 <-->|"env.event wakeup / fáze"| SIG

    CA -->|"volá tick(k)"| T1
    Q --> T1
    SIG --> T3
    FLEET <--> TICK
    T4 -.->|"spouští env.process(walk_to_signal)"| P5

    T5 --> OUT["4. Výstupy: RunMetrics, time_profile, Parquet/NPZ, viewer3d/*.bin"]
```

---

## 3. Časová osa: jak se střídá SimPy a CA v praxi

Následující sekvence ukazuje konkrétní situaci mezi dvěma kroky CA (`t = 10,5 s` a `t = 11,5 s`):

```mermaid
sequenceDiagram
    participant Env as simpy.Environment
    participant Arr as arrival_process
    participant Ped as _arrivals_process
    participant Sig as signal_controller
    participant CA as ca_process (tick)

    Note over Env: t = 10.21 s (spojitý čas)
    Arr->>Env: probuzení po env.timeout(dt)
    Arr->>Arr: vloží auto do entry_queue

    Note over Env: t = 10.38 s (spojitý čas)
    Ped->>Env: probuzení po env.timeout(dt)
    Ped->>Sig: signal.press(10.38) -> _wakeup.succeed(10.38)
    Sig->>Env: přepne na REQUESTED, čeká env.timeout(prodleva)

    Note over Env: t = 10.50 s (půlkrok CA)
    CA->>Env: probuzení po env.timeout(1.0)
    CA->>CA: tick(10): vloží auto z entry_queue, pruhy, NaSch pohyb, metriky
    CA->>Env: yield env.timeout(1.0) -> další krok v 11.50 s

    Note over Env: t = 11.38 s (po prodlevě)
    Sig->>Env: přepne semafor P6 na RED, yield env.timeout(red_duration_s)

    Note over Env: t = 11.50 s (další půlkrok CA)
    CA->>CA: tick(11): vidí signal.is_red == True -> blokuje buňku P6
```

**Proč CA tiká v půlkrocích `(k + 0,5)·Δt`?**
Aby bylo jednoznačné pořadí událostí vůči celým sekundám (např. jízdní řád nebo změna semaforu v `t = 10,0 s` nastane bezpečně *před* krokem CA v `t = 10,5 s`, který zaznamenává stav k `t = 11,0 s`).

---

## 4. Jakých 5 prvků ze SimPy používáme

Aplikace stojí na minimální, čisté podmnožině SimPy:

| Prvek SimPy | Kde se používá | K čemu slouží |
| --- | --- | --- |
| `simpy.Environment()` + `env.run(until=...)` | `engine.py` (`_setup_processes`, `run`) | Drží prioritní frontu budoucích událostí (kalendář událostí) a posouvá simulační čas `env.now` od jedné události k další až do konce měřeného okna. |
| `env.process(generator)` | `engine.py`, `subsystems.py` | Zaregistruje Python generátor jako souběžně běžící proces. Většina procesů se registruje při startu, `walk_to_signal` se spouští **dynamicky za běhu**. |
| `yield env.timeout(dt)` | `events.py`, `subsystems.py`, `engine.py` | Pozastaví daný proces na dobu `dt` (ve spojitých sekundách). Používá se pro náhodné mezičasy příjezdů, pevné takty CA (`Δt`), délku červené i dobu chůze chodce. |
| `env.event()` + `event.succeed(val)` | `events.py` (`PedestrianSignal`, `signal_controller`) | Reaktivní „budíček“ mezi dvěma procesy: `signal_controller` pasivně čeká na `t_press = yield signal._wakeup` a okamžitě se probudí, jakmile chodec zavolá `signal.press(t_s)` (který spustí `_wakeup.succeed(t_s)`). |
| `env.now` | `events.py`, `subsystems.py`, `engine.py` | Vrací přesný aktuální spojitý čas v sekundách – určuje okamžitou intenzitu poptávky při ředění, špičková okna chodců i přesné časové značky událostí. |

---

## 5. Přehled všech 6 SimPy procesů v simulaci

1. **`arrival_process`** (`src/i43sim/events.py`)
   * Běží 1× pro hlavní trasu I/43 a 1× pro každé vedlejší napojení s přítokem (II/379 u P7, místní ulice).
   * Generuje **nehomogenní Poissonův proces** metodou ředění (*Lewis–Shedler thinning*): losuje exponenciální krok podle maximální intenzity `λ_max` přes `yield env.timeout(dt)` a s pravděpodobností `λ(env.now) / λ_max` příjezd přijme a vloží do fronty (`entry_queue` nebo `access.queue`).
2. **`signal_controller`** (`src/i43sim/events.py`)
   * Stavový automat chodeckého semaforu P6 v Lipůvce (`GREEN` → `REQUESTED` → `RED` → `GREEN`).
   * Při `GREEN` spí na `env.event()`. Po stisku tlačítka spočítá čas začátku červené `max(t_press + prodleva, konec_minule_cervene + min_zelena)`, odčeká jej přes `env.timeout(...)`, přepne na `RED`, drží ji po dobu `red_duration_s` a vrátí se na `GREEN`.
3. **`bus_dispatcher`** (`src/i43sim/events.py`)
   * Prochází seřazené spoje IDS JMK z GTFS (linky 301, 313, 152) a přes `yield env.timeout(trip.entry_t_s - env.now)` je vypravuje v přesný plánovaný čas.
4. **`_arrivals_process` / `pedestrian_process`** (`src/i43sim/subsystems.py`, `src/i43sim/events.py`)
   * Pro každý přechod (semafor/podchod P6 i neřízené zebry) generuje nehomogenní Poissonovy příchody skupin chodců s vyšší intenzitou ve špičce `6:45–8:15`.
5. **`walk_to_signal`** (`src/i43sim/subsystems.py`)
   * Jediný **dynamicky spouštěný proces** (vzniká až během simulace při události v kroku CA):
     * když autobus zastaví na zastávce Lipůvka, s pravděpodobností `bus_press_probability` se spustí proces chůze cestujícího k semaforu P6,
     * když auto zaparkuje na P+R parkovišti, s pravděpodobností `park_and_ride_cross_probability` jde řidič na zastávku přes přechod P6.
6. **`ca_process`** (`src/i43sim/engine.py`)
   * Jednoduchá smyčka: počká `0,5 · Δt` a poté `n_ticks`× zavolá `self.tick(k)` s pauzou `yield env.timeout(Δt)`.

---

## 6. Co ze SimPy záměrně NEPOUŽÍVÁME (a proč)

U obhajoby se může objevit otázka, proč nepoužíváme `simpy.Resource`, `Store` nebo proč každé auto není proces v SimPy:

* **Proč každé auto není SimPy proces:**
  V Nagel–Schreckenbergově modelu musí všechna vozidla v pruhu aktualizovat rychlost a polohu **synchronně** (každé auto vidí aktuální mezeru k autu před sebou ve stejném kroku). Vektorový výpočet nad NumPy poli (`Fleet`) vyhodnotí celý pruh najednou, je deterministický a řádově rychlejší (jeden 4hodinový běh trvá zlomek sekundy, což umožňuje 30 replikací, sweepy i citlivostní analýzu).
* **Proč nepoužíváme `simpy.Resource` / `Store`:**
  * Kapacita silnice je dána přímo obsazeností buněk v mřížce CA.
  * Vstupní fronty před Lažany a na vedlejších silnicích jsou obyčejné FIFO fronty `collections.deque` (SimPy procesy do nich jen přidávají a krok CA z nich odebírá, jakmile je volná vstupní buňka).
  * Kapacita autobusových zálivů je jednoduché počítadlo `bay_used / bay_capacity` (záliv s kapacitou 1 pojme jeden autobus, další autobus při plném zálivu zůstane stát v jízdním pruhu).

---

## 7. Reprodukovatelnost a párové experimenty (`RandomStreams`)

Aby bylo možné férově porovnávat scénáře (např. **S0 semafor** vs. **S9 podchod** se stejným seedem – metoda *Common Random Numbers*), má každý běh **9 samostatných generátorů NumPy** (`RandomStreams.from_seed(seed)`):

1. `arrivals` – příjezdy na hlavní I/43
2. `ca` – náhodné zpomalení NaSch a změny pruhu
3. `pedestrians` – příchody a vlastnosti skupin chodců
4. `buses` – doby stanicování autobusů
5. `heavy` – rychlost kamionů ve stoupání a stochastické zaokrouhlování
6. `behavior` – vlastnosti řidičů (vřezávač, kamion vlevo, zdvořilost, odbočení)
7. `side` – příjezdy z vedlejších silnic (II/379, místní ulice)
8. `oncoming` – virtuální protisměr pro odbočování vlevo
9. `zipper` – ochota řidičů pouštět při zipu 1:1

Díky oddělení proudů platí, že když v S9 vypnete semafor, **přijedou na vstup přesně tatáž vozidla ve stejné časy jako v S0** – změna v době průjezdu je tedy způsobena čistě podchodem, nikoli jiným náhodným losem.

---

## 8. Rychlý tahák pro případné dotazy u prezentace

* **„Je to diskrétní simulace nebo celulární automat?“**
  *Hybridní model: čas a asynchronní události (příjezdy, semafor, jízdní řády, chodci) řídí diskrétní simulace SimPy, zatímco samotný pohyb vozidel po úseku běží jako synchronní celulární automat Nagel–Schreckenberg v NumPy s krokem 1 s.*
* **„Jak je naprogramovaný semafor na tlačítko?“**
  *Jako samostatný SimPy proces (`signal_controller`), který spí na `env.event()`. Stisk tlačítka ho probudí, respektuje minimální dobu zelené od minulé červené i zpoždění před červenou, a po dobu `red_duration_s` zablokuje buňku přechodu P6 pro celulární automat.*
* **„Jak zajišťujete, že srovnání scénářů není jen náhodný šum?“**
  *Párovými replikacemi se stejnými seedy (Common Random Numbers) přes 9 oddělených generátorů náhodných čísel a výpočtem 95% Studentových intervalů spolehlivosti rozdílu.*
