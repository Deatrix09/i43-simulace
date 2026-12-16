# i43-simulace

Mikrosimulace ranní dopravy na silnici **I/43 v úseku Lažany → Lipůvka** (směr Brno). Model kombinuje celulární automat **Nagel–Schreckenberg** (NumPy) s diskrétní simulací událostí (**SimPy**) a obsahuje interaktivní 3D vizualizaci a porovnání scénářů (**Three.js / Vite**).

## Odkazy k projektu

- **Zdrojový kód (GitHub repozitář):** [https://github.com/Deatrix09/i43-simulace](https://github.com/Deatrix09/i43-simulace)
- **Živá ukázka – 3D přehrávač (Cloudflare Pages):** [https://i43-simulace.pages.dev/](https://i43-simulace.pages.dev/)
- **Živá ukázka – Porovnání scénářů (Cloudflare Pages):** [https://i43-simulace.pages.dev/compare.html](https://i43-simulace.pages.dev/compare.html)

## Obsah repozitáře

- `src/i43sim/` – jádro simulace (`engine.py`, `ca.py`, `events.py`, `subsystems.py`, `road.py`, `vehicles.py`, `metrics.py`, `units.py`) a podpůrné moduly v `src/i43sim/support/` (načítání dat, konfigurace, exporty, experimenty, reporty, CLI `i43`). Podrobný popis architektury je v `src/i43sim/README.md`.
- `config/` – výchozí konfigurace (`default.yaml`) a scénáře `S0–S12`.
- `data/` – geometrie komunikace (`usek.json`, `osa_i43.json`), dopravní vstupy (`vstupy.json`) a validační měření (`validation/`).
- `viewer3d/` – webová aplikace (3D přehrávač a porovnávací dashboard).
- `tests/` – unit a integrační testy (`pytest`).

## Rychlé lokální spuštění

```bash
git clone https://github.com/Deatrix09/i43-simulace.git
cd i43-simulace

# Python simulace a testy
uv sync
uv run i43 validate
uv run i43 run -s S0 --no-export
uv run python -m pytest

# 3D přehrávač (volitelně lokálně)
cd viewer3d
npm install
npm run dev
```
