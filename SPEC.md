# AerialProof Technical Specification

**Tamper-Evident Evidence Integrity & Cryptographic Provenance Workbench for Drone-Based Intelligence Imagery**

Baseline Specification (`0.1.0`, Milestone 1) · See [README.md](README.md) for current usage and [docs/STATUS.md](docs/STATUS.md) for current implementation and verification status.

> **Document Scope:** This file preserves the original **Milestone 1** technical reference.
> - **Section 4** defines the original Milestone 1 cryptographic core (dual SHA-256/BLAKE3 digests, RFC 8785 JCS, Ed25519 key formatting and SPKI `key_id`, RFC 6962 Merkle proofs, DAG rules, `.aproof` v1 layout, and SQLite v1 custody chaining).
> - **Sections 1–3** preserve the original multi-milestone architecture and threat-model roadmap (including forward-looking concepts such as PRNU/CFA and solar shadow geometry that are not implemented detectors, and early policy labels superseded by `VERIFIED_FOR_REVIEW`, `MANUAL_REVIEW_REQUIRED`, and `INSUFFICIENT_EVIDENCE`).
> - Subsequent hardening and shipped protocols — including `aerialproof/v1/<context>\0` signature domain separation, `key_manifest.json`, `.aproof` v2 manifest inventories and ZIP bounds, `custody_events` v2 framing, optional RFC 3161 TSA anchors, `TrainingCorpusInventory` corpus provenance, and current capability gaps — are documented in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md), [docs/STATUS.md](docs/STATUS.md), and [README.md](README.md).

---

## 1. Architectural Overview & Invariants

AerialProof establishes a verifiable, tamper-evident chain of custody from raw UAV sensor capture through forensic inspection, dataset/model verification, AI inference, human-in-the-loop review, and final intelligence reporting. Every artifact, transformation, model weight, inference output, and analyst decision is content-addressed and bound by Ed25519 digital signatures, RFC 8785 JSON Canonicalization (JCS), RFC 6962 domain-separated Merkle commitments, and an append-only hash-chained custody ledger.

### Non-Negotiable Architectural Invariants

1. **Tamper-Evident Evidence Integrity Engine Isolation:** `engine/` is 100% pure Python with zero web-framework dependencies (no FastAPI, Starlette, Flask, or HTTP server code). All verification can execute completely offline.
2. **Strict Determinism:** All cryptographic hashing and serialization is byte-for-byte reproducible across platforms and Python runtimes via RFC 8785 JCS and explicit binary encodings.
3. **Strong Static Typing:** Every module uses `from __future__ import annotations` and full type annotations across public APIs and immutable Pydantic v2 schemas.
4. **Fail-Closed Verification:** Malformed signatures, non-finite JSON numbers (`NaN`, `Infinity`, `-Infinity`), missing DAG parents, cyclic lineage, broken ledger chains, and bit-flipped Merkle proofs fail explicitly and pinpoint the exact offending `node_hash`, `proof_index`, or ledger `seq`.

---

## 2. Six-Stage Evidence Integrity Architecture

AerialProof decomposes aerial intelligence assurance into six sequential and auditable stages:

### Stage 1 — Ingestion & Custody (`RawArtifact`, `engine/crypto/`, `engine/provenance/`)
- Raw drone imagery (EO/IR/SAR frames, GeoTIFFs, video keyframes) and flight telemetry (KLV/EXIF/MAVLink logs) are ingested into an immutable content-addressed store.
- Dual cryptographic digests (`SHA-256` and `BLAKE3`) are streamed over chunked payloads (`64 KiB` chunks) to establish algorithm agility and collision resilience.
- The capture/ingest operator signs a `RawArtifact` node and appends it immediately to the SQLite WAL hash-chained custody ledger (`custody_events`).

### Stage 2 — Image Forensics & Kinematics (`ForensicAudit`, `PreprocessTransform`, `engine/forensics/` — Milestone 2)
- Computes empirical checks including EXIF/XMP/KLV structural consistency, Error Level Analysis (ELA), PRNU / CFA noise-residual coherence, splice residuals, solar azimuth/elevation shadow geometry validation, and flight kinematic continuity (GPS velocity, altitude, pitch/roll/yaw plausibility). These checks do not reliably detect generative inpainting.
- All forensic findings are recorded in an immutable signed `ForensicAudit` node referencing the `RawArtifact`.
- Subsequent deterministic image operations (ortho-rectification, tiling, bit-depth normalization, color calibration) are captured as signed `PreprocessTransform` nodes with exact parameter and output hashes.

