import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
import { readFile, mkdir } from 'node:fs/promises';
await mkdir('../dist/product', { recursive: true });
const b = await chromium.launch({ channel: 'chrome' });
const p = await b.newPage({ viewport: { width: 1440, height: 960 }, hasTouch: true });
const errors = [],
  posts = [];
p.on('pageerror', (e) => errors.push(e.message));
p.on('request', (r) => {
  if (r.method() === 'POST') posts.push(r.url());
});
p.setDefaultTimeout(7000);
const btn = (name) => p.getByRole('button', { name, exact: true });
const wait = (n) => p.waitForTimeout(n);
const shot = async (name) => {
  await wait(560);
  await p.screenshot({ path: '../dist/product/product-' + name + '.jpg', quality: 90 });
};
const frames = async (name, step) => {
  for (let i = 0; i < 14; i++) {
    await step(i);
    await wait(42);
    await p.screenshot({ path: '../dist/product/' + name + i + '.jpg', quality: 73 });
  }
};
try {
  await p.goto('http://localhost:4173/');
  await btn('Inspect image').waitFor();
  await wait(1050);
  console.log(
    'initial',
    await p.evaluate(() => [
      performance.getEntriesByType('resource').reduce((s, r) => s + r.encodedBodySize, 0),
      performance.getEntriesByType('paint').map((x) => x.startTime),
    ]),
  );
  await shot('landing');
  await frames('lens', async (i) => {
    await p.mouse.move(825 + i * 32, 430 + Math.sin(i * 0.45) * 100);
    if (i === 7) await btn('Residual').click();
  });
  await p.setViewportSize({ width: 390, height: 844 });
  await p.touchscreen.tap(181, 611);
  await shot('mobile');
  await frames('touch', async (i) => p.touchscreen.tap(90 + i * 16, 610 + Math.sin(i * 0.5) * 45));
  await p.setViewportSize({ width: 1440, height: 960 });
  const t = Date.now();
  await btn('Model Lab ↗').click();
  await p.locator('.matrix').waitFor();
  console.log('lab ms', Date.now() - t);
  await shot('lab');
  for (const width of [375, 390, 430, 768, 1024, 1280, 1440, 1920]) {
    await p.setViewportSize({ width, height: 960 });
    await wait(480);
    assert(
      await p.locator('.lab').evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      'Lab overflow ' + width,
    );
  }
  await p.setViewportSize({ width: 1440, height: 960 });
  await p.locator('.regions button').nth(2).click();
  await btn('Row %').click();
  await p.locator('.matrix button').nth(13).hover();
  await shot('geography');
  await frames('matrix', async (i) => {
    if (i === 4 || i === 10)
      await p
        .locator('.regions button')
        .nth(i === 4 ? 1 : 0)
        .click();
    await p.locator('.matrix button').nth(i).hover();
  });
  await p.locator('.regions button').nth(1).click();
  await p.locator('.siteChart button').first().click();
  await p.locator('.siteChart').evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await shot('sites');
  await p.locator('.regions button').nth(3).click();
  await p.getByRole('button', { name: /Historical/ }).click();
  await p.getByRole('button', { name: /EfficientNet/ }).click();
  await shot('training');
  await btn('Fullscreen').click();
  await p.keyboard.press('Escape');
  if (await p.locator('.lab').count()) await btn('Close ×').click();
  await btn('Inspect image').click();
  await btn('Inspect Ontario sample').click();
  await btn('Error level (ELA)').click();
  await shot('workspace');
  const stage = p.getByTestId('split-curtain-stage');
  await stage.scrollIntoViewIfNeeded();
  const rect = await stage.boundingBox();
  await frames('compare', async (i) => {
    await p.mouse.move(rect.x + rect.width * (0.2 + i * 0.045), rect.y + rect.height * 0.5);
    if (i === 0) await p.mouse.down();
  });
  await p.mouse.up();
  await shot('compare');
  await btn('Report preview').click();
  await shot('report');
  await frames('report', async (i) => p.locator('.report').evaluate((el, i) => (el.scrollTop = i * 30), i));
  await p.pdf({ path: '../dist/product/inspection.pdf', format: 'A4' });
  await btn('Close').click();
  if (process.env.AP_CHIP) {
    const input = p.getByLabel('Choose image, aproof bundle, or ONNX model');
    await input.setInputFiles(process.env.AP_CHIP);
    await p.getByText('128 × 128', { exact: false }).first().waitFor({ state: 'attached' });
    await p.locator('.local-scene summary').click();
    const model = p.getByLabel('Local ONNX');
    await model.setInputFiles({
      name: 'bad.onnx',
      mimeType: 'application/octet-stream',
      buffer: Buffer.from('oops'),
    });
    await p.locator('.local-scene summary').filter({ hasText: 'Integrity verification failed' }).waitFor();
    await model.setInputFiles('../.local-models/v3/D/candidate.onnx');
    await p.locator('.local-scene summary').filter({ hasText: 'Ready' }).waitFor();
    assert(await btn('Run V3 locally').isDisabled());
    await p.getByLabel(/I confirm a north/).check();
    await p.getByLabel(/Ground sampling distance/).fill('0.125');
    await btn('Run V3 locally').click();
    await p.locator('.local-scene [aria-live]').filter({ hasText: 'ms' }).waitFor();
    console.log(await p.locator('.local-scene [aria-live]').textContent());
    await p.locator('.local-scene').evaluate((e) => e.scrollIntoView({ block: 'center' }));
    await shot('model');
    await frames('panel', async (i) => p.evaluate((i) => window.scrollBy(0, i < 7 ? 18 : -18), i));
    await btn('Report preview').click();
    const dl = p.waitForEvent('download');
    await btn('Save JSON').click();
    const json = JSON.parse(await readFile(await (await dl).path(), 'utf8'));
    console.log('V3 full score', json.scene.result.score);
    assert.equal(json.scene.version, 'v3');
    assert(json.scene.result);
    assert.equal(json.image.exif, null);
    await btn('Close').click();
    await p.getByLabel(/Ground sampling distance/).fill('');
    assert.equal(await p.locator('.local-scene [aria-live]').textContent(), '');
    if (process.env.AP_V2) {
      await input.setInputFiles(process.env.AP_V2);
      await p.locator('.local-scene summary').filter({ hasText: 'unavailable' }).click();
      await p.getByLabel('Local model').selectOption('v2');
      await model.setInputFiles('../.local-models/v2/run/candidate.onnx');
      await p.locator('.local-scene summary').filter({ hasText: 'Ready' }).waitFor();
      await p.getByLabel(/I confirm a north/).check();
      await p.getByLabel(/Ground sampling distance/).fill('0.125');
      await btn('Run V2 locally').click();
      await p.locator('.local-scene [aria-live]').filter({ hasText: 'ms' }).waitFor();
      console.log(await p.locator('.local-scene [aria-live]').textContent());
    }
    await p.evaluate(async () => {
      const dt = new DataTransfer();
      const blob = await (await fetch('./images/ontario-interchange.jpg')).blob();
      dt.items.add(new File([blob], 'clipboard.jpg', { type: 'image/jpeg' }));
      window.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt }));
    });
    await p.getByRole('heading', { name: 'clipboard.jpg' }).waitFor();
    assert.equal(await p.locator('.local-scene [aria-live]').textContent(), '');
  }
  console.log({ posts, errors });
  assert.deepEqual(errors, []);
  assert.deepEqual(posts, []);
} finally {
  await b.close();
}
