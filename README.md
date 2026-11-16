# i43-simulace

Mikrosimulace ranní dopravy na silnici **I/43 Lažany → Lipůvka** (směr Brno) pro předmět
*Modelování a simulace*. Jádrem je celulární automat Nagel–Schreckenberg (NumPy), který řídí
diskrétní simulace událostí (SimPy).

**Výzkumná otázka:** vzniká kolona hlavně u spojení pruhů (konec stoupacího pruhu před
Lipůvkou), nebo u semaforu pro chodce na výzvu v Lipůvce? Dále se zkoumá vliv kamionů,
autobusů, zipového zařazování, rychlostního limitu a intenzity dopravy.

> **Stav: krok 6 hotový – všechny vrstvy modelu.** Automat NaSch je ověřený na okruhu
> (`i43 ring`) a běží na otevřené silnici s příjezdy po čtvrthodinách, limity po úsecích,
> stoupacím pruhem, přejížděním podle Rickerta et al. (1996), spojením zip / předčasně,
> pomalými kamiony ve stoupání, semaforem pro chodce na výzvu a autobusy podle GTFS
> (`i43 run`). Další krok je kalibrace podle vlastního měření (četnost stisků, délka
> červené, doby průjezdu, počet aut po 5 min). Výchozí buňka 7,5 m odpovídá kapacitě
> naměřené v Lipůvce (DP Londin 2022) lépe než 2,5 m – viz `docs/architektura.md`, oddíl 12.
>
> **Výchozí simulace** běží 6–10 h s poptávkou ve špičce 6:45–8:15 ~1 200 voz/h a mixem
> vozidel ze sčítání (~8 % těžkých). Obsahuje chodce na přechodu se semaforem i na zebře, parkoviště naproti zastávce,
> vedlejší silnice (II/379, místní komunikace) s odbočováním a pouštěním (oddíl 14).
>
> **3D přehrávač** (`viewer3d/`, Three.js) přehraje libovolný běh po `uv run i43 export`
> na skutečné ose silnice z OSM s výškami z DMR 5G. Návod je ve `viewer3d/README.md`.

## Úsek

| Kód | Úsek | s [m] | pruhy | limit |
|---|---|---|---|---|
| U1 | Průjezd Lažany | 0,0–1 223,1 | 1 | 50 |
| U2 | Za Lažany před stoupacím pruhem | 1 223,1–1 247,7 | 1 | 90* |
| U3 | Stoupání se stoupacím pruhem | 1 247,7–1 781,7 | 2 | 90* |
| U4 | Spojení pruhů | 1 781,7–1 939,5 | 2→1 | 90* |
| U5 | Za spojením do Lipůvky | 1 939,5–1 978,2 | 1 | 90* |
| U6 | Lipůvka po přechod se semaforem | 1 978,2–2 489,9 | 1 | 50 |
| U7 | Za přechodem po vyústění II/379 | 2 489,9–2 737,5 | 1 | 50 |

\* neověřeno (implicitní v OSM, možná 70 km/h). Celkem 2 737,5 m = 365 buněk po 7,5 m.

## Rychlý start

```bash
uv sync                      # prostředí (Python 3.13, viz .python-version)
uv run i43 --help            # příkazy run, batch, plot, export, ring, validate
uv run i43 validate          # kontrola data/*.json a scénářů S0–S8
uv run i43 ring              # krok 2: okruh → outputs/ring/ (fundamentální a časoprostorový diagram)
uv run i43 run -s S0         # jeden běh scénáře → outputs/S0/run_<seed>/ (+ spacetime.png)
uv run i43 run -s S6 --cell-length 2.5   # jemná mřížka 2,5 m
uv run i43 export -s S0 --seed 1   # běh pro 3D přehrávač → viewer3d/public/runs/S0_seed1/
uv run i43 compare -s S0 -s S9 -n 10   # semafor × podchod: párové porovnání, 95% IS
uv run i43 batch -s S0 -n 30   # 30 replikací scénáře, CSV v outputs/batch/
uv run i43 validate-delay -s S0 -n 10   # průběh rána × měření Londin 2022 (jen srovnání, doba covidu)
uv run i43 sensitivity -n 5   # citlivost rozdílu S9 − S0 na předpoklady
uv run i43 sweep -s S0 -s S9 -n 5   # bod zlomu: stálá intenzita 600–1 800 voz/h
uv run i43 compare -s S0 -s S10 -s S3:early -n 10   # zip: do mezer × 1:1 × předčasně
uv run i43 report build        # data pro stránku Porovnání (viewer3d/compare.html)
uv run i43 preset list         # konfigurace uložené ve webu (config/presets/*.json)
uv run i43 preset run <id>     # spustí uloženou konfiguraci (běh nebo experiment)
uv run jupyter lab notebooks/analyza_scenaru.ipynb   # grafy experimentů v notebooku
cd viewer3d && npm install && npm run dev   # 3D přehrávač (Node.js LTS)
uv run python -m pytest      # testy
uv run ruff check            # lint
uv run mypy                  # typy (strict, src/)
uv run pre-commit install    # git hooky
```

`make lint | test | check | run SCENARIO=S0 | batch RUNS=30 | data` (Makefile je jen obal
nad `uv run`). `make data` znovu vygeneruje `data/*.json` z `data/raw/`.

## Struktura

```
data/raw/          původní podklady (PDF, JSON)
data/usek.json     úseky, body, stoupání, mapy buněk (generováno)
data/vstupy.json   intenzity, mix vozidel, typy, autobusy (generováno)
config/            default.yaml + scenarios/S0–S8.yaml
src/i43sim/        balíček (units, schemas, config, road, vehicles, ca, events,
                   engine, metrics, experiments, export, export_viewer, viz, cli)
viewer3d/          3D přehrávač (Vite + TypeScript + Three.js)
scripts/           convert_raw.py, fetch_axis.py (osa OSM + DMR 5G), check_viewer.py
tests/             smoke testy
docs/              architektura.md, zdroje.md
notebooks/         kalibrace, průzkum
outputs/           výsledky běhů (není v gitu)
viewer3d/          3D přehrávač (krok 2)
```

Podrobnosti najdete v [docs/architektura.md](docs/architektura.md).

## Licence

MIT, © 2026 Lukáš Kleveta.
