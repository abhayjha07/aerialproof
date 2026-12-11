from __future__ import annotations

import hmac
import hashlib
import json
import math
import re
import stat
import struct
from collections.abc import Callable
import uuid
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.anchoring import (
    ANCHOR_ABSENT,
    ANCHOR_INVALID,
    ANCHOR_NOT_CHECKED,
    ANCHOR_PATH,
    UNTRUSTED,
    encode_anchor,
    verify_anchor,
)
from engine.crypto.hashing import DualDigest, hash_bytes
from engine.crypto.jcs import canonicalize
from engine.crypto.jcs import strict_json_loads
from engine.crypto.key_manifest import KeyManifest, create_key_manifest, manifest_json_bytes, verify_key_manifest
from engine.crypto.merkle import MerkleProof, MerkleTree, SignedTreeHead, sign_tree_head, verify_consistency_proof, verify_proof, verify_tree_head
from engine.crypto.signing import (
    compute_key_id,
    format_key_fingerprint,
    load_public_key_pem,
    public_key_to_pem,
    sign_bytes,
    verify_signature,
)
from engine.crypto.trust_policy import SignerTrustPolicy, load_signer_trust_policy
from engine.provenance.dag import ProvenanceDAG
from engine.provenance.models import ProvenanceNode

REQUIRED_ARCHIVE_MEMBERS: tuple[str, ...] = (
    "bundle.sig",
    "dag_nodes.json",
    "manifest.json",
    "merkle_proofs.json",
    "public_key.pem",
    "key_manifest.json",
    "signed_tree_heads.json",
)

_DETERMINISTIC_ZIP_TIME: tuple[int, int, int, int, int, int] = (2026, 1, 1, 0, 0, 0)
MAX_ARCHIVE_ENTRIES = 50
MAX_ARCHIVE_ENTRY_BYTES = 25 * 1024 * 1024
MAX_ARCHIVE_TOTAL_BYTES = 50 * 1024 * 1024
MAX_ARCHIVE_COMPRESSION_RATIO = 100.0


