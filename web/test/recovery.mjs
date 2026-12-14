// Chrome, local production preview. No private files or network services required.
import { chromium } from 'playwright-core';
import assert from 'node:assert/strict';
const browser = await chromium.launch({ channel: 'chrome' });
try {
  const page = await browser.newPage({ reducedMotion: 'reduce' });
  page.setDefaultTimeout(7000);
  const btn = (name) => page.getByRole('button', { name, exact: true });
  const click = (name) => btn(name).click();
  const posts = [];
  page.on('request', (r) => {
    if (r.method() === 'POST') posts.push(r.url());
  });
  await page.addInitScript(() => {
    for (const property of ['localStorage', 'sessionStorage'])
      Object.defineProperty(window, property, {
        get() {
          throw new DOMException('Denied', 'SecurityError');
        },
      });
  });
  await page.route('**/ModelLab-*.js', (r) => r.abort());
  await page.route('https://cdn.jsdelivr.net/**', async (r) => {
    await new Promise((resolve) => setTimeout(resolve, 1700));
    await r.abort().catch(() => {});
  });
  await page.goto('http://localhost:4173/');
  await click('Inspect image');
  const input = page.getByLabel('Choose image, aproof bundle, or ONNX model');
  const load = () => input.setInputFiles('public/images/ontario-interchange.jpg');
  await load();
  await click('Run Full Engine (Pyodide)');
  await click('Cancel');
  await load();
  await click('Model Lab ↗');
  await click('Dismiss');
  await click('Report preview');
  const consent = page.getByRole('checkbox', { name: /Include EXIF/ });
  await consent.check();
  const prevented = await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(['test'], 'unexpected.jpg', { type: 'image/jpeg' }));
    const event = new Event('paste', { cancelable: true });
    Object.defineProperty(event, 'clipboardData', { value: dt });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  });
  assert.equal(prevented, false);
  await page.keyboard.press('Escape');
  await click('Report preview');
  assert.equal(await consent.isChecked(), false);
  await page.context().setOffline(true);
  await page.evaluate(() => {
    const create = URL.createObjectURL;
    URL.createObjectURL = (blob) => {
      URL.createObjectURL = create;
      throw Error('Simulated download failure');
    };
  });
  await click('Save JSON');
  await page.getByText(/Could not start the download/).waitFor();
  const download = page.waitForEvent('download');
  await click('Save JSON');
  assert.equal(await (await download).failure(), null);
  await click('Close');
  await page.context().setOffline(false);
  await click('Remove');
  assert.deepEqual(posts, []);
  console.log(
    'Recovered from cancellation, blocked storage, unavailable Lab chunk and failed offline export.',
  );
} finally {
  await browser.close();
}
