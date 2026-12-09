"""Offline RFC 3161 verification. OpenSSL consumes only local files."""
from __future__ import annotations

import base64
import hashlib
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509

from engine.crypto.jcs import canonicalize, strict_json_loads
from engine.crypto.merkle import SignedTreeHead

ANCHOR_PATH = "anchors/sth_anchor.json"
ANCHOR_NOT_CHECKED = "Not checked"
ANCHOR_ABSENT = "absent"
ANCHOR_INVALID = "invalid"
UNTRUSTED = "anchor present, not verified offline"
MAX_RESPONSE = 128 * 1024


def sth_bytes(sth: SignedTreeHead) -> bytes:
    return canonicalize(sth.model_dump(mode="json"))


def encode_anchor(sth: SignedTreeHead, response: bytes) -> bytes:
    if not 0 < len(response) <= MAX_RESPONSE:
        raise ValueError("Invalid timestamp response size")
    return canonicalize({"format": "rfc3161-der-v1", "sth_sha256": hashlib.sha256(sth_bytes(sth)).hexdigest(),
                         "response_der": base64.b64encode(response).decode("ascii")})


def _openssl(directory: Path, *args: str) -> bytes:
    result = subprocess.run(["openssl", *args], cwd=directory, timeout=8, capture_output=True,
                            stdin=subprocess.DEVNULL, check=False)
    if result.returncode:
        raise ValueError("OpenSSL rejected timestamp structure, signature, purpose or trust chain")
    return result.stdout


def verify_anchor(raw: bytes, sth: SignedTreeHead, ca_file: Path | None) -> str:
    if len(raw) > 2 * MAX_RESPONSE:
        raise ValueError("Oversized anchor entry")
    obj = strict_json_loads(raw)
    response = base64.b64decode(obj["response_der"], validate=True)
    if not 0 < len(response) <= MAX_RESPONSE or encode_anchor(sth, response) != canonicalize(obj):
        raise ValueError("Invalid timestamp envelope or STH digest")
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        (directory / "response").write_bytes(response)
        # Round trip the DER to reject trailing input and noncanonical outer encoding.
        if _openssl(directory, "ts", "-reply", "-in", "response") != response:
            raise ValueError("Malformed timestamp DER")
        token = _openssl(directory, "ts", "-reply", "-in", "response", "-token_out")
        (directory / "token").write_bytes(token)
        _openssl(directory, "cms", "-verify", "-binary", "-inform", "DER", "-in", "token",
                 "-noverify", "-out", "info")
        # The nonce-free query pins both the imprint OID and digest. Without trust,
        # inspect the parsed TSTInfo too, before returning the unverified state.
        description = _openssl(directory, "ts", "-reply", "-text", "-in", "response").decode("ascii")
        if not re.search(r"^Status: Granted(?: with modifications)?\.$", description, re.M):
            raise ValueError("TSA did not grant timestamp")
        if "\nHash Algorithm: sha256\n" not in description:
            raise ValueError("Expected SHA-256 timestamp imprint")
        dump = description.split("Message data:\n", 1)[1].split("Serial number:", 1)[0]
        chunks = re.findall(r"^\s*[0-9a-f]+ - ((?:[0-9a-f]{2}[ -]){15}[0-9a-f]{2})", dump, re.M)
        if "".join(chunks).replace(" ", "").replace("-", "") != obj["sth_sha256"]:
            raise ValueError("Timestamp imprint differs from signed tree head")
        # Validate at generation time and now. A bounded offline policy cannot
        # establish current revocation status or historical trust-store membership.
        date = re.search(r"^Time stamp: (.+) GMT$", description, re.M)
        if not date:
            raise ValueError("Unsupported timestamp date")
        when = datetime.strptime(date[1], "%b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
        if when > datetime.now(timezone.utc):
            raise ValueError("Future timestamp")
        if ca_file is None:
            return UNTRUSTED
        ca_bytes = ca_file.read_bytes()
        certificates = x509.load_pem_x509_certificates(ca_bytes)
        if not certificates or any(not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
                                   for cert in certificates):
            raise ValueError("TSA trust store must contain CA certificates")
        # Copy only parsed CA certificates into the verifier's private directory.
        from cryptography.hazmat.primitives.serialization import Encoding
        (directory / "roots.pem").write_bytes(b"".join(cert.public_bytes(Encoding.PEM) for cert in certificates))
        _openssl(directory, "ts", "-query", "-sha256", "-no_nonce", "-digest", obj["sth_sha256"], "-out", "query")
        args = ("ts", "-verify", "-in", "response", "-queryfile", "query", "-CAfile",
                "roots.pem", "-x509_strict", "-auth_level", "2")
        _openssl(directory, *args, "-attime", str(int(when.timestamp())))
        _openssl(directory, *args)
        return "VERIFIED_OFFLINE"
