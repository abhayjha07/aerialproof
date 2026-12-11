# AerialProof

AerialProof is a workbench for inspecting aerial imagery and verifying signed evidence bundles. Inspect a local JPEG in your browser, or run a Python mission to sign an ingestion receipt and record how the input was processed. Verify the resulting `.aproof` bundle offline in the browser or Python CLI.

Signing starts with the bytes the mission software receives. The project's signatures establish integrity from that boundary. Camera origin, capture time and what happened in the scene require independent evidence. [Workspace preview](#workspace-preview) · [Threat model](docs/THREAT_MODEL.md) · [Project status](docs/STATUS.md)

**Live Demo** is pending GitHub Pages publication. The [browser Quick Start](#a-browser-workspace) runs the same static workflows locally.

## Quick Start

### A. Browser workspace

Use Node.js 22 LTS or Node.js 24 or newer with npm and a current browser. Start at the repository root. Installation needs registry access or a populated package cache. Leave the Python API stopped to use the checked-in sample.

```bash
cd web
npm ci --no-audit --no-fund
npm run dev -- --host 127.0.0.1 --port 5187 --strictPort
```

Open [http://127.0.0.1:5187/](http://127.0.0.1:5187/). If the port is busy, choose another port and use the URL Vite prints. Stop Vite with Ctrl+C.

#### 90-second walkthrough

1. Choose **Inspect image** → **Choose image**, then select [the Ontario interchange JPEG](assets/demo_uav/urban_01_ontario_interchange.jpg). Open **Metadata and check details** to see its unsigned file digest. ELA and SRM are visual aids for manual review.
2. Select **AerialProof** at the top left to return home. Choose **Verify evidence bundle** → **Load sample bundle**. The browser reports **Bundle integrity verified**, **Signer identity unconfirmed**, and an absent timestamp anchor. The embedded key establishes that the signed contents agree with that key.
3. Choose **Supply trusted public key (.pem)**, select the checked-in [sample public key](web/public/demo/public_key.pem), then choose **Load sample bundle** again. Expect **Matched supplied trusted key**. This demonstrates pinning the signer to a key you chose. For a real investigation, obtain the expected PEM through a trusted channel independent of the bundle. [Browser verification](web/src/lib/bundleUpload.ts)

### B. Python CLI

Use CPython 3.11 or newer with `venv` and pip. The CI workflow targets Python 3.11 and 3.14. Use the tracked dependency constraints for the sample workflow. The included sample verifies offline after installation. Bundles with an RFC 3161 timestamp additionally require an `openssl` executable on `PATH` with the `ts` and `cms` commands. [Package and CLI declarations](pyproject.toml)

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements/constraints.txt .
.venv/bin/aerialproof-verify web/public/demo/demo_mission.aproof --pubkey web/public/demo/public_key.pem --json
```

Expect exit code **0**, `status` of `VERIFIED`, and `anchor_status` of `absent`. The bundle signature, DAG integrity and Merkle proof fields should all be true, with an empty `failures` list. A rejected bundle returns exit code **1**, with unexecuted stages reported as `Not run` and an uninspected timestamp anchor reported as `Not checked`. The accompanying demo PEM checks that the archive matches the key shipped in this checkout. [CLI entry point](cli/verify.py) · [Python verifier](engine/crypto/bundle.py)

## Workspace preview

![Image Forensics showing the sample aerial JPEG, Original, ELA and SRM controls, and a review finding for extra bytes after the JPEG ends](docs/images/image-forensics.webp)

Choose **Explore a sample mission** → **Inspect frame smp-002** to see this finding. Use **Back to mission triage** to return and **Verify sample bundle** to check the archive in this session. The sample combines attributed public imagery with deliberate test changes and simulated telemetry. [Image credits and terms](assets/demo_uav/ATTRIBUTION.md)

## Architecture

- **Review workspace.** React and TypeScript handle local image inspection and single-signer bundle verification. The optional Pyodide worker runs Python analysis in the browser. The FastAPI service runs Python missions and serves their results when connected. [Browser inspection](web/src/components/tabs/LiveInspectTab.tsx) · [API](api/app.py)
- **Signed ingestion and inference.** The mission runner hashes each original JPEG and commits a signed receipt to SQLite before decoding or fitting. The signed preprocessing record binds the exact named feed passed to ONNX Runtime and links it to the frame and registered model. To independently recompute that digest, a reviewer needs the original feed or bit-identical preprocessing. [Receipt and recovery](docs/THREAT_MODEL.md#signed-mission-ingestion) · [Tensor binding](docs/THREAT_MODEL.md#mission-inference-input-binding) · [Offline regression tests](tests/test_attacks_benchmark.py)
- **Offline verification.** The Python verifier checks archive bounds, the signed manifest, payload digests, and the signed provenance graph and Merkle proofs. A separately supplied key pins signer trust. A locally trusted TSA CA is required for offline timestamp authentication when an anchor is present. Python and TypeScript exercise shared cryptographic fixtures. [Verifier](engine/crypto/bundle.py) · [Python tests](tests/test_crypto_interop_vectors.py) · [Browser tests](web/src/lib/cryptoInterop.test.ts)

Docker smoke tests, hosted Linux CI execution, and population-level classifier accuracy remain open. The independent benign JPEG run measured review flags on four published aerial JPEGs across four documented flight or scene groups. The default policy escalated **0/4 untouched files** and **1/24** derived variants. The edits share their source images, so those counts describe only this cohort. [Verification status](docs/STATUS.md) · [Benign JPEG results and reproduction](docs/evaluation/independent-benign-jpeg.md)

## Verification and trust

- **Browser & multi-actor profile.** The browser single-signer profile expects the bundle and every node to use the same Ed25519 key. The browser checks the manifest against the embedded key (or a supplied trusted `.pem`), compares payload paths, lengths, SHA-256 and BLAKE3 digests, and checks node signatures, graph links, signed tree heads and Merkle proofs. With an embedded key only, integrity may pass while signer trust remains `Signer identity unconfirmed`; anyone can generate a key and sign their own records. When a validly signed `.aproof` v2 bundle uses recognized delegated actor keys declared in `actor_keys_pem` and validly authorized by `key_manifest.json`, the browser reports an unsupported signing profile and points to the Python CLI instead of conflating it with malformed (`INVALID`) or signature-failed (`TAMPERED`) bundles. [Manifest and node checks](web/src/lib/cryptoVerify.ts) · [Bundle upload verifier](web/src/lib/bundleUpload.ts)
- **Independent key & canonical fingerprint.** Python, CLI, and TypeScript compute key fingerprints identically in `sha256:<64-lowercase-hex>` format over the canonical 44-byte X.509 SPKI DER Ed25519 public key (`sha256-spki-der-hex`). Supply a `.pem` obtained through a trusted channel with CLI `--pubkey` (or the browser upload key selector) to require a match (`Matched supplied trusted key` vs `Trusted key mismatch`). Remote or upload endpoints that verify without a separate trusted key report `Embedded in bundle` (`Signer identity unconfirmed`) or `Unavailable` rather than inferring trust from a `VERIFIED` verdict. The Python CLI also supports separate actor keys authorized by the bundle signer (`aerialproof-verify <bundle.aproof> --pubkey <trusted.pem>`). [Signer & fingerprint helpers](engine/crypto/signing.py) · [Multi-actor test](tests/test_provenance.py#L539)
- **Offline signer lifecycle.** Supply an independently maintained allowlist and revocation file using `--trust-policy`. A valid bundle can still exit 1 as `UNTRUSTED`. A revoked signing key is rejected regardless of signing time, even with a verified timestamp. The browser and upload API leave this external policy unapplied. [Policy format, rotation, and scope](docs/THREAT_MODEL.md#offline-signer-lifecycle-policy)
- **Timestamps.** An optional RFC 3161 response covers the signed tree head. The API can use an operator-supplied TSA CA for upload verification. See [container runtime and trust](#container-runtime-and-trust). The browser reports presence as unverified. For a well-formed matching timestamp, the CLI reports `anchor present, not verified offline` without a trusted CA. With `--tsa-ca CA.pem`, `VERIFIED_OFFLINE` requires the imprint, signature, TSA purpose, validity and chain checks to pass. Invalid timestamps fail verification (`invalid`). If verification stops before inspecting the signed tree head and anchor entry, both CLI and browser report `Not checked` rather than `absent` or `invalid`. Timestamp verification excludes X.509 revocation checks. A trusted timestamp concerns the recorded head, independently of camera capture time. [Verifier](engine/crypto/anchoring.py) · [Local TSA tests](tests/test_anchoring.py)
- **C2PA.** Python scans JPEG APP11 markers for JUMBF indicators. A missing credential is informational. An indicator alone yields `present_unvalidated`. The optional reader requires a local trust file via `AERIALPROOF_C2PA_CA` and a trusted embedded active manifest for `validated`. Malformed input or a failed validation can yield `invalid`. A native SDK run verified locally generated credentials against an isolated test CA and exercised trusted, untrusted, invalid, and absent cases. This establishes the integration behavior under that test configuration. [Reader](engine/forensics/c2pa_ingest.py) · [Native verification record](docs/STATUS.md#native-c2pa-verification)

### Verification report fields & compatibility

- **Signed bundle format & verification rules unchanged:** `.aproof` v2 archives and their signature/DAG/Merkle/anchor validation rules are preserved cleanly without breaking existing bundles.
- **Additive per-stage counts, `checks`, and signer trust fields:** `BundleVerificationReport` adds optional nullable counts (`hashes_verified`, `hashes_total`, `signatures_verified`, `signatures_total`, `merkle_proofs_verified`, `merkle_proofs_total`, defaulting to `None`), `checks` (`"pass" | "fail" | "not_run" | "unavailable"`, defaulting to `{}`), and additive signer transparency fields (`signer_fingerprint`, `trusted_key_fingerprint`, `signer_key_source`, `signer_trust_status`, `signer_trust_label`, all defaulting to `None`). Existing consumers and exported snapshots omitting these fields remain compatible; when omitted on recorded snapshots or remote API responses, the UI displays `Unavailable` / unrecorded trust source instead of inferring trust.
- **`anchor_status` semantics on early rejection:** `BundleVerificationReport.anchor_status` now defaults to `"Not checked"` instead of `"absent"`. Downstreams that previously expected rejected or truncated inputs to report `anchor_status == "absent"` (or `"invalid"` when `bundle.sig` failed on an anchored bundle) now receive `"Not checked"` until the signed bundle contents are inspected; inspected bundles preserve `"absent"`, `"anchor present, not verified offline"`, `"VERIFIED_OFFLINE"`, and `"invalid"`. CLI exit codes (`0` / `1`) and overall outcomes are unchanged.

## Image inspection engines

The landing page checks API health. Standalone inspection and bundle verification work before mission data loads. When a configured API is reachable, the workspace prefers its missions. In static mode it uses the checked-in sample. [Startup behavior](web/src/lib/dataClient.ts)

Single-file image uploads run in one of three engines (`engine_source` in [LiveInspectTab](web/src/components/tabs/LiveInspectTab.tsx)):

| Capability | Browser-native (`browser_local`) | Pyodide in browser (`browser_pyodide_worker`) | Native Python / FastAPI (`local_python_fastapi`) |
|---|---|---|---|
| **File digests (raw bytes)** | `SHA-256` (Web Crypto) & `BLAKE3` (`hash-wasm`) | `SHA-256` (`hashlib` in WASM) & `BLAKE3` (`hash-wasm` on upload bytes) | `SHA-256` only (`BLAKE3` omitted; UI shows `Unavailable`) |
| **Container, EOI, trailing bytes & DQT** | JS parser ([jpegContainer.ts](web/src/lib/jpegContainer.ts)); DQT table-0 nearest match | Full Python `inspect_container` (all DQT tables, anomaly flags) | Full Python `inspect_container` (identical) |
| **EXIF / GPS** | `exifr` (normalized metadata keys such as `ISO`, `GPSLatitude`) | Pillow `Image.getexif()` (allowlisted IFD0 tags as strings) | Pillow `Image.getexif()` (identical allowlisted IFD0 strings) |
| **ELA (manual review aid)** | Resized `<= 1024px`, browser Canvas JPEG `Q=90` | Full-res Python Pillow WASM JPEG `Q=90`; PIL grayscale overlay | Full-res Python Pillow native JPEG `Q=90`; OpenCV `INFERNO` overlay |
| **SRM / Noise residual (manual review aid)** | Resized `<= 1024px`, 2-axis H+V gradient residual (`Turbo` map) | Full-res 5x5 KV + H/V derivative (`SciPy`/`cv2`); PIL RGB overlay | Full-res 5x5 KV + H/V derivative (`cv2`/`SciPy`); OpenCV `TURBO` overlay |
| **Patch sharpness, exposure & hashes** | Approximate `8x8` Laplacian sharpness only; Tenengrad/FFT/clipping/entropy & pHash/dHash unavailable | Full `analyze_patch_quality` (OpenCV or SciPy fallback) + `dHash`/`pHash` + forensic flags | Full `analyze_patch_quality` + `dHash`/`pHash` + forensic flags |
| **C2PA / Content Credentials** | Unavailable (`C2PA · Credential check unavailable`) | JPEG APP11 JUMBF marker scan only (`absent`/`present_unvalidated`/`invalid`) | JPEG APP11 scan + optional `c2pa-python` trust validation (`AERIALPROOF_C2PA_CA`) |
| **Flight telemetry kinematics** | Unavailable on single-file uploads | Unavailable on single-file uploads | Unavailable on single-file uploads (mission pipeline only) |

Browser-native inspection hashes the selected file before decoding. Pyodide computes BLAKE3 before worker transfer and SHA-256 over the same bytes after analysis. The Python API computes SHA-256 over the received file buffer after analysis. All three display unsigned digests and leave mission custody unchanged. [Signing boundary and tests](docs/THREAT_MODEL.md#image-provenance)

ELA and SRM outputs are manual review aids that highlight compression differences and noise patterns. They cannot establish how or when an image was edited. With default policy 1.1.0, SRM findings are advisory and have no effect on review decisions or triage scores. [Policy and benchmark evidence](docs/evaluation/benign-jpeg.md)

Expected differences across engines arise from JPEG encoder implementations (browser Canvas vs. WASM `libjpeg` vs. native `libjpeg-turbo`), browser `<= 1024px` preprocessing downscaling vs. full-resolution Python analysis, `exifr` vs. Pillow EXIF tag formatting, and OpenCV vs. SciPy boundary kernels. In addition, the upload summary `patch_sharpness.p90` picks the discrete rank `floor(0.9 * (N - 1))` across patches, whereas `forensics.patch_quality.p90_laplacian_var` uses linear interpolation (`np.percentile(..., 90)`).

## Engineering evidence

- **Concurrent custody.** Eight independent writers each append 200 events. The test checks all 1,600 sequence numbers, hash links, signed checkpoints and the complete chain. SQLite serializes appends. Detecting a truncated or replaced local history requires an independently retained checkpoint. [Ledger](engine/provenance/ledger.py) · [Concurrency test](tests/test_provenance.py#L638)
- **Shared cryptographic vectors.** Python and TypeScript exercise [common fixtures](tests/vectors/) for JSON canonicalization, Ed25519 signatures, Merkle proofs and key lifecycle checks. These cover shared operations within the signing profiles described above. [Python tests](tests/test_crypto_interop_vectors.py) · [Browser tests](web/src/lib/cryptoInterop.test.ts)
- **Model training provenance.** When [the real-imagery CNN trainer](engine/attacks/pipeline.py) fits `aerialproof-floodnet-cnn`, `ModelRegistration.training_corpus_hash` records the SHA-256 digest of a canonical RFC 8785 `aerialproof.training_corpus_inventory/v1` document built from the filtered training path (`split == "train"` and valid `MISSION_CLASSES` labels only; evaluation-only and skipped samples excluded; host paths stripped; duplicates preserved). Each inventory entry binds stable machine-independent `source_id`, `raw_digest` (SHA-256 + BLAKE3 of contiguous uint8 RGB bytes), `preprocessed_sha256` (contiguous float32 preprocessed tensor), `label` / `class_index`, and `source_metadata`, alongside `preprocessing` and `training_settings` (including `random_seed` and `dataset_generation`). Inventory entries are canonically sorted so corpus re-enumeration preserves `training_corpus_hash`, while `hyperparameters.training_provenance.training_order` separately records the fit-time sequence digest. Reproduce the digest by reconstructing the canonical `TrainingCorpusInventory` payload from the same training inputs and settings (or from `ModelRegistration.hyperparameters.training_provenance` via `TrainingCorpusInventory.compute_digest()`). Analytical/hand-authored baselines (`build_calibrated_floodnet_onnx`) and models without known training data record `training_corpus_hash = "unknown"` (`hyperparameters.training_provenance.status = "unknown"`). Historical pre-AP-04 records carrying `sha256("synthetic-floodnet-ref")` (`interpret_training_corpus_hash`) represent an unverified placeholder digest and must be treated as unknown effective provenance. [Training provenance module](engine/provenance/training_provenance.py) · [Tests](tests/test_provenance.py)

## Development

From the repository root, use the CLI environment above for optional development tasks. For frontend checks, complete the browser install first. The Python dependency ranges are in [pyproject.toml](pyproject.toml). The frontend uses [package-lock.json](web/package-lock.json).

```bash
.venv/bin/python -m pip install -c requirements/constraints.txt '.[dev]'
.venv/bin/pytest -v
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
```

Run `.venv/bin/uvicorn api.app:app --host 127.0.0.1 --port 8000` to use the local API from the Vite dev server (`127.0.0.1:5187`). By default `create_app()` allows local development origins (`http://127.0.0.1:5187`, `http://localhost:5187`, `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:4173`, `http://127.0.0.1:4173`); set `AERIALPROOF_CORS_ORIGINS` to a comma-separated list of explicit origins (`http://` or `https://`, without `*` wildcards) for hosted deployments. Run `.venv/bin/python -m api.export_static_snapshot` from the repository root to generate a fresh snapshot, bundle and demo-only public key in `dist/demo_snapshot/`. Each export generates a new signing key. [API configuration](api/app.py) · [Snapshot exporter](api/export_static_snapshot.py)

### Model evaluation split

The model runner groups images by the SHA-256 of original file bytes before making crops, flips, and burst views. A seeded hash order within each class assigns at least two originals to each of calibration and evaluation, with at least one original left for training. Extra labeled sources can be supplied as `building_*.jpg`, `grass_*.jpg`, `road_*.jpg`, and `water_*.jpg` alongside the curated inputs. Exact file copies share a group. Re-encoded copies and distinct frames from the same flight require separate dataset curation.

The classifier and its signed training inventory use only training views. Temperature fitting uses one original per calibration source. ECE, ACE, Brier score, NLL and reliability-bin accuracy use one original per evaluation source. The fitted temperature is used for the audit's scaled metrics. Mission inference and canary comparisons use raw model outputs.

The shipped corpus has **11 originals** across four classes (3 building, 3 grass, 2 road, 3 water). It falls below the five-originals-per-class floor. All 11 originals supply **120 training views**, including ten views from the road crop. Calibration and evaluation each have **0 originals and 0 samples**. Held-out metrics are unavailable. Perturbation and patch-sensitivity results are labeled in-sample stress diagnostics. Fingerprint and canary checks still run. The split floor makes the demonstration computable on larger inputs and does not establish field accuracy. [Source partition](engine/model_audit/source_split.py) · [Model tests](tests/test_model_audit.py)

### Benchmark scope

The [benchmark suite](engine/attacks/benchmark.py) reports single-seed synthetic outcomes. The inputs and thresholds are fixed for this run. These results provide no field accuracy estimate.

- **Per-image detector performance** counts only the scenario's named signals. The same signals are required on positives (images labeled with that injection) and negatives (other images in the run). Precision is TP / (TP + FP), recall is TP / (TP + FN), and F1 is 2TP / (2TP + FP + FN). A metric is unavailable when its denominator is zero or no attributable signal is defined. A detector with a defined signal that misses every labeled positive has zero recall.
- **Per-image policy escalation** uses the same image populations. A decision other than `VERIFIED_FOR_REVIEW` counts on either class, including when batch or contributor flags contribute to the decision. This describes review workload. The clean calm-water summary gives escalated images over all calm-water images in the clean run.
- **Batch shift** shows one outcome per run, including the clean baseline. It never earns per-image detector credit.
- **Deterministic integrity checks** report injected and clean flag counts separately. The JPEG trailing-byte check uses images in its injection run. Bundle and model checks each compare one injected case with the clean baseline.

Benchmark JSON uses `scoring_version: 2`. It replaces the legacy aggregate detection rate and mixed scenario scores. [Benchmark tests](tests/test_attacks_benchmark.py)

### Offline evaluation protocol (`ap19.v1`)

Run the versioned multi-seed offline evaluation protocol across predefined seeds `[42, 43, 44]` against local curated or synthetic fixtures (emitting the checked-in precomputed workbench report in [web/public/demo/evaluation_report.json](web/public/demo/evaluation_report.json)):

```sh
.venv/bin/aerialproof evaluate --json --out web/public/demo/evaluation_report.json
# Or run explicitly against the built-in synthetic RNG fixture:
.venv/bin/aerialproof evaluate --fixture synthetic --json
```

- **Protocol & labeling:** Reports emit `protocol_version: "ap19.v1"`, `benchmark_label: "LOCAL_FIXTURE_BENCHMARK_NOT_FIELD_ACCURACY"`, `descriptive_counts_label: "DESCRIPTIVE_POOLED_FIXTURE_COUNTS_ONLY"`, per-seed raw outputs, and micro-pooled counts across `[42, 43, 44]`. When the **Benchmark & Policy** tab opens, the workbench lazily fetches `./demo/evaluation_report.json` (never on startup) and falls back to the single-seed report when unavailable.
- **Original files and derived views:** Curated runs (`assets/demo_uav` via `--fixture auto`/`--fixture curated`, or `--corpus <dir>`) deduplicate unique original files by SHA-256 (`11` aerial + `3` OOD = `14` distinct files in `assets/demo_uav/`), while synthetic RNG runs report zero natural originals. Repeated seeds, burst views, and cropped views increment derived sample counts only.
- **Denominators, undefined metrics & uncertainty:** Every scenario keeps `positive_denominator`, `negative_denominator`, `precision_denominator`, and `recall_denominator` explicit, preserves `null` for `0/0` undefined rates instead of `0.0`, and applies a 95% Wilson interval eligibility check to repeated fixture outcomes after collapsing them by source SHA-256 (`>= 10` consistent unique contributing originals required for that metric). Repeated seeds, crops, and burst views collapse to at most 1 unit, conflicting replicates disallow a binary CI, and corpus-wide totals never qualify unrelated scenarios. Held-out predictive metrics remain `null` unless the AP-06 source split reaches `>= 5` distinct originals per class and one observation per held-out original. [Evaluation module](engine/attacks/evaluation.py) · [CLI entrypoint](cli/evaluate.py) · [Evaluation tests](tests/test_evaluation.py)

The local fixture uses file hashes to collapse repeated originals. Independent flights or scenes require separate evidence. The [external holdout workflow](docs/evaluation/AP-19.md#score-an-approved-external-holdout) scores reviewed local images with a frozen ONNX model. In the separate [NAIP holdout](docs/evaluation/ap19-naip-holdout.md), the pinned classifier got 6/11 crops right across 11 scenes. This convenience cohort supports descriptive counts. Field accuracy and uncertainty intervals remain unavailable.

The [benign JPEG benchmark](docs/evaluation/benign-jpeg.md) measures forensic signals and review decisions on the attributed JPEGs and fixed local edits, with an optional manifest for additional permissioned photos.

The adaptive JPEG fixture benchmark uses a frozen search budget, matched benign controls, and a separate signed-payload integrity control. Its results describe the tested fixtures. [Protocol and results](docs/evaluation/adaptive-jpeg.md)

### Retained custody checkpoint walkthrough (disposable ledger)

Create a disposable SQLite custody ledger, retain a signed checkpoint separately via `aerialproof ledger checkpoint`, append another signed record, verify the extended ledger (`MATCH`, exit `0`), and then verify an older snapshot saved before the checkpoint (`LEDGER_SHORTER_THAN_CHECKPOINT`, exit `1`):

```sh
CHECKPOINT_DEMO_DIR="$(mktemp -d)"
.venv/bin/python - <<PY
import sqlite3
from pathlib import Path
from engine.crypto.hashing import hash_bytes
from engine.crypto.signing import generate_keypair, private_key_to_pem, public_key_to_pem
from engine.provenance import CustodyLedger, NodeType, RawArtifact, create_signed_node

root = Path("$CHECKPOINT_DEMO_DIR")
priv, pub = generate_keypair()
(root / "priv.pem").write_bytes(private_key_to_pem(priv))
(root / "pub.pem").write_bytes(public_key_to_pem(pub))

ledger = CustodyLedger(root / "ledger.db", sth_interval=10)
n1 = create_signed_node(
    NodeType.RAW_ARTIFACT,
    RawArtifact(artifact_id="demo-1", filename="frame1.jpg", byte_size=6, digest=hash_bytes(b"FRAME1")),
    priv,
    actor_id="uav-01",
)
n2 = create_signed_node(
    NodeType.RAW_ARTIFACT,
    RawArtifact(artifact_id="demo-2", filename="frame2.jpg", byte_size=6, digest=hash_bytes(b"FRAME2")),
    priv,
    actor_id="uav-01",
)
ledger.append_node(n1, priv)
with sqlite3.connect(root / "ledger.db") as src, sqlite3.connect(root / "older.db") as dst:
    src.backup(dst)
ledger.append_node(n2, priv)
PY
.venv/bin/aerialproof ledger checkpoint "$CHECKPOINT_DEMO_DIR/ledger.db" \
  --out "$CHECKPOINT_DEMO_DIR/checkpoint.json" \
  --signing-key "$CHECKPOINT_DEMO_DIR/priv.pem" \
  --pubkey "$CHECKPOINT_DEMO_DIR/pub.pem"
.venv/bin/python - <<PY
from pathlib import Path
from engine.crypto.hashing import hash_bytes
from engine.crypto.signing import load_private_key_pem
from engine.provenance import CustodyLedger, NodeType, RawArtifact, create_signed_node

root = Path("$CHECKPOINT_DEMO_DIR")
priv = load_private_key_pem((root / "priv.pem").read_bytes())
n3 = create_signed_node(
    NodeType.RAW_ARTIFACT,
    RawArtifact(artifact_id="demo-3", filename="frame3.jpg", byte_size=6, digest=hash_bytes(b"FRAME3")),
    priv,
    actor_id="uav-01",
)
CustodyLedger(root / "ledger.db", sth_interval=10).append_node(n3, priv)
PY
.venv/bin/aerialproof ledger verify "$CHECKPOINT_DEMO_DIR/ledger.db" \
  --pubkey "$CHECKPOINT_DEMO_DIR/pub.pem" \
  --checkpoint "$CHECKPOINT_DEMO_DIR/checkpoint.json"
.venv/bin/aerialproof ledger verify "$CHECKPOINT_DEMO_DIR/older.db" \
  --pubkey "$CHECKPOINT_DEMO_DIR/pub.pem" \
  --checkpoint "$CHECKPOINT_DEMO_DIR/checkpoint.json"
```

The extended-ledger verification exits `0` with `Status: MATCH` (confirming verified history through `seq=2`, noting that events appended after `seq=2` require a newer checkpoint to detect tail truncation, and reporting `Identity Binding: prefix_root_and_genesis_only` when no signed `FinalReport` `mission_id` appears in `seq 1..2`). The second verification against `older.db` exits `1` with `Status: LEDGER_SHORTER_THAN_CHECKPOINT`. [Checkpoint module](engine/provenance/checkpoint.py) · [Ledger CLI](cli/ledger.py)

## CI and release assets

[GitHub Actions](.github/workflows/ci.yml) runs separate Linux jobs for Python, frontend, and shipped artifacts on main pushes and pull requests. Dependency installation runs during setup. The workflow wraps each job's checks in a Linux network namespace. Execution of that wrapper on Linux and hosted job results remain open. [Verification record](docs/STATUS.md#ci-verification-record) The Python and frontend jobs test both the minimum and newer runtimes. The shipped-artifacts job uses Python 3.11.

Run the same underlying commands from the repository root with OpenSSL available for the local timestamp fixtures. Installation can use package registries. The checks use local fixtures and installed tools.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements/constraints.txt '.[dev]'
.venv/bin/python -m pytest -v
.venv/bin/python -m pytest -v tests/test_crypto_interop_vectors.py
(cd web && npm ci --no-audit --no-fund)
(cd web && npm run typecheck && npm run test && npm run test -- src/lib/cryptoInterop.test.ts && npm run build)
.venv/bin/aerialproof-verify web/public/demo/demo_mission.aproof --pubkey web/public/demo/public_key.pem --json
.venv/bin/python -B -m scripts.check_release_artifacts
```

### Updating dependencies

[Python constraints](requirements/constraints.txt) pin the base and development dependency versions for the macOS and Linux CPython workflow. `pyproject.toml` still declares package compatibility ranges. The generated file keeps Python and platform markers where resolution differs. For example, Python 3.11 uses different NumPy and SciPy versions from Python 3.12 and newer. Platform wheel availability varies. The optional C2PA SDK and isolated build tooling are outside this runtime constraints set.

Regenerate the file from the repository root with `uv 0.13.13`. Pip remains the installer for users and CI. The compiler prefers existing pins on reruns. Use `--upgrade-package <name>` for a targeted refresh or `--upgrade` for an intentional full refresh, then review the diff and rerun the checks above.

```sh
uv pip compile --universal --python-version 3.11 --extra dev pyproject.toml --output-file requirements/constraints.txt
```

The frontend uses the checked-in npm lockfile. Use `npm ci` for installation. Use a targeted `npm install` for a deliberate dependency change and review the lockfile diff.

The December 9, 2026 npm audit reported three findings in the Vitest tooling tree:

- **Vitest 3.2.7**, direct dev dependency. Updated to **4.1.12** to cover the direct finding and its affected dependencies. [GHSA-82fw-gwwq-j7x9](https://github.com/advisories/GHSA-82fw-gwwq-j7x9)
- **@vitest/mocker 3.2.7**, transitive dev dependency. Resolved to **4.1.12** with Vitest. [GHSA-82fw-gwwq-j7x9](https://github.com/advisories/GHSA-82fw-gwwq-j7x9) · [GHSA-qxg6-89mg-rqv8](https://github.com/advisories/GHSA-qxg6-89mg-rqv8)
- **tinypool 1.1.1**, transitive dev dependency. Removed from the resolved tree by the Vitest update. [GHSA-5gmw-xhrv-c9v3](https://github.com/advisories/GHSA-5gmw-xhrv-c9v3) · [GHSA-85c8-ppgw-ccpr](https://github.com/advisories/GHSA-85c8-ppgw-ccpr)

After the update, both `npm audit` and `npm audit --omit=dev` reported zero findings. The Vite version and production dependencies stayed unchanged.

### Regenerating release assets

Regenerate the curated demo as a set. The exporter uses seed 42, the default policy, six mission injections, and the default three candidate slots per class. It runs the synthetic benchmark separately. Missing or extra JPEG inputs in `assets/demo_uav/` fail the release export. The in-process demo exporter still supports explicit synthetic use with `real_images_dir=None`.

```sh
.venv/bin/python -m api.export_static_snapshot
.venv/bin/python scripts/build_pyodide_assets.py
.venv/bin/python -B -m scripts.check_release_artifacts --demo-dir dist/demo_snapshot
cp dist/demo_snapshot/demo_snapshot.json dist/demo_snapshot/demo_mission.aproof dist/demo_snapshot/public_key.pem web/public/demo/
.venv/bin/python -B -m scripts.check_release_artifacts
```

Keep the three demo files together. Each export creates a new demo-only signing key, mission and bundle identifiers, and timestamps. The checker compares the snapshot's mission identity, DAG and proofs, key manifest, and tree heads against its matching verified bundle. It checks the signed source records for all 14 JPEGs, the frame-to-source links, and the signed training provenance for the 11 aerial originals. The snapshot also contains unsigned presentation and benchmark data. Pyodide checks compare the archive SHA-256 with its manifest and each packaged engine file with the repository. [Release inventory](api/demo_release.py) · [Consistency checker](scripts/check_release_artifacts.py)

## API Endpoints (`api/app.py`)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Backend liveness, pure-Python flag, policy version/digest, and timestamp capability |
| `GET` | `/api/policy` | Active YAML `PolicyConfig` & RFC 8785 `policy_digest` |
| `GET` | `/api/missions` | List executed missions in memory/store |
| `POST` | `/api/missions/run-demo` | Execute 6-stage mission with selectable attack vectors |
| `GET` | `/api/missions/{mission_id}` | 5-axis policy report, dataset audit, timings & sample overview |
| `GET` | `/api/missions/{mission_id}/samples/{sample_id}` | Per-sample telemetry, forensics, RGB/ELA/SRM previews & lineage |
| `GET` | `/api/missions/{mission_id}/dag` | `ProvenanceDAG`, RFC 6962 `merkle_proofs`, Ed25519 pubkey & status |
| `GET` | `/api/missions/{mission_id}/model-audit` | ONNX identity, diff, canary, calibration, perturbation & SVD probes |
| `POST` | `/api/missions/{mission_id}/tamper-simulate` | Non-destructive cloned `.aproof` attack & diff report |
| `GET` | `/api/missions/{mission_id}/bundle` | Download `.aproof` ZIP archive |
| `POST` | `/api/benchmark/run` | Execute deterministic and statistical benchmark suites |
| `GET` | `/api/benchmark/latest` | Retrieve latest benchmark report |

## Static Hosting & Optional Remote Engine

The Vite workbench can be hosted as static files on Netlify. Tier 1 image and bundle checks run in the browser; Tier 2 Pyodide starts only after the analyst chooses **Run Full Engine (Pyodide)**. The pinned Pyodide runtime and its package wheels are fetched from the official Pyodide CDN on first use, while AerialProof's engine zip and ONNX protobuf module are served from `web/public/pyodide/` and SHA-256 checked against the generated manifest. Browser analysis keeps files on the device. Choosing a local Python or remote API engine sends files to that server. ONNX external tensor data and custom operator libraries are rejected or left unloaded.

Regenerate the engine bundle after changing Python sources:

```bash
.venv/bin/python scripts/build_pyodide_assets.py
```

The optional Remote Engine toggle can target a FastAPI deployment by entering its base URL, or by building with `VITE_REMOTE_API_URL` configured. Set `AERIALPROOF_CORS_ORIGINS` on that API deployment to an explicit comma-separated allowlist containing your hosted frontend origin (for example `https://your-site.netlify.app`). Remote mode is off by default and shows an upload warning. The root [Dockerfile](Dockerfile) starts the same local API on port 8000 and can be used for a CPU Hugging Face Space deployment.

### API capacity and mission retention

Each API process admits two concurrent analysis requests and lets two more wait. Configure these limits with `AERIALPROOF_ANALYSIS_WORKERS` (at least 1) and `AERIALPROOF_ANALYSIS_WAITING` (0 or more). The limits apply to image, bundle and model uploads, mission generation, tamper simulation, and benchmark requests. Upload admission happens before multipart parsing. Health, policy, and mission reads are outside this queue, so the workbench can still load an existing mission and its images. A full queue returns HTTP `503` with `detail.code: API_CAPACITY_EXHAUSTED` and `Retry-After: 1`. Waiting slots bound the number of requests in line. Work already running can finish after a client disconnects.

`AERIALPROOF_MAX_MISSIONS` defaults to four retained or reserved mission slots per process (at least 1). At capacity, a new run evicts the earliest registered idle mission before generation. Reads and tamper simulation hold a lease while using a mission, so eviction skips it. If all slots are in use or reserved, creation returns HTTP `503` with `detail.code: MISSION_CAPACITY_EXHAUSTED` and `Retry-After: 1`. Eviction drops the mission record and removes its store-owned directory, including its bundle, models, and custody database. Evicted IDs return the usual `404`. A failed synthetic demo cleans up its partial files and releases its slot. Local callers running real imagery with persistent storage manage failed custody workspaces separately. Download evidence you want to retain.

For a local measurement after installing development dependencies, run:

```sh
.venv/bin/python -m scripts.measure_api_capacity
```

On macOS 27.2.1 arm64 with Python 3.11.18, 15 in-process health requests had a median of 0.51 ms and a maximum of 0.66 ms at idle. During three shipped-JPEG uploads, 15 overlapping health requests had a median of 0.71 ms and a maximum of 1.72 ms. Across eight sequential seed-42 clean mission runs, retained records and directories reached four and stayed there. Retained base64 image data reached 4.30 MiB and stayed there. Process peak RSS was 284.48 MiB at run four and 287.89 MiB at run eight. Peak RSS measures the process high-water mark, including native allocations, and cannot show whether the allocator returns memory after eviction. These are local observations with fixture inputs and in-process HTTP, without network latency.

### Container runtime and trust

The static site serves the sample mission and performs browser-native image and bundle checks. It reports a timestamp anchor as unverified. Optional Pyodide image and model analysis also runs client-side and loads runtime packages on first use. Connect to FastAPI for live missions and Python-backed uploads.

The Docker image installs the Python 3.11 runtime dependencies from the tracked constraints and runs FastAPI as the `aerialproof` user (UID 10001). RFC 3161 verification uses the local OpenSSL CLI. `ts` parses replies, creates the matching local query, and checks the timestamp chain and purpose. `cms` checks the token signature. Neither command contacts a TSA. The image includes both commands and checks their availability during the build.

Set `AERIALPROOF_CORS_ORIGINS` to the exact frontend origins you authorize for a hosted API. To verify trusted timestamps on uploads, mount your independently trusted TSA CA PEM read-only and set `AERIALPROOF_TSA_CA` to its path **inside the container**. Without that setting, a structurally valid, matching anchor is reported as `anchor present, not verified offline`. A missing anchor is reported as `absent`. `GET /api/health` reports `timestamp_verification.runtime_available` and `timestamp_verification.trusted_ca_configured` separately. The first is a startup probe for the two OpenSSL commands. The second means a readable file was configured. The verifier validates that file and the token during the upload check. TSA trust and bundle signing-key trust are separate.

### Local container smoke checks

Install the [Python development dependencies](#ci-and-release-assets) on the host for the fixture generator. Build the container, then run it on loopback to check the configured command and UID.

```sh
docker build -t aerialproof:local .
docker run -d --rm --name aerialproof-smoke -p 127.0.0.1:8000:8000 aerialproof:local
docker exec aerialproof-smoke id -u
docker exec aerialproof-smoke openssl version
curl --fail --silent --show-error --retry 10 --retry-connrefused --retry-delay 1 http://127.0.0.1:8000/api/health
docker stop aerialproof-smoke
```

Expect UID `10001`, health `status: ok`, runtime availability `true`, and TSA CA configured `false` with default settings. Verify the sample in an isolated container with its checked-in key. It should return `VERIFIED` and `anchor_status: absent`.

```sh
docker run --rm --network none \
  --mount "type=bind,src=$PWD/web/public/demo,dst=/demo,readonly" aerialproof:local \
  aerialproof-verify /demo/demo_mission.aproof --pubkey /demo/public_key.pem --json
```

For a separate RFC 3161 smoke check, create an ephemeral fixture with the existing test generator. The command prints a temporary directory containing only the anchored bundle, its public key, and the public test CA. Generate a fresh fixture for each session because its certificates are short-lived.

```sh
TSA_FIXTURE_DIR="$(.venv/bin/python - <<'PYFIXTURE'
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from zipfile import ZipFile

sys.path.insert(0, "tests")
from test_anchoring import make_local_timestamp_bundle

output = Path(mkdtemp(prefix="aerialproof-tsa-smoke-"))
with TemporaryDirectory() as directory:
    bundle, ca, _, _ = make_local_timestamp_bundle(Path(directory))
    shutil.copy2(bundle, output / "anchored.aproof")
    shutil.copy2(ca, output / "ca.pem")
    with ZipFile(bundle) as archive:
        (output / "public_key.pem").write_bytes(archive.read("public_key.pem"))
# The container has a different UID. Expose only these public fixtures.
for fixture in output.iterdir():
    fixture.chmod(0o644)
output.chmod(0o755)
print(output)
PYFIXTURE
)"
docker run --rm --network none \
  --mount "type=bind,src=$TSA_FIXTURE_DIR,dst=/fixture,readonly" aerialproof:local \
  aerialproof-verify /fixture/anchored.aproof --pubkey /fixture/public_key.pem --tsa-ca /fixture/ca.pem --json
docker run --rm --network none \
  --mount "type=bind,src=$TSA_FIXTURE_DIR,dst=/fixture,readonly" aerialproof:local \
  aerialproof-verify /fixture/anchored.aproof --pubkey /fixture/public_key.pem --json
```

Expect `anchor_status: VERIFIED_OFFLINE` with the test CA and `anchor present, not verified offline` without it. Both CLI containers have networking disabled.

To check that the API passes its configured CA to the verifier, use a separate loopback-only smoke container with the same read-only mount.

```sh
docker run -d --rm --name aerialproof-tsa-smoke -p 127.0.0.1:8000:8000 \
  --mount "type=bind,src=$TSA_FIXTURE_DIR,dst=/fixture,readonly" \
  -e AERIALPROOF_TSA_CA=/fixture/ca.pem aerialproof:local
curl --fail --silent --show-error --retry 10 --retry-connrefused --retry-delay 1 http://127.0.0.1:8000/api/health
curl --fail --silent --show-error \
  -F "file=@$TSA_FIXTURE_DIR/anchored.aproof;type=application/zip" \
  http://127.0.0.1:8000/api/bundles/verify-upload
docker stop aerialproof-tsa-smoke
```

Expect health to report `timestamp_verification.runtime_available` and `timestamp_verification.trusted_ca_configured` both `true`. The upload result should report `report.anchor_status: VERIFIED_OFFLINE` and `report.checks.timestamp_anchor: pass`.

The Pyodide parity harness distinguishes native adapter checks from real WASM execution:

```bash
.venv/bin/pytest -v tests/test_pyodide_parity.py
.venv/bin/python scripts/check_pyodide_parity.py --runtime-dir /path/to/node_modules/pyodide
```

The real-runtime check requires a local Pyodide distribution and access to its package wheels. See the [parity harness](scripts/check_pyodide_parity.py) for the comparison policy and the [adapter tests](tests/test_pyodide_parity.py) for offline coverage.

## License

The project source currently has no repository-wide license. The sample images retain the terms listed in [image attribution](assets/demo_uav/ATTRIBUTION.md).
