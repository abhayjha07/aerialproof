from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import onnx
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra import numpy as hnp
from onnx import TensorProto, helper
from PIL import Image

from engine.dataset.auditor import DatasetAuditConfig, DatasetAuditor
from engine.dataset.embeddings import (
    EmbeddingExtractor,
    OnnxEmbeddingExtractor,
    SpectralSpatialEmbeddingExtractor,
)
from engine.dataset.floodnet import (
    discover_floodnet_samples,
    generate_synthetic_floodnet_samples,
    load_floodnet_manifest,
)
from engine.dataset.label_audit import audit_labels
from engine.dataset.models import DatasetSample
from engine.dataset.ood_shift import (
    OODDetector,
    compute_mmd_rbf,
    compute_psi,
    detect_distribution_shift,
)
from engine.dataset.trust import ContributorTrustTracker


def _build_tiny_onnx_embedder(onnx_path: Path, out_dim: int = 16) -> None:
    """Create a deterministic pure-ONNX `(N, 3, 32, 32) -> (N, out_dim)` model offline."""
    rng = np.random.default_rng(7)
    w_init = rng.normal(0.0, 0.25, size=(3, out_dim)).astype(np.float32)

    inp = helper.make_tensor_value_info("images", TensorProto.FLOAT, ["N", 3, 32, 32])
    out = helper.make_tensor_value_info("embeddings", TensorProto.FLOAT, ["N", out_dim])
    w_tensor = helper.make_tensor("W", TensorProto.FLOAT, [3, out_dim], w_init.ravel().tolist())

    gap = helper.make_node("GlobalAveragePool", inputs=["images"], outputs=["pooled"])
    squeeze_axes = helper.make_tensor("axes", TensorProto.INT64, [2], [2, 3])
    squeeze = helper.make_node("Squeeze", inputs=["pooled", "axes"], outputs=["vec"])
    matmul = helper.make_node("MatMul", inputs=["vec", "W"], outputs=["embeddings"])

    graph = helper.make_graph(
        [gap, squeeze, matmul],
        "tiny_aerial_embedder",
        [inp],
        [out],
        initializer=[w_tensor, squeeze_axes],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.checker.check_model(model)
    onnx.save(model, str(onnx_path))


def test_floodnet_loaders_and_synthetic_fixture(tmp_path: Path) -> None:
    samples = generate_synthetic_floodnet_samples(samples_per_class=2, image_size=64, seed=10)
    assert len(samples) == 8

    # Create standard FloodNet directory layout: train/train-org-img + train-label-img
    org_dir = tmp_path / "train" / "train-org-img"
    lbl_dir = tmp_path / "train" / "train-label-img"
    org_dir.mkdir(parents=True)
    lbl_dir.mkdir(parents=True)

    for idx, sample in enumerate(samples[:2]):
        img_file = org_dir / f"img_{idx:03d}.png"
        Image.fromarray(sample.load_rgb(), mode="RGB").save(img_file)
        # Mask filled with FloodNet class index 5 ("Water")
        mask = np.full((64, 64), 5, dtype=np.uint8)
        Image.fromarray(mask, mode="L").save(lbl_dir / f"img_{idx:03d}_lab.png")

    discovered = discover_floodnet_samples(tmp_path, splits=("train",))
    assert len(discovered) == 2
    assert all(s.label == "Water" for s in discovered)
    assert discovered[0].load_rgb().shape == (64, 64, 3)

    # Test CSV and JSON manifest loading
    csv_path = tmp_path / "manifest.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["sample_id", "image_path", "label", "contributor_id", "uav_id", "split"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "sample_id": "csv-01",
                "image_path": "train/train-org-img/img_000.png",
                "label": "Water",
                "contributor_id": "uav-op-1",
                "uav_id": "uav-1",
                "split": "train",
            }
        )
    csv_samples = load_floodnet_manifest(csv_path)
    assert len(csv_samples) == 1
    assert csv_samples[0].sample_id == "csv-01"
    assert csv_samples[0].load_rgb().shape == (64, 64, 3)

    json_path = tmp_path / "manifest.json"
    json_path.write_text(
        json.dumps(
            {
                "samples": [
                    {
                        "sample_id": "json-01",
                        "image_path": "train/train-org-img/img_001.png",
                        "label": "Water",
                        "contributor_id": "uav-op-2",
                        "uav_id": "uav-2",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    json_samples = load_floodnet_manifest(json_path)
    assert len(json_samples) == 1
    assert json_samples[0].contributor_id == "uav-op-2"
    assert json_samples[0].load_rgb().shape == (64, 64, 3)


def test_spectral_and_onnx_embedding_extractors(tmp_path: Path) -> None:
    samples = generate_synthetic_floodnet_samples(samples_per_class=3, image_size=64, seed=21)
    images = [s.load_rgb() for s in samples]

    spectral = SpectralSpatialEmbeddingExtractor(feature_dim=128)
    assert isinstance(spectral, EmbeddingExtractor)
    emb_a = spectral.extract(images)
    emb_b = spectral.extract(images)
    assert emb_a.shape == (len(images), 128)
    assert emb_a.dtype == np.float64
    assert np.allclose(emb_a, emb_b)
    assert np.allclose(np.linalg.norm(emb_a, axis=1), 1.0, atol=1e-9)

    onnx_path = tmp_path / "embedder.onnx"
    _build_tiny_onnx_embedder(onnx_path, out_dim=16)
    onnx_ext = OnnxEmbeddingExtractor(onnx_path)
    assert isinstance(onnx_ext, EmbeddingExtractor)
    emb_onnx = onnx_ext.extract(images)
    assert emb_onnx.shape == (len(images), 16)
    assert emb_onnx.dtype == np.float64
    assert np.allclose(np.linalg.norm(emb_onnx, axis=1), 1.0, atol=1e-6)


def test_ood_detector_separates_in_dist_from_outliers() -> None:
    ref_samples = generate_synthetic_floodnet_samples(
        samples_per_class=10, image_size=64, split="train", seed=100
    )
    in_dist_samples = generate_synthetic_floodnet_samples(
        samples_per_class=4, image_size=64, split="val", seed=202
    )

    # Create anomalous OOD outliers (extreme high-amplitude magenta/cyan static & inverted patterns)
    rng = np.random.default_rng(999)
    ood_samples: list[DatasetSample] = []
    for i in range(6):
        static = rng.integers(0, 256, size=(64, 64, 3), dtype=np.uint8)
        static[:, :, 0] = 250
        static[:, :, 1] = 5
        static[:, :, 2] = 245
        ood_samples.append(
            DatasetSample(
                sample_id=f"ood-{i}",
                contributor_id="contrib-rogue",
                uav_id="uav-rogue",
                split="val",
                image_rgb=static,
            )
        )

    extractor = SpectralSpatialEmbeddingExtractor(feature_dim=128)
    X_ref = extractor.extract([s.load_rgb() for s in ref_samples])
    y_ref = [str(s.label) for s in ref_samples]
    X_in = extractor.extract([s.load_rgb() for s in in_dist_samples])
    X_out = extractor.extract([s.load_rgb() for s in ood_samples])

    detector = OODDetector(knn_k=5, threshold_quantile=0.95, z_threshold=2.5).fit(X_ref, y_ref)
    in_scores = detector.score(
        X_in,
        sample_ids=[s.sample_id for s in in_dist_samples],
        contributor_ids=[s.contributor_id for s in in_dist_samples],
    )
    out_scores = detector.score(
        X_out,
        sample_ids=[s.sample_id for s in ood_samples],
        contributor_ids=[s.contributor_id for s in ood_samples],
    )

    assert all(not item.is_ood for item in in_scores)
    assert all(item.is_ood for item in out_scores)

    mean_in_maha = float(np.mean([s.mahalanobis_distance for s in in_scores]))
    mean_out_maha = float(np.mean([s.mahalanobis_distance for s in out_scores]))
    mean_in_knn = float(np.mean([s.knn_cosine_distance for s in in_scores]))
    mean_out_knn = float(np.mean([s.knn_cosine_distance for s in out_scores]))

    assert mean_out_maha > mean_in_maha * 2.0
    assert mean_out_knn > mean_in_knn * 2.0


def test_distribution_shift_mmd_and_psi() -> None:
    extractor = SpectralSpatialEmbeddingExtractor(feature_dim=128)
    ref_samples = generate_synthetic_floodnet_samples(
        samples_per_class=10, image_size=64, split="train", seed=42
    )
    same_dist_samples = generate_synthetic_floodnet_samples(
        samples_per_class=10, image_size=64, split="val", seed=84
    )
    # Shifted distribution: strong radiometric overexposure/haze (+80 bias) & restricted class mix
    shifted_samples = generate_synthetic_floodnet_samples(
        samples_per_class=20,
        classes=("Building-flooded", "Water"),
        image_size=64,
        split="test",
        seed=77,
        radiometric_bias=80.0,
    )

    X_ref = extractor.extract([s.load_rgb() for s in ref_samples])
    X_same = extractor.extract([s.load_rgb() for s in same_dist_samples])
    X_shift = extractor.extract([s.load_rgb() for s in shifted_samples])

    same_report = detect_distribution_shift(X_ref, X_same, n_permutations=200, seed=42)
    assert same_report.mmd_squared < 0.05
    assert same_report.max_psi < 0.25
    assert same_report.shift_detected is False

    # Pure identical feature PSI check (< 0.1) vs shifted scalar feature (> 0.25)
    rng = np.random.default_rng(5)
    f_ref = rng.normal(0.0, 1.0, size=500)
    f_same = rng.normal(0.0, 1.0, size=500)
    f_shifted = rng.normal(1.8, 1.3, size=500)
    assert compute_psi(f_ref, f_same) < 0.1
    assert compute_psi(f_ref, f_shifted) > 0.25

    shift_report = detect_distribution_shift(
        X_ref,
        X_shift,
        ref_features={"brightness": np.mean([s.load_rgb() for s in ref_samples], axis=(1, 2, 3))},
        cand_features={"brightness": np.mean([s.load_rgb() for s in shifted_samples], axis=(1, 2, 3))},
        n_permutations=200,
        seed=42,
    )
    assert shift_report.mmd_squared > same_report.mmd_squared
    assert shift_report.max_psi > 0.25
    assert shift_report.permutation_p_value <= 0.05
    assert shift_report.shift_detected is True


def test_confident_learning_detects_label_flips() -> None:
    classes = ["Water", "Grass", "Building", "Road"]
    n_per_class = 10
    n_total = len(classes) * n_per_class

    sample_ids = [f"s-{i:03d}" for i in range(n_total)]
    contrib_ids = ["contrib-a" if i < 34 else "contrib-bad" for i in range(n_total)]
    true_labels = [classes[i // n_per_class] for i in range(n_total)]

    # Build confident predicted probabilities matching true labels.
    P_pred = np.full((n_total, len(classes)), 0.03, dtype=np.float64)
    for i, lbl in enumerate(true_labels):
        P_pred[i, classes.index(lbl)] = 0.91

    # Deliberately flip 6 observed labels (indices 2, 12, 22, 32, 35, 38).
    flipped_indices = {2, 12, 22, 32, 35, 38}
    y_obs = list(true_labels)
    for idx in flipped_indices:
        true_cls_idx = classes.index(true_labels[idx])
        y_obs[idx] = classes[(true_cls_idx + 1) % len(classes)]

    summary = audit_labels(sample_ids, contrib_ids, y_obs, P_pred, class_names=classes)
    assert summary.suspected_flip_count == len(flipped_indices)
    assert abs(summary.estimated_label_noise_rate - (len(flipped_indices) / n_total)) < 1e-9

    flagged_indices = {
        i for i, item in enumerate(summary.items) if item.suspected_flip
    }
    assert flagged_indices == flipped_indices
    for idx in flipped_indices:
        item = summary.items[idx]
        assert item.suggested_label == true_labels[idx]
        assert item.label_quality_score < 0.1

    # Off-diagonal entries in confident_joint must be non-zero.
    cj = np.array(summary.confident_joint, dtype=np.float64)
    off_diag_sum = float(np.sum(cj) - np.trace(cj))
    assert off_diag_sum > 0.0
    assert summary.items[0].confident_joint == summary.confident_joint


def test_contributor_beta_binomial_trust_and_quarantine() -> None:
    alpha_0, beta_0 = 1.0, 9.0
    tracker = ContributorTrustTracker(
        alpha_prior=alpha_0,
        beta_prior=beta_0,
        quarantine_threshold=0.35,
        min_samples_for_quarantine=5,
    )

    # Clean contributor: 20 clean samples, 0 flagged
    for _ in range(20):
        tracker.record("contrib-clean", flagged=False)

    # Rogue contributor: 16 bad, 4 clean
    for _ in range(16):
        tracker.record("contrib-rogue", flagged=True)
    for _ in range(4):
        tracker.record("contrib-rogue", flagged=False)

    # Low-sample contributor: 1 bad out of 1 (< min_samples_for_quarantine=5) -> not quarantined yet
    tracker.record("contrib-new", flagged=True)

    clean_prof = tracker.get_profile("contrib-clean")
    rogue_prof = tracker.get_profile("contrib-rogue")
    new_prof = tracker.get_profile("contrib-new")

    # Verify exact closed-form Beta-Binomial math
    assert clean_prof.alpha == alpha_0 + 0.0
    assert clean_prof.beta == beta_0 + 20.0
    exp_clean_mean = 1.0 / 30.0
    exp_clean_var = (1.0 * 29.0) / ((30.0 ** 2) * 31.0)
    assert abs(clean_prof.posterior_risk_mean - exp_clean_mean) < 1e-12
    assert abs(clean_prof.posterior_variance - exp_clean_var) < 1e-12
    assert clean_prof.quarantined is False

    assert rogue_prof.alpha == alpha_0 + 16.0
    assert rogue_prof.beta == beta_0 + 4.0
    exp_rogue_mean = 17.0 / 30.0
    exp_rogue_var = (17.0 * 13.0) / ((30.0 ** 2) * 31.0)
    assert abs(rogue_prof.posterior_risk_mean - exp_rogue_mean) < 1e-12
    assert abs(rogue_prof.posterior_variance - exp_rogue_var) < 1e-12
    assert rogue_prof.posterior_risk_mean > clean_prof.posterior_risk_mean
    assert rogue_prof.quarantined is True

    assert new_prof.quarantined is False


def test_dataset_auditor_end_to_end() -> None:
    ref_samples = generate_synthetic_floodnet_samples(
        samples_per_class=8,
        image_size=64,
        split="train",
        contributor_ids=("contrib-clean",),
        seed=11,
    )
    clean_cand = generate_synthetic_floodnet_samples(
        samples_per_class=4,
        image_size=64,
        split="val",
        contributor_ids=("contrib-clean",),
        seed=22,
    )

    auditor = DatasetAuditor(config=DatasetAuditConfig(mmd_permutations=100))
    clean_report = auditor.audit(ref_samples, clean_cand)
    assert clean_report.overall_verdict == "PASS"
    assert clean_report.ood_count == 0
    assert clean_report.quarantined_contributors == []

    # Build contaminated candidate batch from rogue contributor (OOD static + flipped labels)
    rng = np.random.default_rng(777)
    rogue_samples: list[DatasetSample] = []
    for i in range(8):
        noisy = rng.integers(0, 256, size=(64, 64, 3), dtype=np.uint8)
        noisy[:, :, 0] = 250
        noisy[:, :, 1] = 10
        noisy[:, :, 2] = 240
        rogue_samples.append(
            DatasetSample(
                sample_id=f"rogue-{i}",
                contributor_id="contrib-rogue",
                uav_id="uav-rogue",
                split="val",
                image_rgb=noisy,
                label="Water",
            )
        )

    mixed_cand = clean_cand + rogue_samples
    classes = sorted({str(s.label) for s in ref_samples})
    probs = np.full((len(mixed_cand), len(classes)), 0.02, dtype=np.float64)
    for idx, s in enumerate(mixed_cand):
        if s.contributor_id == "contrib-clean":
            probs[idx, classes.index(str(s.label))] = 0.94
        else:
            # Model strongly predicts "Grass" while rogue labeled all as "Water"
            probs[idx, classes.index("Grass")] = 0.94

    bad_report = auditor.audit(
        ref_samples, mixed_cand, predicted_probabilities=probs, class_names=classes
    )
    assert bad_report.overall_verdict == "FAIL"
    assert bad_report.ood_count >= 8
    assert "contrib-rogue" in bad_report.quarantined_contributors
    assert bad_report.label_audit is not None
    assert bad_report.label_audit.suspected_flip_count >= 8


@given(
    X=hnp.arrays(
        dtype=np.float64,
        shape=st.tuples(st.integers(2, 12), st.integers(2, 6)),
        elements=st.floats(-10.0, 10.0, allow_nan=False, allow_infinity=False),
    ),
    Y_rows=st.integers(2, 12),
    seed=st.integers(0, 10_000),
)
@settings(max_examples=75, deadline=None)
def test_mmd_rbf_non_negativity_and_symmetry_property(
    X: np.ndarray,
    Y_rows: int,
    seed: int,
) -> None:
    rng = np.random.default_rng(seed)
    Y = rng.uniform(-10.0, 10.0, size=(Y_rows, X.shape[1]))

    mmd_xy = compute_mmd_rbf(X, Y)
    mmd_yx = compute_mmd_rbf(Y, X)
    mmd_xx = compute_mmd_rbf(X, X)

    assert mmd_xy >= 0.0
    assert mmd_yx >= 0.0
    assert mmd_xx < 1e-12
    assert abs(mmd_xy - mmd_yx) < 1e-12


@given(
    alpha_prior=st.floats(0.1, 20.0, allow_nan=False, allow_infinity=False),
    beta_prior=st.floats(0.1, 20.0, allow_nan=False, allow_infinity=False),
    clean_count=st.integers(0, 200),
    bad_count=st.integers(0, 200),
)
@settings(max_examples=100, deadline=None)
def test_beta_binomial_posterior_bounds_and_formula_property(
    alpha_prior: float,
    beta_prior: float,
    clean_count: int,
    bad_count: int,
) -> None:
    tracker = ContributorTrustTracker(alpha_prior=alpha_prior, beta_prior=beta_prior)
    tracker.record("c1", flagged=False, count=clean_count)
    tracker.record("c1", flagged=True, count=bad_count)

    profile = tracker.get_profile("c1")
    alpha = alpha_prior + bad_count
    beta = beta_prior + clean_count
    expected_mean = alpha / (alpha + beta)
    expected_var = (alpha * beta) / (((alpha + beta) ** 2) * (alpha + beta + 1.0))

    assert 0.0 < profile.posterior_risk_mean < 1.0
    assert profile.posterior_variance > 0.0
    assert abs(profile.posterior_risk_mean - expected_mean) < 1e-12
    assert abs(profile.posterior_variance - expected_var) < 1e-12
