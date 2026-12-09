from __future__ import annotations

from pathlib import Path

from engine.attacks.benchmark import run_adversarial_benchmark
from engine.attacks.pipeline import MissionRunner


def test_mission_runner_clean_baseline_and_all_attacks(tmp_path: Path) -> None:
    runner = MissionRunner(tmp_path)
    clean_art = runner.run_mission(seed=42, enabled_attacks=())
    assert clean_art.bundle_verification.verified is True
    assert clean_art.ledger_verified is True
    assert clean_art.policy_report.decision_counts["VERIFIED_FOR_REVIEW"] == len(clean_art.samples)

    # Combined multi-attack mission detects all injected vectors cleanly.
    multi_art = runner.run_mission(
        seed=42,
        enabled_attacks=[
            "splice",
            "trailing_bytes",
            "telemetry_spoof",
            "near_dup_flood",
            "ood_injection",
            "label_flip",
        ],
    )
    assert multi_art.bundle_verification.verified is True
    assert multi_art.ledger_verified is True
    assert multi_art.policy_report.decision_counts["INSUFFICIENT_EVIDENCE"] >= 5
    assert multi_art.policy_report.decision_counts["MANUAL_REVIEW_REQUIRED"] >= 1
    assert "contrib-flipper" in multi_art.policy_report.quarantined_contributors


def test_adversarial_benchmark_split_suites_and_markdown_table(tmp_path: Path) -> None:
    report = run_adversarial_benchmark(seed=42, workspace_dir=tmp_path)
    assert len(report.scenarios) == 9
    assert report.clean_water_false_positive_rate <= 0.15
    assert report.overall_detection_rate >= 0.90

    by_name = {sc.attack_name: sc for sc in report.scenarios}
    for name, sc in by_name.items():
        assert sc.f1 >= 0.85, f"Scenario {name} F1={sc.f1} below 0.85"

    assert {s.attack_name for s in report.deterministic_guarantees} == {
        "post_hoc_report_tamper", "silent_model_swap", "trailing_bytes", "telemetry_hash_tamper"
    }
    assert {s.attack_name for s in report.statistical_detection} == {
        "splice", "telemetry_spoof", "near_dup_flood", "ood_injection", "label_flip"
    }
    assert not ({s.attack_name for s in report.deterministic_guarantees} & {s.attack_name for s in report.statistical_detection})
    assert len(report.deterministic_guarantees) + len(report.statistical_detection) == len(report.scenarios)
    assert all(s.f1 == 1.0 for s in report.deterministic_guarantees)
    assert all(s.n == s.injected_count and s.recall == 1.0 for s in report.deterministic_guarantees)
    # Statistical metrics are synthetic baseline checks, not generalization guarantees.
    for hard_name in (
        "trailing_bytes",
        "telemetry_spoof",
    ):
        assert by_name[hard_name].f1 == 1.0, f"{hard_name} F1={by_name[hard_name].f1}"

    assert len(report.stage_latencies) == 6
    assert "Deterministic (by construction)" in report.markdown_table
    assert "| Detection |" in report.markdown_table
    assert "| 1.000 | 1.000 |" in report.markdown_table
    assert "Single-seed synthetic baseline" in report.markdown_table
    assert "bootstrap 95% CIs" in report.markdown_table
    for name in by_name:
        assert f"`{name}`" in report.markdown_table


def _write_offline_real_corpus_fixture(root: Path) -> Path:
    import numpy as np
    from PIL import Image

    root.mkdir(parents=True, exist_ok=True)
    specs = {
        "flood": (4, (45, 110, 70)),
        "urban": (4, (140, 125, 118)),
        "water": (3, (28, 76, 136)),
        "ood": (3, (210, 40, 190)),
    }
    for prefix, (count, base_rgb) in specs.items():
        for i in range(count):
            arr = np.zeros((480, 640, 3), dtype=np.uint8)
            arr[:, :, 0] = (base_rgb[0] + i * 5) % 256
            arr[:, :, 1] = (base_rgb[1] + i * 3) % 256
            arr[:, :, 2] = (base_rgb[2] + i * 7) % 256
            arr[100:200, 150:250, :] = np.clip(arr[100:200, 150:250, :] + 18, 0, 255)
            Image.fromarray(arr, mode="RGB").save(root / f"{prefix}_{i:02d}_fixture.jpg", format="JPEG", quality=92)
    return root


