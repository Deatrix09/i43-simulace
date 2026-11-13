import { defineConfig } from 'vitest/config';

// Static app: runs are fetched from public/runs/ (relative base so dist/ works from any path).
export default defineConfig({
  base: './',
  server: { port: 5173, strictPort: false },
  preview: { port: 4173 },
  build: { target: 'es2022', chunkSizeWarningLimit: 1200 },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
});
