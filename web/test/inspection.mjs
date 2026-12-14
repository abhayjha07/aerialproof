// Run against a local Vite preview with Chrome installed.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright-core';

const browser = await chromium.launch({ channel: 'chrome' });
try {
  const page = await browser.newPage({ reducedMotion: 'reduce', hasTouch: true });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const posts = [];
  page.on('request', (request) => {
    if (request.method() === 'POST') posts.push(request.url());
  });
  const button = (name) => page.getByRole('button', { name, exact: true });
  const click = (name) => button(name).click();
  const widths = [
    [375, 812],
    [390, 844],
    [430, 932],
    [768, 1024],
    [1024, 768],
    [1280, 800],
    [1440, 960],
    [1920, 1080],
    [844, 390],
  ];
  async function check(view) {
    for (const [width, height] of widths) {
      await page.setViewportSize({ width, height });
      await page.evaluate(
        () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))),
      );
      assert(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        view + ' overflows at ' + width,
      );
    }
  }
  await page.goto('http://localhost:4173/');
  await button('Inspect image').waitFor();
  await check('landing');
  await click('Inspect image');
  await check('upload');
  await click('Inspect Ontario sample');
  await click('Error level (ELA)');
  await check('comparison');
  await page.setViewportSize({ width: 1280, height: 900 });
  const stage = page.getByTestId('split-curtain-stage');
  await stage.focus();
  await stage.press('+');
  await stage.hover();
  await page.mouse.wheel(0, -120);
  await page.waitForFunction(() => parseInt(document.querySelector('.tools span').textContent) > 100);
  const bounds = await stage
    .locator('img')
    .evaluateAll((images) => images.map((image) => image.getBoundingClientRect().toJSON()));
  assert.equal(bounds.length, 2);
  assert.deepEqual(bounds[0], bounds[1]);
  await click('Side by side');
  await page.getByTestId('side-by-side-viewer').waitFor();
  await click('Blend');
  await page.getByRole('slider', { name: 'Overlay opacity' }).press('ArrowRight');
  await click('Report preview');
  await check('report');
  const download = page.waitForEvent('download');
  await click('Save JSON');
  const data = JSON.parse(await readFile(await (await download).path(), 'utf8'));
  assert.equal(
    data.image.sha256,
    createHash('sha256')
      .update(await readFile('public/images/ontario-interchange.jpg'))
      .digest('hex'),
  );
  assert.equal(
    data.image.luminance_histogram.reduce((a, b) => a + b),
    640 * 480,
  );
  await click('Close');
  await click('Remove');
  assert.equal(await button('Report preview').count(), 0);
  const input = page.getByLabel('Choose image, aproof bundle, or ONNX model');
  for (const buffer of [Buffer.alloc(0), Buffer.from('wrong')]) {
    await input.setInputFiles({ name: 'bad.jpg', mimeType: 'image/jpeg', buffer });
    await page.getByRole('alert').waitFor();
    assert.equal(await button('Report preview').count(), 0);
  }
  for (const mime of ['image/png', 'image/webp', 'image/jpeg']) {
    const data = await page.evaluate((mime) => {
      const c = document.createElement('canvas');
      c.width = 160;
      c.height = 100;
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#37e5ac';
      ctx.fillRect(0, 0, 80, 100);
      return c.toDataURL(mime, 0.65).split(',')[1];
    }, mime);
    await input.setInputFiles({
      name: 'graphic.' + mime.split('/')[1],
      mimeType: mime,
      buffer: Buffer.from(data, 'base64'),
    });
    await page.getByRole('heading', { name: 'graphic.' + mime.split('/')[1] }).waitFor();
    await button('Report preview').waitFor();
  }
  assert.deepEqual(posts, []);
  assert.deepEqual(errors, []);
  console.log(
    'Verified',
    widths.length,
    'viewports, file replacement, maps, export identity, three formats and local processing.',
  );
} finally {
  await browser.close();
}
