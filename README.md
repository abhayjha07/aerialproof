# <img src="web/public/mark.svg" width="34" alt=""> AerialProof

AerialProof is a browser workspace for inspecting aerial photographs, comparing forensic signals and verifying signed evidence bundles.

**[Open AerialProof](https://abhayjha07.github.io/aerialproof/)** · [Run locally](#running-locally) · [Evaluation results](#evaluation-results) · [Documentation](#documentation)

[![CI](https://github.com/abhayjha07/aerialproof/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/abhayjha07/aerialproof/actions/workflows/ci.yml)
[![GitHub Pages](https://github.com/abhayjha07/aerialproof/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/abhayjha07/aerialproof/actions/workflows/pages.yml)

![An inspection lens moves over the Ontario highway interchange, switching between edges, residuals and recompression differences](docs/images/demos/lens.gif)

*Move the lens over a lane marking, then over the trees. Both can produce strong responses for different reasons. [Photo credit](#license-and-attribution)*

## Investigating an image

Choose **Inspect image → Inspect Ontario sample** to follow along without supplying a file. You can also open a JPEG, PNG or WebP up to 50 MiB. The public site processes the selected image in your browser. No account or local Python installation is required.

Start with the original. Zoom in on the edge of a road, pan along it and turn on **Source lens** to examine a small group of source pixels. Switch to **Error level (ELA)** and drag the divider across the same area. ELA measures differences after JPEG recompression. A sharp edge can stand out even when the image has never been edited.

![Opening the sample, selecting ELA, zooming, panning and inspecting individual pixels with the source lens](docs/images/demos/workspace.gif)

The browser's **Gradient residual** highlights local changes in brightness. Compare the road with nearby vegetation at the same magnification. Use **Blend** to adjust the overlay opacity without losing the position of the feature. Each map uses its own display scale, so colours in two different files cannot be compared as absolute measurements.

<details>
<summary>Watch the comparison slider and opacity controls</summary>

![The split moves across the original and ELA map before switching to a blended gradient residual](docs/images/demos/compare.gif)

</details>

**Report preview** collects the file digest, findings, unavailable checks and limitations. Save JSON for further analysis or use **Print / PDF** for a readable copy. EXIF details are excluded by default. Review filenames and embedded imagery before sharing, even with metadata withheld. [Example report](docs/images/product-report.jpg)

## Verifying evidence

A photograph and a signed mission bundle answer different questions. Inspecting a file computes an unsigned digest. A signed ingestion receipt records the bytes the mission software received. The provenance graph links subsequent processing steps to those records.

Choose **Verify evidence bundle** and open the [sample archive](web/public/demo/demo_mission.aproof). The browser checks the signed manifest, payload hashes, graph links and Merkle proofs for the single-signer profile. Use the Python verifier for delegated signing keys and offline timestamp validation.

A valid signature establishes integrity relative to a key. Obtain the trusted public key independently when the signer's identity matters. The [demo key](web/public/demo/public_key.pem) travels with the example so you can reproduce the check. Camera origin, capture time and the scene itself require separate evidence.

## Model Lab

Open **Model Lab** to explore the recorded experiments without downloading model weights. Select a cohort and switch between models where a paired comparison exists. In the confusion matrix, rows are reference classes and columns are predictions. Select **Row %** to compare classes with different sample counts.

![Model Lab compares V2 and V3 on the same towns, normalizes the matrix and shows validation curves for different training runs](docs/images/demos/lab.gif)

The experimental classifier assigns one of four scene labels to a patch of ground. Building, grass, road and water describe surface cover. They say nothing about whether an image is authentic or AI-generated.

## Evaluation results

Both versions of MobileNetV3-Small were evaluated on the same 2,263 targets in ten held-out Dutch towns. V2 saw the 8 × 8 metre target alone. V3 saw a 16 × 16 metre window while predicting the same central 8 × 8 metres. Nearby roof edges and connected stretches of road can help distinguish surfaces that look alike in isolation.

| Model | Accuracy | Macro F1 | ECE |
|---|---:|---:|---:|
| V2 | 81.18% | 0.791 | 0.0561 |
| V3 | 93.86% | 0.939 | 0.0108 |

Macro F1 gives each supported class equal weight. Expected calibration error (ECE) measures the gap between mean score and observed accuracy across ten score bins, weighted by bin size. Lower values indicate closer agreement on that cohort. [Paired comparison](docs/MODEL_V3.md) · [Recorded metrics](docs/evaluation/model-v3/results.json)

### How well does V3 travel?

| Evaluation | Patches | Geographic groups | Accuracy |
|---|---:|---:|---:|
| Netherlands | 2,263 | 10 | 93.86% |
| India · OpenAerialMap | 196 | 7 | 82.65% |
| Bhopal · UAVPal | 274 | 1 | 67.52% |

The Bhopal survey had no grass reference labels. Of 88 mapped water patches, V3 recognized **12** and called the other **76** grass. The OpenAerialMap sample was visually selected. These studies span different sensors, sampling methods and landscapes. Neither Indian result estimates national performance.

![Switching between the Netherlands, OpenAerialMap and Bhopal reveals the water-to-grass errors and changing calibration](docs/images/demos/geography.gif)

Use V3 for research only. Its Dutch scores do not support operational decisions elsewhere, particularly water or flood detection. See the [Indian evaluation](docs/INDIA_EVALUATION.md) for sampling limitations and failure cases.

## How it works

```mermaid
flowchart TD
    I[Image or signed bundle] --> W[Browser workspace]
    W --> D[Browser diagnostics]
    W --> P[Pyodide worker]
    W --> A[Optional Python API]
    P --> F[Python forensics]
    A --> F
    W --> V[Bundle verification]
    W --> O[Local ONNX inference]
    M[Model registry] --> O
    D --> R[Image report]
    F --> R
    O --> R
```

The [browser](web/src/lib) hashes the original bytes before decoding. It loads the [Python worker](web/src/workers/pyodideWorker.ts) and ONNX runtime on demand. **Run Full Engine** downloads Pyodide packages on first use and runs Python in the tab. The optional [FastAPI service](api/app.py) receives files when you choose remote processing.

The [model registry](training/registry.py) identifies the expected graphs. [Browser preprocessing](web/src/lib/sceneInference.ts) uses RGB channels, two-pass bilinear resizing and the training normalization. Tests compare tensor hashes with Python fixtures. The [Lab build script](web/scripts/lab.mjs) reads saved evaluation records separately from inference. [Evidence tests](tests/test_scene_evidence.py) check geographic separation and reconstruct metrics from saved logits.

## Running locally

Use Node.js 22.x or ≥24 with npm. Installation requires registry access or a populated cache.

```sh
git clone https://github.com/abhayjha07/aerialproof.git
cd aerialproof
npm --prefix web ci
npm --prefix web run dev -- --host 127.0.0.1 --port 5187 --strictPort
```

Open [the local workspace](http://127.0.0.1:5187). Leave the API stopped to use the checked-in sample mission. Its historical predictions are separate from V2 and V3.

### Optional Python tools

From the repository root, use Python 3.11 or newer. These commands use a POSIX shell.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements/constraints.txt .
.venv/bin/aerialproof-verify web/public/demo/demo_mission.aproof --pubkey web/public/demo/public_key.pem --json
```

Expect `VERIFIED` with `anchor_status` set to `absent`. For RFC 3161 verification, supply a trusted TSA CA with `--tsa-ca` and install OpenSSL with the `ts` and `cms` commands.

To run new missions or use native processing, start the API in a second terminal and reload the workspace.

```sh
.venv/bin/uvicorn api.app:app --host 127.0.0.1 --port 8000
```

## Testing

```sh
.venv/bin/python -m pip install -c requirements/constraints.txt '.[dev]'
.venv/bin/python -m pytest -q
.venv/bin/python -B -m scripts.check_release_artifacts
npm --prefix web run typecheck
npm --prefix web test
npm --prefix web run build
```

The standard suite uses public fixtures. Reproducing the training experiments requires additional imagery and research dependencies described in [Training](docs/TRAINING.md).

## Limitations

- Compression patterns and residuals are investigative signals. No diagnostic establishes manipulation on its own.
- Pyodide scans JPEG markers for possible C2PA credentials. Native trust validation requires the optional C2PA SDK and a configured `AERIALPROOF_C2PA_CA`. Missing credentials do not establish fabrication.
- V2 and V3 weights are excluded pending redistribution clearance. With an authorized graph, expand **Experimental scene analysis** and select the matching ONNX file. The browser verifies its digest. Use north-up RGB orthophotos at 0.125 m/pixel, 64 × 64 pixels for V2 or 128 × 128 for V3. Leave unknown scale unspecified.

## Documentation

- **Evidence and verification** · [Threat model](docs/THREAT_MODEL.md) · [Specification](SPEC.md) · [Engineering audit](docs/ENGINEERING_AUDIT.md)
- **Models and data** · [Model card](docs/MODEL_CARD.md) · [Datasets](docs/DATASETS.md) · [Evaluation protocol](docs/EVALUATION.md) · [Earlier model comparison](docs/MODEL_COMPARISON.md)
- **Reproduction** · [Application integration](docs/PRODUCT_INTEGRATION.md) · [Training](docs/TRAINING.md) · [Model licensing](docs/MODEL_LICENSING.md)

## License and attribution

The source has no repository-wide license. Third-party imagery retains its original terms. The demonstrations use Coolcaesar's [Ontario interchange photograph](https://commons.wikimedia.org/wiki/File:Aerial_View_of_Interchange_Between_Ontario_Highways_401,_403,_and_410.jpg) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), resized, cropped and shown with diagnostic overlays. See the [image credits](assets/demo_uav/ATTRIBUTION.md) for the full sample collection.
