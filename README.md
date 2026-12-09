# AerialProof

**Tamper-Evident Evidence Integrity & Cryptographic Provenance Workbench for Drone-Based Intelligence Imagery**

AerialProof is a defense- and humanitarian-grade telemetry, imagery, dataset, ONNX model, and provenance auditing system. It binds every stage of an uncrewed aerial vehicle (UAV) intelligence pipeline — from raw sensor capture through image forensics, OOD/distribution-shift auditing, ONNX model identity & stress-testing, analyst review, and final reporting — into an offline-verifiable cryptographic chain of custody.

> **Audit Scope Notice:** AerialProof outputs analytical **software evidence assurance statuses** (`VERIFIED_FOR_REVIEW`, `MANUAL_REVIEW_REQUIRED`, `INSUFFICIENT_EVIDENCE`). It does **not** certify tactical accuracy, flight safety, or operational intelligence readiness.

## Claims vs. Evidence vs. Limits

| Claim | Test / File Proving It | Known Limit |
|---|---|---|
| `.aproof` edits are checked against content hashes, signatures, and Merkle proofs | [`engine/crypto/bundle.py`](engine/crypto/bundle.py), [`tests/test_crypto.py`](tests/test_crypto.py), [`tests/test_provenance.py`](tests/test_provenance.py) | The demo has no external timestamp anchor; see [Threat Model](docs/THREAT_MODEL.md). |
| `engine/` stays free of web framework imports | [`tests/test_api.py`](tests/test_api.py), [`engine/`](engine/) | Does not make the full API or deployment air-gapped. |
| Five assurance axes and scope limitations are returned by policy evaluation | [`engine/policy/evaluator.py`](engine/policy/evaluator.py), [`tests/test_policy.py`](tests/test_policy.py) | Policy statuses are software evidence assessments, not operational certification. |
| Statistical image, dataset, and contributor signals are computed | [`engine/forensics/`](engine/forensics/), [`engine/dataset/`](engine/dataset/), [`tests/test_forensics.py`](tests/test_forensics.py), [`tests/test_dataset.py`](tests/test_dataset.py) | Heuristics depend on reference data and active thresholds; they are not guaranteed against adaptive inputs. |
| Model identity, canary, calibration, perturbation, and patch-sensitivity diagnostics are available | [`engine/model_audit/`](engine/model_audit/), [`tests/test_model_audit.py`](tests/test_model_audit.py) | Patch-sensitivity and SVD checks are empirical diagnostics and do not prove a model benign or backdoor-free. |
| Benchmark separates deterministic integrity guarantees from statistical detection baselines | [`engine/attacks/benchmark.py`](engine/attacks/benchmark.py), [`tests/test_attacks_benchmark.py`](tests/test_attacks_benchmark.py), [`web/src/components/tabs/BenchmarkPolicyTab.tsx`](web/src/components/tabs/BenchmarkPolicyTab.tsx) | Statistical results are single-seed synthetic checks; multi-seed curves, AUROC, and bootstrap 95% CIs are pending Phase 5. |
| Browser verification uses Python-exported bundle artifacts | [`web/src/lib/cryptoVerify.ts`](web/src/lib/cryptoVerify.ts), [`web/src/lib/cryptoVerify.test.ts`](web/src/lib/cryptoVerify.test.ts), [`api/export_static_snapshot.py`](api/export_static_snapshot.py) | Browser WebCrypto support and key trust remain deployment responsibilities. |

See the full [Threat Model](docs/THREAT_MODEL.md) for protected assets, adversaries, and non-goals.

---

## Core Architecture & Design Invariants

```text
aerialproof/
├── engine/                     # 100% pure Python assurance engine (zero web imports)
│   ├── crypto/                 # Dual SHA-256/BLAKE3, RFC 8785 JCS, Ed25519, RFC 6962 Merkle, .aproof bundles
│   ├── provenance/             # Cycle-free content-addressed ProvenanceDAG + SQLite WAL CustodyLedger
│   ├── forensics/              # JPEG EOI/DQT, ELA, SRM noise residuals, pHash/dHash BK-Tree, UAV kinematics
│   ├── dataset/                # Ledoit-Wolf Mahalanobis + k-NN cosine OOD, MMD²/PSI shift, Confident Learning, Beta trust
│   ├── model_audit/            # ONNX identity, calibration, perturbation & patch-sensitivity diagnostics
│   ├── policy/                 # Declarative YAML Policy-as-Code + uncoupled 5-Axis Evidence Confidence Map & triage ranking
│   └── attacks/                # Seeded injectors, 6-stage MissionRunner & separated benchmark suites
├── cli/                        # `aerialproof-verify` offline air-gapped `.aproof` verifier CLI
├── api/                        # FastAPI service layer delegating to `engine/` + static demo snapshot exporter
├── web/                        # Vite + React 19 + TypeScript forensic workbench + real browser WebCrypto/Ed25519 verifier
├── tests/                      # Unit, property-based (Hypothesis), benchmark, and API tests
├── SPEC.md                     # Technical & cryptographic specification
└── netlify.toml                # Zero-backend static SPA deployment config
```

