// Headless rendering, capture and checks of the 3D viewer via Playwright.
//
//   npm run record -- --mode shots --run sample_S0 --at 7:30
//   npm run record -- --mode png   --run sample_S0 --from 7:30 --to 7:31 --fps 10
//   npm run record -- --mode webm  --run sample_S0 --from 7:30 --seconds 60 --speed 1
//   npm run record -- --mode fps   --run sample_S0 --at 7:30 --speed 10
//   npm run check-page             (= --mode check: console errors, layout, signal, positions)
//
// Uses the installed Microsoft Edge (or Chrome with --browser chrome) – Playwright does not
// download any browser. Output goes to viewer3d/captures/ (ignored by git).
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { createServer } from 'vite';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');

function parseArgs(argv) {
  const a = {
    mode: 'shots',
    run: 'sample_S0',
    at: '7:30',
    from: '7:30',
    to: '7:31',
    seconds: 60,
    speed: 1,
    fps: 10,
    width: 1600,
    height: 900,
    out: join(ROOT, 'captures'),
    browser: 'msedge',
    view: 'signal',
    stress: 0,
    headed: false,
    color: 'kind',
  };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (k === '--check') a.mode = 'check';
    else if (k === '--headed') a.headed = true;
    else if (k.startsWith('--')) a[k.slice(2)] = argv[++i];
  }
  for (const k of ['seconds', 'speed', 'fps', 'width', 'height', 'stress']) a[k] = Number(a[k]);
  return a;
}

const clockToS = (c) => {
  const [h, m, s = 0] = c.split(':').map(Number);
  return h * 3600 + m * 60 + s;
};