### Stage 3 — Dataset, OOD & Label Auditing (`engine/dataset/` — Milestone 3)
- Audits training, calibration, and evaluation corpora for label noise, inter-annotator disagreement, class imbalance, geospatial train/test leakage, and covariate / out-of-distribution (OOD) shift against incoming mission telemetry.
- Links verified dataset manifests and distribution baselines cryptographically to downstream model evaluation records.

### Stage 4 — ONNX Model Verification & Stress-Testing (`ModelRegistration`, `ModelAudit`, `InferenceRecord`, `engine/model_audit/` — Milestone 4)
- Registers serialized ONNX model weights, architecture manifests, and training corpus provenance as signed `ModelRegistration` nodes.
- Performs static ONNX graph verification, deterministic output parity checks, adversarial perturbation robustness evaluation, and OOD calibration stress-testing, recording outcomes in signed `ModelAudit` nodes.
- Binds every automated target detection or segmentation run to both its `PreprocessTransform` input lineage and its `ModelRegistration` / `ModelAudit` lineage via `InferenceRecord` nodes.

### Stage 5 — Cryptographic Provenance DAG & `.aproof` Bundles (`engine/provenance/`, `engine/crypto/bundle.py`, `cli/verify.py`)
- Assembles all signed nodes (`RawArtifact` through `HumanReview` and `FinalReport`) into a cycle-free content-addressed Directed Acyclic Graph (DAG).
- Commits the topologically ordered DAG leaves into an RFC 6962 domain-separated SHA-256 Merkle Tree.
- Exports a self-contained portable `.aproof` ZIP archive containing the signed manifest, DAG nodes, Merkle inclusion proofs, and public key material for air-gapped verification using `aerialproof-verify`.

### Stage 6 — 5-Axis Evidence Confidence Map & Policy Engine (`engine/policy/`, `engine/attacks/`, `api/` — Milestone 5 & 6)
- Computes a structured **5-Axis Evidence Confidence Map** across:
  1. Cryptographic Chain Integrity
  2. Sensor & Pixel Forensics
  3. Kinematic & Geospatial Plausibility
  4. Model Calibration & OOD Alignment
  5. Human-in-the-Loop Corroboration
- Applies deterministic tamper-evident evidence integrity policy rules (`VERIFIED` / `REVIEW_REQUIRED` / `REJECTED`) and provides an adversarial **Tamper Lab** (`engine/attacks/`) to continuously stress-test detection across all threat vectors.

---

## 3. Threat Model (8-Vector Matrix)

| # | Attack Vector | Target Layer | Detection Mechanism |
|---|---------------|--------------|---------------------|
| 1 | **Post-capture pixel alteration** | Ingestion & Image Forensics | Signed artifact digest detects later byte changes; PRNU, ELA, and frequency-domain residual scores are empirical diagnostics and do not reliably detect generative inpainting. |
| 2 | **Telemetry, GPS, or timestamp spoofing (EXIF/KLV tampering)** | Kinematics & Custody | Discrepancy between signed custody timestamps, solar elevation/azimuth shadow geometry, and IMU/GPS kinematic trajectory limits. |
| 3 | **Silent preprocessing alteration (context cropping, contrast stretch, resize)** | Preprocessing Lineage | Unrecorded transform parameters fail `PreprocessTransform` content-hash verification or sever parent hash continuity in the Provenance DAG. |
| 4 | **Silent AI model swap** | Model Verification | `InferenceRecord` references a `ModelRegistration` hash or unverified `ModelAudit` absent from the signed DAG or failing ONNX weight digest validation. |
| 5 | **Covariate drift, OOD blind spots, or adversarial camouflage patches** | Dataset & Model Audit | OOD distance / calibration thresholds and synthetic perturbation stress tests gated in `ModelAudit` and penalized on the Policy Confidence Map. |
| 6 | **Provenance node payload mutation or actor impersonation** | Provenance DAG | Independent RFC 8785 JCS re-canonicalization recomputes `node_hash`, rejecting payload mutations and forged Ed25519 signatures via `key_id` lookup. |
| 7 | **Custody ledger history rewriting (row deletion, reordering, or SQL mutation)** | Custody Ledger (SQLite WAL) | Walking `custody_events` from genesis (`0x00...00`) detects `prev_entry_hash` breaks, recomputed `entry_hash` mismatches, and invalid Ed25519 row signatures at exact `seq`. |
| 8 | **Archive tampering, Merkle proof forgery, or cyclic lineage injection** | `.aproof` Bundle & Offline CLI | `verify_bundle()` checks bundle Ed25519 signature, verifies DAG acyclicity and parent references, and validates every RFC 6962 `0x00`/`0x01` Merkle inclusion proof against the signed root. |

