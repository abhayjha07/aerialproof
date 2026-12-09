"""Real offline timestamp fixture. The private test CA exists only in tmp_path."""
import hashlib
import subprocess
import zipfile

import pytest

from engine.crypto.anchoring import ANCHOR_PATH, UNTRUSTED, encode_anchor, sth_bytes, verify_anchor
from engine.crypto.bundle import export_bundle, verify_bundle
from test_provenance import _build_full_mission_dag


def test_offline_timestamp_chain(tmp_path):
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
    with zipfile.ZipFile(path) as archive:
        assert archive.read(ANCHOR_PATH)
    assert verify_bundle(path).anchor_status == UNTRUSTED
    report = verify_bundle(path, tsa_ca=tmp_path/"root.pem")
    assert report.verified and report.anchor_status == "VERIFIED_OFFLINE", report.failures
    assert verify_bundle(path, tsa_ca=tmp_path/"tsa.pem").anchor_status == "invalid"
    report = verify_bundle(path, tsa_ca=tmp_path/"other.pem")
    assert not report.verified and report.anchor_status == "invalid"
    head = heads[0]
    different_head = head.model_copy(update={"root_hash":"a"*64})
    response = issue(head)
    for raw, target in [(encode_anchor(different_head, response), different_head),
                        (encode_anchor(head,response[:-1]+bytes([response[-1]^1])),head),
                        (encode_anchor(head,b"invalid DER"),head)]:
        with pytest.raises(ValueError):
            verify_anchor(raw,target,None)
