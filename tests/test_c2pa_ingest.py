import sys
from contextlib import nullcontext
from types import SimpleNamespace
from engine.forensics.c2pa_ingest import inspect_c2pa

segment = b"JP" + bytes(6) + bytes.fromhex("00000008") + b"jumb"
jpeg = b"\xff\xd8\xff\xeb" + (len(segment)+2).to_bytes(2,"big") + segment + b"\xff\xd9"


def test_jpeg_marker_boundaries(monkeypatch):
    monkeypatch.delenv("AERIALPROOF_C2PA_CA", raising=False)
    assert inspect_c2pa(b"\xff\xd8\xff\xd9").status == "absent"
    assert inspect_c2pa(jpeg).status == "present_unvalidated"
    assert inspect_c2pa(jpeg[:2]).status == "invalid"
    assert inspect_c2pa(b"\xff\xd8\xff\xda\x00\x10").status == "invalid"
    assert inspect_c2pa(jpeg[:11]).status == "invalid"


def test_sdk_adapter_with_explicit_reader_double(tmp_path,monkeypatch):
    class Reader:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def get_validation_state(self): return "Trusted"
        def get_active_manifest(self): return {"label":"test"}
        def is_embedded(self): return True
    cert = tmp_path/"trust"
    cert.write_text("-----BEGIN CERTIFICATE-----")
    monkeypatch.setenv("AERIALPROOF_C2PA_CA",str(cert))
    monkeypatch.setitem(sys.modules,"c2pa",SimpleNamespace(Reader=Reader,Context=SimpleNamespace(from_dict=nullcontext)))
    assert inspect_c2pa(jpeg).status == "validated"
    monkeypatch.setattr(Reader,"get_validation_state",lambda self:"Invalid")
    assert inspect_c2pa(jpeg).status == "invalid"
    monkeypatch.setattr(Reader, "get_validation_state", lambda self: "Valid")
    assertion = inspect_c2pa(jpeg)
    assert assertion.status == "present_unvalidated"
    assert "did not establish signer trust" in assertion.detail


def test_demo_absence_is_signed_and_annotated():
    from pathlib import Path
    import json
    demo = json.loads((Path(__file__).resolve().parents[1]/"web/public/demo/demo_snapshot.json").read_text())
    audits = [node for node in demo["dag"]["nodes"] if node["node_type"] == "ForensicAudit"]
    assert audits and all(node["payload"]["c2pa"]["status"] == "absent" for node in audits)
    sample = next(iter(demo["samples"].values()))
    axes = sample["confidence_map"]["axes"]
    assert any("C2PA absent" in reason for reason in axes["provenance"]["reasons"])
