# AerialProof product review · 14 December 2026

[Subsequent integration review, Model Lab and browser verification](PRODUCT_INTEGRATION.md)

AerialProof connects image diagnostics with signed processing records and checks on aerial scene classifiers. Its strongest portfolio demonstration is following one finding from a frame through a signed mission and then verifying the archive independently. The file inspector also runs without a mission.

[Try the edge comparison](images/demos/edges.webp) · [Watch a real ELA comparison](images/demos/comparison.webp) · [Open the report preview](images/after-report.jpg)

![Image workspace with pixel readout and compression map](images/after-zoom.jpg)

## Starting point

The clean local checkout was a5c5e66. The local checkpoint is `checkpoint/pre-product-overhaul`. The feature branch starts at GitHub main 348b618, which had the same application source plus README and test updates. The existing API already had bounded execution, mission retention, upload cleanup and structured errors. The browser already had request ownership, signed archive verification, a terminable cached Python worker with retry, and a sample comparison slider. The backend, CLI, trust policy, static sample, Dockerfile and Pages workflow remain in place. The full README redesign is deferred.

The original product looked polished but put a decorative moving photo ahead of its working tools. The important defects were scientific and functional. The upload viewer labeled a lossy JPEG preview as original, used an SRM name for a different browser filter, and lacked a way to verify a returned report against the selected bytes. The model summary could imply a positive outcome despite missing checks. Graphite, mint accents and the serif headline are design choices. They have no analytical significance.

## Review scores

These are engineering judgments on a ten-point portfolio scale. They are independent of model accuracy.

| Area | Before | After | Evidence and limits |
|---|---:|---:|---|
| Problem relevance | 9 | 9 | Signed data lineage and image intake address real review needs. |
| Originality | 8 | 9 | Source records, model checks and pixel investigation now connect visually. |
| AI implementation | 6 | 7 | Corrected NHWC input layout, blur normalization and failed-session cleanup. Limited model domain. |
| Model evaluation | 5 | 5 | Eleven external crops remain the only recorded NAIP score cohort. |
| Scientific credibility | 6 | 8 | Accurate filter names, diagnostic resolution and inconclusive outcomes. |
| Explainability | 6 | 8 | Method keys, uncertainty, credential scope and report fields. |
| Frontend design | 6 | 8 | Original mark, local typography and media-first controls. Older secondary tabs retain some styling. |
| Graphics | 6 | 8 | Real edge map, luminance histogram, lens and aligned comparisons. |
| Motion | 5 | 7 | Direct manipulation and reduced motion. Limited transition choreography. |
| User experience | 6 | 8 | Paste, example, cancel, remove, retry, report and keyboard controls. |
| Backend architecture | 8 | 8 | Bounded FastAPI pipeline retained. Improved decode validation. |
| Readability | 6 | 7 | Explicit canary inputs and separate inspection fields. Some legacy JSX remains dense. |
| Maintainability | 6 | 7 | Shared viewport and isolated report rendering. Live tab still coordinates several workflows. |
| Performance | 6 | 8 | Landing JS fell 59%. Cold WASM startup is expensive. |
| Reliability | 7 | 8 | Decode, stale result, digest and numerical guards. Device memory limits remain. |
| Testing | 8 | 9 | Native suite, browser tests, runtime parity and reproducible viewport checks. |
| Privacy | 8 | 9 | Local default, local-only paste, removal, explicit remote controls and export notice. |
| Documentation | 8 | 8 | Existing technical evidence plus this reproducible review. |
| GitHub presentation | 6 | 7 | New media and review on the branch. Main README unchanged. |
| Interview readiness | 6 | 8 | Can demonstrate failure, provenance and uncertainty on a reproducible fixture. |

## Walkthrough and architecture

1. On the landing page drag across the Ontario sample. The mint edge display uses central brightness differences, clipped at 55 luma units per pixel. Contrast highlights structures even on a benign photograph.
2. Choose **Inspect image** and **Inspect Ontario sample**. Native processing hashes the file, checks its container, reads selected metadata, then decodes and computes maps. The file stays in the browser. The optional Python server sends it to the displayed endpoint. Pyodide downloads runtime code and packages from jsDelivr and runs locally.
3. Choose **Error level (ELA)** or **Gradient residual**. Try split, synchronized panels or opacity blending. Click the viewport before wheel zoom. Use +, −, 0, arrow keys, pinch or double-click. Fit resets the view. 1:1 maps one raster pixel to one CSS pixel. The lens reads an 11 × 11 area. The grid requires 800% or greater. Drag with the box tool to measure an area. Measurements leave global metrics unchanged.
4. Open **Metadata and check details** for hashes, EXIF, JPEG tables and the native 256-bin luminance histogram. **Report preview** offers print/PDF and a JSON record including maps and metadata. Treat both as private. Neither is a certified evidence bundle.
5. On the home screen choose **Explore a sample mission**. Inspect the queued frame, trace its processing in Provenance and run **Verify sample bundle**. The sample has 114 signed nodes and no timestamp anchor. An embedded key establishes internal consistency. Signer identity requires independent trust.

