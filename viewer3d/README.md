# viewer3d – 3D přehrávač simulace I/43

Webová aplikace (Vite + TypeScript + Three.js) přehrává jeden běh simulace ve 3D.
Simulace se v prohlížeči nepočítá. Přehrávač čte soubory, které vyexportuje Python
(`uv run i43 export`), a běží offline (žádné mapové API ani klíče).

Při `npm run dev` jde novou simulaci spustit přímo z přehrávače (panel **Simulace**). Dev
server na pozadí zavolá `uv run i43 export` a hotový běh se sám načte. Statický build
(`npm run build`) je jen přehrávač bez backendu.

## Spuštění

Potřebuje Node.js LTS (≥ 20). npm má cache ve složce projektu (`.npmrc` → `.npm-cache/`).

```powershell
# 1) export běhu (z kořene repozitáře)
uv run i43 export --scenario S0 --seed 1                       # spustí S0 a převede ho → public/runs/S0_seed1/
uv run i43 export --run-dir outputs/S0/run_43 --out viewer3d/public/runs/S0_seed43   # převede hotový běh
uv run i43 export --scenario S7 --variant 1800 --from 07:00 --to 08:00               # varianta + výřez času

# 2) přehrávač
cd viewer3d
npm install
npm run dev        # http://localhost:5173  (výběr běhu, spouštění simulací z panelu)
npm run build      # typová kontrola + dist/ (statický web, otevře se přes npm run preview)
npm run lint       # ESLint + Prettier
npm test           # Vitest: loader, hodiny, semafor, geometrie pruhů, interpolace vozidel
```

V gitu je jen malý ukázkový běh `public/runs/sample_S0/` (S0, seed 43, výřez 7:00–7:30).
Ostatní běhy a `index.json` git ignoruje. Bez `index.json` se nabídne jen ukázka.

Parametry URL: `?run=<id>`, `&t=7:30` (čas), `&view=overview|lazany|climb|merge|signal`,
`&nogui`, `&nohud` a `&stress=500`. Poslední jen pro test výkonu: doplní vykreslovaná
vozidla kopiemi do 500.

## Ovládání

| co              | jak                                                                                                                                                                                                                                                           |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| přehrát / pauza | tlačítko v panelu nebo mezerník                                                                                                                                                                                                                               |
| rychlost        | posuvník 1×–60×                                                                                                                                                                                                                                               |
| čas             | posuvník, šipky ←/→ (±1 s, se Shiftem ±60 s), klik do časoprostorového diagramu                                                                                                                                                                               |
| skok na čas     | pole „skok na čas“ (např. `7:30`), potvrdit Enterem                                                                                                                                                                                                           |
| běh             | výběr v panelu „Běh“ (seznam z `public/runs/index.json`)                                                                                                                                                                                                      |
| kamera          | volně (myš: otáčení, posun, zoom), shora, sledovat vybrané vozidlo; pohledy Celý úsek, Lažany, Stoupací pruh, Spojení pruhů, Semafor, Lipůvka – kamera na ně plynule přeletí (1–1,8 s, chycení myší přelet zastaví; při „omezit pohyb“ v systému bez animace) |
| vozidlo         | najetí myší → typ a rychlost u kurzoru; klik → karta nahoře uprostřed (typ, rychlost, doba v systému, poloha, chování řidiče), „Sledovat kamerou“; Esc zavře                                                                                                  |
| barvy           | podle typu (každý typ má i vlastní tvar: auto, dodávka, lehké nákladní, sólo, kamion s návěsem, autobus) nebo podle rychlosti (jednobarevná škála 0–90 km/h)                                                                                                  |
| převýšení       | zvětšení výšek ×1–×5 (výchozí ×1,5, měřítko 1 jednotka = 1 m)                                                                                                                                                                                                 |
| budovy          | Zobrazení → „budovy (OpenStreetMap)“: domy Lažan a Lipůvky z OSM, podbarvené obytné zóny a názvy obcí                                                                                                                                                         |
| export          | snímek PNG, nahrávání WebM (MediaRecorder z canvasu)                                                                                                                                                                                                          |

Vzhled vychází ze silnice: grafitové panely, bílé písmo jako vodorovné značení a písmo
Overpass, které je přibalené, takže přehrávač běží offline. Karta vybraného vozidla je
modrá jako informativní dopravní značka. Jantarová barva patří zóně zipu a kurzoru času,
červená a zelená jen semaforu. Auta čekající na II/379 stojí na výběžku silnice u P7.

HUD ukazuje:

