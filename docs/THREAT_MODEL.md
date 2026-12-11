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

The optional anchors/sth_anchor.json holds a base64 DER TimeStampResp and SHA-256 imprint of the UTF-8 JCS encoding of the complete latest custody SignedTreeHead (including signature), or the final DAG head for a bundle without custody history. Supply the response via the exporter's timestamp_response callback. Verification uses local OpenSSL ts and cms commands. The native verifier checks granted status, SHA-256 imprint, CMS signature and, with an explicit CA PEM, the TSA purpose and strict X.509 path at generation time and current time. The supported trusted-verification profile uses whole-second GMT generation times. The timestamp verifier excludes X.509 certificate revocation and historical CA trust-list tracking. The browser checks the signed inventory and reports timestamp presence without authenticating the TSA. Retain the verified timestamp and head separately to detect replacement of local evidence.

## Offline signer lifecycle policy

The bundle's signed `KeyManifest` binds each authorized public key to validity windows and status. Its existing checks evaluate recorded signing times for the manifest, DAG nodes, and signed tree heads. `successor_key_id` is signed metadata and does not establish trust in the successor. The manifest authority comes from the bundle signer, with an independent PEM pin when supplied. [KeyManifest checks](../engine/crypto/key_manifest.py)

The relying verifier or their security operator maintains a separate UTF-8 JSON policy, distributes it through a trusted channel, and supplies it with `--trust-policy`. Keep that file current and protect it against unauthorized changes and rollback. The verifier reads the supplied file on each invocation and never adopts a bundle-supplied policy. The file is limited to 64 KiB, with at most 256 unique canonical `sha256:<64 lowercase hex digits>` fingerprints in each list. Both lists are required. An empty allowlist accepts no signer. Overlap across the lists is allowed and revocation takes precedence.

```json
{
  "schema_version": 1,
  "accepted_fingerprints": ["sha256:1111111111111111111111111111111111111111111111111111111111111111"],
  "revoked_fingerprints": []
}
```

Use independently authenticated fingerprints in place of the example. During rotation, add the authenticated replacement fingerprint to the allowlist. Revoke the old fingerprint to reject its bundles. The allowlist applies to the bundle signer. Authenticated `KeyManifest` delegations still authorize node signers, and a revoked key used to sign either the bundle or any node causes rejection. An unused manifest entry does not count as a signature. When a PEM is also supplied, it is an additional required pin on the bundle signer.

External revocation is unconditional in version 1. Neither the claimed signing time nor an independently verified RFC 3161 token can create a historical exception. The accepted/revoked decision is a check against the operator's current file. There is no network lookup, distribution service, expiry or freshness guarantee. Browser verification and the upload API do not apply this external policy. [Policy parser](../engine/crypto/trust_policy.py) · [Bundle verifier](../engine/crypto/bundle.py)

With an external policy, a cryptographically valid bundle can report `UNTRUSTED` with passing integrity checks and a distinct trust failure. Malformed policies fail closed as `INVALID` before inspecting the archive. Omitting the policy preserves the existing embedded-key and PEM-pin behavior and leaves older bundle formats subject to the same compatibility rules. [Rotation regression](../tests/test_cli.py) · [Timestamp regression](../tests/test_anchoring.py)

```sh
.venv/bin/aerialproof-verify evidence.aproof --trust-policy /trusted/signer-policy.json --json
.venv/bin/aerialproof verify evidence.aproof --trust-policy /trusted/signer-policy.json --pubkey /trusted/signer.pem
.venv/bin/python -m pytest -q tests/test_cli.py::test_cli_trust_policy_rotates_signers_without_changing_signature_verdict
```

## Image provenance

### Signed mission ingestion

The runner reads each selected JPEG once and computes SHA-256 and BLAKE3 over the exact file bytes. It signs a root `RawArtifact` receipt as `mission-ingest`, then commits a separate signed custody event over that node to SQLite. The signed artifact identifier binds the mission ID and SHA-256, and the payload binds the filename, byte count and both digests. Unique byte contents are receipted before decoding, making views or fitting the model. Exact duplicate files share the first receipt for their contents. The decoder and any untouched mission frame use the same in-memory bytes. [Mission runner](../engine/attacks/pipeline.py) · [Ledger append](../engine/provenance/ledger.py)

A frame `RawArtifact` hashes the exact JPEG bytes used for frame forensics and carries signed parent hashes to its source records. An untouched frame has the same file digests as its source. A derived road crop has its own JPEG digests and a parent link to the original. A real-image splice has a second parent for the donor. The model registration separately records the source SHA-256 and derived pixel/tensor digests for training inputs. [Offline source-binding regression](../tests/test_attacks_benchmark.py)

With a trusted mission key, the receipt establishes which bytes the software recorded as received. To match an external JPEG, independently hash it and compare with the verified receipt. The source and custody event timestamps are readings of the app host's clock. An independently verified RFC 3161 token over a tree head can establish that the head existed by the TSA's stated time. Receipt creation does not contact a TSA. Camera origin, capture time and scene authenticity still require independent evidence. The archive carries the hashes and links. Keep the original JPEG separately. Sample telemetry and its frame timestamps are simulated. [Bundle exporter](../engine/crypto/bundle.py) · [Timestamp verification](../engine/crypto/anchoring.py)