`App` owns mission state. Chart and graph tabs load on demand. `useLiveInspection` owns selected bytes, progress and abort tokens. `UploadedImageReview` separates results from dispatch. `SplitCurtainViewer` selects sources and layouts. `InspectionStage` gives every layer the same display geometry, including EXIF rotation and mirroring on Python previews. Native inspection displays the local file through a revocable URL. Mission and Python images are labeled previews. RGB reads are decoded display values, affected by color management and compression.

### Defects and caveats

- Truncated files could escape Pillow identification and fail at load. Images below 8 pixels per axis could reach spatial code. These now return structured 422 responses. File-size and pixel guards remain. Browser JPEG inspection reuses parsed markers.
- Server image responses must include expected report fields and match the local SHA-256. Matching bytes cannot establish that a server executed an honest analysis. Changing files clears report state. Cancellation suppresses late updates. Synchronous canvas operations can still occupy the main thread until they yield.
- The worker now scopes decoded arrays to a function, fixes unsigned color-channel overflow and retains the existing abort, timeout and retry path. The progress UI uses actual events with an indeterminate bar.
- Native diagnostic rasters have a maximum edge of 1024 pixels. Transparent pixels are composited on black. The native path rejects animated PNG and WebP to avoid moving originals under still overlays. Python visual previews and full-resolution metrics have different scales. ELA uses quality 90 JPEG recompression. Native residuals use second differences. Python uses SRM-family filters. Publication previews may smooth, quantize or clip maps. Map colors are relative to each file. In the [independent benign check](evaluation/independent-benign-jpeg.md), all four untouched images drew SRM advisories.
- The [C2PA reader](../engine/forensics/c2pa_ingest.py) looks for JPEG APP11 JUMBF indicators before the first scan. Native browser analysis does not validate credentials. Pyodide checks indicators. Trusted validation needs the optional Python SDK and configured anchors. An indicator may be unrelated to a signed manifest. Malformed headers can fail the check. Missing credentials are neutral. A trusted manifest does not establish event truth. The current response contains status and detail only, so no signer biography, ingredient graph or editing timeline is inferred. The mission DAG is separate.
- A blank initial print result was corrected by rendering the report outside the workspace root. The sample Chrome PDF rendered one page with maps and text. Very long reports and other browser print engines need follow-up.

## Model assessment

The [registered four-class ONNX model](evaluation/AP-19.md) has SHA-256 `f2d04d6f2a6a1fc626a128325c90badd5b9538c2cbcec2d9c0f05536b5af4f69`. The [local pipeline](../engine/attacks/pipeline.py) builds a fixed 12-filter convolutional bank, ReLU, quadrant average pooling, flatten and a learned logistic-regression head exported as Gemm, opset 17. It uses 64 × 64 RGB NCHW float32 scaled by 1/255. Argmax selects building, grass, road or water. Uploaded photos receive diagnostics. No synthetic-generation model runs on them.

The [NAIP record](evaluation/ap19-naip-holdout.md) reports 6/11 correct, one crop per scene. The development inventory has 120 fitting views from 11 parents, zero calibration views. In-sample stress probes cannot measure generalization. Model audit components are heuristic checks averaged over available results. The UI suppresses an empty score. The original engine retains a legacy 1.0 fallback when no components run, so downstream consumers must check availability. No retraining, new calibration or accuracy increase is claimed. The repository grants no general source license. Check source, model and individual dataset rights before redistributing.

**Next evaluation phase.** Freeze a geographically separated, source-grouped cohort before scoring. Preserve the current model digest, class definitions, crop purity rules, duplicate checks and exclusions. Set aside calibration groups separately. Publish per-class support, confusion matrix, macro F1 and scene-clustered uncertainty. Measure reliability with held-out ECE and Brier score. Separately measure forensic false alarms across benign re-exports and sensitivity on known edits. Report abstentions and failures per engine. Do not optimize thresholds on the final holdout.

