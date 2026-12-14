# Release engineering audit

14 December 2026 · Baseline `ec6cff3` · [Reproduction and model access](PRODUCT_INTEGRATION.md)

## Findings and changes

| Failure and cause | Correction and evidence |
|---|---|
| Fresh checkout failed to collect three Python test modules. The console entry point lacked a repository import path. | Scoped the path to pytest. Clean install, CLI verification, health endpoint, frontend build and both test runners worked without private files. Docker context now excludes local research outputs and credentials by common path. Docker was unavailable. |
| An unlisted EXIF tag could yield “absent”. Python exposed GPS directory offsets and missed nested camera fields. | API and Pyodide share a filtered extractor with separate presence status. Tests cover private-only tags, nested dates and GPS. Browser parsing remains independent. “None detected” does not establish removal. |
| Report consent persisted after close, paste could change the image behind a dialog, and export failure had no feedback. | Reset consent, suppress background paste, report synchronous errors and revoke temporary URLs. Capture tests write to ignored output. Filenames, embedded imagery and hashes can still identify people or places. |
| Missing lazy chunks could take down the workspace. Old scene jobs could update a replacement inspection. | Isolate optional views, discard late updates, release the graph reference and preserve the session release in finally. Recovery tests exercise denied storage, cancellation, missing Lab, offline export failure and retry. A failed module import needs a reload. |
| Landing residual compared pixels across row boundaries. Plot values were pointer-dependent and a workspace heading lacked a landmark. | Tested row-safe horizontal differences, removed the unused sample component, added chart tables, matrix labels, focus styling, a landmark and vertical touch scrolling. The sample layer differs from the browser gradient and Python SRM. None establishes manipulation. |
| Python V2 accepted undeclared scale and larger crops. The report could mark low-detail inputs eligible. | Require exact RGB chips and declared scale in Python. Detail rejection now overrides report eligibility. Added a regression and checked both graphs. |

## Scientific checks

For local Python inference use `python -m training.registry v2 chip.png --orthophoto-gsd-m 0.125` only for a verified north-up 64 × 64 RGB orthophoto. V3 requires 128 × 128 at the same scale. Both predict central 8 m cover. Eligibility is based on declarations. Browser decoding can convert source colour modes. See [model limits](MODEL_CARD.md) and [transfer study](INDIA_EVALUATION.md).

The new [evidence test](../tests/test_scene_evidence.py) checks 17,727 manifest entries for cross-partition reuse of towns, tiles and recorded hashes. It joins all 2,263 test targets to logits and reconstructs V2 and V3 confusion, scaled calibration error and threshold performance. This cannot exclude all near duplicates or map errors. Dutch accuracy was 81.18% and 93.86% respectively. V3 scored 82.65% on 196 selected OAM chips and 67.52% on 274 Bhopal targets without grass labels. No new model evaluation or claim of global accuracy.

Browser tensor fixtures cover RGB, resampling and normalization. On the two [reference chips](PRODUCT_INTEGRATION.md), Python and Chrome agreed on V2 inconclusive (0.76037) and V3 Water (0.999909). Scores are experimental. Neither graph ships. The sample uses recorded historical findings. Public users can inspect files, verify bundles, view the Lab and export reports without these graphs. First-use Pyodide packages require CDN access. Native credential validation needs the optional SDK.

## Measurements and limits

Chrome on M4, 35 cycles per build, forced GC after removal at cycles 1, 5, …, 35. The comparison isolates the UI work before the final metadata changes. Both runs used eight V3 loads and the same local files.

| Measurement | Baseline | Revised UI |
|---|---:|---:|
| JS heap, decimal MB | 9.31 → 11.31 | 9.33 → 11.31 |
| DOM nodes / listeners at each sample | 174 / 335 | 174 / 335 |
| Workers / live object URLs / mounted canvases | 0 / 0 / 0 | 0 / 0 / 0 |
| Requests / POSTs by end | 73 / 0 | 73 / 0 |
| Median session.run, eight calls | 10.1 ms | 10.0 ms |

The first harness reached 15,262 nodes. A heap snapshot traced detached sections to DevTools handles on file inputs. Dispatching a File change in-page removed that growth on both builds. Native file selection is tested separately. The remaining heap trend merits longer profiling. GPU memory, WASM allocator capacity and live native session counts were not measured. Timings exclude graph setup and do not demonstrate a speedup. Final entry JS grew from 153.87 to 154.42 kB gzip. Lab and plotting code remain deferred.

Chrome and WebKit exercised uploads, synthetic paste/drop, zoom, blending, reports, Lab, blocked runtime retry and V3. Linux Firefox CI exercised the public path. Local Firefox failed at profile startup. Safari remote automation was disabled. Nine viewport checks included landscape. Keyboard checks and axe scans on landing, workspace, report and Lab found no remaining automated violations in Chrome or WebKit. No physical device, screen reader, printer or full WCAG conformance assessment.

## Repeat

Install with the repository constraints and dev extras, then run from the checkout. Use a local production preview on port 4173 for browser tests. The optional AXE_PATH points to a local axe.min.js. Provide AP_GRAPH and AP_CHIP together for authorized local V3 testing.

```sh
python -m pytest -q
python -B -m scripts.check_release_artifacts
python -m scripts.check_pyodide_parity --runtime-dir /path/to/node_modules/pyodide
cd web
npm ci && npm run build && npm test
# In a separate terminal in web run npm run preview -- --port 4173
npm run test:inspection
node test/recovery.mjs
ENGINE=chromium CYCLES=35 node test/lifecycle.mjs
```

Local checks covered 205 Python tests with optional native dependencies plus four evidence tests added afterward, 114 frontend tests, targeted Ruff, TypeScript, real Pyodide 0.27.7 parity and the shipped demo. A clean environment passed 201 tests with two optional skips before the six additions. The added tests passed there separately. CI checks generated evidence for drift. Remaining work includes self-hosted runtime packaging, broader independent imagery, weight redistribution review and longer device-level profiling.
