# AerialProof Threat Model (Current Version)

## Scope and security claim

AerialProof provides **tamper-evident evidence integrity** for records signed by the software mission workflow. The verifier checks recorded hashes, Ed25519 signatures and provenance links. Statistical diagnostics have their own scope. Verifying a record against a trusted key binds the record to that key and detects changes since signing. Signer honesty, sensor authenticity and a model's safety require separate evidence.

## Protected assets

- Raw imagery and its captured bytes.
- UAV telemetry and sensor metadata.
- Provenance DAG and custody ledger.
- ML model weights (`.onnx`) and preprocessing specification.
- Dataset samples, contributor identities, and labels.
- Final intelligence and audit report.

## Adversary matrix

| Adversary | Status | Mechanism or gap |
|---|---|---|
| Post-hoc editor with file access | **Partially Defended** | Content hashes, DAG links, Ed25519 signatures, and bundle verification detect edits to signed bundle contents. A local SQLite ledger alone cannot detect tail truncation or a full-chain rewrite without external timestamp anchoring. |
| Insider holding the active Ed25519 signing key | **NOT Defended** | The holder can sign malicious or altered data at ingestion and can create validly signed replacement records. Separately retained trusted checkpoints allow comparison to previously witnessed history. |
| Compromised drone or sensor at capture time | **NOT Defended** | The software mission signs digests of inputs it received. A compromised source can supply fabricated imagery or telemetry for signing. Camera hardware attestation requires independent evidence. |
| Data contributor (label/OOD/near-duplicate poisoner, including Sybil risk on unauthenticated contributor IDs) | **Partially Defended** | Label quality, OOD/shift, near-duplicate, and contributor-risk heuristics can flag suspicious patterns. Contributor IDs are not authenticated identities, so Sybil resistance and adaptive poisoning are not assured. |
| Model supplier: silent weight swap | **Partially Defended** | ONNX digests, model registration, preprocessing binding, and canary comparisons detect a mismatch against the registered baseline. An initially malicious but consistently registered model can pass. |
| Model supplier: stealthy trigger or backdoor | **NOT Defended** | Patch-sensitivity and spectral representation outlier checks are empirical diagnostics. They do not reliably detect adaptive, distributed, or imperceptible triggers and do NOT prove a model benign or backdoor-free. |
| Adaptive adversary who knows active policy thresholds | **Partially Defended** | Deterministic cryptographic integrity checks remain checkable, while heuristic gates expose policy thresholds and may be evaded by an adaptive attacker. No robustness guarantee is made. |

## Explicit non-goals (current version)

- Hardware root-of-trust, including camera TEE or TPM attestation.
- Defeating a malicious signer at ingestion time.
- Reliably detecting diffusion or GAN generative inpainting.
- Formally proving a neural network model benign or backdoor-free.
- Local-only tamper detection against full-ledger rewrite or tail truncation without external anchoring. Retain the witnessed head independently to compare against later histories.

## Diagnostic caveat

Localized patch probing and SVD representation outlier checks are empirical diagnostics. They do NOT prove the absence of backdoors or stealthy triggers. ELA/SRM, OOD, contributor trust, and other statistical checks also depend on the data, thresholds, and assumptions recorded by the active policy.

## Cryptographic interoperability policy

Ed25519 verification uses strict RFC 8032 decoding (`zip215: false` in the browser) and rejects non-canonical scalars and small-order public keys; signatures are domain-separated with `aerialproof/v1/<context>\0` to prevent replay between node types and protocol records. SHA-256 and BLAKE3 are both required for stored dual digests as an algorithm-agility hedge against a break in either hash construction.

## Custody database v2

SQLite WAL supports concurrent reads and durable writes with FULL synchronization. Ed25519 signatures and hash links provide tamper evidence. Each writer takes a BEGIN IMMEDIATE lock with a five-second busy timeout, inserts the sequence primary key, and commits any due checkpoint in the same transaction. The sequence is in 1..2^63−1.

The event hash is SHA-256 over `frame(prev) || frame(payload) || u64be(seq) || frame(ts)`, where frame prefixes its bytes with their unsigned 64-bit big-endian length. The previous hash is 32 binary bytes and genesis is 32 zero bytes. Payload is RFC 8785 UTF-8 for the object with version (integer 2), event_id, node_hash, node_type and raw_node_json (the canonical signed node as a JSON string). The timestamp is ASCII UTC with six fractional digits and a trailing Z. The custody_event signature covers the lowercase ASCII hex event hash with the existing versioned domain prefix.

The database carries SQLite user_version 2. Preserve pre-v2 databases and their original verifier for historical audits. Start a new database to record new events. Re-signing old rows would create a new history.

## Bundle v2 and timestamps

The signed manifest requires schema_version 2.0. Its entries cover every decompressed payload, including the embedded public key and optional anchor. Only manifest.json and bundle.sig are exempt. Legacy bundles lack this inventory and must be audited with their original verifier or re-exported from trusted inputs. The browser uses the embedded key for self-consistency. Independent identity verification requires a separately trusted key.

