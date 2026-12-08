from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from engine.forensics.analyzer import ForensicsConfig, ForensicsEngine
from engine.forensics.container import analyze_container
from engine.forensics.kinematics import audit_kinematics, haversine_meters
from engine.forensics.models import DroneTelemetryFrame
from engine.forensics.perceptual import (
    BKTree,
    compute_dhash,
    compute_phash,
    hamming_distance,
)
from engine.forensics.quality import analyze_patch_quality
from engine.forensics.spatial import analyze_spatial, compute_ela, compute_srm_noise


def _make_textured_scene(width: int = 256, height: int = 256, seed: int = 42) -> np.ndarray:
    """Create a deterministic multi-scale terrain-like RGB scene with uniform mild noise."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    base_r = 110.0 + 45.0 * np.sin(xx / 18.0) * np.cos(yy / 22.0) + 20.0 * np.sin((xx + yy) / 7.0)
    base_g = 125.0 + 40.0 * np.cos(xx / 15.0) * np.sin(yy / 19.0) + 18.0 * np.cos((xx - yy) / 9.0)
    base_b = 95.0 + 35.0 * np.sin(xx / 25.0 + yy / 21.0) + 15.0 * np.sin(yy / 6.0)
    noise = rng.normal(0.0, 2.0, size=(height, width, 3))
    rgb = np.stack([base_r, base_g, base_b], axis=-1) + noise
    return np.clip(rgb, 0, 255).astype(np.uint8)


def _encode_jpeg(rgb: np.ndarray, *, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def _make_telemetry(
    *,
    frame_id: str,
    uav_id: str = "uav-alpha",
    ts: str = "2026-12-07T12:00:00+00:00",
    lat: float = 34.0500,
    lon: float = -117.2500,
    alt_m: float = 150.0,
    exif_xmp: dict[str, object] | None = None,
) -> DroneTelemetryFrame:
    return DroneTelemetryFrame(
        frame_id=frame_id,
        uav_id=uav_id,
        contributor_id="operator-01",
        timestamp_utc=ts,
        lat=lat,
        lon=lon,
        alt_m=alt_m,
        gimbal_pitch_deg=-45.0,
        gimbal_yaw_deg=120.0,
        gimbal_roll_deg=0.5,
        iso=200,
        shutter_s=0.001,
        exif_xmp=exif_xmp,
    )


def test_shared_dqt_database_nearest_lookup_is_informational() -> None:
    from engine.forensics.qtables import lookup_nearest_dqt

    exact = lookup_nearest_dqt([1] * 64)
    assert exact.severity == "INFO"
    assert exact.nearest_table
    assert exact.exact_match is True
    custom = lookup_nearest_dqt([7] * 64, metric="l2")
    assert custom.severity == "INFO"
    assert custom.distance >= 0
    assert custom.estimated_quality in range(50, 101)


def test_container_jpeg_trailing_bytes_dqt_anomaly_and_truncation() -> None:
    rgb = _make_textured_scene(128, 128)
    jpeg_bytes = _encode_jpeg(rgb, quality=90)

    # 1. Clean standard JPEG
    clean_res = analyze_container(jpeg_bytes)
    assert clean_res.decode_ok is True
    assert clean_res.is_jpeg is True
    assert clean_res.truncated is False
    assert clean_res.trailing_bytes_count == 0
    assert clean_res.eoi_offset == len(jpeg_bytes) - 2
    assert clean_res.dqt_anomaly is False
    assert len(clean_res.dqt_tables) >= 2
    assert all(t.matches_standard_ijg for t in clean_res.dqt_tables)
    assert clean_res.dqt_tables[0].estimated_quality == 90.0

    # 2. Trailing bytes appended after 0xFFD9 EOI
    trailer = b"HIDDEN_PAYLOAD_AFTER_EOI_123456"
    appended = jpeg_bytes + trailer
    trail_res = analyze_container(appended)
    assert trail_res.decode_ok is True
    assert trail_res.eoi_offset == len(jpeg_bytes) - 2
    assert trail_res.trailing_bytes_count == len(trailer)
    assert any(
        f.code == "JPEG_TRAILING_BYTES"
        and f.metrics["trailing_bytes_count"] == len(trailer)
        and f.metrics["eoi_offset"] == len(jpeg_bytes) - 2
        for f in trail_res.flags
    )

    # 3. Embedded thumbnail/payload containing its own 0xFFD8..0xFFD9 inside APP1 must NOT trip EOI!
    thumb_bytes = _encode_jpeg(_make_textured_scene(32, 32, seed=7), quality=75)
    app1_payload = b"http://ns.adobe.com/xap/1.0/\x00<xmp/>" + thumb_bytes
    app1_seg = b"\xff\xe1" + (len(app1_payload) + 2).to_bytes(2, "big") + app1_payload
    with_app1 = jpeg_bytes[:2] + app1_seg + jpeg_bytes[2:]
    app1_res = analyze_container(with_app1)
    assert app1_res.decode_ok is True
    assert app1_res.trailing_bytes_count == 0
    assert app1_res.eoi_offset == len(with_app1) - 2

    # 4. Non-standard / modified JPEG DQT table
    dqt_idx = jpeg_bytes.find(b"\xff\xdb")
    assert dqt_idx != -1
    mutated_dqt = bytearray(jpeg_bytes)
    # Modify an entry inside the first quantization table (skipping FF DB len_hi len_lo pq_tq).
    mutated_dqt[dqt_idx + 10] = 240 if mutated_dqt[dqt_idx + 10] != 240 else 200
    dqt_res = analyze_container(bytes(mutated_dqt))
    assert dqt_res.dqt_anomaly is False
    dqt_reference = next(f for f in dqt_res.flags if f.code == "JPEG_DQT_ANOMALY")
    assert dqt_reference.severity.value == "INFO"

    # 5. Truncated / corrupted byte streams caught cleanly without exceptions
    trunc_res = analyze_container(jpeg_bytes[:-80])
    assert trunc_res.decode_ok is False
    assert trunc_res.truncated is True
    assert any(f.code in ("IMAGE_DECODE_ERROR", "JPEG_TRUNCATED_STREAM") for f in trunc_res.flags)

    corrupt_res = analyze_container(b"NOT_AN_IMAGE_STREAM_AT_ALL")
    assert corrupt_res.decode_ok is False
    assert corrupt_res.truncated is True

    # 6. Metadata dimension mismatch flagged
    bad_meta = _make_telemetry(
        frame_id="meta-bad",
        exif_xmp={"ExifImageWidth": 1920, "ExifImageHeight": 1080},
    )
    meta_res = analyze_container(jpeg_bytes, telemetry=bad_meta)
    assert meta_res.metadata_dimension_mismatch is True
    assert any(f.code == "DIMENSION_MISMATCH" for f in meta_res.flags)


def test_spatial_ela_and_srm_detect_spliced_patch() -> None:
    clean_rgb = _make_textured_scene(256, 256, seed=11)
    clean_jpeg_bytes = _encode_jpeg(clean_rgb, quality=90)
    with Image.open(io.BytesIO(clean_jpeg_bytes)) as img:
        clean_decoded = np.asarray(img.convert("RGB"), dtype=np.uint8)

    clean_ela = compute_ela(clean_decoded, quality=90, grid_size=8)
    clean_srm = compute_srm_noise(clean_decoded, block_size=32)

    assert clean_ela.ela_map is not None
    assert isinstance(clean_ela.ela_map, np.ndarray)
    assert clean_ela.ela_map.dtype == np.float32
    assert clean_ela.ela_map.shape == (256, 256)
    assert float(clean_ela.ela_map.min()) >= 0.0
    assert float(clean_ela.ela_map.max()) <= 1.0

    # Create a spliced image: paste a sharp high-contrast / high-noise uncompressed patch
    # into the bottom-right quadrant of the Q=90 JPEG image.
    spliced_rgb = clean_decoded.copy()
    rng = np.random.default_rng(99)
    patch_noise = rng.normal(0.0, 28.0, size=(64, 64, 3))
    checker = np.indices((64, 64)).sum(axis=0) % 4 == 0
    patch = np.where(checker[..., None], 230.0, 30.0) + patch_noise
    spliced_rgb[176:240, 176:240] = np.clip(patch, 0, 255).astype(np.uint8)

    spliced_ela = compute_ela(spliced_rgb, quality=90, grid_size=8)
    spliced_srm = compute_srm_noise(spliced_rgb, block_size=32)

    assert spliced_ela.ela_block_max_to_median_ratio > clean_ela.ela_block_max_to_median_ratio * 2.0
    assert (
        spliced_ela.ela_cell_mean_max_to_median_ratio
        > clean_ela.ela_cell_mean_max_to_median_ratio * 2.0
    )
    assert spliced_srm.noise_inconsistency_ratio > clean_srm.noise_inconsistency_ratio * 3.0
    assert abs(spliced_srm.residual_excess_kurtosis) > abs(clean_srm.residual_excess_kurtosis)

    clean_spatial = analyze_spatial(clean_decoded)
    spliced_spatial = analyze_spatial(spliced_rgb)
    assert spliced_spatial.anomaly_score > clean_spatial.anomaly_score
    assert any(f.code == "ELA_SPLICE_ANOMALY" for f in spliced_spatial.flags)
    assert any(f.code == "SRM_NOISE_INCONSISTENCY" for f in spliced_spatial.flags)


def test_uav_aware_patch_sharpness_and_exposure_metrics() -> None:
    # Half calm uniform water (left 128 cols), half crisp high-frequency urban/terrain texture (right 128 cols).
    h, w = 256, 256
    half_water = np.full((h, w, 3), 120, dtype=np.uint8)
    yy, xx = np.mgrid[0:h, 0 : w // 2]
    checker = ((xx // 2 + yy // 2) % 2) * 180 + 35
    sharp_half = np.stack([checker, np.clip(checker * 0.9, 0, 255), np.clip(checker * 0.8, 0, 255)], axis=-1).astype(np.uint8)
    half_water[:, w // 2 :] = sharp_half

    water_res = analyze_patch_quality(half_water, grid_size=8, blur_p90_laplacian_threshold=50.0)
    assert water_res.p90_laplacian_var > water_res.mean_laplacian_var * 1.5
    assert water_res.p90_laplacian_var > 500.0
    assert water_res.p90_fft_high_freq_ratio > 0.20
    assert not any(f.code == "GLOBAL_BLUR_DETECTED" for f in water_res.flags)

    # Genuinely blurred image must score low on p90 sharpness and trigger GLOBAL_BLUR_DETECTED.
    blurred = cv2.GaussianBlur(half_water, (25, 25), sigmaX=8.0)
    blur_res = analyze_patch_quality(blurred, grid_size=8, blur_p90_laplacian_threshold=50.0)
    assert blur_res.p90_laplacian_var < 20.0
    assert blur_res.p90_fft_high_freq_ratio < water_res.p90_fft_high_freq_ratio
    assert any(f.code == "GLOBAL_BLUR_DETECTED" for f in blur_res.flags)

    # Overexposed whiteout frame triggers EXPOSURE_CLIPPING and LOW_LUMINANCE_ENTROPY.
    overexposed = np.full((128, 128, 3), 253, dtype=np.uint8)
    exp_res = analyze_patch_quality(overexposed, grid_size=8)
    assert exp_res.highlight_clip_fraction > 0.99
    assert exp_res.luminance_entropy_bits < 0.5
    assert any(f.code == "EXPOSURE_CLIPPING" for f in exp_res.flags)
    assert any(f.code == "LOW_LUMINANCE_ENTROPY" for f in exp_res.flags)


def test_perceptual_hashes_and_bktree_near_duplicate_retrieval() -> None:
    scene_a = _make_textured_scene(256, 256, seed=5)
    # Re-compressed JPEG (Q=55) + brightness shift (+25)
    recomp_bytes = _encode_jpeg(np.clip(scene_a.astype(np.int16) + 25, 0, 255).astype(np.uint8), quality=55)
    with Image.open(io.BytesIO(recomp_bytes)) as img:
        scene_a_recomp = np.asarray(img.convert("RGB"), dtype=np.uint8)

    # Slight 2-degree rotation of scene_a
    center = (128.0, 128.0)
    rot_mat = cv2.getRotationMatrix2D(center, 2.0, 1.0)
    scene_a_rot = cv2.warpAffine(scene_a, rot_mat, (256, 256), borderMode=cv2.BORDER_REFLECT_101)

    # Completely unrelated scene (radial rings + diagonal stripes)
    yy, xx = np.mgrid[0:256, 0:256].astype(np.float64)
    r = np.sqrt((xx - 128.0) ** 2 + (yy - 128.0) ** 2)
    unrelated = np.stack(
        [
            128.0 + 120.0 * np.cos(r / 4.0),
            128.0 + 120.0 * np.sin((xx - yy) / 5.0),
            128.0 + 120.0 * np.cos((xx + 2.0 * yy) / 8.0),
        ],
        axis=-1,
    ).clip(0, 255).astype(np.uint8)

    ph_a = compute_phash(scene_a)
    ph_recomp = compute_phash(scene_a_recomp)
    ph_rot = compute_phash(scene_a_rot)
    ph_unrel = compute_phash(unrelated)

    dh_a = compute_dhash(scene_a)
    dh_recomp = compute_dhash(scene_a_recomp)
    dh_unrel = compute_dhash(unrelated)

    assert hamming_distance(ph_a, ph_recomp) <= 4
    assert hamming_distance(ph_a, ph_rot) <= 10
    assert hamming_distance(dh_a, dh_recomp) <= 4
    assert hamming_distance(ph_a, ph_unrel) > hamming_distance(ph_a, ph_recomp)
    assert hamming_distance(dh_a, dh_unrel) > hamming_distance(dh_a, dh_recomp)

    tree = BKTree()
    tree.insert("scene-a-recomp", ph_recomp)
    tree.insert("scene-a-rot", ph_rot)
    tree.insert("unrelated", ph_unrel)
    assert len(tree) == 3

    hits = tree.query(ph_a, max_distance=10)
    hit_ids = [item_id for item_id, _, _ in hits]
    assert "scene-a-recomp" in hit_ids
    assert "scene-a-rot" in hit_ids
    assert "unrelated" not in hit_ids
    assert hits == sorted(hits, key=lambda x: (x[2], x[0], x[1]))


@given(
    a=st.integers(min_value=0, max_value=(1 << 64) - 1),
    b=st.integers(min_value=0, max_value=(1 << 64) - 1),
    c=st.integers(min_value=0, max_value=(1 << 64) - 1),
)
@settings(max_examples=100, deadline=None)
def test_hamming_distance_metric_axioms_property(a: int, b: int, c: int) -> None:
    assert hamming_distance(a, a) == 0
    assert hamming_distance(a, b) == hamming_distance(b, a)
    assert hamming_distance(a, c) <= hamming_distance(a, b) + hamming_distance(b, c)


@given(
    entries=st.lists(
        st.tuples(
            st.text(min_size=1, max_size=12, alphabet="abcdef0123456789"),
            st.integers(min_value=0, max_value=(1 << 64) - 1),
        ),
        min_size=1,
        max_size=40,
        unique_by=lambda pair: pair[0],
    ),
    query_hash=st.integers(min_value=0, max_value=(1 << 64) - 1),
    max_dist=st.integers(min_value=0, max_value=64),
)
@settings(max_examples=75, deadline=None)
def test_bktree_matches_brute_force_property(
    entries: list[tuple[str, int]],
    query_hash: int,
    max_dist: int,
) -> None:
    tree = BKTree()
    for item_id, hv in entries:
        tree.insert(item_id, hv)

    tree_results = tree.query(query_hash, max_dist)
    brute_results = sorted(
        [
            (item_id, hv, hamming_distance(query_hash, hv))
            for item_id, hv in entries
            if hamming_distance(query_hash, hv) <= max_dist
        ],
        key=lambda x: (x[2], x[0], x[1]),
    )
    assert tree_results == brute_results


def test_kinematics_realistic_vs_jump_oob_and_clock_reversal() -> None:
    t0 = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
    # Realistic 15 m/s flight (~0.00135 deg lat in 10 s ≈ 150 m) and 1 m/s climb.
    realistic_frames = [
        _make_telemetry(
            frame_id="f1",
            ts=t0.isoformat(),
            lat=34.0000,
            lon=-117.0000,
            alt_m=100.0,
        ),
        _make_telemetry(
            frame_id="f2",
            ts=(t0 + timedelta(seconds=10)).isoformat(),
            lat=34.00135,
            lon=-117.0000,
            alt_m=110.0,
        ),
        _make_telemetry(
            frame_id="f3",
            ts=(t0 + timedelta(seconds=20)).isoformat(),
            lat=34.00270,
            lon=-117.0000,
            alt_m=115.0,
        ),
    ]
    res_ok = audit_kinematics(realistic_frames)
    assert res_ok.valid is True
    assert res_ok.frames_checked == 3
    assert res_ok.transitions_checked == 2
    assert 14.0 <= res_ok.max_observed_horiz_speed_mps <= 16.0
    assert res_ok.flags == []

    # 1. Sudden ~15 km jump in 1 second (~0.135 deg lat ≈ 15,011 m)
    jump_frames = [
        realistic_frames[0],
        _make_telemetry(
            frame_id="f_jump",
            ts=(t0 + timedelta(seconds=1)).isoformat(),
            lat=34.1350,
            lon=-117.0000,
            alt_m=100.0,
        ),
    ]
    expected_dist = haversine_meters(34.0000, -117.0000, 34.1350, -117.0000)
    assert 14_500.0 < expected_dist < 15_500.0
    res_jump = audit_kinematics(jump_frames)
    assert res_jump.valid is False
    assert res_jump.max_observed_jump_meters == expected_dist
    assert res_jump.max_observed_horiz_speed_mps == expected_dist
    assert any(
        f.code == "TELEPORTATION_JUMP" and f.metrics["distance_meters"] == expected_dist
        for f in res_jump.flags
    )
    assert any(
        f.code == "IMPLAUSIBLE_HORIZONTAL_SPEED"
        and f.metrics["horiz_speed_mps"] == expected_dist
        for f in res_jump.flags
    )

    # 2. Out-of-range coordinates flagged with exact lat/lon
    oob_frames = [
        _make_telemetry(frame_id="f_oob", lat=95.5, lon=-192.25, alt_m=120.0),
    ]
    res_oob = audit_kinematics(oob_frames)
    assert res_oob.valid is False
    assert any(
        f.code == "COORDINATE_OUT_OF_RANGE"
        and f.metrics["lat"] == 95.5
        and f.metrics["lon"] == -192.25
        for f in res_oob.flags
    )

    # 3. Clock reversal in telemetry stream flagged with exact dt_seconds
    rev_frames = [
        _make_telemetry(frame_id="f_a", ts=(t0 + timedelta(seconds=20)).isoformat()),
        _make_telemetry(frame_id="f_b", ts=(t0 + timedelta(seconds=5)).isoformat()),
    ]
    res_rev = audit_kinematics(rev_frames)
    assert res_rev.valid is False
    assert any(
        f.code == "CLOCK_REVERSAL" and f.metrics["dt_seconds"] == -15.0
        for f in res_rev.flags
    )


def test_forensics_engine_end_to_end_pipeline() -> None:
    engine = ForensicsEngine()
    rgb = _make_textured_scene(256, 256, seed=77)
    # Add realistic optical-PSF terrain structures across the frame.
    for y in range(16, 256, 32):
        for x in range(16, 256, 32):
            cv2.rectangle(
                rgb,
                (x, y),
                (x + 14, y + 14),
                (200, 210, 195),
                thickness=2,
                lineType=cv2.LINE_AA,
            )
    rgb = cv2.GaussianBlur(rgb, (3, 3), sigmaX=0.65)
    jpeg_bytes = _encode_jpeg(rgb, quality=92)

    t0 = datetime(2026, 12, 7, 14, 0, 0, tzinfo=timezone.utc)
    f1 = _make_telemetry(frame_id="mission-f1", ts=t0.isoformat(), lat=34.1000, lon=-117.1000)
    f2 = _make_telemetry(
        frame_id="mission-f2",
        ts=(t0 + timedelta(seconds=10)).isoformat(),
        lat=34.1012,
        lon=-117.1000,
    )

    report_clean = engine.analyze_image(jpeg_bytes, telemetry=f1)
    assert report_clean.container.decode_ok is True
    assert report_clean.spatial_tampering is not None
    assert report_clean.patch_quality is not None
    assert report_clean.perceptual_hashes is not None
    assert report_clean.kinematics is not None
    assert report_clean.flags == []
    assert report_clean.risk_summary.verdict == "PASS"
    assert len(report_clean.model_dump_json()) > 100

    # Custom ForensicsConfig threshold override check
    strict_engine = ForensicsEngine(ForensicsConfig(blur_p90_laplacian_threshold=1e9))
    assert any(
        f.code == "GLOBAL_BLUR_DETECTED"
        for f in strict_engine.analyze_image(jpeg_bytes).flags
    )

    # Submitting a re-compressed duplicate frame under a different frame_id triggers near-duplicate match.
    dup_bytes = _encode_jpeg(rgb, quality=70)
    report_dup = engine.analyze_image(dup_bytes, telemetry=f2, trajectory_history=[f1])
    assert report_dup.perceptual_hashes is not None
    assert len(report_dup.perceptual_hashes.near_duplicates) >= 1
    assert any(f.code == "NEAR_DUPLICATE_FOUND" for f in report_dup.flags)

    # Submitting trailing-byte tampered image + teleporting telemetry yields FAIL verdict.
    tampered_bytes = jpeg_bytes + b"\xde\xad\xbe\xef" * 10
    f_bad = _make_telemetry(
        frame_id="mission-f3",
        ts=(t0 + timedelta(seconds=11)).isoformat(),
        lat=34.3000,
        lon=-117.1000,
    )
    report_fail = engine.analyze_image(tampered_bytes, telemetry=f_bad, trajectory_history=[f1, f2])
    assert report_fail.risk_summary.verdict == "FAIL"
    assert report_fail.risk_summary.overall_risk_score >= 0.70
    assert any(f.code == "JPEG_TRAILING_BYTES" for f in report_fail.flags)
    assert any(f.code == "TELEPORTATION_JUMP" for f in report_fail.flags)
