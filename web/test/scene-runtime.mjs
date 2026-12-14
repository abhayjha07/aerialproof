// From repository root. Only local fixtures and npm runtime assets are served.
import { chromium } from 'playwright-core';
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const dir = 'dist/scene-study';
const model = await readFile('dist/evaluation/naip-ap19-v1/frozen.onnx');
const study = JSON.parse(await readFile('docs/evaluation/scene-study/floodnet-challenge.scores.json'));
assert.equal(createHash('sha256').update(model).digest('hex'), study.sha256);
const browser = await chromium.launch({channel:'chrome'});
try {
  const page = await browser.newPage({viewport:{width:640,height:480}});
  await page.route('**/*',async route=>{
    const path = new URL(route.request().url()).pathname.slice(1);
    if (!path) return route.fulfill({contentType:'text/html',body:'<style>*{margin:0}</style><img>'});
    if (path==='model') return route.fulfill({body:model});
    if (path==='inputs') return route.fulfill({path:dir+'/inputs.bin'});
    if (path==='sample') return route.fulfill({path:'web/public/images/ontario-interchange.jpg',contentType:'image/jpeg'});
    if (!/^ort[-\w.]+\.(mjs|wasm)$/.test(path)) return route.abort();
    await route.fulfill({path:'web/node_modules/onnxruntime-web/dist/'+path,
      contentType:path.endsWith('wasm')?'application/wasm':'text/javascript'});
  });
  await page.goto('http://localhost/');
  await page.evaluate(async()=>{const img=document.querySelector('img');img.src='/sample';await img.decode()});
  await page.screenshot({path:dir+'/capture.png'});
  const {timing,outputs} = await page.evaluate(async()=>{
    const bytes = await (await fetch('/model')).arrayBuffer();
    const inputs = new Float32Array(await (await fetch('/inputs')).arrayBuffer());
    const start = performance.now();
    const ort = await import('/ort.wasm.min.mjs');
    ort.env.wasm.numThreads = 1;
    const session = await ort.InferenceSession.create(bytes,{executionProviders:['wasm']});
    const timing = {init_ms:performance.now()-start};
    const infer = async (data,n=1)=>(await session.run({images:new ort.Tensor('float32',data,[n,3,64,64])})).logits.data;
    const first = inputs.slice(0,12288);
    const reference = await infer(first);
    const t = performance.now();
    let drift = 0;
    for(let i=0;i<200;i++){
      const result = await infer(first);
      drift = Math.max(drift,...result.map((x,j)=>Math.abs(x-reference[j])));
    }
    timing.warm_mean_ms=(performance.now()-t)/200;
    timing.repeat_max_delta=drift;
    const outputs = Array.from(await infer(inputs,inputs.length/12288));
    await session.release();
    return {timing,outputs};
  });
  const diffs = study.predictions.map(({prediction,logits},i)=>{
    const row = outputs.slice(i*4,i*4+4);
    assert.equal(row.indexOf(Math.max(...row)),prediction);
    return Math.max(...row.map((x,j)=>Math.abs(x-logits[j])));
  });
  const report = {chrome:browser.version(),...timing,rows:diffs.length,max_logit_delta:Math.max(...diffs)};
  assert(report.max_logit_delta<0.001 && report.repeat_max_delta===0);
  console.log(report);
  await writeFile(dir+'/browser.json',JSON.stringify(report,null,2)+'\n');
} finally {await browser.close()}