### Non-Negotiable Invariants
1. **Air-Gapped Pure Engine (`engine/`)**: Zero FastAPI, Starlette, Uvicorn, Flask, or HTTP framework dependencies inside `engine/`.
2. **Cross-Language Cryptographic Parity**: RFC 8785 JSON Canonicalization (UTF-16 code-unit key sorting, finite ES2015 numbers), Ed25519 signatures over `node_hash`, and RFC 6962 domain-separated Merkle trees (`0x00` leaf, `0x01` internal) execute identically in both Python (`engine/crypto/`) and browser TypeScript (`web/src/lib/cryptoVerify.ts` via Web Crypto + `@noble/ed25519`).
3. **5-Axis Uncoupled Assurance**: Evaluation axes (`data_integrity`, `metadata_quality`, `image_quality`, `model_reliability`, `provenance`) never mask failures behind a single blended scalar score.
4. **Dual-Mode Frontend**: Automatically connects to local FastAPI (`LIVE ENGINE` mode) when running locally, or falls back seamlessly to the self-contained signed static snapshot (`STATIC DEMO` mode with real client-side cryptographic verification & tamper simulation) on Netlify/static hosting.

---

## Six-Stage Pipeline Overview

1. **Stage 1 — Ingestion & Custody**: Streaming `SHA-256` + `BLAKE3` hashing, signed `RawArtifact` & `ModelRegistration` DAG nodes, and hash-chained SQLite WAL `CustodyLedger` (`custody_events`).
2. **Stage 2 — Image Forensics & Kinematics**: JPEG SOI/DQT/EOI structural validation (trailing payload detection), Error Level Analysis (`ELA`), Spatial Rich Model (`SRM`) high-pass block residuals & excess kurtosis, UAV patch sharpness (`p90` Laplacian variance, Tenengrad, FFT high-freq ratio), 64-bit `pHash`/`dHash` with BK-Tree duplicate clustering, and UAV telemetry kinematic bounds + timestamp monotonicity.
3. **Stage 3 — Dataset, OOD & Contributor Trust**: Ledoit-Wolf regularized Mahalanobis distance + 5-NN cosine OOD scoring, unbiased RBF `MMD²` permutation testing + per-feature radiometric `PSI`, Confident Learning joint-matrix label flip detection, and conjugate Beta-Binomial contributor quarantine tracking.
4. **Stage 4 — ONNX Model Assurance**: Canonical ONNX AST + nested subgraph hashing, initializer digests & preprocess binding (`composite_model_id`), canary lockfile drift checks, calibration metrics, UAV perturbation stress testing, and patch-sensitivity / spectral SVD heuristics. These diagnostics do not prove model benignity.
5. **Stage 5 — Portable Evidence Bundle**: Cycle-free `ProvenanceDAG` export into `.aproof` ZIP archives with `manifest.json`, `bundle.sig`, `dag_nodes.json`, RFC 6962 `merkle_proofs.json`, and `public_key.pem`.
6. **Stage 6 — Policy-as-Code & Forensic Workbench**: Versioned YAML policy (`engine/policy/default_policy.yaml`) driving hard/review/pass gating, risk-prioritized triage queues, interactive overlay inspection, provenance tamper lab, and separated benchmark suites.

---

## Quick Start

### 1. Python Backend, CLI & Test Suite

```bash
# Activate virtualenv (Python 3.14 / 3.11+)
source .venv/bin/activate

# Run full pytest + Hypothesis property-based suite (46 tests)
.venv/bin/pytest -v --hypothesis-show-statistics

# Offline air-gapped verification of the exported demo bundle
.venv/bin/aerialproof-verify web/public/demo/demo_mission.aproof \
  --pubkey web/public/demo/public_key.pem --json

# Regenerate static snapshot + .aproof bundle + public key into web/public/demo/
.venv/bin/python -c "from pathlib import Path; from api.export_static_snapshot import export_demo_snapshot; export_demo_snapshot(Path('web/public/demo'), seed=42)"

# Start Live Engine API server (http://127.0.0.1:8000)
.venv/bin/uvicorn api.app:app --host 127.0.0.1 --port 8000
```

### 2. Frontend Workbench & Cross-Language Crypto Tests (`web/`)

```bash
cd web
npm install

# Run TypeScript check, Vitest cross-language crypto + UI tests, and production bundle build
npm run typecheck
npm run test
npm run build

# Start Vite dev server (connects to FastAPI Live Engine if running, or falls back to Static Demo)
npm run dev
```

---

## Benchmark Suites

The benchmark report and Tab 6 show distinct suites with per-scenario sample counts (`n`):

### Deterministic Guarantees (By Construction)

`post_hoc_report_tamper`, `silent_model_swap`, `trailing_bytes`, and `telemetry_hash_tamper`. Detection at `1.000` is expected for these integrity checks by construction.

### Statistical Detection (Synthetic Baseline — Curves & CIs Pending Phase 5)