- čas a počet vozidel ve vozovce a ve frontě před vstupem,
- stav semaforu se zbývající červenou,
- délku kolony před spojením a před semaforem (`queue_spojeni_m`, `queue_semafor_m` ze simulace),
- počet aut čekajících na II/379 (`side_queue`),
- lidi na přechodech (jdou / čekají) a počet zaparkovaných aut.

Chodci jsou postavy: bílé = pěšky, zelené = z autobusu, modré = z parkoviště. U semaforu
čekají u obrubníku a vyjdou na zelenou chodců, na zebře jakmile jim auta dají přednost.
Vozidla odbočující na parkoviště nebo do ulice zatáčejí na výběžek. Fronty čekajících
aut z vedlejších silnic stojí na výběžcích, zaparkovaná auta na parkovišti naproti
zastávce. Pohled „Lipůvka: přechody a parkoviště“ ukáže celé místo.

Budovy (`public/map/buildings.json`, `scripts/fetch_buildings.py`) jsou skutečné půdorysy
z OpenStreetMap (© přispěvatelé OSM, ODbL). Výška je z počtu podlaží, jinak podle typu
(rodinný dům 1 podlaží s podkrovím a sedlovou střechou, garáž a kůlna 2,5 m s rovnou
střechou, stodola 5 m). Domy mezi kamerou a místem, kam se kamera dívá, se v kuželu kolem
pohledu „rozpustí“ (v jádru zmizí, na okraji zrní), takže auta na silnici zůstanou vidět.
Do simulace budovy nevstupují.

- časoprostorový diagram celého běhu s kurzorem.

## Spouštění simulací z přehrávače (panel „Simulace“, jen `npm run dev`)

1. Vyber scénář S0–S8, u S3, S4, S5, S6, S7 a S8 i variantu, a seed.
2. V části „Parametry“ uprav hodnoty. Výchozí jsou hodnoty zvolené varianty, „↺“ je vrátí.
   Měnit jde:
   - násobek poptávky, konstantní poptávka (S7), podíl kamionů a délka buňky,
   - semafor (zapnutý, délka červené, min. odstup červených, četnost stisků mimo špičku a ve špičce),
   - zip × předčasné zařazení a konec stoupacího pruhu (P4, nebo P6 = bez spojení),
   - limit mimo obec, autobusy a pomalé kamiony ve stoupání.
3. „▶ Spustit simulaci“ spustí celý běh (06:15–08:30). S0 trvá asi 5 s, zahlcený S7 déle.
   Stav ukazuje uplynulý čas. Hotový běh se přidá do seznamu „Běh“ a hned se načte.

Seznam parametrů je jediný a je v `src/i43sim/catalog.py`. Dev server (`sim-api.ts`)
pošle do `i43 export --set` jen klíče z tohoto seznamu s hodnotou správného typu a rozsahu,
proces spouští bez shellu a vždy jen jednu simulaci najednou. Stejné nastavení dává stejné
id běhu (`S0_seed43_<hash>`), takže se jen přepíše. Totéž z příkazové řádky:

```powershell
uv run i43 scenarios                                         # scénáře, varianty, parametry
uv run i43 export -s S0 --seed 7 --set signal.red_duration_s=25 --set demand.scale=1.5
```

## Uložené konfigurace (presety)

Nastavení, které upravuješ, jde uložit pod názvem a později znovu vyvolat. Funguje v panelu
**Simulace → Uložené konfigurace** (scénář, varianta, seed a změněné parametry) i ve
formuláři **Nový experiment** na stránce Porovnání (druh, scénáře, počet běhů a změny
parametrů pro všechny scénáře).

| akce             | co dělá                                                                                                                                                                      |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| uložit           | v `npm run dev` zapíše `config/presets/<id>.json` (id = název bez diakritiky); bez dev serveru jen do prohlížeče                                                             |
| načíst           | seznam nabízí **3 naposled uložené**; vybraná se nastaví do panelu / formuláře, pak stačí ▶ Spustit. Starší soubory zůstávají v `config/presets/` (`uv run i43 preset list`) |
| exportovat JSON  | stáhne soubor `i43-<id>.json` (např. pro kolegu nebo do gitu)                                                                                                                |
| importovat JSON  | načte exportovaný soubor (i víc najednou), uloží ho a nastaví                                                                                                                |
| smazat           | smaže vybranou konfiguraci                                                                                                                                                   |
| kopírovat příkaz | zkopíruje odpovídající `uv run i43 …`                                                                                                                                        |

