# AerialProof

**Zero-Trust AI Evidence Integrity & Cryptographic Provenance Workbench for Drone-Based Intelligence Imagery**

AerialProof is a defense- and humanitarian-grade telemetry, imagery, dataset, ONNX model, and provenance auditing system. It binds every stage of an uncrewed aerial vehicle (UAV) intelligence pipeline — from raw sensor capture through image forensics, OOD/distribution-shift auditing, ONNX model identity & stress-testing, analyst review, and final reporting — into an offline-verifiable cryptographic chain of custody.

> **Audit Scope Notice:** AerialProof outputs analytical **software evidence assurance statuses** (`VERIFIED_FOR_REVIEW`, `MANUAL_REVIEW_REQUIRED`, `INSUFFICIENT_EVIDENCE`). It does **not** certify tactical accuracy, flight safety, or operational intelligence readiness.

---

## Core Architecture & Design Invariants

```text
aerialproof/
├── engine/                     # 100% pure Python assurance engine (zero web imports)
│   ├── crypto/                 # Dual SHA-256/BLAKE3, RFC 8785 JCS, Ed25519, RFC 6962 Merkle, .aproof bundles
│   ├── provenance/             # Cycle-free content-addressed ProvenanceDAG + SQLite WAL CustodyLedger
│   ├── forensics/              # JPEG EOI/DQT, ELA, SRM noise residuals, pHash/dHash BK-Tree, UAV kinematics
│   ├── dataset/                # Ledoit-Wolf Mahalanobis + k-NN cosine OOD, MMD²/PSI shift, Confident Learning, Beta trust
│   ├── model_audit/            # ONNX AST/weight digests, canary lockfile, ECE/ACE temperature scaling, perturbation & trojan SVD probes
│   ├── policy/                 # Declarative YAML Policy-as-Code + uncoupled 5-Axis Evidence Confidence Map & triage ranking
│   └── attacks/                # 8 seeded adversarial injectors, 6-stage MissionRunner & automated benchmark harness
├── cli/                        # `aerialproof-verify` offline air-gapped `.aproof` verifier CLI
├── api/                        # FastAPI service layer delegating to `engine/` + static demo snapshot exporter
├── web/                        # Vite + React 19 + TypeScript forensic workbench + real browser WebCrypto/Ed25519 verifier
├── tests/                      # 46 unit, property-based (Hypothesis), adversarial benchmark, and API tests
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
4. **Stage 4 — ONNX Model Assurance**: Canonical ONNX AST + nested subgraph hashing, initializer digests & preprocess binding (`composite_model_id`), canary lockfile drift detection, ECE/ACE/Brier/NLL temperature scaling, 8-condition multi-severity UAV perturbation stress testing, and patch-hijack / spectral SVD trojan probes.
5. **Stage 5 — Portable Evidence Bundle**: Cycle-free `ProvenanceDAG` export into `.aproof` ZIP archives with `manifest.json`, `bundle.sig`, `dag_nodes.json`, RFC 6962 `merkle_proofs.json`, and `public_key.pem`.
6. **Stage 6 — Policy-as-Code & Forensic Workbench**: Versioned YAML policy (`engine/policy/default_policy.yaml`) driving hard/review/pass gating, risk-prioritized triage queues, interactive overlay inspection, interactive provenance tamper lab, and 8-attack adversarial benchmarking.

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

## 8-Attack Adversarial Benchmark Results (`seed=42`)

Measured on AerialProof's deterministic seeded synthetic FloodNet-style UAV evaluation harness (`run_adversarial_benchmark(seed=42)`):
- **Clean Calm-Water False Positive Rate:** `0.0` (`0.00%`)
- **Overall Detection Rate:** `1.0` (`100.0%`)

| Attack Vector | Target Layer | Injected | TP | FP | FN | Precision | Recall | F1 | Latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `splice` | Stage 2: Spatial ELA / SRM | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 360.2 |
| `trailing_bytes` | Stage 2: JPEG EOI Container | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 352.8 |
| `telemetry_spoof` | Stage 2: UAV Kinematics | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 373.3 |
| `near_dup_flood` | Stage 2: BK-Tree pHash + Trust | 3 | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 | 402.3 |
| `ood_injection` | Stage 3: Ledoit-Wolf + k-NN OOD | 3 | 3 | 0 | 0 | 1.000 | 1.000 | 1.000 | 389.7 |
| `label_flip` | Stage 3: Confident Learning + Trust | 5 | 5 | 0 | 0 | 1.000 | 1.000 | 1.000 | 438.9 |
| `silent_model_swap` | Stage 4: ONNX AST/Weights + Canary | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 359.8 |
| `post_hoc_report_tamper` | Stage 5: Bundle Ed25519 + Merkle | 1 | 1 | 0 | 0 | 1.000 | 1.000 | 1.000 | 358.5 |

---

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
| `POST` | `/api/benchmark/run` | Execute 8-attack benchmark harness |
| `GET` | `/api/benchmark/latest` | Retrieve latest benchmark report |

---

## Known Analytical Limitations

- **Empirical Heuristic Detectors:** ELA/SRM residuals, patch-hijack sensitivity probes, and SVD spectral checks raise assurance scrutiny and require manual analyst review, rather than offering mathematical immunity against adaptive white-box attacks or distributed backdoors.
- **Pre-Capture Analog Gap:** Digital signatures and container integrity bind data from sensor capture onward; physical staging, optical spoofing, or sensor fabrication prior to signing cannot be ruled out cryptographically.
- **Domain Assumptions:** OOD, MMD², and PSI baseline gates assume reference calibration datasets reflect valid operational operating conditions.
- **Synthetic Harness Scope:** Precision, recall, and latency metrics reported in the built-in benchmark come from AerialProof's seeded synthetic FloodNet-style evaluation suite.
