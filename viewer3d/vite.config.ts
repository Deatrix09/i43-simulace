import { defineConfig } from 'vitest/config';
import { simApi } from './sim-api';

// Static app: runs are fetched from public/runs/ (relative base so dist/ works from any path).
// In `npm run dev` the sim-api plugin also lets the viewer run new simulations (uv run i43).
export default defineConfig({
  base: './',
  plugins: [simApi()],
  server: { port: 5173, strictPort: false },
  preview: { port: 4173 },
  build: {
    target: 'es2022',
    chunkSizeWarningLimit: 1200,
    // two pages: the 3D viewer and the scenario comparison
    rollupOptions: { input: { main: 'index.html', compare: 'compare.html' } },
  },
  test: { environment: 'node', include: ['src/**/*.test.ts', '*.test.ts'] },
});