Konfiguraci hotového experimentu ukazuje stránka Porovnání nad hlavními čísly
(„Upravit a spustit znovu“, „Uložit konfiguraci“, „Export JSON“). Z příkazové řádky:

```powershell
uv run i43 preset list                         # uložené konfigurace
uv run i43 preset show cervena-20-s            # obsah a odpovídající příkaz
uv run i43 preset run cervena-20-s             # spustí ji (běh → export, experiment → compare …)
uv run i43 preset run C:\cesta\i43-x.json      # nebo exportovaný soubor
uv run i43 preset run cervena-20-s --dry-run   # jen vypíše příkaz
```

Formát (`src/presets.ts`, `src/i43sim/presets.py`): `format: "i43-preset"`, `version: 1`,
`name`, `target: "run" | "experiment"` a buď `run: {scenario, variant, seed, set}`, nebo
`experiment: {kind, scenarios, runs, set}`. `set` obsahuje jen změněné parametry
(`klíč: hodnota`, stejné klíče jako `--set`). Dev server konfiguraci před uložením
zkontroluje proti katalogu stejně jako spuštění, takže uložit jde jen to, co jde i spustit.

## Stránka Porovnání (`compare.html`) – notebook

Každý experiment z `public/experiments/` (vytváří `uv run i43 compare`, `validate-delay`,
`sensitivity`, `sweep`, případně `uv run i43 report build`) je jeden **notebook**: textové
buňky (co a proč), buňka s příkazem, který výsledek spočítal (`In [n]`, jeho textový výstup
`Out[n]`), a buňky s grafy (sbalený vstup s popisem, pod ním graf). Otevře se v
`npm run dev` na http://localhost:5173/compare.html nebo tlačítkem „📊 Porovnání scénářů“.

Buňka s příkazem má tlačítka ▶ spustit znovu (jen `npm run dev`, průběh se ukazuje
v buňce a hotový notebook se sám načte), ✎ upravit ve formuláři, ⧉ kopírovat příkaz,
💾 uložit konfiguraci a ⤓ exportovat ji jako JSON.

Notebook porovnání (např. semafor S0 × podchod S9):

1. **Úvod a závěr**: scénáře, počet párových běhů, závěr vygenerovaný z párových rozdílů;
   `In [1]` je příkaz experimentu, výstup je tabulka hlavních ukazatelů jako v CLI.
2. **Efekt na všechny ukazatele** (forest plot): změna v % základu s 95% IS.
3. **Spolehlivost cesty**: průměr, medián (P50), P85 a P95 doby průjezdu s 95% IS a P95 po
   10 minutách během rána (kolik musí řidič počítat, když má smůlu).
4. **Kde se ztrácí čas a kdy je kolona**: rozklad doby průjezdu a období se zdržením ≥ 2 min.
5. **Průběh rána**: zdržení, mapa párových rozdílů ukazatel × čas, délka kolony.
6. **Autobusy po spojích**: každý spoj (plánovaný čas vjezdu, linka) – stání mimo
   zastávky (v koloně, na semaforu) nebo doba průjezdu; v režimu Rozdíl párový rozdíl
   po spojích s 95% IS.
7. **Bod zlomu podle intenzity**: odkaz na experiment `i43 sweep` se stejnými scénáři
   (zdržení × intenzita, bod zlomu, rozdíl po intenzitách, další ukazatele). Když ještě
   není spočten, buňka s příkazem ho spustí (▶, asi 2 min).
8. **Kolik běhů stačí**: průměr s 95% IS po 2, 3, … bězích pro každý scénář i párový
   rozdíl a pás ±5 % (cíl přesnosti); text pod grafem říká, zda počet běhů stačí.
9. **Srovnání s měřením** Londin 2022 (jen srovnání: měření z doby covidu, časy byly menší
   než dnes a dnes nejsou ověřitelné), **citlivost** (tornádo), **párové běhy**
   (svahový graf + rozložení); výsledky jsou v grafech, tabulka všech ukazatelů je sbalená
   (data, CSV).

**Zip** (oddíl, když experiment má data pořadí): kolik aut na konci spojení přijelo
zleva, jak často se pruhy střídají, kolik aut zleva jede za sebou a kolik zprava mezi nimi
(zip 1:1 = 1 a 1), a vedle toho dopad na kolony.

Seznam experimentů a formulář Nový experiment jsou v postranním panelu, který je po
načtení sbalený; otevře ho tlačítko **☰ Experimenty** v hlavičce (a ✎ v buňce s příkazem).

