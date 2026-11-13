# viewer3d – 3D přehrávač (krok 2, zatím neimplementováno)

Plán: webová aplikace **Three.js + Vite**, která přehraje jeden běh simulace ve 3D.

* Vstup: adresář běhu `outputs/<varianta>/run_<seed>/` (`meta.json` + `trajectories.parquet`),
  nebo jeho převod přes `uv run i43 export --target viewer3d/public/data`.
* Formát dat popisuje `docs/architektura.md`, oddíl 5, a definuje `src/i43sim/export.py`.
* Silnice se vykreslí z `meta.polyline` (s_m → lat/lon/z) a `meta.segments` (počet pruhů).
  Vozidla jsou kvádry délky `vehicle_types[kind].length_m` a mezi ticky se interpolují.

`node_modules/`, `dist/` a `public/data/` nepatří do gitu (viz `.gitignore`).