## Verification and measurements

Local macOS, Chrome, Node 26.6.0, Python 3.14.3. Timings are single observations under local conditions.

| Measurement | Baseline | Branch |
|---|---:|---:|
| Landing JavaScript, decoded resource bytes | 1,226,307 | 505,610 |
| Ontario JPEG selection to visible heading | 218 ms | 156 ms |
| Pyodide first image, including cold downloads | Unmeasured | 9.36 s |
| Same worker, repeated image | Unmeasured | 295 ms |
| CDN response bodies on cold run | Unmeasured | 39,914,109 bytes |
| NHWC Add fixture first ONNX Runtime Web invocation | Unmeasured | 3.6 ms |

The loading improvement comes from deferring charts, graphs and EXIF parsing and removing forced vendor grouping. Browser timing varies. No statistical latency or memory claim follows from these observations.

- 163 Python tests passed with the optional c2pa-python 0.39.1 SDK, including signed fixtures, trust-policy cases, worker parity fixtures and API capacity. The first run exposed a stale installed CLI lacking --trust-policy. The rerun put the checkout first on PYTHONPATH and used an isolated SDK. The existing virtual environment was left intact.
- 105 frontend tests passed in 16 files. TypeScript, Vite production and repository-subpath static builds passed. The release checker matched 55 Python engine files and the shipped bundle verified against its sample PEM.
- Node Pyodide 0.27.7 parity passed the repository's 35% relative tolerance and exact identity checks. The largest observed ELA ratio difference was 32.25% on the generated fixture (1.592 versus 2.105). Do not transfer thresholds between encoders without validation.
- Chrome smoke covered 375, 390, 430, 768, 1024, 1280, 1440 and 1920 px plus 844 × 390 landscape. It checked layout overflow, replacement, empty and unsupported data, JPEG/PNG/WebP graphics, overlay bounds, JSON digest, histogram counts and no upload POST in browser mode. Separate runs exercised an EXIF 6 fixture, Python server, cached worker, NHWC model, signed bundle, live mission verification and all static mission tabs.
- No Docker executable or configured lint script was available. Physical touch devices, full screen-reader behavior, sustained heap growth, all EXIF orientations, third-party remote servers and hosted CI were not verified. Generated geometric fixtures test decoding, not AI detection. No public deployment was performed.

With dependencies installed, run the following from the repository root. The Chrome script expects the Vite preview on localhost port 4173.

```sh
PYTHONPATH="$PWD" .venv/bin/python -m pytest -q
.venv/bin/python -m scripts.check_release_artifacts
cd web
npm ci
npm test
npm run build
npm run preview -- --port 4173
# In another terminal in web
npm run test:inspection
```

## Visual comparison

| Workflow | Before | After |
|---|---|---|
| Landing | [Before](images/before-home.jpg) | [After](images/after-home.jpg) |
| Upload | [Before](images/before-upload.jpg) | [After](images/after-upload.jpg) |
| Original | [Before](images/before-original.jpg) | [After](images/after-original.jpg) |
| Comparison | [Before](images/before-compare.jpg) | [After](images/after-compare.jpg) |
| Frame | [Before](images/before-frame.jpg) | [After](images/after-frame.jpg) |
| Triage | [Before](images/before-mission.jpg) | [After](images/after-mission.jpg) |
| Provenance | [Before](images/before-graph.jpg) | [After](images/after-graph.jpg) |
| Credentials | [Before](images/before-c2pa.jpg) | [After](images/after-c2pa.jpg) |
| Metadata | [Before](images/before-metadata.jpg) | [After](images/after-metadata.jpg) |
| Mobile-landing | [Before](images/before-mobile-home.jpg) | [After](images/after-mobile-home.jpg) |
| Mobile-inspection | [Before](images/before-mobile.jpg) | [After](images/after-mobile.jpg) |

[Residual comparison](images/after-residual.jpg) · [Report](images/after-report.jpg) · [Zoom and lens](images/after-zoom.jpg). These uploaded-image views had no direct baseline equivalent.

The Ontario photograph is [Coolcaesar's interchange aerial](https://commons.wikimedia.org/wiki/File:Aerial_View_of_Interchange_Between_Ontario_Highways_401,_403,_and_410.jpg), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Adaptations include crop, scaling, edge rendering, recompression and residual overlays. Mission images and thumbnails retain [individual credits and licenses](../assets/demo_uav/ATTRIBUTION.md). Motion files are compressed browser captures.
