from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from blake3 import blake3

from api.store import MissionStore
from engine.attacks import pipeline
from engine.attacks.benchmark import _SAMPLE_SIGNALS, _score_images, run_adversarial_benchmark
from engine.attacks.pipeline import MissionRunner
from engine.crypto.bundle import verify_bundle
from engine.crypto.signing import load_public_key_pem
from engine.policy.models import EvidenceConfidenceMap
from engine.provenance.ledger import CustodyLedger
from engine.provenance.models import ProvenanceNode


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


def test_mission_binds_exact_source_bytes_and_links_the_derived_road_crop(tmp_path, monkeypatch) -> None:
    sources = tmp_path / "sources"
    shutil.copytree(Path(__file__).resolve().parents[1] / "assets/demo_uav", sources)
    source = sources / "urban_01_ontario_interchange.jpg"
    raw = source.read_bytes()
    digest = {"sha256": hashlib.sha256(raw).hexdigest(), "blake3": blake3(raw).hexdigest()}
    mission_root = tmp_path / "missions"
    mission_dir = mission_root / "receipt-order"

    def persisted_source() -> ProvenanceNode:
        ledger = CustodyLedger(mission_dir / "custody.db")
        key = load_public_key_pem((mission_dir / "public_key.pem").read_bytes())
        assert ledger.verify_chain(key).verified
        receipts = [ProvenanceNode.model_validate_json(event.raw_node_json) for event in ledger.list_entries()]
        assert len(receipts) == 11
        assert all(node.actor_id == "mission-ingest" for node in receipts)
        receipt = next(node for node in receipts if node.payload["filename"] == source.name)
        assert receipt.verify_signature(key)
        assert receipt.payload["digest"] == digest
        assert not (mission_dir / "mission.aproof").exists()
        return receipt

    load_rgb = pipeline._load_rgb_640x480
    checked_at_decode: list[str] = []

    def replace_source_after_read(received: bytes):
        if not checked_at_decode:
            checked_at_decode.append(persisted_source().node_hash)
        if received == raw:
            shutil.copyfile(sources / "urban_02_belleville_interchange.jpg", source)
        return load_rgb(received)

    monkeypatch.setattr(pipeline, "_load_rgb_640x480", replace_source_after_read)

    fit_model = pipeline.train_real_aerial_floodnet_onnx
    checked_at_fit: list[str] = []

    def observe_fit(*args, **kwargs):
        checked_at_fit.append(persisted_source().node_hash)
        return fit_model(*args, **kwargs)

    monkeypatch.setattr(pipeline, "train_real_aerial_floodnet_onnx", observe_fit)

    analyzed: dict[str, bytes] = {}
    analyze_image = pipeline.ForensicsEngine.analyze_image
    def observe_analysis(engine, data, *, frame_id, **kwargs):
        analyzed[frame_id] = data
        return analyze_image(engine, data, frame_id=frame_id, **kwargs)
    monkeypatch.setattr(pipeline.ForensicsEngine, "analyze_image", observe_analysis)

    mission = MissionRunner(mission_root).run_mission(mission_id=mission_dir.name, real_images_dir=sources)
    bundle = Path(mission.bundle_path)
    assert verify_bundle(bundle, trusted_pubkey_path=bundle.with_name("public_key.pem")).verified
    with ZipFile(bundle) as archive:
        nodes = json.loads(archive.read("dag_nodes.json"))
    source_node = next(node for node in nodes if (
        node["node_type"] == "RawArtifact" and node["payload"]["filename"] == source.name
    ))
    assert source_node["actor_id"] == "mission-ingest"
    assert source_node["parent_hashes"] == []
    assert source_node["payload"]["byte_size"] == len(raw)
    assert source_node["payload"]["digest"] == digest
    assert source.read_bytes() != raw
    assert checked_at_decode == checked_at_fit == [source_node["node_hash"]]

    by_id = {node["payload"]["artifact_id"]: node for node in nodes if node["node_type"] == "RawArtifact"}
    original_frame, crop = by_id["smp-006"], by_id["smp-008"]
    assert analyzed["smp-006"] == raw
    assert original_frame["payload"]["digest"] == digest
    crop_bytes = analyzed["smp-008"]
    assert crop["payload"]["digest"] == {
        "sha256": hashlib.sha256(crop_bytes).hexdigest(), "blake3": blake3(crop_bytes).hexdigest(),
    }
    assert crop["payload"]["digest"] != digest
    for frame in (original_frame, crop):
        assert frame["parent_hashes"] == [source_node["node_hash"]]

    ledger = CustodyLedger(Path(mission.ledger_db_path))
    assert ledger.verify_chain(load_public_key_pem(mission.public_key_pem)).verified
    events = {event.node_hash: event for event in ledger.list_entries()}
    source_event = events[source_node["node_hash"]]
    assert json.loads(source_event.raw_node_json) == source_node
    assert source_event.seq < events[crop["node_hash"]].seq