The archive profile permits only the specified ASCII names and stored or raw DEFLATE records. Limits are 50 members, 25 MiB per member, 50 MiB total, 100:1 expansion, and 64 KiB central directory. Local headers must match the directory. Encryption, descriptors, ZIP64, extra fields, archive comments, links and path aliases are unsupported.

The optional anchors/sth_anchor.json holds a base64 DER TimeStampResp and SHA-256 imprint of the UTF-8 JCS encoding of the complete latest custody SignedTreeHead (including signature), or the final DAG head for a bundle without custody history. Supply the response via the exporter's timestamp_response callback. Verification uses local OpenSSL ts and cms commands. The native verifier checks granted status, SHA-256 imprint, CMS signature and, with an explicit CA PEM, the TSA purpose and strict X.509 path at generation time and current time. The supported trusted-verification profile uses whole-second GMT generation times. Revocation and historical trust-list changes are outside this policy. The browser checks the signed inventory and reports timestamp presence without authenticating the TSA. Retain the verified timestamp and head separately to detect replacement of local evidence.

## Image provenance

### Signed mission ingestion

The runner reads each selected JPEG once and computes SHA-256 and BLAKE3 over its exact file bytes before any decoding, crop, resize or JPEG re-encoding. The original bytes supplied to the decoder and any untouched mission frame come from that same in-memory read. The earliest signed source record is a root `RawArtifact` by `mission-ingest` with the input filename, size and both hashes. The runner signs that record **later**, after view preparation, model fitting and configured fixture edits, then appends it to SQLite before signing and appending the frame records. The custody append creates a separate signed event over the canonical node and commits it to SQLite. The event time and source node time are local software times at append and signing. A run that fails during preparation produces no signed receipt for the earlier reads. [Mission runner](../engine/attacks/pipeline.py) · [Ledger append](../engine/provenance/ledger.py)

A frame `RawArtifact` hashes the exact JPEG bytes used for frame forensics and carries signed parent hashes to its source records. An untouched frame has the same file digests as its source. A derived road crop has its own JPEG digests and a parent link to the original. A real-image splice has a second parent for the donor. The model registration separately records the source SHA-256 and derived pixel/tensor digests for training inputs. The frame-level `PreprocessTransform` currently repeats the frame digest in its output field, so that field cannot be used to validate the actual inference tensor. [Offline source-binding regression](../tests/test_attacks_benchmark.py)

The exporter signs an inventory covering the nodes, Merkle proofs and tree-head payload. The bundle retains signed digests and source links. To establish that a particular external JPEG matches the recorded source, independently hash that file and compare it with the verified record. The archive does not contain the source JPEGs or a signed receipt from the instant of reading. The mission key can attest to the bytes the software recorded, including any alterations made before receipt. The authenticity of the camera, capture time and physical scene still require independent evidence. Sample telemetry and the timestamps carried by its frames are simulated. [Bundle exporter](../engine/crypto/bundle.py)

The offline regression compares the signed source record for `urban_01_ontario_interchange.jpg` against independently computed digests. It replaces a disposable copy of that file during decoding, checks the untouched frame against the originally read bytes, and verifies the derived road crop's digest and parent link in the exported bundle and custody ledger. [Regression test](../tests/test_attacks_benchmark.py)

```sh
.venv/bin/python -m pytest -q tests/test_attacks_benchmark.py::test_mission_binds_exact_source_bytes_and_links_the_derived_road_crop
.venv/bin/python -B -m scripts.check_release_artifacts
```

### Standalone file inspection

The browser-native engine reads the selected file and parses its container before hashing the original bytes with SHA-256 and BLAKE3. It then decodes, sizes previews and re-encodes for ELA. For Pyodide, the front end computes BLAKE3 over the selected bytes before handing them to the worker. The worker decodes and analyzes the image and computes SHA-256 over the same raw bytes while building its result. The FastAPI upload route reads the multipart file into a bounded buffer, decodes and analyzes it, then computes SHA-256 over that buffer for the response. These displayed digests identify the bytes analyzed. The inspection paths create no AerialProof signature, DAG node, custody event or bundle. [Browser engine](../web/src/lib/browserForensics.ts) · [Pyodide worker](../web/src/workers/pyodideWorker.ts) · [API upload route](../api/app.py)

### Embedded credentials

JPEG marker inspection covers APP11 JPEG XT JUMBF before the first image scan. A matching indicator may contain unrelated metadata. With an optional compatible c2pa-python reader and AERIALPROOF_C2PA_CA pointing to a local PEM, the adapter requires an embedded active manifest and the SDK's Trusted state under its configured certificate policy. Remote manifest and OCSP fetching are disabled. An absent credential adds context to the provenance axis without a penalty. The adapter tests use a reader double and do not certify any real camera credential.