### Interrupted missions

The workspace publishes `mission.aproof` by atomic rename only after processing and report assembly finish. The runner uses a private staging directory and removes it on normal exception unwinding. An abrupt process stop can leave staging files. Treat the workspace as incomplete if it lacks the published file, even if its ledger contains a signed `FinalReport`. The runner preserves the public key and already committed receipts. Use a new mission ID or fresh workspace to retry. With persistent storage, the local mission store retains failed real-image custody files for operator recovery and leaves the run out of its completed missions list. The operator manages these incomplete workspaces separately. Temporary benchmark and snapshot export workspaces are discarded with their owning command.

Verify any retained ledger offline with a trusted key and inspect its committed source receipts. Ledger verification establishes integrity of the rows present. It does not establish that every intended input was received or that the mission finished.

The offline regressions check the SQLite receipts before the first decode and model fit, verify the original and road crop in the bundle, and interrupt fitting and policy evaluation to test the separation between receipt and completion. [Regression tests](../tests/test_attacks_benchmark.py)

```sh
.venv/bin/aerialproof ledger verify /path/to/custody.db --pubkey /path/to/trusted-public-key.pem
.venv/bin/python -m pytest -q tests/test_attacks_benchmark.py -k 'mission_binds or failed_real_mission'
.venv/bin/python -B -m scripts.check_release_artifacts
```

### Mission inference input binding

The mission runner preprocesses its RGB views once, builds the named feed, hashes that feed and passes the same arrays to `onnxruntime.InferenceSession.run`. It signs the `PreprocessTransform` alongside each sample's inference record after the call. The transform records the preprocessing settings, the SHA-256 and BLAKE3 of the sample's immediate resized uint8 RGB row (`input_digest`), and the dual digest of the entire runtime feed (`output_digest`). The signed `tensor_binding.batch_index` is the sample's zero-based row in that feed. The `InferenceRecord` links to the preprocessing record and the registered ONNX model through the existing DAG. The frame and source links associate the sample with its evidence. In some fixtures, forensics examines an injected or re-encoded JPEG while inference consumes the separate mission RGB view. Re-decoding that JPEG alone may yield a different tensor. [Mission runner](../engine/attacks/pipeline.py) · [Runtime-boundary regression](../tests/test_attacks_benchmark.py)

The `aerialproof.onnx-feed/v1` digest preimage is the unsigned 64-bit big-endian header length, followed by the UTF-8 RFC 8785 canonical JSON of `tensor_binding.encoding`, then the contiguous bytes of each input in header order. The header contains `version`, `memory_order` (`C`, last axis contiguous) and the `inputs` array sorted by name in Unicode code-point order. Each input records its exact name, NumPy fixed-width numeric dtype name, full shape including batch dimension, storage byte order (`little`, `big`, or `not_applicable` for one-byte types), and semantic layout such as `NCHW`. The byte length of each input follows from shape and dtype. Bytes are used in their supplied order without endian conversion. This version covers C-contiguous boolean, integer and floating-point arrays with one-, two-, four- or eight-byte elements as applicable. [Encoding implementation](../engine/provenance/tensor_binding.py) · [Encoding tests](../tests/test_tensor_binding.py)

Bundle verification authenticates the signed declaration and its lineage. To independently check the digest, supply the exact named feed arrays or reproduce all batch rows in the recorded order with bit-identical preprocessing. Run `hash_inference_feed(feed, layouts=layouts)` and compare both its encoding and dual digest against the signed record. The archive carries no tensor bytes. The binding covers the Python-to-ONNX Runtime call for mission predictions. It gives no independent proof of execution inside a runtime or accelerator, and it does not cover separate canary, calibration or audit calls. Older mission records without `tensor_binding` retain signature verification in bundle v2 and provide no runtime tensor binding. [Bundle verification](../engine/crypto/bundle.py)

### Standalone file inspection

The browser-native engine reads the selected file and parses its container before hashing the original bytes with SHA-256 and BLAKE3. It then decodes, sizes previews and re-encodes for ELA. For Pyodide, the front end computes BLAKE3 over the selected bytes before handing them to the worker. The worker decodes and analyzes the image and computes SHA-256 over the same raw bytes while building its result. The FastAPI upload route reads the multipart file into a bounded buffer, decodes and analyzes it, then computes SHA-256 over that buffer for the response. These displayed digests identify the bytes analyzed. The inspection paths create no AerialProof signature, DAG node, custody event or bundle. [Browser engine](../web/src/lib/browserForensics.ts) · [Pyodide worker](../web/src/workers/pyodideWorker.ts) · [API upload route](../api/app.py)

### Embedded credentials

JPEG marker inspection covers APP11 JPEG XT JUMBF before the first image scan. A matching indicator may contain unrelated metadata. With an optional compatible c2pa-python reader and AERIALPROOF_C2PA_CA pointing to a local PEM, the adapter requires an embedded active manifest and the SDK's Trusted state under its configured certificate policy. Remote manifest and OCSP fetching are disabled. An absent credential adds context to the provenance axis without a penalty. The adapter tests use a reader double and do not certify any real camera credential.
