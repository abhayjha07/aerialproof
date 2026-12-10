from __future__ import annotations

import hashlib
import io
import json

import numpy as np
import pytest
from PIL import Image

from scripts import benchmark_benign_jpeg as bench


def _jpeg(size=(32, 24), *, seed=1):
    rng = np.random.default_rng(seed)
    pixels = rng.integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    exif = Image.Exif()
    exif[271] = "Test camera"
    output = io.BytesIO()
    Image.fromarray(pixels).save(output, format="JPEG", exif=exif, comment=b"test metadata")
    return output.getvalue()


def test_variants_are_reproducible_and_metadata_removal_does_not_reencode():
    # Extra bytes after EOI must survive the header-only operation.
    original = _jpeg() + b"test footer"
    first = dict(bench.variants(original))
    assert first == dict(bench.variants(original))
    assert first["untouched"] == original
    stripped = first["remove_header_metadata"]
    assert stripped != original
    assert stripped.endswith(b"test footer")
    with Image.open(io.BytesIO(original)) as control, Image.open(io.BytesIO(stripped)) as edited:
        assert control.getexif()[271] == "Test camera"
        assert not edited.getexif() and "comment" not in edited.info
        assert edited.tobytes() == control.tobytes()
        assert edited.quantization == control.quantization

    for name, size in (
        ("resize_half_export_q95", (16, 12)), ("resize_half_recompress_q80", (16, 12)),
        ("recompress_q60", (32, 24)), ("recompress_q80", (32, 24)), ("recompress_q95", (32, 24)),
    ):
        with Image.open(io.BytesIO(first[name])) as edited:
            assert edited.size == size
            assert edited.getexif()[271] == "Test camera"
    assert len({first[f"recompress_q{q}"] for q in (60, 80, 95)}) == 3
    with Image.open(io.BytesIO(first["resize_half_recompress_q80"])) as combined, Image.open(
        io.BytesIO(first["recompress_q80"])
    ) as q80:
        assert combined.quantization == q80.quantization


def _entry(name, raw, category):
    return bench.Photo(
        path=name, sha256=hashlib.sha256(raw).hexdigest(), source="Fixture source",
        attribution="Test suite", permission="Generated test image", source_category=category,
        origin_evidence="Declared test category for an offline benchmark fixture",
    )


def test_groups_variants_by_source_and_preserves_unavailable_checks(tmp_path, monkeypatch):
    monkeypatch.delenv("AERIALPROOF_C2PA_CA", raising=False)
    raw = _jpeg((12, 12))
    baseline = _entry("baseline.jpg", raw, "published_jpeg")
    monkeypatch.setattr(bench, "_baseline", lambda: iter([("repository_aerial", baseline, raw)]))

    extra_raw = _jpeg(seed=2) + b"test JPEG footer"
    extra = _entry("additional.jpg", extra_raw, "documented_camera_original")
    (tmp_path / extra.path).write_bytes(extra_raw)
    manifest = tmp_path / "input.json"

    def write_manifest(record):
        manifest.write_text(json.dumps({"schema_version": 1, "photos": [record.model_dump()]}), encoding="utf-8")

    write_manifest(extra)
    result = bench.run_benchmark(manifest)
    assert result["counts"] == {"originals": 2, "derived_variants": 12}
    assert len(result["rows"]) == 14
    for source in (baseline, extra):
        sequence = [r for r in result["rows"] if r["source_sha256"] == source.sha256]
        assert [r["transform"] for r in sequence] == [t.name for t in bench.TRANSFORMS]
        assert all(r["source_category"] == source.source_category for r in sequence)
        assert sequence[0]["output_sha256"] == source.sha256
        assert sequence[0]["paired_to_control"] is None
        assert sequence[0]["exif"] == "present"
        assert next(r for r in sequence if r["transform"] == "remove_header_metadata")["exif"] == "absent"

    resized = next(r for r in result["rows"] if r["source_sha256"] == baseline.sha256
                   and r["transform"] == "resize_half_export_q95")
    assert resized["checks"]["spatial_review"] is None
    assert resized["checks"]["srm_hint"] is None
    assert resized["checks"]["quality_review"] is None
    assert resized["paired_to_control"]["checks"]["spatial_review"] == "unavailable"
    assert resized["paired_to_control"]["checks"]["srm_hint"] == "unavailable"
    assert resized["checks"]["jpeg_trailing_data"] is False
    extra_rows = [r for r in result["rows"] if r["source_sha256"] == extra.sha256]
    assert extra_rows[0]["checks"]["jpeg_trailing_data"] is True
    assert extra_rows[0]["policy"]["hard_gates"] == ["HG_TRAILING_EOI_PAYLOAD"]
    q80 = next(r for r in extra_rows if r["transform"] == "recompress_q80")
    assert q80["paired_to_control"]["checks"]["jpeg_trailing_data"] == "removed"

    write_manifest(extra.model_copy(update={"sha256": "0" * 64}))
    with pytest.raises(ValueError, match="SHA-256 does not match"):
        bench.run_benchmark(manifest)
    (tmp_path / extra.path).write_bytes(raw)
    write_manifest(extra.model_copy(update={"sha256": baseline.sha256}))
    with pytest.raises(ValueError, match="duplicate original SHA-256"):
        bench.run_benchmark(manifest)


def test_hand_checked_summary_and_paired_transitions():
    def row(source, transform, trailing, spatial, gates=()):
        return {
            "source_sha256": source,
            "source_category": "published_jpeg",
            "transform": transform,
            "checks": {
                "jpeg_trailing_data": trailing,
                "other_forensic_review": spatial is True,
                "spatial_review": spatial,
                "container_review": False,
                "quality_review": None,
                "policy_escalation": bool(gates),
            },
            "forensic_flags": ([{"code": "SRM_NOISE_INCONSISTENCY", "layer": "spatial", "severity": "WARNING"}]
                              if spatial else []),
            "policy": {"hard_gates": [], "review_gates": list(gates)},
        }

    gate = "RG_SRM_NOISE_RESIDUAL"
    controls = [row("a", "untouched", False, False), row("b", "untouched", False, True, (gate,)),
                row("c", "untouched", False, True, (gate,))]
    edits = [row("a", "recompress_q80", False, True, (gate,)), row("b", "recompress_q80", False, False),
             row("c", "recompress_q80", None, None)]
    for control, edit in zip(controls, edits, strict=True):
        edit["paired_to_control"] = bench._pair(control, edit)

    recompressed, untouched = bench.summarize(controls + edits)
    assert recompressed["checks"]["jpeg_trailing_data"] == {"flagged": 0, "checked": 2, "rate": 0.0}
    assert recompressed["checks"]["quality_review"] == {"flagged": 0, "checked": 0, "rate": None}
    assert recompressed["checks"]["spatial_review"] == {"flagged": 1, "checked": 2, "rate": 0.5}
    assert recompressed["checks"]["policy_escalation"]["flagged"] == 1
    assert untouched["checks"]["policy_escalation"]["flagged"] == 2
    assert recompressed["policy_gate_counts"] == {gate: 1}
    assert recompressed["paired_counts"]["spatial_review"] == {"introduced": 1, "removed": 1, "unavailable": 1}
    assert edits[0]["paired_to_control"]["other_flags_introduced"] == ["SRM_NOISE_INCONSISTENCY"]
    assert edits[1]["paired_to_control"]["other_flags_removed"] == ["SRM_NOISE_INCONSISTENCY"]
    assert edits[2]["paired_to_control"]["other_flags_removed"] == []