---

## 4. Milestone 1 Cryptographic Specification

### 4.1 Dual Cryptographic Hashing (`engine/crypto/hashing.py`)
- Every binary artifact or byte stream produces an immutable `DualDigest(sha256, blake3)`:
  - `sha256`: lowercase 64-character hex digest of `hashlib.sha256(data)`.
  - `blake3`: lowercase 64-character hex digest of `blake3.blake3(data)`.
- Streaming file hashing (`hash_file(path, chunk_size=65536)`) feeds identical byte chunks simultaneously into both hashers in `O(1)` memory.

### 4.2 RFC 8785 JSON Canonicalization Scheme (`engine/crypto/jcs.py`)
- Function `canonicalize(obj: Any) -> bytes` produces canonical UTF-8 JSON bytes compliant with **RFC 8785**:
  - **Key Ordering:** JSON object keys are sorted strictly by **UTF-16 code units** (`key.encode("utf-16-be")`), matching ECMAScript lexicographical ordering even for supplementary Unicode plane code points (`U+10000+`).
  - **Whitespace:** Zero insignificant whitespace (`:` and `,` separators without spaces or newlines).
  - **Numbers:** ECMAScript / ES2015 compliant number representation (`-0.0` normalized to `0`).
  - **Non-Finite Rejection:** `NaN`, `Infinity`, and `-Infinity` (anywhere in nested structures) raise `ValueError`. Non-string object keys are also rejected with `ValueError`.

### 4.3 Ed25519 Digital Signatures & Key Fingerprints (`engine/crypto/signing.py`)
- Asymmetric signature primitive: **Ed25519** (RFC 8032) backed by `cryptography.hazmat.primitives.asymmetric.ed25519`.
- **Key Serialization:**
  - Private keys: unencrypted PKCS#8 PEM (`Encoding.PEM`, `PrivateFormat.PKCS8`, `NoEncryption()`).
  - Public keys: SubjectPublicKeyInfo PEM (`Encoding.PEM`, `PublicFormat.SubjectPublicKeyInfo`).
- **Key Identifier (`key_id`):** Lowercase 64-character `SHA-256` hex digest of the public key's SubjectPublicKeyInfo DER bytes (`public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)`).
- **Signature Encoding:** Lowercase 128-character hexadecimal encoding of the raw 64-byte Ed25519 signature.
- **Exception-Safe Verification:** `verify_signature(public_key, data, signature) -> bool` returns `False` on any malformed hex string, wrong signature length, invalid UTF-8/bytes, or cryptographic `InvalidSignature` error; it never raises on untrusted signature inputs.

### 4.4 RFC 6962 Domain-Separated Merkle Tree (`engine/crypto/merkle.py`)
- Hash function: `SHA-256` with explicit 1-byte domain prefixes to prevent second-preimage ambiguity between leaves and internal nodes:
  - **Leaf Hash:** $\text{MTH}(\{d_0\}) = \text{SHA-256}(\texttt{0x00} \parallel d_0)$
  - **Internal Node Hash:** $\text{MTH}(D[0:n]) = \text{SHA-256}(\texttt{0x01} \parallel \text{MTH}(D[0:k]) \parallel \text{MTH}(D[k:n]))$, where $k$ is the largest power of two strictly less than $n$ ($k = 2^{\lfloor \log_2(n - 1) \rfloor}$ for $n > 1$).
- **Edge Cases:**
  - $n = 1$: root equals the single leaf hash $\text{SHA-256}(\texttt{0x00} \parallel d_0)$ with an empty sibling list (`steps=[]`).
  - Odd or non-power-of-two $n > 1$: recursively split at $k$ without duplicating leaves, eliminating duplicate-leaf malleability.
  - Empty input ($n = 0$): explicitly rejected (`ValueError`) to prevent ambiguous empty-tree commitments.
- **Stateless Inclusion Proofs (`MerkleProof`):** Stores `leaf_index`, `tree_size`, and ordered `steps` (`sibling_hash: str`, `is_left_sibling: bool`). `verify_proof(leaf_bytes, proof, expected_root)` re-derives the leaf hash (`0x00`), folds each step (`0x01`) from bottom to root, and compares via constant-time `hmac.compare_digest`.

