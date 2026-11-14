// Screenshots of the comparison page for every experiment (+ console error check).
//   node scripts/compare-shots.mjs            → captures/compare_<experiment>.png
import { mkdir, readFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const out = join(ROOT, 'captures');
await mkdir(out, { recursive: true });
const index = JSON.parse(await readFile(join(ROOT, 'public', 'experiments', 'index.json'), 'utf8'));
const server = await createServer({ root: ROOT, logLevel: 'error', server: { port: 5194 } });
await server.listen();
const browser = await chromium.launch({ channel: process.env.BROWSER ?? 'msedge' });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
try {
  for (const e of index.experiments) {
    await page.goto(`${server.resolvedUrls.local[0]}compare.html?exp=${e.name}`);
    await page.waitForFunction(() => window.__cmp?.ready, null, { timeout: 60000 });
    await page.waitForSelector('.chart svg', { timeout: 30000 });
    await page.waitForTimeout(300);
    const file = join(out, `compare_${e.name}.png`);
    await page.screenshot({ path: file, fullPage: true });
    console.log(`${e.name}: ${file}`);
  }
  console.log(`chyby v konzoli: ${errors.length}${errors.length ? '\n' + errors.join('\n') : ''}`);
  if (errors.length) process.exitCode = 1;
} finally {
  await browser.close();
  await server.close();
}