Lišta nahoře platí pro celý notebook: **Scénáře** (Semafor (S0) | Podchod (S9) | Oba |
Rozdíl podchod − semafor; rozdíl je párový po seedech), **Časové grafy** (výřez času,
pásmo 95% IS, jednotlivé běhy) a obsah s odkazy na oddíly. U každého grafu jsou CSV
(pro Excel: `;` a desetinná čárka), PNG a SVG, u časových grafů i Tabulka.

Experimenty spočtené před přidáním percentilů a dat po spojích tyto oddíly nemají;
notebook to napíše a nabídne je přepočítat (▶ v `In [1]`).

Snímky všech experimentů: `node scripts/compare-shots.mjs` (do `captures/`).

## Nahrávání a kontroly (`npm run record`)

Skript `scripts/record.mjs` spustí Vite server a ovládá stránku přes Playwright
(`playwright-core`). Používá nainstalovaný Edge (`--browser chrome` pro Chrome), žádný
prohlížeč nestahuje. Výstupy jdou do `captures/`, kterou git ignoruje.

```powershell
npm run record -- --mode shots --run sample_S0 --at 7:21:45              # 3 snímky: celek, spojení, semafor
npm run record -- --mode png   --run sample_S0 --from 7:30 --to 7:31 --fps 10   # PNG sekvence
npm run record -- --mode webm  --run sample_S0 --from 7:21 --seconds 60 --speed 1 --view signal
npm run record -- --mode fps   --run sample_S0 --at 7:30 --speed 10 [--stress 500]
npm run check-page -- --run sample_S0                                  # konzole, semafor, staničení, polohy
npm run record -- --mode ui-sim --red 25        # přes panel Simulace změní červenou, spustí S0, ověří načtený běh
uv run python ../scripts/check_viewer.py captures/check_sample_S0.json    # polohy vs. trajectories.parquet
```

## Formát dat

Popis je v `docs/architektura.md`, oddíl 5.2, a v `src/i43sim/export_viewer.py`. Typy jsou
v `src/data/types.ts`. Stručně:

- `manifest.json`: běh, body P0–P8, úseky, zastávky, intervaly červené, autobusy v zálivu,
  osa silnice a rozvržení binárních souborů;
- `frames_NNN.bin`: CSR po snímcích se sloupci `offsets`, `id`, `s` (čelo [m]), `v` [m/s],
  `kind`, `lane`;
- `vehicles.bin` (příjezd, vjezd, výjezd) a `series.bin` (časové řady, kolony).

## Struktura

```
src/
├── main.ts               start aplikace, smyčka, výběr vozidla, API pro skripty (window.__i43)
├── data/loader.ts        index.json, manifest, binární chunky → typová pole
├── data/types.ts         typy formátu exportu
├── scene/road.ts         osa (GPS → lokální metry, výška z DMR 5G), pruhy, spojení, zálivy
├── scene/terrain.ts      pás terénu podle profilu osy
├── scene/props.ts        cedule obcí, semafor, zastávky, staničení po 100 m, popisky
├── scene/labels.ts       textové sprity
├── scene/vehicles.ts     VehicleSampler (interpolace) + VehicleLayer (InstancedMesh)
├── playback/clock.ts     čas, rychlost, seek, převod na hodiny
├── playback/events.ts    časová osa semaforu a zálivů
├── camera/controls.ts    orbit, shora, sledování, pevné pohledy
├── ui/panel.ts, ui/hud.ts
├── ui/simPanel.ts        panel Simulace (+ uložené konfigurace běhu)
├── presets.ts            formát, kontrola, úložiště, export/import konfigurací
├── compare/              stránka Porovnání: main.ts, charts.ts (Observable Plot),
│                         exporting.ts (CSV, PNG, SVG), config.ts
└── capture/record.ts     PNG, WebM
```

## Známá omezení

- Šířka pruhu (3,5 m), šířka a výška vozidel, tvar zálivu, náběh stoupacího pruhu (20 m před
  P2) a zaústění II/379 jsou jen vizuální, v datech nejsou. Staničení všech prvků je z dat.
- Terén vedle silnice je rovný v příčném směru. Výška je známá jen na ose (DMR 5G).
- Semafor ukazuje jen červenou a zelenou, jak je exportováno. Žlutou model nemá (prodleva
  3 s po stisku není samostatná fáze).
- Zastávky, které nemají v `usek.json` vlastní bod („Lažany, rozcestí Újezd“), mají jen
  staničení z `vstupy.json`.
