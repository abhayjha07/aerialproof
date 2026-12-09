from __future__ import annotations

import warnings
import zipfile
from pathlib import Path

import pytest

from engine.crypto.bundle import REQUIRED_ARCHIVE_MEMBERS, verify_bundle


def _archive(path: Path, extra: tuple[zipfile.ZipInfo | str, bytes] | None = None) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in REQUIRED_ARCHIVE_MEMBERS:
            zf.writestr(name, b"placeholder")
        if extra is not None:
            zf.writestr(extra[0], extra[1])
    return path


@pytest.mark.parametrize("name", ["../evil", "/etc/passwd", "C:/Windows/system.ini", "folder/../../evil"])
def test_bundle_rejects_unsafe_paths_before_reading(tmp_path: Path, name: str) -> None:
    report = verify_bundle(_archive(tmp_path / "unsafe.aproof", (name, b"x")))
    assert report.status == "INVALID"
    assert "Unsafe archive" in report.failures[0].reason


def test_bundle_rejects_duplicate_and_unlisted_entries(tmp_path: Path) -> None:
    path = tmp_path / "duplicate.aproof"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in REQUIRED_ARCHIVE_MEMBERS:
            zf.writestr(name, b"placeholder")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            zf.writestr("manifest.json", b"duplicate")
    report = verify_bundle(path)
    assert report.status == "INVALID" and "duplicate" in report.failures[0].reason.lower()
    extra = verify_bundle(_archive(tmp_path / "extra.aproof", ("extra.txt", b"x")))
    assert extra.status == "INVALID" and "unlisted" in extra.failures[0].reason.lower()


def test_bundle_rejects_symlink_and_compression_ratio_bomb(tmp_path: Path) -> None:
    link = zipfile.ZipInfo("link")
    link.create_system = 3
    link.external_attr = (0o120777 << 16)
    symlink = verify_bundle(_archive(tmp_path / "link.aproof", (link, b"target")))
    assert symlink.status == "INVALID" and "symlink" in symlink.failures[0].reason.lower()
    bomb = verify_bundle(_archive(tmp_path / "bomb.aproof", ("bomb.bin", b"0" * 20_000)))
    assert bomb.status == "INVALID" and "compression ratio" in bomb.failures[0].reason.lower()


def test_bundle_corrupt_bytes_return_structured_failure(tmp_path: Path) -> None:
    path = tmp_path / "garbage.aproof"
    path.write_bytes(b"not a zip archive")
    report = verify_bundle(path)
    assert report.status == "INVALID" and report.verified is False
    assert report.anchor_status == "Not checked"
    assert report.hashes_verified is None
    assert report.signatures_verified is None
    assert report.merkle_proofs_verified is None
    assert report.checks["archive_safety"] == "fail"
    assert report.checks["bundle_signature"] == "not_run"
    assert report.checks["timestamp_anchor"] == "not_run"
    assert report.failures and report.failures[0].layer == "archive"


def test_bundle_entry_count_entry_size_and_total_size_caps(tmp_path: Path, monkeypatch) -> None:
    import engine.crypto.bundle as bundle_module

    monkeypatch.setattr(bundle_module, "MAX_ARCHIVE_ENTRIES", 5)
    too_many = _archive(tmp_path / "count.aproof", ("sixth", b"x"))
    assert "entry count" in verify_bundle(too_many).failures[0].reason.lower()

    monkeypatch.setattr(bundle_module, "MAX_ARCHIVE_ENTRIES", 50)
    monkeypatch.setattr(bundle_module, "MAX_ARCHIVE_ENTRY_BYTES", 10)
    too_large = _archive(tmp_path / "entry.aproof")
    assert "exceeds 10 bytes" in verify_bundle(too_large).failures[0].reason

    monkeypatch.setattr(bundle_module, "MAX_ARCHIVE_ENTRY_BYTES", 25 * 1024 * 1024)
    monkeypatch.setattr(bundle_module, "MAX_ARCHIVE_TOTAL_BYTES", 10)
    too_much = _archive(tmp_path / "total.aproof")
    assert "uncompressed size" in verify_bundle(too_much).failures[0].reason.lower()


@pytest.mark.parametrize("name", ["./manifest.json", "x/../manifest.json", "x\\manifest.json", "manifest.json/"])
def test_alias_and_separator_rejection(tmp_path, name):
    report = verify_bundle(_archive(tmp_path/"alias.aproof",(name,b"")))
    assert not report.verified and report.failures[0].layer == "archive"


def test_empty_required_payload_rejected(tmp_path):
    path = tmp_path/"empty.aproof"
    with zipfile.ZipFile(path,"w") as archive:
        for name in REQUIRED_ARCHIVE_MEMBERS:
            archive.writestr(name,b"")
    assert verify_bundle(path).status == "INVALID"
