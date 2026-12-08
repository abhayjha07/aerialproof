# AerialProof Threat Model (Current Version)

## Scope and security claim

AerialProof provides **tamper-evident evidence integrity** for software artifacts after ingestion. It detects changes that conflict with recorded content hashes, Ed25519 signatures, provenance links, or configured statistical checks. It does not establish that evidence was truthful at capture time or that a model is safe. Signatures prove possession of a signing key and integrity since signing; they do not prove signer honesty or sensor authenticity.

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
| Insider holding the active Ed25519 signing key | **NOT Defended** | The holder can sign malicious or altered data at ingestion and can create validly signed replacement records. Key lifecycle controls and external anchoring are outside current scope. |
| Compromised drone or sensor at capture time | **NOT Defended** | Signatures begin at software ingestion. There is no camera TEE/TPM or hardware root-of-trust attestation; fabricated telemetry or imagery can be signed as received. |
| Data contributor (label/OOD/near-duplicate poisoner, including Sybil risk on unauthenticated contributor IDs) | **Partially Defended** | Label quality, OOD/shift, near-duplicate, and contributor-risk heuristics can flag suspicious patterns. Contributor IDs are not authenticated identities, so Sybil resistance and adaptive poisoning are not assured. |
| Model supplier: silent weight swap | **Partially Defended** | ONNX digests, model registration, preprocessing binding, and canary comparisons detect a mismatch against the registered baseline. An initially malicious but consistently registered model can pass. |
| Model supplier: stealthy trigger or backdoor | **NOT Defended** | Patch-sensitivity and spectral representation outlier checks are empirical diagnostics. They do not reliably detect adaptive, distributed, or imperceptible triggers and do NOT prove a model benign or backdoor-free. |
| Adaptive adversary who knows active policy thresholds | **Partially Defended** | Deterministic cryptographic integrity checks remain checkable, while heuristic gates expose policy thresholds and may be evaded by an adaptive attacker. No robustness guarantee is made. |

## Explicit non-goals (current version)

- Hardware root-of-trust, including camera TEE or TPM attestation.
- Defeating a malicious signer at ingestion time.
- Reliably detecting diffusion or GAN generative inpainting.
- Formally proving a neural network model benign or backdoor-free.
- Local-only tamper detection against full-ledger rewrite or tail truncation without external anchoring. External timestamp anchoring is a Phase 1 roadmap item.

## Diagnostic caveat

Localized patch probing and SVD representation outlier checks are empirical diagnostics. They do NOT prove the absence of backdoors or stealthy triggers. ELA/SRM, OOD, contributor trust, and other statistical checks also depend on the data, thresholds, and assumptions recorded by the active policy.

## Cryptographic interoperability policy

Ed25519 verification uses strict RFC 8032 decoding (`zip215: false` in the browser) and rejects non-canonical scalars and small-order public keys; signatures are domain-separated with `aerialproof/v1/<context>\0` to prevent replay between node types and protocol records. SHA-256 and BLAKE3 are both required for stored dual digests as an algorithm-agility hedge against a break in either hash construction.
