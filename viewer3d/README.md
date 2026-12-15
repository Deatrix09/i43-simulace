# i43-viewer3d

Webové rozhraní simulace silnice **I/43 Lažany → Lipůvka** (Three.js + Vite + Observable Plot).

## Stránky

- `index.html` — **3D přehrávač** vyexportovaných běhů (`public/runs/`), s výběrem pohledů,
  kartou vybraného vozidla, exportem PNG/WebM a panelem **Simulace** pro spouštění nových běhů
  v režimu `npm run dev`.
- `compare.html` — **Porovnání scénářů** (`public/experiments/`): srovnání S0 (semafor) vs. S9
  (podchod), optimalizace semaforu, příčiny kolon a citlivostní analýza.

## Spuštění

```bash
cd viewer3d
npm install
npm run dev       # http://localhost:5173/ a /compare.html (včetně /api/run přes uv run i43)
npm run build     # statický build do dist/
npm test          # Vitest
npm run lint      # ESLint + Prettier
```

## Ovládání 3D přehrávače

- **Myš**: tažení otáčí, pravé tlačítko posouvá, kolečko přibližuje, klik na vozidlo otevře jeho kartu.
- **Klávesnice**: `Mezerník` spustí/pozastaví, `←`/`→` posune o 1 s (`Shift` o 60 s), `P` otevře/zavře Petriho síť semaforu P6, `Esc` zavře kartu.
- **URL parametry**: `?run=<id>&t=07:15&view=overview|lazany|climb|zip|lipuvka|signal|parking&petri&nogui&nohud`.