async function main() {
  const args = parseArgs(process.argv.slice(2));
  await mkdir(args.out, { recursive: true });
  const server = await createServer({
    root: ROOT,
    logLevel: 'error',
    server: { port: 5199, strictPort: false },
  });
  await server.listen();
  const url = server.resolvedUrls.local[0];
  const browser = await chromium.launch({
    channel: args.browser,
    headless: !args.headed,
    args: ['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=d3d11'],
  });
  const page = await browser.newPage({ viewport: { width: args.width, height: args.height } });
  const errors = [];
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  page.on('pageerror', (e) => errors.push(String(e)));
  try {
    await page.goto(`${url}?run=${args.run}&stress=${args.stress}`);
    await page.waitForFunction(() => window.__i43?.ready || window.__i43?.error, null, {
      timeout: 60000,
    });
    const err = await page.evaluate(() => window.__i43.error);
    if (err) throw new Error(err);
    const info = await page.evaluate(() => window.__i43.info());
    const start = clockToS(info.startClock);
    const tOf = (clock) => clockToS(clock) - start;
    await page.evaluate((c) => window.__i43.setColorMode(c), args.color);
    const gpu = await page.evaluate(() => {
      const gl = document.createElement('canvas').getContext('webgl2');
      const ext = gl?.getExtension('WEBGL_debug_renderer_info');
      return ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'unknown';
    });
    console.log(`běh ${args.run}: ${info.frames} kroků, WebGL: ${gpu}`);

    if (args.mode === 'shots') {
      for (const view of ['overview', 'merge', 'signal']) {
        await page.evaluate((v) => window.__i43.preset(v), view);
        const data = await page.evaluate((t) => window.__i43.renderAt(t), tOf(args.at));
        await page.waitForTimeout(150);
        const file = join(args.out, `${args.run}_${view}_${args.at.replace(/:/g, '-')}.png`);
        await page.screenshot({ path: file });
        console.log(`snímek ${view}: ${file} (${Math.round(data.length / 1024)} kB canvas)`);
      }
    } else if (args.mode === 'png') {
      const dir = join(args.out, `${args.run}_png`);
      await mkdir(dir, { recursive: true });
      await page.evaluate(() => window.__i43.preset('signal'));
      const t0 = tOf(args.from);
      const t1 = tOf(args.to);
      const n = Math.round((t1 - t0) * args.fps);
      for (let i = 0; i <= n; i++) {
        const dataUrl = await page.evaluate((t) => window.__i43.renderAt(t), t0 + i / args.fps);
        const buf = Buffer.from(dataUrl.split(',')[1], 'base64');
        await writeFile(join(dir, `frame_${String(i).padStart(5, '0')}.png`), buf);
      }
      console.log(`${n + 1} snímků → ${dir}`);
    } else if (args.mode === 'webm') {
      await page.evaluate((v) => window.__i43.preset(v), args.view);
      const b64 = await page.evaluate(
        ([t, s, sp]) => window.__i43.recordWebm(t, s, sp),
        [tOf(args.from), args.seconds, args.speed],
      );
      const file = join(
        args.out,
        `${args.run}_${args.from.replace(/:/g, '-')}_${args.seconds}s.webm`,
      );
      await writeFile(file, Buffer.from(b64, 'base64'));
      console.log(`video: ${file} (${((b64.length * 0.75) / 1e6).toFixed(1)} MB)`);
    } else if (args.mode === 'fps') {
      await page.evaluate((v) => window.__i43.preset(v), args.view);
      await page.evaluate((t) => window.__i43.setTime(t), tOf(args.at));
      const r = await page.evaluate((sp) => window.__i43.measureFps(10000, sp), args.speed);
      console.log(
        `fps: ${r.fps.toFixed(1)} (${r.frames} snímků za 10 s, max. ${r.maxDrawn} vozidel, ` +
          `CPU na snímek průměr ${r.cpuMeanMs.toFixed(2)} ms, max. ${r.cpuMaxMs.toFixed(2)} ms)`,
      );
    } else if (args.mode === 'ui-sim') {
      // end-to-end: change „červená [s]“ in the Simulace panel, run S0, check the loaded run
      const red = Number(args.red ?? 25);
      await page.locator('.lil-gui .lil-title', { hasText: 'Parametry' }).first().click();
      const row = page.locator('.lil-gui .lil-controller', { hasText: 'červená [s]' }).first();
      await row.waitFor({ timeout: 60000 });
      const input = row.locator('input').first();
      await input.fill(String(red));
      await input.press('Enter');
      await page.locator('.lil-gui button', { hasText: 'Spustit simulaci' }).first().click();
      const status = page.locator('.lil-gui .lil-controller', { hasText: 'stav' }).locator('input');
      await page.waitForFunction(
        (el) => /hotovo|chyba/.test(el.value),
        await status.elementHandle(),
        { timeout: 600000, polling: 500 },
      );
      const text = await status.inputValue();
      const loaded = await page.evaluate(() => window.__i43.manifest());
      const reds = loaded.signal.red.slice(0, -1).map(([a, b]) => b - a);
      const ok = /hotovo/.test(text) && reds.every((d) => Math.abs(d - red) < 1e-3); // float32 event times;
      await page.evaluate(() => window.__i43.preset('signal'));
      await page.waitForTimeout(500);
      const file = join(args.out, `ui-sim_${loaded.run.id}.png`);
      await page.screenshot({ path: file });
      console.log(`stav: ${text}`);
      console.log(
        `načtený běh: ${loaded.run.id} (${loaded.run.label}), červené ${reds.length}× po ${[...new Set(reds.map((d) => d.toFixed(2)))].join(', ')} s`,
      );
      console.log(`snímek: ${file}`);
      if (!ok) process.exitCode = 1;
    } else if (args.mode === 'check') {
      const manifest = JSON.parse(
        await readFile(join(ROOT, 'public', 'runs', args.run, 'manifest.json'), 'utf8'),
      );
      const report = { run: args.run, gpu, errors };
      // 1) stationing of lanes, merge and signal
      report.layout = await page.evaluate(() => window.__i43.layoutCheck());
      // 2) signal lamp vs exported red intervals (around every boundary + random times)
      const times = [];
      for (const [a, b] of manifest.signal?.red ?? []) {
        times.push(a - 0.01, a, a + 0.5, b - 0.01, b, b + 0.5);
      }
      for (let i = 0; i < 500; i++) {
        times.push(info.t0 + (i / 499) * (info.t1 - info.t0));
      }
      const shown = await page.evaluate((ts) => window.__i43.signalAt(ts), times);
      const expected = times.map((t) =>
        (manifest.signal?.red ?? []).some(([a, b]) => t >= a && t < b),
      );
      report.signal = {
        checked: times.length,
        mismatches: times.filter((t, i) => shown[i] !== expected[i]).length,
      };
      // 3) drawn vehicle positions at a few frame times (compared in Python with the export)
      // frame times spread over the run (+ one between two frames) inside its time window
      const mid = Math.round((info.t0 + info.t1) / 2);
      const at = [Math.round(info.t0) + 60, mid, mid + 0.5, Math.round(info.t1) - 60];
      // plus the middle of every 4th bus-bay interval (a bus must be drawn in the bay)
      manifest.bays
        .filter((_, i) => i % 4 === 0)
        .map((b) => Math.round((b.t_in_s + b.t_out_s) / 2))
        .filter((t) => t > info.t0 + 1 && t < info.t1 - 1)
        .forEach((t) => at.push(t));
      report.drawn = {};
      for (const t of at) report.drawn[t] = await page.evaluate((x) => window.__i43.drawnAt(x), t);
      const file = join(args.out, `check_${args.run}.json`);
      await writeFile(file, JSON.stringify(report));
      console.log(`layout: ${JSON.stringify(report.layout)}`);
      console.log(`semafor: ${report.signal.checked} časů, neshod ${report.signal.mismatches}`);
      console.log(
        `chyby v konzoli: ${errors.length}${errors.length ? '\n' + errors.join('\n') : ''}`,
      );
      console.log(`zpráva: ${file}`);
      if (errors.length || report.signal.mismatches) process.exitCode = 1;
    } else {
      throw new Error(`neznámý režim ${args.mode}`);
    }
    if (errors.length && args.mode !== 'check') {
      console.error(`chyby v konzoli:\n${errors.join('\n')}`);
      process.exitCode = 1;
    }
  } finally {
    await browser.close();
    await server.close();
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
