// Root invocation. Benchmarks local ORT-WASM on the frozen validation tensors.
import { chromium } from 'playwright-core';
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const dir = process.argv[2] ?? 'dist/v2/run';
assert(/^(dist\/v2\/run|\.local-models\/v3\/[ABCD])$/.test(dir));
const graph = await readFile(dir + '/candidate.onnx');
const probe = JSON.parse(await readFile(dir + '/probe.json'));
assert.equal(createHash('sha256').update(graph).digest('hex'), probe.sha256);
const browser = await chromium.launch({ channel: 'chrome' });
try {
  const page = await browser.newPage();
  await page.route('**/*', async route => {
    const name = new URL(route.request().url()).pathname.slice(1);
    if (!name) return route.fulfill({ contentType: 'text/html', body: '<title>Local validation</title>' });
    if (name === 'graph') return route.fulfill({ body: graph });
    if (name === 'inputs') return route.fulfill({ path: dir + '/inputs.bin' });
    if (!/^ort[-\w.]+\.(mjs|wasm)$/.test(name)) return route.abort();
    return route.fulfill({ path: 'web/node_modules/onnxruntime-web/dist/' + name,
      contentType: name.endsWith('wasm') ? 'application/wasm' : 'text/javascript' });
  });
  await page.goto('http://localhost/');
  const { outputs, timing } = await page.evaluate(async () => {
    const bytes = await (await fetch('/graph')).arrayBuffer();
    const inputs = new Float32Array(await (await fetch('/inputs')).arrayBuffer());
    const start = performance.now();
    const ort = await import('/ort.wasm.min.mjs');
    ort.env.wasm.numThreads = 1;
    const session = await ort.InferenceSession.create(bytes, { executionProviders: ['wasm'] });
    const timing = { init_ms: performance.now() - start };
    const width = 3 * 224 * 224;
    async function infer(i) {
      const tensor = new ort.Tensor('float32', inputs.subarray(i, i + width), [1, 3, 224, 224]);
      return Array.from((await session.run({ images: tensor })).logits.data);
    }
    const outputs = [];
    for (let i = 0; i < inputs.length; i += width) outputs.push(await infer(i));
    const elapsed = [];
    for (let i = 0; i < 100; i++) {
      const t = performance.now();
      const row = await infer(0);
      elapsed.push(performance.now() - t);
      if (row.some((value, j) => value !== outputs[0][j])) throw new Error('Repeat drift');
    }
    elapsed.sort((a,b) => a-b);
    timing.median_ms = elapsed[49];
    timing.p95_ms = elapsed[94];
    await session.release();
    return { outputs, timing };
  });
  assert.equal(outputs.length, probe.logits.length);
  const argmax = row => row.indexOf(Math.max(...row));
  const delta = Math.max(...outputs.map((row, i) => {
    assert.equal(argmax(row), argmax(probe.logits[i]));
    return Math.max(...row.map((v,j) => Math.abs(v - probe.logits[i][j])));
  }));
  assert(delta < 0.001);
  const report = { sha256: probe.sha256, chrome: browser.version(), rows: outputs.length,
    repeat_runs: 100, max_logit_delta: delta, ...timing };
  await writeFile(dir + '/browser.json', JSON.stringify(report,null,2)+'\n');
  console.log(report);
} finally {
  await browser.close();
}
