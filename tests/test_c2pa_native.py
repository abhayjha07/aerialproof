"""Offline integration using the optional pinned C2PA SDK and ephemeral test certificates."""

import hashlib
import io
import json
from datetime import datetime, timedelta, timezone
from importlib.metadata import version

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from PIL import Image

from engine.forensics.analyzer import ForensicsEngine

_COMMENT = b"AerialProof C2PA integration fixture"


def _certificate(name, key, issuer=None, issuer_key=None):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    ca = issuer is None
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject if ca else issuer.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
        .add_extension(x509.KeyUsage(not ca, False, False, False, False, ca, ca, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )
    if not ca:
        builder = builder.add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False,
        ).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
    return builder.sign(key if ca else issuer_key, hashes.SHA256())


def _fixtures(sdk):
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = _certificate("AerialProof ephemeral test CA", ca_key)
    wrong_ca = _certificate("AerialProof unrelated test CA", ec.generate_private_key(ec.SECP256R1()))
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = _certificate("AerialProof test signer", key, ca, ca_key)
    pem = serialization.Encoding.PEM
    unsigned = io.BytesIO()
    Image.new("RGB", (96, 80), (110, 150, 190)).save(unsigned, format="JPEG")
    # Insert a legal JPEG comment before signing; changing its bytes preserves JPEG decode.
    raw = unsigned.getvalue()
    unsigned = raw[:2] + b"\xff\xfe" + (len(_COMMENT) + 2).to_bytes(2, "big") + _COMMENT + raw[2:]
    info = sdk.C2paSignerInfo(
        sdk.C2paSigningAlg.ES256, leaf.public_bytes(pem) + ca.public_bytes(pem),
        key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        None,
    )
    signed = io.BytesIO()
    manifest = {
        "title": "AerialProof test JPEG", "format": "image/jpeg",
        "assertions": [{"label": "c2pa.actions.v2", "data": {"actions": [{
            "action": "c2pa.created",
            "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/digitalCreation",
        }]}}],
    }
    with sdk.Signer.from_info(info) as signer, sdk.Builder(manifest) as builder:
        builder.sign(signer, "image/jpeg", io.BytesIO(unsigned), signed)
    valid = signed.getvalue()
    assert valid.count(_COMMENT) == 1
    invalid = valid.replace(_COMMENT, b"X" + _COMMENT[1:], 1)
    return unsigned, valid, invalid, ca.public_bytes(pem), wrong_ca.public_bytes(pem)


def _sdk_outcome(sdk, jpeg, anchors):
    with sdk.Context.from_dict({
        "verify": {"verify_after_reading": True, "verify_cert_anchors": True,
                   "remote_manifest_fetch": False, "ocsp_fetch": False},
        "trust": {"trust_anchors": anchors.decode("ascii")},
    }) as context:
        with sdk.Reader("image/jpeg", io.BytesIO(jpeg), context=context) as reader:
            report = json.loads(reader.json())
            active = report.get("validation_results", {}).get("activeManifest", {})
            codes = {level: [item["code"] for item in items] for level, items in active.items()}
            return reader.get_validation_state(), codes


def test_native_signed_jpegs_through_engine_and_api(tmp_path, monkeypatch):
    sdk = pytest.importorskip("c2pa", exc_type=ImportError)
    from fastapi.testclient import TestClient
    from api.app import create_app

    unsigned, signed, invalid, ca, wrong_ca = _fixtures(sdk)
    print("C2PA SDK", version("c2pa-python"), sdk.sdk_version())
    for label, fixture in (("unsigned", unsigned), ("signed", signed), ("invalid", invalid)):
        print(label, hashlib.sha256(fixture).hexdigest())

    path = tmp_path / "operator-ca.pem"
    monkeypatch.setenv("AERIALPROOF_C2PA_CA", str(path))
    with TestClient(create_app(storage_dir=tmp_path / "store")) as client:
        for label, jpeg, anchors, expected, sdk_state, evidence in (
            ("trusted", signed, ca, "validated", "Trusted", ("success", "signingCredential.trusted")),
            ("wrong CA", signed, wrong_ca, "present_unvalidated", "Valid", ("failure", "signingCredential.untrusted")),
            ("changed binding", invalid, ca, "invalid", "Invalid", ("failure", "assertion.dataHash.mismatch")),
            ("unsigned", unsigned, ca, "absent", "no manifest", None),
        ):
            path.write_bytes(anchors)
            try:
                outcome = _sdk_outcome(sdk, jpeg, anchors)
            except sdk.C2paError.ManifestNotFound:
                outcome = ("no manifest", {})
            analysis = ForensicsEngine().analyze_image(jpeg, frame_id="c2pa-fixture", register_hash=False)
            response = client.post("/api/forensics/upload", files={"file": ("fixture.jpg", jpeg, "image/jpeg")})
            assert response.status_code == 200, response.text
            credential = response.json()["forensics"]["c2pa"]
            print(label, outcome, credential)
            assert outcome[0] == sdk_state
            if evidence:
                level, code = evidence
                assert code in outcome[1][level]
                assert "claimSignature.validated" in outcome[1]["success"]
            assert credential == analysis.c2pa.model_dump()
            assert credential["status"] == expected
            if sdk_state == "Valid":
                assert "did not establish signer trust" in credential["detail"]
