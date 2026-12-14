// Run from web against a local preview. Optional AXE_PATH, AP_CHIP and AP_GRAPH stay local.
import { chromium, firefox, webkit } from 'playwright-core';
import { readFile } from 'node:fs/promises';
import assert from 'node:assert/strict';
const url = process.env.PREVIEW ?? 'http://localhost:4173/';
assert(['localhost', '127.0.0.1'].includes(new URL(url).hostname));
const cycles = Number(process.env.CYCLES || 1);
assert(Number.isInteger(cycles) && cycles >= 1);
assert(!process.env.ENGINE || ['chromium', 'webkit', 'firefox'].includes(process.env.ENGINE));
assert.equal(Boolean(process.env.AP_CHIP), Boolean(process.env.AP_GRAPH));
async function run(engine) {
  const b = await engine.launch(
    engine === chromium
      ? { channel: 'chrome' }
      : engine === firefox
        ? { executablePath: process.env.FIREFOX_PATH }
        : {},
  );
  try {
    const p = await b.newPage({ reducedMotion: 'reduce' });
    p.setDefaultTimeout(15000);
    const cdp = engine === chromium ? await p.context().newCDPSession(p) : null;
    await cdp?.send('Performance.enable');
    const errors = [],
      posts = [];
    let requests = 0;
    p.on('pageerror', (e) => errors.push(e.message));
    p.on('request', (r) => {
      requests++;
      if (r.method() === 'POST') posts.push(r.url());
    });
    await p.route(/^https?:/, (r) =>
      new URL(r.request().url()).origin === new URL(url).origin ? r.continue() : r.abort(),
    );
    await p.addInitScript(() => {
      const urls = new Set();
      const create = URL.createObjectURL.bind(URL),
        revoke = URL.revokeObjectURL.bind(URL);
      URL.createObjectURL = (x) => {
        const u = create(x);
        urls.add(u);
        return u;
      };
      URL.revokeObjectURL = (u) => {
        urls.delete(u);
        revoke(u);
      };
      window.countUrls = () => urls.size;
    });
    const btn = (name) => p.getByRole('button', { name, exact: true });
    const click = (name) => btn(name).click();
    const input = p.getByLabel('Choose image, aproof bundle, or ONNX model');
    async function audit(view) {
      if (!process.env.AXE_PATH) return;
      await p.addScriptTag({ path: process.env.AXE_PATH });
      const results = await p.evaluate(async () =>
        (await window.axe.run()).violations.map((v) => [
          v.id,
          v.nodes.length,
          v.nodes[0].target,
          v.nodes[0].failureSummary.slice(0, 145),
        ]),
      );
      console.log(view, JSON.stringify(results));
      assert.deepEqual(results, []);
    }
    async function metrics(i) {
      await cdp?.send('HeapProfiler.collectGarbage');
      const m = cdp
        ? Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map((x) => [x.name, x.value]))
        : {};
      const counts = await p.evaluate(() => [window.countUrls(), document.querySelectorAll('canvas').length]);
      console.log(
        engine.name(),
        i,
        m.JSHeapUsedSize,
        m.Nodes,
        m.JSEventListeners,
        p.workers().length,
        counts,
        requests,
      );
      assert.deepEqual(counts, [0, 0]);
      assert.equal(p.workers().length, 0);
    }
    await p.goto(url);
    assert.equal(new URL(p.url()).origin, new URL(url).origin);
    await btn('Inspect image').waitFor();
    await audit('landing');
    await p.locator('.lensSurface').press('ArrowLeft');
    await click('Inspect image');
    for (let i = 1; i <= cycles; i++) {
      await input.setInputFiles('public/images/ontario-interchange.jpg');
      await click('Error level (ELA)');
      const stage = p.getByTestId('split-curtain-stage');
      await stage.press('+');
      await stage.press('ArrowRight');
      if (await btn('Toggle fullscreen').count()) {
        await click('Toggle fullscreen');
        if (await p.evaluate(() => !!document.fullscreenElement)) await click('Toggle fullscreen');
      }
      await click('Blend');
      await p.getByRole('slider', { name: 'Overlay opacity' }).press('ArrowRight');
      await click('Gradient residual');
      if (i === 1) await audit('workspace');
      await click('Report preview');
      if (i === 1) await audit('report');
      const dl = p.waitForEvent('download');
      await click('Save JSON');
      assert.equal(JSON.parse(await readFile(await (await dl).path(), 'utf8')).image.exif, null);
      await click('Close');
      await click('Model Lab ↗');
      await p.locator('.regions button').nth(2).click();
      await click('Row %');
      await p.locator('.matrix button').nth(13).focus();
      if (i === 1) {
        await audit('lab');
        for (const width of [375, 390, 430, 768, 1024, 1280, 1440, 1920, 844]) {
          await p.setViewportSize({ width, height: width === 844 ? 390 : 900 });
          await p.waitForTimeout(100);
          assert(
            await p.locator('.lab').evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
            'Lab overflow ' + width,
          );
        }
        await p.setViewportSize({ width: 1280, height: 820 });
      }
      await p.keyboard.press('Escape');
      await p.locator('.lab').waitFor({ state: 'detached' });
      await p.evaluate(
        async (event) => {
          const dt = new DataTransfer();
          dt.items.add(
            new File([await (await fetch('./images/ontario-interchange.jpg')).blob()], event + '.jpg', {
              type: 'image/jpeg',
            }),
          );
          const target = document.querySelector('[data-drop]');
          if (event === 'drop')
            target.dispatchEvent(
              new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }),
            );
          else {
            const e = new Event('paste', { bubbles: true, cancelable: true });
            Object.defineProperty(e, 'clipboardData', { value: dt });
            window.dispatchEvent(e);
          }
        },
        i % 2 ? 'drop' : 'paste',
      );
      await p.getByRole('heading', { name: (i % 2 ? 'drop' : 'paste') + '.jpg' }).waitFor();
      if (i === 1 || i % 10 === 0) {
        await click('Run Full Engine (Pyodide)');
        const retry = p.getByRole('button', { name: /Retry Pyodide/ });
        await retry.click();
        await p.getByRole('alert').waitFor();
      }
      if (process.env.AP_CHIP && process.env.AP_GRAPH && (i === 1 || i % 5 === 0)) {
        await input.setInputFiles(process.env.AP_CHIP);
        await p.locator('.local-scene summary').click();
        // Playwright setInputFiles on the changing graph input retained DevTools handles in Chrome.
        // Exercise the same change handler with a browser File. product.mjs covers native selection.
        await p.locator('.local-scene input[type=file]').evaluate(
          (input, b64) => {
            const dt = new DataTransfer();
            dt.items.add(new File([Uint8Array.from(atob(b64), (s) => s.charCodeAt(0))], 'local.onnx'));
            input.files = dt.files;
            input.dispatchEvent(new Event('change', { bubbles: true }));
          },
          (await readFile(process.env.AP_GRAPH)).toString('base64'),
        );
        await p.locator('.local-scene summary').filter({ hasText: 'Ready' }).waitFor();
        await p.getByLabel(/I confirm a north/).check();
        await p.getByLabel(/Ground sampling distance/).fill('0.125');
        await click('Run V3 locally');
        await p.locator('.local-scene [aria-live]').filter({ hasText: 'ms' }).waitFor();
        console.log(await p.locator('.local-scene [aria-live]').textContent());
      }
      await click('Remove');
      if (i === 1 || i % 5 === 0) {
        await p.waitForTimeout(1100);
        await metrics(i);
      }
    }
    assert.deepEqual(posts, []);
    assert.deepEqual(errors, []);
  } finally {
    await b.close();
  }
}
for (const engine of [chromium, firefox, webkit]) {
  if (process.env.ENGINE && engine.name() !== process.env.ENGINE) continue;
  try {
    await run(engine);
  } catch (err) {
    console.error(engine.name(), err);
    process.exitCode = 1;
  }
}