def test_signed_candidate_tensor_matches_the_real_onnx_runtime_feed(tmp_path, monkeypatch):
    sources = Path(__file__).resolve().parents[1] / "assets/demo_uav"
    apply_preprocess = pipeline.apply_preprocess
    runtime_run = pipeline.ort.InferenceSession.run
    prepared = []
    captured = []

    def watch_preprocess(images, spec):
        tensor = apply_preprocess(images, spec)
        if images.shape[0] == 12:  # 4 classes × 3 mission frames; training has 120 views.
            prepared.append((images, tensor))
        return tensor

    def watch_run(session, output_names, input_feed, run_options=None):
        for name, tensor in input_feed.items():
            if any(tensor is prepared_tensor for _, prepared_tensor in prepared):
                assert len(input_feed) == 1
                assert tensor.flags.c_contiguous
                captured.append((name, tensor.shape, tensor.tobytes(order="C")))
        return runtime_run(session, output_names, input_feed, run_options)

    monkeypatch.setattr(pipeline, "apply_preprocess", watch_preprocess)
    monkeypatch.setattr(pipeline.ort.InferenceSession, "run", watch_run)
    mission = MissionRunner(tmp_path).run_mission(real_images_dir=sources, enabled_attacks=("splice",))
    [(rgb_batch, _)] = prepared
    [(name, shape, tensor_bytes)] = captured
    assert shape == (12, 3, 64, 64)

    # Independent v1 encoder for this ASCII/integer header and the captured bytes.
    encoding = {
        "version": "aerialproof.onnx-feed/v1",
        "memory_order": "C",
        "inputs": [{
            "name": name, "dtype": "float32", "byte_order": sys.byteorder,
            "shape": list(shape), "layout": "NCHW",
        }],
    }
    header = json.dumps(encoding, sort_keys=True, separators=(",", ":")).encode("utf-8")
    wire = len(header).to_bytes(8, "big") + header + tensor_bytes
    digest = {"sha256": hashlib.sha256(wire).hexdigest(), "blake3": blake3(wire).hexdigest()}

    bundle = Path(mission.bundle_path)
    assert verify_bundle(bundle, trusted_pubkey_path=bundle.with_name("public_key.pem")).verified
    with ZipFile(bundle) as archive:
        nodes = json.loads(archive.read("dag_nodes.json"))
    by_hash = {node["node_hash"]: node for node in nodes}
    for index, sample in enumerate(mission.samples):
        inference = by_hash[sample.inference_node_hash]
        preproc = by_hash[inference["payload"]["input_artifact_hash"]]
        assert preproc["node_hash"] in inference["parent_hashes"]
        assert preproc["payload"]["output_digest"] == digest
        assert preproc["payload"]["tensor_binding"] == {"encoding": encoding, "batch_index": index}
        rgb = rgb_batch[index].tobytes(order="C")
        assert preproc["payload"]["input_digest"] == {
            "sha256": hashlib.sha256(rgb).hexdigest(), "blake3": blake3(rgb).hexdigest(),
        }
        assert preproc["payload"]["parameters"]["layout"] == "NCHW"
        model = by_hash[inference["payload"]["model_registration_hash"]]
        assert model["node_type"] == "ModelRegistration"
        assert any(model["node_hash"] in by_hash[parent]["parent_hashes"] for parent in inference["parent_hashes"])
        forensic = by_hash[preproc["parent_hashes"][0]]
        assert forensic["parent_hashes"] == [sample.raw_artifact_node_hash]

    crop = next(sample for sample in mission.samples if sample.sample_id == "smp-008")
    frame = by_hash[crop.raw_artifact_node_hash]
    [origin] = [by_hash[parent] for parent in frame["parent_hashes"]]
    raw = (sources / "urban_01_ontario_interchange.jpg").read_bytes()
    assert origin["payload"]["digest"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert frame["payload"]["digest"] != origin["payload"]["digest"]


@pytest.mark.parametrize("failure_stage", ["fit", "policy"])
def test_failed_real_mission_retains_receipts_without_publishing_bundle(tmp_path, monkeypatch, failure_stage):
    sources = Path(__file__).resolve().parents[1] / "assets/demo_uav"
    store = MissionStore(tmp_path, max_missions=1)

    def fail_downstream(*args, **kwargs):
        (mission_dir,) = (tmp_path / "missions").iterdir()
        assert not (mission_dir / "mission.aproof").exists()
        if failure_stage == "policy":
            assert len(list(mission_dir.glob(".bundle-*/bundle.pending"))) == 1
        raise RuntimeError(f"fixture {failure_stage} failed")

    if failure_stage == "fit":
        monkeypatch.setattr(pipeline, "train_real_aerial_floodnet_onnx", fail_downstream)
    else:
        monkeypatch.setattr(store._runner._policy_engine, "evaluate_mission", fail_downstream)
    with pytest.raises(RuntimeError, match=f"fixture {failure_stage} failed"):
        store.run_demo_mission(real_images_dir=sources)

    (mission_dir,) = (tmp_path / "missions").iterdir()
    assert not (mission_dir / "mission.aproof").exists()
    assert not list(mission_dir.glob(".bundle-*"))
    assert store.list_missions() == []
    with pytest.raises(KeyError, match="Unknown mission_id"):
        store.get_bundle_bytes(mission_dir.name)

    ledger = CustodyLedger(mission_dir / "custody.db")
    key = load_public_key_pem((mission_dir / "public_key.pem").read_bytes())
    assert ledger.verify_chain(key).verified
    nodes = [ProvenanceNode.model_validate_json(event.raw_node_json) for event in ledger.list_entries()]
    assert any(node.node_type == "FinalReport" for node in nodes) == (failure_stage == "policy")
    receipt = next(node for node in nodes if node.actor_id == "mission-ingest")
    raw = (sources / receipt.payload["filename"]).read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    assert receipt.payload["artifact_id"] == f"source:{mission_dir.name}:{sha256}"
    assert receipt.payload["digest"] == {"sha256": sha256, "blake3": blake3(raw).hexdigest()}
    assert receipt.verify_signature(key)
    with pytest.raises(FileExistsError, match="workspace already used"):
        MissionRunner(mission_dir.parent).run_mission(mission_id=mission_dir.name, real_images_dir=sources)
    assert ledger.verify_chain(key).event_count == len(nodes)


def test_adversarial_benchmark_split_suites_and_markdown_table(tmp_path: Path) -> None:
    report = run_adversarial_benchmark(seed=42, workspace_dir=tmp_path)
    assert len(report.scenarios) == 9
    assert report.scoring_version == 2
    assert report.clean_water_total > 0
    assert report.clean_water_escalations == 0

    assert {s.attack_name for s in report.deterministic_checks} == {
        "post_hoc_report_tamper", "silent_model_swap", "trailing_bytes", "telemetry_hash_tamper"
    }
    assert {s.attack_name for s in report.statistical_detection} == {
        "splice", "telemetry_spoof", "near_dup_flood", "ood_injection", "label_flip"
    }
    for scenario in report.deterministic_checks:
        check = scenario.integrity_check
        assert check is not None
        assert check.injected_rejections == check.injected_total == 1
        assert check.clean_rejections == 0
        assert check.clean_total > 0
        assert scenario.detector is None

    for scenario in report.statistical_detection:
        detector, policy = scenario.detector, scenario.policy_escalation
        assert detector is not None and policy is not None
        assert scenario.batch_shift_detected is not None
        assert detector.true_positives + detector.false_negatives == policy.true_positives + policy.false_negatives
        assert detector.false_positives + detector.true_negatives == policy.false_positives + policy.true_negatives
    by_name = {s.attack_name: s for s in report.scenarios}
    assert by_name["telemetry_spoof"].detector.recall == 1.0
    assert len(report.stage_latencies) == 6
    assert "Image detector signals" in report.markdown_table
    assert "Image policy escalation" in report.markdown_table
    assert "Deterministic integrity checks" in report.markdown_table
    assert "Batch shift (one result per run)" in report.markdown_table


def _policy_map(*review: str) -> EvidenceConfidenceMap:
    return EvidenceConfidenceMap(
        sample_id="fixture", contributor_id="fixture",
        decision="MANUAL_REVIEW_REQUIRED" if review else "VERIFIED_FOR_REVIEW",
        audit_status_notice="", policy_version="fixture", policy_digest="fixture",
        axes={}, review_triggers=list(review),
    )


def test_attribution_and_policy_use_symmetric_image_rules() -> None:
    signal = "RG_ELA_SPLICE_RESIDUAL"
    unrelated = "RG_GLOBAL_BLUR"
    batch = "RG_DATASET_SHIFT"
    detector, policy = _score_images([
        (True, _policy_map(unrelated)),
        (True, _policy_map(batch)),
        (True, _policy_map(signal, unrelated)),
        (False, _policy_map(batch)),
        (False, _policy_map(signal, unrelated)),
        (False, _policy_map()),
    ], (signal,))
    assert detector.model_dump() == dict(
        true_positives=1, false_positives=1, false_negatives=2, true_negatives=2,
        precision=0.5, recall=0.3333, f1=0.4,
    )
    assert policy.model_dump() == dict(
        true_positives=3, false_positives=2, false_negatives=0, true_negatives=1,
        precision=0.6, recall=1.0, f1=0.75,
    )


def test_unavailable_attribution_and_zero_denominators() -> None:
    rows = [(True, _policy_map("RG_DATASET_SHIFT"))]
    detector, policy = _score_images(rows, ())
    assert detector is None and policy.recall == 1.0
    detector, _ = _score_images(rows, ("RG_OOD_BORDERLINE",))
    assert detector.precision is None
    assert detector.recall == detector.f1 == 0.0
    detector, policy = _score_images([], ("RG_OOD_BORDERLINE",))
    for matrix in (detector, policy):
        assert matrix.precision is matrix.recall is matrix.f1 is None


def test_splice_attribution_excludes_srm_even_if_a_policy_escalated() -> None:
    detector, policy = _score_images([
        (True, _policy_map("RG_SRM_NOISE_RESIDUAL")),
        (True, _policy_map("RG_SRM_NOISE_RESIDUAL", "RG_ELA_SPLICE_RESIDUAL")),
    ], _SAMPLE_SIGNALS["splice"])
    assert detector.true_positives == detector.false_negatives == 1
    assert policy.true_positives == 2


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


def test_ap06_mission_routes_original_source_groups(tmp_path, monkeypatch) -> None:
    import cv2
    import numpy as np
    import onnxruntime as ort
    from PIL import Image

    from engine.model_audit.source_split import partition_model_sources

    corpus = _write_offline_real_corpus_fixture(tmp_path / "corpus")
    # Add independently authored fixture originals to reach five per class.
    rng = np.random.default_rng(217)
    for prefix, count in (("building", 2), ("grass", 2), ("road", 3), ("water", 2)):
        for index in range(count):
            image = rng.integers(0, 256, (480, 640, 3), dtype=np.uint8)
            Image.fromarray(image).save(corpus / f"{prefix}_z{index}.jpg")

    files = {
        "Building-non-flooded": [*sorted(corpus.glob("urban_*.jpg"))[2:4],
                                sorted(corpus.glob("flood_*.jpg"))[3], *sorted(corpus.glob("building_*.jpg"))],
        "Grass": [*sorted(corpus.glob("flood_*.jpg"))[:3], *sorted(corpus.glob("grass_*.jpg"))],
        "Road-non-flooded": [*sorted(corpus.glob("urban_*.jpg"))[:2], *sorted(corpus.glob("road_*.jpg"))],
        "Water": sorted(corpus.glob("water_*.jpg")),
    }
    sources = [(pipeline.hash_file(path).sha256, label) for label, paths in files.items() for path in paths]
    assignments, reason = partition_model_sources(sources, pipeline.MISSION_CLASSES, 42)
    assert reason is None
    assert partition_model_sources(reversed(sources + sources[:1]), pipeline.MISSION_CLASSES, 42) == (assignments, None)
    assert list(assignments.values()).count("train") == 4
    assert list(assignments.values()).count("calibration") == list(assignments.values()).count("evaluation") == 8

    observed = {}
    train = pipeline.train_real_aerial_floodnet_onnx
    audit = pipeline.ModelAuditor.audit

    def capture_train(path, samples, **kwargs):
        observed["train"] = list(samples)
        observed["fit"] = train(path, samples, **kwargs)
        return observed["fit"]

    def capture_temperature(logits, labels):
        observed["calibration"] = (logits.copy(), labels.copy())
        return 2.0

    def capture_audit(self, path, **kwargs):
        observed["audit"] = kwargs
        return audit(self, path, **kwargs)

    monkeypatch.setattr(pipeline, "train_real_aerial_floodnet_onnx", capture_train)
    monkeypatch.setattr(pipeline, "fit_temperature", capture_temperature)
    monkeypatch.setattr(pipeline.ModelAuditor, "audit", capture_audit)
    mission = MissionRunner(tmp_path / "mission").run_mission(real_images_dir=corpus, seed=42)
    path, preprocess, provenance = observed["fit"]
    fitted_sources = {sample.metadata["source_file_sha256"] for sample in observed["train"]}
    assert fitted_sources == {source for source, split in assignments.items() if split == "train"}
    assert all(sample.split == "train" for sample in observed["train"])
    assert provenance.inventory is not None
    assert provenance.inventory.sample_count == len(observed["train"])
    registration = next(n for n in mission.dag_nodes if n["node_type"] == "ModelRegistration")
    assert registration["payload"]["training_corpus_hash"] == provenance.training_corpus_hash

    session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    for split in ("calibration", "evaluation"):
        entries = [
            (pipeline.MISSION_CLASSES.index(label), candidate)
            for label, paths in files.items() for candidate in paths
            if assignments[pipeline.hash_file(candidate).sha256] == split
        ]
        images = np.stack([cv2.resize(pipeline._load_rgb_640x480(candidate.read_bytes()), (64, 64), interpolation=cv2.INTER_AREA)
                           for _, candidate in entries])
        logits = session.run(None, {preprocess.input_name: pipeline.apply_preprocess(images, preprocess)})[0]
        if split == "calibration":
            actual_logits, actual_labels = observed["calibration"]
        else:
            actual_logits, actual_labels = observed["audit"]["eval_logits"], observed["audit"]["eval_labels"]
            np.testing.assert_array_equal(observed["audit"]["eval_images_rgb"], images)
        np.testing.assert_allclose(actual_logits, logits, atol=1e-5, rtol=1e-5)
        np.testing.assert_array_equal(actual_labels, [label for label, _ in entries])
    assert observed["audit"]["calibration_temperature"] == 2.0
    assert mission.model_audit.calibration.optimal_temperature == 2.0
    assert sum(mission.model_audit.calibration.bin_counts) == 8


def test_ap06_small_corpus_has_no_held_out_metrics(tmp_path, monkeypatch) -> None:
    from collections import Counter

    corpus = _write_offline_real_corpus_fixture(tmp_path / "corpus")
    train = pipeline.train_real_aerial_floodnet_onnx

    def inspect_training(path, samples, **kwargs):
        source_frames = Counter(sample.metadata["source_file_sha256"] for sample in samples)
        road_parent = pipeline.hash_file(sorted(corpus.glob("urban_*.jpg"))[0]).sha256
        assert source_frames[road_parent] == 20
        assert set(source_frames.values()) == {10, 20}
        assert all(sample.split == "train" for sample in samples)
        return train(path, samples, **kwargs)

    def unexpected_fit(*args):
        raise AssertionError("No calibration fit should run on an insufficient corpus")

    monkeypatch.setattr(pipeline, "train_real_aerial_floodnet_onnx", inspect_training)
    monkeypatch.setattr(pipeline, "fit_temperature", unexpected_fit)
    audit = MissionRunner(tmp_path / "mission").run_mission(real_images_dir=corpus).model_audit
    assert audit.calibration is None
    assert audit.canary is not None and audit.canary.passed
    assert audit.evaluation_population.stress_population == "in_sample"
    assert audit.evaluation_population.unavailable_reason
    counts = audit.evaluation_population.splits
    assert (counts["train"].source_count, counts["train"].sample_count) == (11, 120)
    assert all(counts[split].source_count == counts[split].sample_count == 0
               for split in ("calibration", "evaluation"))