def test_ap04_training_corpus_inventory_provenance(tmp_path: Path) -> None:
    import hashlib
    import json
    import zipfile

    import numpy as np

    from engine.attacks.pipeline import train_real_aerial_floodnet_onnx
    from engine.crypto.jcs import canonicalize
    from engine.crypto.signing import load_public_key_pem
    from engine.dataset.models import DatasetSample
    from engine.model_audit.models import PreprocessSpec
    from engine.provenance.models import ProvenanceNode
    from engine.provenance.training_provenance import (
        LEGACY_PLACEHOLDER_CORPUS_HASH,
        TRAINING_CORPUS_INVENTORY_SCHEMA,
        UNKNOWN_TRAINING_PROVENANCE,
        interpret_training_corpus_hash,
    )

    # 1. Analytical baseline (no real training corpus) must record unknown provenance, not placeholder.
    synth_art = MissionRunner(tmp_path / "synth").run_mission(seed=42, enabled_attacks=())
    synth_reg = next(n for n in synth_art.dag_nodes if n["node_type"] == "ModelRegistration")
    assert synth_reg["payload"]["training_corpus_hash"] == UNKNOWN_TRAINING_PROVENANCE
    assert synth_reg["payload"]["hyperparameters"]["training_provenance"]["status"] == "unknown"

    # 2. Identical real corpus across distinct host paths must yield identical signed training_corpus_hash.
    corpus_a = _write_offline_real_corpus_fixture(tmp_path / "machine_a" / "corpus")
    corpus_b = _write_offline_real_corpus_fixture(tmp_path / "machine_b" / "nested" / "corpus")

    art_a = MissionRunner(tmp_path / "run_a").run_mission(
        seed=42, enabled_attacks=("splice",), real_images_dir=corpus_a, samples_per_class=2
    )
    art_b = MissionRunner(tmp_path / "run_b").run_mission(
        seed=42, enabled_attacks=("splice",), real_images_dir=corpus_b, samples_per_class=2
    )

    reg_a = next(n for n in art_a.dag_nodes if n["node_type"] == "ModelRegistration")
    reg_b = next(n for n in art_b.dag_nodes if n["node_type"] == "ModelRegistration")
    assert reg_a["payload"]["training_corpus_hash"] == reg_b["payload"]["training_corpus_hash"]
    assert reg_a["payload"]["training_corpus_hash"] != LEGACY_PLACEHOLDER_CORPUS_HASH
    assert reg_a["payload"]["training_corpus_hash"] != UNKNOWN_TRAINING_PROVENANCE

    with zipfile.ZipFile(art_a.bundle_path, "r") as zf:
        bundled_nodes = json.loads(zf.read("dag_nodes.json").decode("utf-8"))
        bundled_pub = load_public_key_pem(zf.read("public_key.pem"))
    bundled_reg_raw = next(n for n in bundled_nodes if n["node_type"] == "ModelRegistration")
    bundled_reg_node = ProvenanceNode.model_validate(bundled_reg_raw)
    assert bundled_reg_node.verify_hash()
    assert bundled_reg_node.verify_signature(bundled_pub)
    assert bundled_reg_raw["payload"]["training_corpus_hash"] == reg_a["payload"]["training_corpus_hash"]
    interpreted = interpret_training_corpus_hash(
        bundled_reg_raw["payload"]["training_corpus_hash"],
        bundled_reg_raw["payload"]["hyperparameters"],
    )
    assert interpreted["provenance_status"] == "recorded_inventory"
    assert interpreted["known_inputs"] is True

    # 3. Direct training-path checks: repeatability, enumeration reorder invariance,
    #    exclusion of filtered/eval samples, duplicate retention, and independent recomputation.
    rng = np.random.default_rng(7)
    base_samples: list[DatasetSample] = []
    for cls_idx, cls_name in enumerate(("Building-non-flooded", "Grass", "Road-non-flooded", "Water")):
        for k in range(3):
            arr = np.full((64, 64, 3), 30 + cls_idx * 45 + k * 5, dtype=np.uint8)
            arr[8:24, 8:24, cls_idx % 3] = 220
            arr = np.clip(arr + rng.integers(0, 4, size=arr.shape, dtype=np.uint8), 0, 255).astype(np.uint8)
            base_samples.append(
                DatasetSample(
                    sample_id=f"tr-{cls_idx}-{k}",
                    contributor_id="ref",
                    uav_id="uav-train",
                    split="train",
                    image_path=Path(f"/host/alpha/tr_{cls_idx}_{k}.png"),
                    image_rgb=arr,
                    label=cls_name,
                    metadata={"seed": 7, "variant": k},
                )
            )

    _, _, prov_orig = train_real_aerial_floodnet_onnx(tmp_path / "m_orig.onnx", base_samples, seed=42)
    _, _, prov_repeat = train_real_aerial_floodnet_onnx(tmp_path / "m_rep.onnx", base_samples, seed=42)
    assert prov_orig.training_corpus_hash == prov_repeat.training_corpus_hash
    assert prov_orig.inventory is not None
    assert prov_orig.inventory.schema_version == TRAINING_CORPUS_INVENTORY_SCHEMA
    assert (
        hashlib.sha256(canonicalize(prov_orig.inventory.canonical_payload())).hexdigest()
        == prov_orig.training_corpus_hash
    )

    # Re-enumerating same corpus (even from different host path prefix) preserves inventory digest,
    # while training_order records the different fit sequence separately.
    reordered = [
        s.model_copy(update={"image_path": Path(f"/other/machine/{s.image_path.name}")})
        for s in reversed(base_samples)
    ]
    _, _, prov_reordered = train_real_aerial_floodnet_onnx(tmp_path / "m_reord.onnx", reordered, seed=42)
    assert prov_reordered.training_corpus_hash == prov_orig.training_corpus_hash
    assert prov_orig.training_order is not None and prov_reordered.training_order is not None
    assert prov_reordered.training_order.sequence_digest != prov_orig.training_order.sequence_digest

    # Evaluation-only (`val`, `test`) and skipped (`label=None`) samples must not alter inventory digest.
    eval_extras = [
        base_samples[0].model_copy(update={"sample_id": "eval-1", "split": "val"}),
        base_samples[1].model_copy(update={"sample_id": "eval-2", "split": "test"}),
        base_samples[2].model_copy(update={"sample_id": "unlabeled-3", "label": None}),
    ]
    _, _, prov_with_eval = train_real_aerial_floodnet_onnx(
        tmp_path / "m_eval.onnx", [*base_samples, *eval_extras], seed=42
    )
    assert prov_with_eval.skipped_count == 3
    assert prov_with_eval.training_corpus_hash == prov_orig.training_corpus_hash

    # Keeping duplicates if training uses them must change the digest.
    _, _, prov_dup = train_real_aerial_floodnet_onnx(
        tmp_path / "m_dup.onnx", [*base_samples, base_samples[0]], seed=42
    )
    assert prov_dup.inventory is not None
    assert prov_dup.inventory.sample_count == len(base_samples) + 1
    assert prov_dup.training_corpus_hash != prov_orig.training_corpus_hash

    # Changing actual training image pixel changes digest.
    mutated_rgb = base_samples[0].load_rgb().copy()
    mutated_rgb[0, 0, 0] = (int(mutated_rgb[0, 0, 0]) + 17) % 256
    mutated_img_samples = [base_samples[0].model_copy(update={"image_rgb": mutated_rgb}), *base_samples[1:]]
    _, _, prov_img_chg = train_real_aerial_floodnet_onnx(tmp_path / "m_img.onnx", mutated_img_samples, seed=42)
    assert prov_img_chg.training_corpus_hash != prov_orig.training_corpus_hash

    # Changing a training label changes digest.
    mutated_lbl_samples = [base_samples[0].model_copy(update={"label": "Water"}), *base_samples[1:]]
    _, _, prov_lbl_chg = train_real_aerial_floodnet_onnx(tmp_path / "m_lbl.onnx", mutated_lbl_samples, seed=42)
    assert prov_lbl_chg.training_corpus_hash != prov_orig.training_corpus_hash

    # Changing relevant preprocessing settings or seed changes digest.
    alt_prep = PreprocessSpec(
        input_name="images",
        target_width=64,
        target_height=64,
        channel_order="BGR",
        mean=[0.1, 0.2, 0.3],
        std=[1.0, 1.0, 1.0],
        scale_factor=1.0 / 255.0,
        layout="NCHW",
    )
    _, _, prov_prep_chg = train_real_aerial_floodnet_onnx(
        tmp_path / "m_prep.onnx", base_samples, seed=42, preprocess=alt_prep
    )
    assert prov_prep_chg.training_corpus_hash != prov_orig.training_corpus_hash

    _, _, prov_interp_chg = train_real_aerial_floodnet_onnx(
        tmp_path / "m_interp.onnx", base_samples, seed=42, resize_interpolation="bilinear"
    )
    assert prov_interp_chg.training_corpus_hash != prov_orig.training_corpus_hash

    _, _, prov_seed_chg = train_real_aerial_floodnet_onnx(tmp_path / "m_seed.onnx", base_samples, seed=99)
    assert prov_seed_chg.training_corpus_hash != prov_orig.training_corpus_hash