`splice`, `telemetry_spoof`, `near_dup_flood`, `ood_injection`, and `label_flip`. These are single-seed synthetic baseline checks; multi-seed curves, AUROC, and bootstrap 95% CIs are pending Phase 5. No unqualified aggregate F1 claim is made.

## API Endpoints (`api/app.py`)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Backend liveness, pure-Python flag, policy version/digest |
| `GET` | `/api/policy` | Active YAML `PolicyConfig` & RFC 8785 `policy_digest` |
| `GET` | `/api/missions` | List executed missions in memory/store |
| `POST` | `/api/missions/run-demo` | Execute 6-stage mission with selectable attack vectors |
| `GET` | `/api/missions/{mission_id}` | 5-axis policy report, dataset audit, timings & sample overview |
| `GET` | `/api/missions/{mission_id}/samples/{sample_id}` | Per-sample telemetry, forensics, RGB/ELA/SRM PNGs & lineage |
| `GET` | `/api/missions/{mission_id}/dag` | `ProvenanceDAG`, RFC 6962 `merkle_proofs`, Ed25519 pubkey & status |
| `GET` | `/api/missions/{mission_id}/model-audit` | ONNX identity, diff, canary, calibration, perturbation & SVD probes |
| `POST` | `/api/missions/{mission_id}/tamper-simulate` | Non-destructive cloned `.aproof` attack & diff report |
| `GET` | `/api/missions/{mission_id}/bundle` | Download `.aproof` ZIP archive |
| `POST` | `/api/benchmark/run` | Execute deterministic and statistical benchmark suites |
| `GET` | `/api/benchmark/latest` | Retrieve latest benchmark report |

## Static Hosting & Optional Remote Engine

The Vite workbench can be hosted as static files on Netlify. Tier 1 image and bundle checks run in the browser; Tier 2 Pyodide starts only after the analyst chooses **Run Full Engine (Pyodide)**. The pinned Pyodide runtime and its package wheels are fetched from the official Pyodide CDN on first use, while AerialProof's engine zip and ONNX protobuf module are served from `web/public/pyodide/` and SHA-256 checked against the generated manifest. Image and model bytes remain in the browser unless the analyst explicitly enables Remote Engine. ONNX external tensor data and custom operator libraries are rejected or left unloaded.

Regenerate the engine bundle after changing Python sources:

```bash
.venv/bin/python scripts/build_pyodide_assets.py
```

The optional Remote Engine toggle can target a FastAPI deployment by entering its base URL, or by building with `VITE_REMOTE_API_URL` configured. Remote mode is off by default and shows an upload warning. The root [Dockerfile](Dockerfile) starts the same local API on port 8000 and can be used for a CPU Hugging Face Space deployment.

The Pyodide parity harness distinguishes native adapter checks from real WASM execution:

```bash
.venv/bin/pytest -v tests/test_pyodide_parity.py
.venv/bin/python scripts/check_pyodide_parity.py --runtime-dir /path/to/node_modules/pyodide
```

It compares image and model SHA-256/BLAKE3 values, JPEG marker offsets, ONNX graph identity, and weight identity exactly. ELA block ratio, SRM inconsistency ratio, and p90 sharpness allow up to 35% relative variance because JPEG re-encoding and image-kernel implementations differ between native OpenCV and the Pyodide WASM build. The current real-runtime run loads Pyodide 0.27.7 and its package wheels from the official CDN; the deterministic pytest adapter tests do not depend on CDN access.

---

## Known Analytical Limitations

- **Empirical Heuristic Detectors:** ELA/SRM residuals, patch-hijack sensitivity probes, and SVD spectral checks raise assurance scrutiny and require manual analyst review, rather than offering mathematical immunity against adaptive white-box attacks or distributed backdoors.
- **Pre-Capture Analog Gap:** Digital signatures and container integrity bind data from sensor capture onward; physical staging, optical spoofing, or sensor fabrication prior to signing cannot be ruled out cryptographically.
- **Domain Assumptions:** OOD, MMD², and PSI baseline gates assume reference calibration datasets reflect valid operational operating conditions.
- **Synthetic Harness Scope:** Precision, recall, and latency metrics reported in the built-in benchmark come from AerialProof's seeded synthetic FloodNet-style evaluation suite.

### Phase 1B evidence formats

Version 2 bundles bind every payload path, byte length, SHA-256 and BLAKE3 to the signed manifest. Provide an independently trusted signer PEM to establish signer identity and `--tsa-ca CA.pem` to verify an optional embedded timestamp offline. The checked-in public key is demo-only and is regenerated with the demo. See [verification policy and migration](docs/THREAT_MODEL.md), [bundle verifier](engine/crypto/bundle.py), [archive tests](tests/test_bundle_fuzz.py), and [offline timestamp tests](tests/test_anchoring.py).

JPEG ingestion records embedded C2PA indicators and reader results in the signed forensic audit. Missing credentials annotate the provenance assessment without changing its score. See [reader policy](engine/forensics/c2pa_ingest.py) and [integration tests](tests/test_c2pa_ingest.py).
