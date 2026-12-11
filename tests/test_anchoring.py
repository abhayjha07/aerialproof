"""Real offline timestamp fixture. The private test CA exists only in tmp_path."""
import hashlib
import json
import subprocess
import zipfile

import pytest

from engine.crypto.anchoring import ANCHOR_PATH, UNTRUSTED, encode_anchor, sth_bytes, verify_anchor
from engine.crypto.bundle import export_bundle, verify_bundle
from engine.crypto.signing import format_key_fingerprint
from test_provenance import _build_full_mission_dag


def make_local_timestamp_bundle(tmp_path):
    def openssl(*args):
        return subprocess.run(["openssl", *args], cwd=tmp_path, capture_output=True, check=True).stdout

    def root(name):
        openssl("req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                "-subj", f"/CN={name}", "-keyout", name+".key", "-out", name+".pem",
                "-addext", "subjectKeyIdentifier=hash", "-addext", "basicConstraints=critical,CA:true", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    root("root")
    root("other")
    openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=Test TSA",
            "-keyout", "tsa.key", "-out", "tsa.csr")
    (tmp_path/"ext").write_text("subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\nbasicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,timeStamping\n")
    openssl("x509", "-req", "-in", "tsa.csr", "-CA", "root.pem", "-CAkey", "root.key",
            "-CAcreateserial", "-days", "1", "-extfile", "ext", "-out", "tsa.pem")
    (tmp_path/"serial").write_text("01\n")
    (tmp_path/"config").write_text("[tsa]\ndefault_tsa=tsa_config\n[tsa_config]\nserial=serial\nsigner_cert=tsa.pem\nsigner_key=tsa.key\ncerts=root.pem\nsigner_digest=sha256\ndefault_policy=1.2.3.4\ndigests=sha256\ness_cert_id_alg=sha256\n")
    heads = []
    def issue(head):
        heads.append(head)
        openssl("ts", "-query", "-sha256", "-digest", hashlib.sha256(sth_bytes(head)).hexdigest(),
                "-cert", "-out", "request")
        return openssl("ts", "-reply", "-config", "config", "-queryfile", "request")

    dag, _, (key, _) = _build_full_mission_dag()
    path = tmp_path/"anchored.aproof"
    export_bundle(dag, key, path, timestamp_response=issue)
    return path, tmp_path / "root.pem", heads[0], issue


def test_offline_timestamp_chain(tmp_path):
    path, ca_path, head, issue = make_local_timestamp_bundle(tmp_path)
    with zipfile.ZipFile(path) as archive:
        assert archive.read(ANCHOR_PATH)
    untrusted = verify_bundle(path)
    assert untrusted.verified and untrusted.anchor_status == UNTRUSTED
    assert untrusted.checks["timestamp_anchor"] == "unavailable"
    report = verify_bundle(path, tsa_ca=ca_path)
    assert report.verified and report.anchor_status == "VERIFIED_OFFLINE", report.failures
    assert report.checks["timestamp_anchor"] == "pass"

    fingerprint = format_key_fingerprint(head.key_id)
    policy = tmp_path / "trust.json"
    policy.write_text(json.dumps({
        "schema_version": 1, "accepted_fingerprints": [fingerprint],
        "revoked_fingerprints": [fingerprint],
    }), encoding="utf-8")
    revoked = verify_bundle(path, tsa_ca=ca_path, trust_policy_path=policy)
    assert revoked.status == "UNTRUSTED" and revoked.signer_trust_status == "policy_key_revoked"
    assert revoked.bundle_signature_valid and revoked.anchor_status == "VERIFIED_OFFLINE"
    assert not revoked.verified
    wrong_cert = verify_bundle(path, tsa_ca=tmp_path/"tsa.pem")
    assert not wrong_cert.verified and wrong_cert.anchor_status == "invalid"
    assert wrong_cert.checks["timestamp_anchor"] == "fail"
    report = verify_bundle(path, tsa_ca=tmp_path/"other.pem")
    assert not report.verified and report.anchor_status == "invalid"
    assert report.checks["timestamp_anchor"] == "fail"

    # Early signature rejection on an anchored bundle must report Not checked, not invalid/absent.
    bad_sig_path = tmp_path / "anchored_bad_sig.aproof"
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(bad_sig_path, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "bundle.sig":
                text = data.decode("ascii")
                data = (("e" if text[0] != "e" else "f") + text[1:]).encode("ascii")
            zout.writestr(item, data)
    early_rejected = verify_bundle(bad_sig_path, tsa_ca=tmp_path / "root.pem")
    assert not early_rejected.verified
    assert early_rejected.status == "TAMPERED"
    assert early_rejected.anchor_status == "Not checked"
    assert early_rejected.checks["bundle_signature"] == "fail"
    assert early_rejected.checks["timestamp_anchor"] == "not_run"
    assert early_rejected.hashes_verified is None
    assert early_rejected.signatures_verified is None
    assert early_rejected.merkle_proofs_verified is None
    different_head = head.model_copy(update={"root_hash":"a"*64})
    response = issue(head)
    for raw, target in [(encode_anchor(different_head, response), different_head),
                        (encode_anchor(head,response[:-1]+bytes([response[-1]^1])),head),
                        (encode_anchor(head,b"invalid DER"),head)]:
        with pytest.raises(ValueError):
            verify_anchor(raw,target,None)
