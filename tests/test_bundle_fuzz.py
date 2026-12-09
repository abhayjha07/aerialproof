import tempfile
import zipfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

from engine.crypto.bundle import verify_bundle


@given(st.binary(max_size=2048), st.booleans())
@settings(max_examples=75, deadline=None)
def test_invalid_bytes_return_a_structured_result(data, in_archive):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "input.aproof"
        if in_archive:
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", data)
        else:
            path.write_bytes(data)
        report = verify_bundle(path)
        assert not report.verified and report.failures


def test_signed_inventory_rejections(tmp_path):
    import json
    from engine.crypto.bundle import export_bundle
    from engine.crypto.jcs import canonicalize
    from engine.crypto.signing import sign_bytes
    from test_provenance import _build_full_mission_dag

    dag, _, (signer, _) = _build_full_mission_dag()
    path = export_bundle(dag, signer, tmp_path/"inventory.aproof")
    with zipfile.ZipFile(path) as archive:
        files = {key: archive.read(key) for key in archive.namelist()}
    for mode in ("missing sha256", "missing blake3", "wrong blake3", "wrong size", "omit entry", "duplicate entry", "old version"):
        manifest = json.loads(files["manifest.json"])
        entries = manifest["entries"]
        if mode.startswith("missing"):
            del entries[0][mode.split()[1]]
        elif mode == "wrong blake3":
            entries[0]["blake3"] = "0"*64
        elif mode == "wrong size":
            entries[0]["size"] += 1
        elif mode == "omit entry":
            entries.pop()
        elif mode == "duplicate entry":
            entries.append(entries[0])
        else:
            manifest["schema_version"] = "1.0"
        data = canonicalize(manifest)
        altered = dict(files, **{"manifest.json":data, "bundle.sig":sign_bytes(signer,data,context="bundle_manifest").encode()})
        with zipfile.ZipFile(path,"w") as archive:
            for name, payload in altered.items():
                archive.writestr(name,payload)
        report = verify_bundle(path)
        assert not report.verified and report.failures, mode


@given(st.data())
@settings(max_examples=50, deadline=None)
def test_corrupted_local_records(case):
    source = Path(__file__).resolve().parents[1] / "web/public/demo/demo_mission.aproof"
    data = bytearray(source.read_bytes())
    with zipfile.ZipFile(source) as archive:
        member = case.draw(st.sampled_from(archive.infolist()))
    # Change a local CRC, declared size or filename while leaving its central
    # record and the rest of the signed archive intact.
    field = case.draw(st.sampled_from([range(14, 26), range(30, 30 + len(member.filename))]))
    offset = member.header_offset + case.draw(st.sampled_from(field))
    data[offset] ^= case.draw(st.integers(min_value=1, max_value=255))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "damaged.aproof"
        path.write_bytes(data)
        report = verify_bundle(path)
        assert not report.verified and report.failures