def _zip_safety_failure(zf: zipfile.ZipFile) -> str | None:
    """Return a deterministic safety rejection before any archive member is decompressed."""
    infos = zf.infolist()
    if len(infos) > MAX_ARCHIVE_ENTRIES:
        return f"Unsafe archive: entry count {len(infos)} exceeds limit {MAX_ARCHIVE_ENTRIES}"
    names: set[str] = set()
    total = 0
    for info in infos:
        name = info.filename
        normalized = name.replace("\\", "/")
        parts = normalized.split("/")
        if (
            name != info.orig_filename or normalized != name or normalized.startswith("/")
            or re.match(r"^[A-Za-z]:", normalized) is not None
            or any(part == ".." for part in parts)
        ):
            return f"Unsafe archive: prohibited member path {name!r}"
        if name in names:
            return f"Unsafe archive: duplicate member name {name!r}"
        names.add(name)
        mode = (info.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(mode):
            return f"Unsafe archive: symlink member {name!r}"
        if info.file_size > MAX_ARCHIVE_ENTRY_BYTES:
            return f"Unsafe archive: member {name!r} exceeds {MAX_ARCHIVE_ENTRY_BYTES} bytes"
        total += info.file_size
        if total > MAX_ARCHIVE_TOTAL_BYTES:
            return f"Unsafe archive: uncompressed size exceeds {MAX_ARCHIVE_TOTAL_BYTES} bytes"
        ratio = (info.file_size / info.compress_size) if info.compress_size else (math.inf if info.file_size else 1.0)
        if ratio > MAX_ARCHIVE_COMPRESSION_RATIO:
            return f"Unsafe archive: member {name!r} compression ratio exceeds {MAX_ARCHIVE_COMPRESSION_RATIO}:1"
    extras = names.difference(REQUIRED_ARCHIVE_MEMBERS, {ANCHOR_PATH})
    if extras:
        return f"Unsafe archive: unlisted members are not allowed: {', '.join(sorted(extras))}"
    return None


class PayloadEntry(DualDigest):
    path: str
    size: int = Field(ge=0, strict=True)


def _inventory(files: dict[str, bytes]) -> list[PayloadEntry]:
    return [PayloadEntry(path=name, size=len(files[name]), **hash_bytes(files[name]).model_dump())
            for name in sorted(files.keys() - {"manifest.json", "bundle.sig"})]


def _read_members(zf: zipfile.ZipFile) -> dict[str, bytes]:
    """Check actual local records and cap inflation even if directory sizes are false."""
    source = zf.fp
    files = {}
    total = 0
    offset = 0
    for info in sorted(zf.infolist(), key=lambda entry: entry.header_offset):
        if info.header_offset != offset:
            raise ValueError("Overlapping or unlisted local ZIP data")
        source.seek(offset)
        magic, _, flags, method, _, _, crc, compressed, size, n, extra = struct.unpack(
            "<4s5H3I2H", source.read(30))
        if (magic != b"PK\x03\x04" or flags & ~0x800 or extra or info.extra or
            (flags, method, crc, compressed, size) !=
            (info.flag_bits, info.compress_type, info.CRC, info.compress_size, info.file_size)
            or source.read(n) != info.filename.encode("ascii")):
            raise ValueError("Unsupported or inconsistent local ZIP metadata")
        budget = min(size, MAX_ARCHIVE_ENTRY_BYTES, MAX_ARCHIVE_TOTAL_BYTES - total,
                     int(compressed * MAX_ARCHIVE_COMPRESSION_RATIO))
        data = source.read(compressed)
        if len(data) != compressed:
            raise ValueError("Truncated ZIP payload")
        if method == zipfile.ZIP_DEFLATED:
            decoder = zlib.decompressobj(-15)
            data = decoder.decompress(data, budget + 1)
            if not decoder.eof or decoder.unused_data:
                raise ValueError("Invalid or oversized DEFLATE stream")
        elif method != zipfile.ZIP_STORED:
            raise ValueError("Unsupported ZIP method")
        if len(data) != size or len(data) > budget or zlib.crc32(data) != crc:
            raise ValueError("ZIP size, ratio or CRC mismatch")
        total += len(data)
        files[info.filename] = data
        offset = source.tell()
    if offset != zf.start_dir:
        raise ValueError("Unlisted ZIP data before central directory")
    return files


class BundleManifest(BaseModel):
    """Signed manifest embedded as `manifest.json` inside an `.aproof` archive."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["2.0"]
    entries: list[PayloadEntry]
    bundle_id: str
    created_at_utc: str
    signer_key_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    merkle_root: str
    node_count: int = Field(ge=1)
    node_hashes: list[str]
    actor_keys_pem: dict[str, str] = Field(default_factory=dict)
    key_manifest_sha256: str
    sth_sha256: str


CheckStatus = Literal["pass", "fail", "not_run", "unavailable"]
SignerKeySource = Literal["embedded", "trusted_file", "not_checked", "unavailable"]
SignerTrustStatus = Literal[
    "trusted_key_matched",
    "trusted_key_mismatch",
    "signer_identity_unconfirmed",
    "signature_failed",
    "key_invalid",
    "policy_accepted",
    "policy_not_allowlisted",
    "policy_key_revoked",
    "policy_invalid",
    "not_checked",
    "unavailable",
]


def _resolve_signer_trust(
    *,
    embedded_key_id: str | None,
    trusted_key_id: str | None,
    manifest_signer_id: str | None,
    has_trusted_input: bool,
    bundle_sig_valid: bool,
) -> tuple[str | None, str | None, SignerKeySource, SignerTrustStatus, str]:
    """Compute canonical signer fingerprint, key source, and explicit trust outcome."""
    effective_bundle_id = manifest_signer_id or embedded_key_id
    signer_fp = format_key_fingerprint(effective_bundle_id) if effective_bundle_id else None
    trusted_fp = format_key_fingerprint(trusted_key_id) if trusted_key_id else None

    if has_trusted_input:
        key_source: SignerKeySource = "trusted_file"
        if trusted_key_id is None:
            return signer_fp, None, key_source, "key_invalid", "Failed to load supplied trusted key"
        if (
            (embedded_key_id is not None and not hmac.compare_digest(trusted_key_id, embedded_key_id))
            or (manifest_signer_id is not None and not hmac.compare_digest(manifest_signer_id, trusted_key_id))
        ):
            return signer_fp, trusted_fp, key_source, "trusted_key_mismatch", "Trusted key mismatch"
        if embedded_key_id is None:
            return signer_fp, trusted_fp, key_source, "key_invalid", "Invalid embedded public key"
        if manifest_signer_id is None:
            return signer_fp, trusted_fp, key_source, "not_checked", "Not checked (invalid manifest)"
        if bundle_sig_valid:
            return signer_fp, trusted_fp, key_source, "trusted_key_matched", "Matched supplied trusted key"
        return (
            signer_fp,
            trusted_fp,
            key_source,
            "signature_failed",
            "Signature verification failed (supplied trusted key)",
        )

    key_source = "embedded"
    if embedded_key_id is None:
        return signer_fp, None, key_source, "key_invalid", "Invalid embedded public key"
    if manifest_signer_id is None:
        return signer_fp, None, key_source, "not_checked", "Not checked (invalid manifest)"
    if bundle_sig_valid:
        return (
            signer_fp,
            None,
            key_source,
            "signer_identity_unconfirmed",
            "Signer identity unconfirmed",
        )
    if not hmac.compare_digest(manifest_signer_id, embedded_key_id):
        return (
            signer_fp,
            None,
            key_source,
            "trusted_key_mismatch",
            "Manifest signer_key_id mismatches embedded public key",
        )
    return (
        signer_fp,
        None,
        key_source,
        "signature_failed",
        "Signature verification failed (embedded key)",
    )


def _initial_checks() -> dict[str, CheckStatus]:
    """Return default per-stage check states before verification executes them."""
    return {
        "archive_safety": "not_run",
        "bundle_signature": "not_run",
        "payload_inventory": "not_run",
        "dag_integrity": "not_run",
        "node_hashes": "not_run",
        "node_signatures": "not_run",
        "signed_tree_head": "not_run",
        "merkle_proofs": "not_run",
        "timestamp_anchor": "not_run",
    }


class BundleVerificationFailure(BaseModel):
    """Structured failure entry pinpointing the exact node, proof index, or reason."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    layer: Literal["archive", "signature", "dag", "merkle", "trust"]
    reason: str
    node_hash: str | None = None
    proof_index: int | None = None


class BundleVerificationReport(BaseModel):
    """Offline forensic audit report produced by `verify_bundle()`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["VERIFIED", "TAMPERED", "INVALID", "UNTRUSTED"]
    verified: bool
    bundle_path: str
    anchor_status: str = ANCHOR_NOT_CHECKED
    bundle_id: str | None = None
    signer_key_id: str | None = None
    signer_fingerprint: str | None = None
    trusted_key_fingerprint: str | None = None
    signer_key_source: SignerKeySource | None = None
    signer_trust_status: SignerTrustStatus | None = None
    signer_trust_label: str | None = None
    merkle_root: str | None = None
    node_count: int = 0
    bundle_signature_valid: bool = False
    dag_integrity_valid: bool = False
    merkle_proofs_valid: bool = False
    hashes_verified: int | None = None
    hashes_total: int | None = None
    signatures_verified: int | None = None
    signatures_total: int | None = None
    merkle_proofs_verified: int | None = None
    merkle_proofs_total: int | None = None
    checks: dict[str, CheckStatus] = Field(default_factory=dict)
    failed_node_hashes: list[str] = Field(default_factory=list)
    failed_proof_indices: list[int] = Field(default_factory=list)
    failures: list[BundleVerificationFailure] = Field(default_factory=list)


def _policy_rejection(
    report: BundleVerificationReport, outcome: SignerTrustStatus, label: str, reason: str,
) -> BundleVerificationReport:
    return report.model_copy(update={
        "status": "UNTRUSTED",
        "verified": False,
        "signer_trust_status": outcome,
        "signer_trust_label": label,
        "checks": {**report.checks, "signer_trust_policy": "fail"},
        "failures": [BundleVerificationFailure(layer="trust", reason=reason)],
    })


def _apply_signer_trust_policy(
    report: BundleVerificationReport,
    policy: SignerTrustPolicy,
    signing_key_ids: set[str],
    trusted_pubkey_path: Path | None,
) -> BundleVerificationReport:
    # Only authenticated, actually used signing keys participate in revocation.
    used_fingerprints = {format_key_fingerprint(key_id) for key_id in signing_key_ids}
    revoked = sorted(used_fingerprints.intersection(policy.revoked_fingerprints))
    if revoked:
        return _policy_rejection(
            report, "policy_key_revoked", "Revoked signing key rejected by external policy",
            f"Revoked signing fingerprints: {', '.join(revoked)}",
        )
    if report.signer_fingerprint not in policy.accepted_fingerprints:
        return _policy_rejection(
            report, "policy_not_allowlisted", "Bundle signer is outside the external allowlist",
            f"Bundle signer {report.signer_fingerprint} is outside accepted_fingerprints",
        )
    if trusted_pubkey_path is not None:
        try:
            fingerprint = format_key_fingerprint(load_public_key_pem(trusted_pubkey_path.read_bytes()))
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
            return _policy_rejection(
                report, "key_invalid", "Failed to load supplied trusted key",
                f"Failed to load trusted public key {trusted_pubkey_path}: {exc}",
            )
        report = report.model_copy(update={"trusted_key_fingerprint": fingerprint})
        if fingerprint != report.signer_fingerprint:
            return _policy_rejection(
                report, "trusted_key_mismatch", "Trusted key mismatch",
                "Bundle signer does not match the separately supplied trusted public key",
            )
    return report.model_copy(update={
        "signer_trust_status": "policy_accepted",
        "signer_trust_label": "Accepted by external signer trust policy",
        "checks": {**report.checks, "signer_trust_policy": "pass"},
    })


def _write_deterministic_zip_entry(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(filename=name, date_time=_DETERMINISTIC_ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def export_bundle(
    dag: ProvenanceDAG,
    signing_key: Ed25519PrivateKey,
    output_path: Path,
    *,
    timestamp_response: Callable[[SignedTreeHead], bytes] | None = None,
    actor_public_keys: dict[str, Ed25519PublicKey] | None = None,
    bundle_id: str | None = None,
    created_at_utc: str | None = None,
    custody_tree_heads: list[dict[str, Any]] | None = None,
    custody_leaf_hashes: list[str] | None = None,
) -> Path:
    """Export a ProvenanceDAG, RFC 6962 Merkle proofs, and Ed25519 signature into `.aproof`."""
    ordered_nodes = dag.topological_order()
    if not ordered_nodes:
        raise ValueError("Cannot export an empty ProvenanceDAG into an .aproof bundle")

    signer_pub = signing_key.public_key()
    signer_key_id = compute_key_id(signer_pub)

    # Assemble trusted actor public keys map for manifest attestation.
    merged_keys: dict[str, Ed25519PublicKey] = {signer_key_id: signer_pub}
    if actor_public_keys is not None:
        for kid, pub in actor_public_keys.items():
            resolved_kid = compute_key_id(pub)
            if resolved_kid != kid:
                raise ValueError(f"Actor key_id mismatch: passed {kid}, computed {resolved_kid}")
            merged_keys[kid] = pub

    # Ensure every node's key_id has a known public key before exporting.
    for node in ordered_nodes:
        if node.key_id not in merged_keys:
            raise ValueError(
                f"Missing public key for node {node.node_hash} (key_id={node.key_id}); "
                "pass actor_public_keys to export_bundle"
            )

    dag_verification = dag.verify_all(merged_keys)
    if not dag_verification.verified:
        first_err = dag_verification.failed_nodes[0]
        raise ValueError(
            f"Cannot export unverified DAG: node {first_err.node_hash} failed ({first_err.reason})"
        )

    leaf_bytes_list = [canonicalize(node.model_dump(mode="json")) for node in ordered_nodes]
    merkle_tree = MerkleTree(leaf_bytes_list)
    proofs = [merkle_tree.get_proof(i) for i in range(len(ordered_nodes))]

    resolved_bundle_id = bundle_id or str(uuid.uuid4())
    resolved_created_at = (
        created_at_utc if created_at_utc is not None else datetime.now(timezone.utc).isoformat()
    )
    sth = sign_tree_head(len(ordered_nodes), merkle_tree.root_hex, resolved_created_at, signing_key)
    sth_record = {
        "history": [sth.model_dump(mode="json")],
        "consistency_proofs": [],
        "custody_history": custody_tree_heads or [],
        "custody_leaf_hashes": custody_leaf_hashes or [],
    }
    sth_bytes = json.dumps(sth_record, separators=(",", ":"), sort_keys=True).encode("utf-8")

    actor_keys_pem = {
        kid: public_key_to_pem(merged_keys[kid]).decode("ascii")
        for kid in sorted(merged_keys)
    }
    key_manifest = create_key_manifest(signing_key, merged_keys)
    key_manifest_bytes = manifest_json_bytes(key_manifest)

    entries: dict[str, bytes] = {
        "dag_nodes.json": json.dumps(
            [node.model_dump(mode="json") for node in ordered_nodes],
            indent=2,
            sort_keys=True,
        ).encode("utf-8"),
        "merkle_proofs.json": json.dumps(
            [proof.model_dump(mode="json") for proof in proofs],
            indent=2,
            sort_keys=True,
        ).encode("utf-8"),
        "public_key.pem": public_key_to_pem(signer_pub),
        "key_manifest.json": key_manifest_bytes,
        "signed_tree_heads.json": sth_bytes,
    }

    if timestamp_response is not None:
        target = SignedTreeHead.model_validate(custody_tree_heads[-1]["sth"]) if custody_tree_heads else sth
        entries[ANCHOR_PATH] = encode_anchor(target, timestamp_response(target))
        verify_anchor(entries[ANCHOR_PATH], target, None)
    manifest = BundleManifest(
        schema_version="2.0", entries=_inventory(entries),
        bundle_id=resolved_bundle_id,
        created_at_utc=resolved_created_at,
        signer_key_id=signer_key_id,
        merkle_root=merkle_tree.root_hex,
        node_count=len(ordered_nodes),
        node_hashes=[node.node_hash for node in ordered_nodes],
        actor_keys_pem=actor_keys_pem,
        key_manifest_sha256=hashlib.sha256(key_manifest_bytes).hexdigest(),
        sth_sha256=hashlib.sha256(sth_bytes).hexdigest(),
    )
    manifest_canonical = canonicalize(manifest.model_dump(mode="json"))
    bundle_sig = sign_bytes(signing_key, manifest_canonical, context="bundle_manifest")

    entries["manifest.json"] = manifest_canonical
    entries["bundle.sig"] = bundle_sig.encode("ascii")
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, mode="w") as zf:
        for member_name in sorted(entries):
            _write_deterministic_zip_entry(zf, member_name, entries[member_name])

    return out_path


def verify_bundle(
    bundle_path: Path,
    trusted_pubkey_path: Path | None = None,
    *, tsa_ca: Path | None = None,
    trust_policy_path: Path | None = None,
) -> BundleVerificationReport:
    """Offline tamper-evident integrity verification of an `.aproof` archive."""
    path = Path(bundle_path)
    failures: list[BundleVerificationFailure] = []
    checks = _initial_checks()
    policy = None
    if trust_policy_path is not None:
        try:
            policy = load_signer_trust_policy(Path(trust_policy_path))
        except (OSError, ValueError, RecursionError) as exc:
            checks["signer_trust_policy"] = "fail"
            return BundleVerificationReport(
                status="INVALID",
                verified=False,
                bundle_path=str(path),
                signer_key_source="not_checked",
                signer_trust_status="policy_invalid",
                signer_trust_label="Invalid external signer trust policy",
                checks=checks,
                failures=[BundleVerificationFailure(
                    layer="trust", reason=f"Cannot load trust policy {trust_policy_path}: {exc}",
                )],
            )
        checks["signer_trust_policy"] = "not_run"
    # Keep legacy PEM-only behavior. Policy requests check signatures first with
    # the embedded key, then enforce the external policy and any required pin.
    signature_pin_path = trusted_pubkey_path if policy is None else None

    if not path.is_file():
        checks["archive_safety"] = "fail"
        failures.append(
            BundleVerificationFailure(
                layer="archive",
                reason=f"Bundle file does not exist: {path}",
            )
        )
        return BundleVerificationReport(
            status="INVALID",
            verified=False,
            bundle_path=str(path),
            anchor_status=ANCHOR_NOT_CHECKED,
            signer_key_source="not_checked",
            signer_trust_status="not_checked",
            signer_trust_label="Not checked",
            checks=checks,
            failures=failures,
        )

    raw_files: dict[str, bytes] = {}
    try:
        if path.stat().st_size > MAX_ARCHIVE_TOTAL_BYTES + 65536:
            raise ValueError("Archive exceeds input size cap")
        # Bound the central directory before ZipFile constructs a ZipInfo per record.
        with path.open("rb") as source:
            source.seek(-22, 2)
            magic, disk, directory_disk, disk_count, count, length, offset, comment = struct.unpack(
                "<4s4H2IH", source.read(22))
            if (magic != b"PK\x05\x06" or disk or directory_disk or disk_count != count or comment
                    or offset + length != source.tell() - 22 or length > 65536):
                raise ValueError("Invalid or unsupported central directory")
        with zipfile.ZipFile(path, mode="r") as zf:
            if len(zf.infolist()) != count:
                raise ValueError("ZIP directory entry count mismatch")
            safety_error = _zip_safety_failure(zf)
            if safety_error is not None:
                checks["archive_safety"] = "fail"
                return BundleVerificationReport(
                    status="INVALID",
                    verified=False,
                    bundle_path=str(path),
                    anchor_status=ANCHOR_NOT_CHECKED,
                    signer_key_source="not_checked",
                    signer_trust_status="not_checked",
                    signer_trust_label="Not checked",
                    checks=checks,
                    failures=[BundleVerificationFailure(layer="archive", reason=safety_error)],
                )
            names = set(zf.namelist())
            missing = [m for m in REQUIRED_ARCHIVE_MEMBERS if m not in names]
            if missing:
                checks["archive_safety"] = "fail"
                failures.append(
                    BundleVerificationFailure(
                        layer="archive",
                        reason=f"Missing required archive members: {', '.join(missing)}",
                    )
                )
                return BundleVerificationReport(
                    status="INVALID",
                    verified=False,
                    bundle_path=str(path),
                    anchor_status=ANCHOR_NOT_CHECKED,
                    signer_key_source="not_checked",
                    signer_trust_status="not_checked",
                    signer_trust_label="Not checked",
                    checks=checks,
                    failures=failures,
                )
            raw_files = _read_members(zf)
    except Exception as exc:
        checks["archive_safety"] = "fail"
        failures.append(
            BundleVerificationFailure(
                layer="archive",
                reason=f"Corrupt or unreadable .aproof ZIP archive: {exc}",
            )
        )
        return BundleVerificationReport(
            status="INVALID",
            verified=False,
            bundle_path=str(path),
            anchor_status=ANCHOR_NOT_CHECKED,
            signer_key_source="not_checked",
            signer_trust_status="not_checked",
            signer_trust_label="Not checked",
            checks=checks,
            failures=failures,
        )

    checks["archive_safety"] = "pass"

    # Parse embedded public key and optional external trusted public key.
    bundle_pub_key: Ed25519PublicKey | None = None
    trusted_pub_key: Ed25519PublicKey | None = None
    embedded_key_id: str | None = None
    trusted_key_id: str | None = None
    try:
        bundle_pub_key = load_public_key_pem(raw_files["public_key.pem"])
        embedded_key_id = compute_key_id(bundle_pub_key)
    except Exception as exc:
        failures.append(
            BundleVerificationFailure(
                layer="signature",
                reason=f"Invalid embedded public_key.pem: {exc}",
            )
        )

    if signature_pin_path is not None:
        try:
            trusted_pub_key = load_public_key_pem(Path(signature_pin_path).read_bytes())
            trusted_key_id = compute_key_id(trusted_pub_key)
        except Exception as exc:
            failures.append(
                BundleVerificationFailure(
                    layer="signature",
                    reason=f"Failed to load trusted public key {signature_pin_path}: {exc}",
                )
            )
            signer_fp, trusted_fp, key_source, trust_status, trust_label = _resolve_signer_trust(
                embedded_key_id=embedded_key_id,
                trusted_key_id=None,
                manifest_signer_id=None,
                has_trusted_input=True,
                bundle_sig_valid=False,
            )
            return BundleVerificationReport(
                status="INVALID",
                verified=False,
                bundle_path=str(path),
                anchor_status=ANCHOR_NOT_CHECKED,
                signer_key_id=embedded_key_id,
                signer_fingerprint=signer_fp,
                trusted_key_fingerprint=trusted_fp,
                signer_key_source=key_source,
                signer_trust_status=trust_status,
                signer_trust_label=trust_label,
                checks=checks,
                failures=failures,
            )

    # Parse manifest.json
    manifest: BundleManifest | None = None
    manifest_raw_obj: Any = None
    try:
        manifest_raw_obj = strict_json_loads(raw_files["manifest.json"])
        manifest = BundleManifest.model_validate(manifest_raw_obj)
    except Exception as exc:
        failures.append(
            BundleVerificationFailure(
                layer="archive",
                reason=f"Invalid manifest.json: {exc}",
            )
        )

    # Verify bundle.sig against trusted key (if supplied) and embedded public_key.pem.
    bundle_sig_str = raw_files["bundle.sig"].decode("utf-8", errors="replace").strip()
    bundle_sig_valid = False
    verify_key = trusted_pub_key or bundle_pub_key

    if trusted_pub_key is not None and bundle_pub_key is not None:
        if not hmac.compare_digest(
            compute_key_id(trusted_pub_key), compute_key_id(bundle_pub_key)
        ):
            failures.append(
                BundleVerificationFailure(
                    layer="signature",
                    reason="Embedded public_key.pem does not match trusted_pubkey_path",
                )
            )

    if manifest is not None and verify_key is not None:
        expected_signer_kid = compute_key_id(verify_key)
        if not hmac.compare_digest(manifest.signer_key_id, expected_signer_kid):
            failures.append(
                BundleVerificationFailure(
                    layer="signature",
                    reason=(
                        f"manifest signer_key_id {manifest.signer_key_id} does not match "
                        f"verification key fingerprint {expected_signer_kid}"
                    ),
                )
            )
        else:
            try:
                manifest_bytes = canonicalize(manifest_raw_obj)
                if not verify_signature(verify_key, manifest_bytes, bundle_sig_str, context="bundle_manifest"):
                    failures.append(BundleVerificationFailure(layer="signature", reason="bundle.sig Ed25519 signature verification failed"))
                elif hashlib.sha256(raw_files["key_manifest.json"]).hexdigest() != manifest.key_manifest_sha256:
                    failures.append(BundleVerificationFailure(layer="signature", reason="key_manifest.json digest does not match signed manifest"))
                elif not verify_key_manifest(
                    strict_json_loads(raw_files["key_manifest.json"]),
                    verify_key,
                    key_id=manifest.signer_key_id,
                    signed_at=manifest.created_at_utc,
                ):
                    failures.append(BundleVerificationFailure(layer="signature", reason="key_manifest.json signature or signer validity failed"))
                else:
                    bundle_sig_valid = not failures
            except Exception as exc:
                failures.append(
                    BundleVerificationFailure(
                        layer="signature",
                        reason=f"Failed to canonicalize manifest.json for signature verification: {exc}",
                    )
                )

    signer_fp, trusted_fp, signer_key_source, signer_trust_status, signer_trust_label = _resolve_signer_trust(
        embedded_key_id=embedded_key_id,
        trusted_key_id=trusted_key_id,
        manifest_signer_id=manifest.signer_key_id if manifest is not None else None,
        has_trusted_input=signature_pin_path is not None,
        bundle_sig_valid=bundle_sig_valid,
    )

    if not bundle_sig_valid or manifest is None:
        if manifest is None:
            checks["bundle_signature"] = "not_run"
        elif any(f.layer == "signature" for f in failures) or verify_key is not None:
            checks["bundle_signature"] = "fail"
        else:
            checks["bundle_signature"] = "not_run"
        return BundleVerificationReport(
            status="INVALID" if manifest is None else "TAMPERED",
            verified=False,
            bundle_path=str(path),
            anchor_status=ANCHOR_NOT_CHECKED,
            bundle_id=manifest.bundle_id if manifest is not None else None,
            signer_key_id=manifest.signer_key_id if manifest is not None else embedded_key_id,
            signer_fingerprint=signer_fp,
            trusted_key_fingerprint=trusted_fp,
            signer_key_source=signer_key_source,
            signer_trust_status=signer_trust_status,
            signer_trust_label=signer_trust_label,
            merkle_root=manifest.merkle_root if manifest is not None else None,
            checks=checks,
            failures=failures,
        )

    checks["bundle_signature"] = "pass"

    by_path = {entry.path: entry for entry in manifest.entries}
    actual = _inventory(raw_files)
    inventory_valid = (
        len(by_path) == len(manifest.entries)
        and by_path == {entry.path: entry for entry in actual}
    )
    checks["payload_inventory"] = "pass" if inventory_valid else "fail"
    if not inventory_valid:
        failures.append(
            BundleVerificationFailure(
                layer="archive",
                reason="Signed payload inventory mismatch (path, size or digest)",
            )
        )

    # Parse dag_nodes.json
    nodes: list[ProvenanceNode] = []
    nodes_parse_ok = False
    try:
        raw_nodes = strict_json_loads(raw_files["dag_nodes.json"])
        if not isinstance(raw_nodes, list):
            raise ValueError("dag_nodes.json must be a JSON array")
        nodes = [ProvenanceNode.model_validate(item) for item in raw_nodes]
        if not nodes:
            raise ValueError("dag_nodes.json cannot be empty")
        nodes_parse_ok = True
    except Exception as exc:
        failures.append(
            BundleVerificationFailure(
                layer="dag",
                reason=f"Invalid dag_nodes.json: {exc}",
            )
        )

    # Parse merkle_proofs.json
    proofs: list[MerkleProof] = []
    proofs_parse_ok = False
    try:
        raw_proofs = strict_json_loads(raw_files["merkle_proofs.json"])
        if not isinstance(raw_proofs, list):
            raise ValueError("merkle_proofs.json must be a JSON array")
        proofs = [MerkleProof.model_validate(item) for item in raw_proofs]
        proofs_parse_ok = True
    except Exception as exc:
        failures.append(
            BundleVerificationFailure(
                layer="merkle",
                reason=f"Invalid merkle_proofs.json: {exc}",
            )
        )

    # Build public keys dictionary from verification key + manifest actor keys (if manifest parsed).
    key_pool: dict[str, Ed25519PublicKey] = {}
    if bundle_pub_key is not None and trusted_pub_key is None:
        key_pool[compute_key_id(bundle_pub_key)] = bundle_pub_key
    if trusted_pub_key is not None:
        key_pool[compute_key_id(trusted_pub_key)] = trusted_pub_key
    for kid, pem_str in manifest.actor_keys_pem.items():
        try:
            loaded_actor_key = load_public_key_pem(pem_str)
        except Exception as exc:
            failures.append(
                BundleVerificationFailure(
                    layer="signature",
                    reason=f"Invalid actor PEM for key_id={kid} in manifest: {exc}",
                )
            )
            continue
        actual_kid = compute_key_id(loaded_actor_key)
        if actual_kid != kid:
            failures.append(
                BundleVerificationFailure(
                    layer="signature",
                    reason=f"Manifest actor key fingerprint mismatch for {kid} (got {actual_kid})",
                )
            )
        elif trusted_pub_key is None or bundle_sig_valid:
            key_pool[kid] = loaded_actor_key

    # Verify DAG structure, node hashes, node signatures, acyclicity, and parent links.
    dag_integrity_valid = False
    hashes_verified: int | None = None
    hashes_total: int | None = None
    signatures_verified: int | None = None
    signatures_total: int | None = None
    if nodes_parse_ok:
        try:
            dag = ProvenanceDAG.from_nodes(nodes, strict=False)
        except Exception as exc:
            checks["dag_integrity"] = "fail"
            failures.append(
                BundleVerificationFailure(
                    layer="dag",
                    reason=f"Duplicate or conflicting node hashes in dag_nodes.json: {exc}",
                )
            )
        else:
            key_manifest = None
            try:
                key_manifest = KeyManifest.model_validate(strict_json_loads(raw_files["key_manifest.json"]))
            except Exception as exc:
                failures.append(BundleVerificationFailure(layer="signature", reason=f"Invalid key_manifest.json: {exc}"))
            dag_res = dag.verify_all(key_pool, key_manifest=key_manifest, authority_public_key=bundle_pub_key)
            dag_integrity_valid = dag_res.verified
            hashes_verified = dag_res.hashes_verified
            hashes_total = len(nodes)
            signatures_verified = dag_res.signatures_verified
            signatures_total = len(nodes)
            if hashes_verified is not None:
                checks["node_hashes"] = "pass" if hashes_verified == len(nodes) else "fail"
            if signatures_verified is not None:
                checks["node_signatures"] = "pass" if signatures_verified == len(nodes) else "fail"
            for err in dag_res.failed_nodes:
                failures.append(
                    BundleVerificationFailure(
                        layer="dag",
                        node_hash=err.node_hash,
                        reason=err.reason,
                    )
                )

            actual_hashes = [n.node_hash for n in nodes]
            if len(nodes) != manifest.node_count or actual_hashes != manifest.node_hashes:
                dag_integrity_valid = False
                # Identify exact mismatched positions/nodes.
                max_len = max(len(actual_hashes), len(manifest.node_hashes))
                mismatch_reported = False
                for idx in range(max_len):
                    actual_h = actual_hashes[idx] if idx < len(actual_hashes) else None
                    expected_h = (
                        manifest.node_hashes[idx] if idx < len(manifest.node_hashes) else None
                    )
                    if actual_h != expected_h:
                        mismatch_reported = True
                        failures.append(
                            BundleVerificationFailure(
                                layer="dag",
                                node_hash=actual_h or expected_h,
                                proof_index=idx,
                                reason=(
                                    f"Node list divergence at index {idx}: "
                                    f"manifest expected {expected_h}, found {actual_h}"
                                ),
                            )
                        )
                if not mismatch_reported:
                    failures.append(
                        BundleVerificationFailure(
                            layer="dag",
                            reason="Node count mismatch against manifest.node_count",
                        )
                    )
            checks["dag_integrity"] = "pass" if dag_integrity_valid else "fail"
    else:
        checks["dag_integrity"] = "fail"

    # Verify Signed Tree Head and custody checkpoints before optional timestamp anchor.
    sth_verified = False
    anchor_target_sth: SignedTreeHead | None = None
    try:
        sth_record = strict_json_loads(raw_files["signed_tree_heads.json"])
        history = sth_record["history"] if isinstance(sth_record, dict) else None
        if not isinstance(history, list) or not history:
            raise ValueError("signed_tree_heads.json must contain a non-empty history")
        if hashlib.sha256(raw_files["signed_tree_heads.json"]).hexdigest() != manifest.sth_sha256:
            raise ValueError("signed_tree_heads.json digest does not match signed manifest")
        sth_obj = SignedTreeHead.model_validate(history[-1])
        key_manifest_obj = strict_json_loads(raw_files["key_manifest.json"])
        if (
            sth_obj.tree_size != manifest.node_count
            or not verify_tree_head(sth_obj, verify_key, manifest.merkle_root)
            or not verify_key_manifest(key_manifest_obj, verify_key, key_id=sth_obj.key_id, signed_at=sth_obj.timestamp_utc)
        ):
            raise ValueError("Signed Tree Head signature or root binding failed")
        custody_history = sth_record.get("custody_history", [])
        custody_hashes = sth_record.get("custody_leaf_hashes", [])
        if not isinstance(custody_history, list) or not isinstance(custody_hashes, list):
            raise ValueError("Invalid custody history")
        previous: SignedTreeHead | None = None
        for item in custody_history:
            custody_sth = SignedTreeHead.model_validate(item["sth"])
            if custody_sth.tree_size > len(custody_hashes):
                raise ValueError("Custody STH is larger than included custody leaf hash list")
            custody_root = MerkleTree([value.encode("ascii") for value in custody_hashes[:custody_sth.tree_size]]).root_hex
            if not verify_tree_head(custody_sth, verify_key, custody_root) or not verify_key_manifest(key_manifest_obj, verify_key, key_id=custody_sth.key_id, signed_at=custody_sth.timestamp_utc):
                raise ValueError("Custody STH signature or root verification failed")
            proof = item.get("consistency_proof", [])
            if previous is None and proof or previous is not None and previous.tree_size >= custody_sth.tree_size:
                raise ValueError("Invalid custody checkpoint sequence")
            if previous is not None and not verify_consistency_proof(previous.root_hash, previous.tree_size, custody_sth.root_hash, custody_sth.tree_size, proof):
                raise ValueError("Custody STH consistency proof verification failed")
            previous = custody_sth
        if (previous.tree_size if previous else 0) != len(custody_hashes):
            raise ValueError("Final custody checkpoint missing")
        sth_verified = True
        anchor_target_sth = previous or sth_obj
        checks["signed_tree_head"] = "pass"
    except Exception as exc:
        checks["signed_tree_head"] = "fail"
        failures.append(BundleVerificationFailure(layer="signature", reason=f"Invalid Signed Tree Head: {exc}"))

    # Inspect/verify optional RFC 3161 timestamp anchor only after STH verification passes.
    anchor_status = ANCHOR_NOT_CHECKED
    if not sth_verified or anchor_target_sth is None:
        checks["timestamp_anchor"] = "not_run"
    elif ANCHOR_PATH in raw_files:
        if ANCHOR_PATH not in by_path:
            anchor_status = ANCHOR_INVALID
            checks["timestamp_anchor"] = "fail"
        else:
            try:
                anchor_status = verify_anchor(raw_files[ANCHOR_PATH], anchor_target_sth, tsa_ca)
                checks["timestamp_anchor"] = "pass" if anchor_status == "VERIFIED_OFFLINE" else "unavailable"
            except Exception as exc:
                anchor_status = ANCHOR_INVALID
                checks["timestamp_anchor"] = "fail"
                failures.append(
                    BundleVerificationFailure(
                        layer="signature",
                        reason=f"Invalid timestamp anchor: {exc}",
                    )
                )
    elif ANCHOR_PATH in by_path:
        anchor_status = ANCHOR_INVALID
        checks["timestamp_anchor"] = "fail"
    else:
        anchor_status = ANCHOR_ABSENT
        checks["timestamp_anchor"] = "unavailable"

    # Verify every Merkle inclusion proof against the manifest's merkle_root.
    merkle_proofs_valid = False
    merkle_proofs_verified: int | None = None
    merkle_proofs_total: int | None = None
    if nodes_parse_ok and proofs_parse_ok:
        all_proofs_ok = True
        merkle_proofs_total = len(nodes)
        verified_proof_count = 0
        if len(proofs) != len(nodes):
            all_proofs_ok = False
            failures.append(
                BundleVerificationFailure(
                    layer="merkle",
                    reason=f"Proof count ({len(proofs)}) does not match node count ({len(nodes)})",
                )
            )

        pair_count = min(len(nodes), len(proofs))
        for idx in range(pair_count):
            node = nodes[idx]
            proof = proofs[idx]
            if proof.leaf_index != idx or proof.tree_size != len(nodes):
                all_proofs_ok = False
                failures.append(
                    BundleVerificationFailure(
                        layer="merkle",
                        node_hash=node.node_hash,
                        proof_index=idx,
                        reason=(
                            f"Proof metadata mismatch at index {idx}: "
                            f"got leaf_index={proof.leaf_index}, tree_size={proof.tree_size}"
                        ),
                    )
                )
                continue

            try:
                leaf_bytes = canonicalize(node.model_dump(mode="json"))
            except Exception as exc:
                all_proofs_ok = False
                failures.append(
                    BundleVerificationFailure(
                        layer="merkle",
                        node_hash=node.node_hash,
                        proof_index=idx,
                        reason=f"Failed to canonicalize node at index {idx}: {exc}",
                    )
                )
                continue

            if not verify_proof(leaf_bytes, proof, manifest.merkle_root):
                all_proofs_ok = False
                failures.append(
                    BundleVerificationFailure(
                        layer="merkle",
                        node_hash=node.node_hash,
                        proof_index=idx,
                        reason=(
                            f"Merkle inclusion proof failed at proof_index={idx} "
                            f"(node_hash={node.node_hash})"
                        ),
                    )
                )
            else:
                verified_proof_count += 1

        merkle_proofs_valid = all_proofs_ok
        merkle_proofs_verified = verified_proof_count
        checks["merkle_proofs"] = "pass" if all_proofs_ok else "fail"
    elif not proofs_parse_ok:
        checks["merkle_proofs"] = "fail"
    else:
        checks["merkle_proofs"] = "not_run"

    failed_node_hashes = list(
        dict.fromkeys(f.node_hash for f in failures if f.node_hash is not None)
    )
    failed_proof_indices = sorted(
        {f.proof_index for f in failures if f.proof_index is not None}
    )

    overall_verified = (
        bundle_sig_valid
        and dag_integrity_valid
        and merkle_proofs_valid
        and len(failures) == 0
    )

    status: Literal["VERIFIED", "TAMPERED", "INVALID"]
    if overall_verified:
        status = "VERIFIED"
    elif not nodes_parse_ok or not proofs_parse_ok:
        status = "INVALID"
    else:
        status = "TAMPERED"

    report = BundleVerificationReport(
        status=status,
        anchor_status=anchor_status,
        verified=overall_verified,
        bundle_path=str(path),
        bundle_id=manifest.bundle_id,
        signer_key_id=manifest.signer_key_id,
        signer_fingerprint=signer_fp,
        trusted_key_fingerprint=trusted_fp,
        signer_key_source=signer_key_source,
        signer_trust_status=signer_trust_status,
        signer_trust_label=signer_trust_label,
        merkle_root=manifest.merkle_root,
        node_count=len(nodes) if nodes_parse_ok else 0,
        bundle_signature_valid=bundle_sig_valid,
        dag_integrity_valid=dag_integrity_valid,
        merkle_proofs_valid=merkle_proofs_valid,
        hashes_verified=hashes_verified,
        hashes_total=hashes_total,
        signatures_verified=signatures_verified,
        signatures_total=signatures_total,
        merkle_proofs_verified=merkle_proofs_verified,
        merkle_proofs_total=merkle_proofs_total,
        checks=checks,
        failed_node_hashes=failed_node_hashes,
        failed_proof_indices=failed_proof_indices,
        failures=failures,
    )
    if policy is not None and report.verified:
        return _apply_signer_trust_policy(
            report, policy, {manifest.signer_key_id, *(node.key_id for node in nodes)},
            Path(trusted_pubkey_path) if trusted_pubkey_path is not None else None,
        )
    return report
