# i43-simulace

Mikrosimulace ranní dopravy na silnici **I/43 Lažany → Lipůvka** (směr Brno). Jádrem modelu je
celulární automat **Nagel–Schreckenberg** (NumPy) řízený diskrétní simulací událostí (**SimPy**),
doplněný o 3D vizualizaci a porovnání scénářů ve **Three.js / Vite** (`viewer3d/`).

## Struktura repozitáře

```text
config/            default.yaml, scenarios/S0–S12.yaml, presets/*.json
data/              usek.json, vstupy.json, osa_i43.json, validation/
docs/              zdroje.md
src/i43sim/
  units.py         převody fyzikálních a modelových jednotek
  schemas.py       Pydantic schémata pro data/*.json
  config.py        načítání YAML konfigurace a scénářů
  road.py          úseky a mapy buněk (rychlostní limit, pruhy, sklon)
  vehicles.py      typy vozidel, dopravní mix a stav vozidel (Fleet)
  ca.py            pravidla NaSch, změna pruhu / zip a omezení ve stoupání
  events.py        SimPy procesy (příjezdy, semafor, autobusy, chodci, vjezdy)
  metrics.py       sběr metrik (doby průjezdu, kolony, propustnost, zip)
  engine.py        SimulationEngine propojující SimPy a kroky CA
  export.py        export běhu (Parquet/NPZ/JSON) a binární export pro viewer3d
  experiments.py   replikace, intervaly spolehlivosti, sweep, citlivost, validace
  report.py        ukládání experimentů a generování JSON pro compare.html
  catalog.py       katalog parametrů a uložené konfigurace (presety)
  plots.py         časoprostorové a fundamentální diagramy (Matplotlib)
  cli.py           příkazová řádka i43 (Typer)
tests/             unit a integrační testy (pytest)
viewer3d/          webová aplikace: 3D přehrávač (index.html) a Porovnání (compare.html)
```

## Rychlý start

```bash
# Python simulace
uv sync
uv run i43 --help
uv run i43 validate
uv run i43 run -s S0
uv run i43 export -s S0 --seed 1
uv run i43 compare -s S0 -s S9 -n 10
uv run python -m pytest

# 3D přehrávač a Porovnání (Node.js >= 20)
cd viewer3d
npm install
npm run dev        # http://localhost:5173/ (3D přehrávač) a /compare.html
npm run build
npm test
```

## Licence

MIT, © 2026 Lukáš Kleveta.