### 4.5 Provenance DAG & Content-Addressed Nodes (`engine/provenance/`)
- Supported node types (`NodeType`):
  1. `RawArtifact`
  2. `ForensicAudit`
  3. `PreprocessTransform`
  4. `ModelRegistration`
  5. `ModelAudit`
  6. `InferenceRecord`
  7. `HumanReview`
  8. `FinalReport`
- **Immutable `ProvenanceNode`:**
  - Canonical body fields: `{ "node_type", "parent_hashes", "payload", "timestamp_utc", "actor_id", "key_id" }`.
  - `node_hash = SHA-256(canonicalize(canonical_body)).hexdigest()`
  - `signature = sign_bytes(private_key, node_hash.encode("utf-8"))`
- **DAG Rules (`ProvenanceDAG`):**
  - Rejects duplicate conflicting `node_hash`, missing parents (unless root types `RawArtifact` / `ModelRegistration` with `parent_hashes == []`), self-references, and any topological cycle.
  - Provides deterministic topological lineage tracing (`trace_lineage(node_hash)`) and exhaustive graph verification (`verify_all(public_keys)`).

### 4.6 Portable `.aproof` Archive Specification (`engine/crypto/bundle.py`)
An `.aproof` file is a deterministic ZIP archive (normalized timestamps and sorted entries) containing exactly five JSON/PEM artifacts at the archive root:
1. `manifest.json`: Bundle schema version, `bundle_id`, `created_at_utc`, `merkle_root`, `node_count`, `node_hashes` (in canonical tree leaf order), and `signer_key_id`.
2. `dag_nodes.json`: Ordered array of serialized `ProvenanceNode` records (ordered matching `merkle_proofs.json` and `manifest.json`).
3. `merkle_proofs.json`: Ordered array of `MerkleProof` records corresponding 1-to-1 with `dag_nodes.json` (where each leaf payload is `canonicalize(node.model_dump(mode="json"))`).
4. `public_key.pem`: Primary bundle/trusted actor Ed25519 public key in SubjectPublicKeyInfo PEM format (plus optional `actor_keys.json` mapping `key_id -> PEM` inside `manifest.json` or separate trusted key lookup when multi-actor nodes are present; `public_key.pem` holds the bundle signer public key).
5. `bundle.sig`: Hex-encoded Ed25519 signature over `canonicalize(manifest_payload)`.

`verify_bundle(bundle_path, trusted_pubkey_path=None)` independently checks:
1. Archive integrity and required member presence.
2. Bundle signer key binding (if `trusted_pubkey_path` is provided, rejects mismatched `public_key.pem` or forged `bundle.sig`).
3. `bundle.sig` Ed25519 validity over canonical `manifest.json`.
4. Every node's JCS re-canonicalization (`node_hash` match) and Ed25519 `signature` match.
5. Full `ProvenanceDAG` acyclicity and parent referential integrity.
6. Every `MerkleProof` inclusion verification against the signed `merkle_root` in `manifest.json`.

### 4.7 SQLite WAL Append-Only Custody Ledger (`engine/provenance/ledger.py`)
- SQLite configured on open with:
  - `PRAGMA journal_mode=WAL;`
  - `PRAGMA foreign_keys=ON;`
  - `PRAGMA synchronous=FULL;`
- Table `custody_events`:
  - `seq INTEGER PRIMARY KEY AUTOINCREMENT`
  - `event_id TEXT UNIQUE NOT NULL`
  - `node_hash TEXT NOT NULL`
  - `node_type TEXT NOT NULL`
  - `prev_entry_hash TEXT NOT NULL`
  - `entry_hash TEXT NOT NULL`
  - `signature TEXT NOT NULL`
  - `timestamp_utc TEXT NOT NULL`
  - `raw_node_json TEXT NOT NULL`
- **Hash Chaining:**
  - Genesis row (`seq = 1`) uses `prev_entry_hash = "0" * 64`.
  - Subsequent rows use `prev_entry_hash = previous_row.entry_hash`.
  - `entry_hash = SHA-256(canonicalize({"seq": seq, "event_id": event_id, "node_hash": node_hash, "node_type": node_type, "prev_entry_hash": prev_entry_hash, "timestamp_utc": timestamp_utc, "raw_node_json": raw_node_json})).hexdigest()`
  - `signature = sign_bytes(signing_key, entry_hash.encode("utf-8"))`
- `verify_chain(public_key)` scans `ORDER BY seq ASC`, checking contiguous/linked `prev_entry_hash`, recomputed `entry_hash`, Ed25519 `signature`, and `raw_node_json` `node_hash` integrity, pinpointing the exact failing `seq` on any deletion, alteration, or reordering.
