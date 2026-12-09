from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from onnx import TensorProto, helper, numpy_helper, save_model
from PIL import Image

from cli import evaluate, holdout
from cli.aerialproof import main
from cli.evaluation_manifest import ROOT
from engine.attacks import pipeline
from engine.model_audit import calibration
from engine.policy.loader import load_policy


CLASSES = ["Building-non-flooded", "Grass", "Road-non-flooded", "Water"]
COLORS = [(205, 55, 55), (55, 205, 55), (55, 55, 205), (55, 55, 55)]


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def _write_model(path):
    # A hand-built color classifier. There is no fitting on any fixture image.
    centers = np.asarray(COLORS, dtype=np.float32) / 255
    graph = helper.make_graph(
        [
            helper.make_node("ReduceMean", ["pixels"], ["mean"], axes=[2, 3], keepdims=0),
            helper.make_node("Gemm", ["mean", "weights", "bias"], ["scores"]),
        ],
        "fixed color prototypes",
        [helper.make_tensor_value_info("pixels", TensorProto.FLOAT, [1, 3, 32, 32])],
        [helper.make_tensor_value_info("scores", TensorProto.FLOAT, [1, 4])],
        [
            numpy_helper.from_array(centers.T, "weights"),
            numpy_helper.from_array(-0.5 * (centers**2).sum(axis=1), "bias"),
        ],
    )
    save_model(helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)], ir_version=8), path)


def _inventory(samples):
    return {
        "schema_version": 1,
        "dataset": "Synthetic plumbing fixture",
        "version": "1",
        "source": "Generated offline",
        "license": "Fixture",
        "attribution": "AerialProof test suite",
        "samples": samples,
        "exclusions": {"ambiguous label": 2},
    }


@pytest.fixture
def cohort(tmp_path):
    rng = np.random.default_rng(121)
    development = tmp_path / "development"
    images = tmp_path / "evaluation"
    development.mkdir()
    images.mkdir()

    def record(root, name, label, group, split, color):
        path = root / f"{name}.jpg"
        texture = rng.integers(-40, 41, (16, 16, 1)).repeat(4, axis=0).repeat(4, axis=1)
        Image.fromarray((texture + COLORS[color]).astype(np.uint8)).save(path, quality=90)
        return {
            "path": path.name, "sha256": _sha(path), "label": CLASSES[label], "split": split,
            "group": group, "group_evidence": "Fixture scene ID", "label_evidence": "Test oracle",
        }

    holdout_path = tmp_path / "holdout.json"
    payload = _inventory([
        record(images, f"image-{index}", label, group, "evaluation", color)
        for index, (label, group, color) in enumerate([
            (0, "scene-a", 0), (1, "scene-a", 2), (1, "scene-b", 1),
            (2, "scene-c", 2), (3, "scene-d", 3),
        ])
    ])
    _write(holdout_path, payload)
    development_path = tmp_path / "development.json"
    _write(development_path, _inventory([
        record(development, "train", 0, "train-scene", "train", 0),
        record(development, "calibration", 1, "calibration-scene", "calibration", 1),
    ]))
    model = tmp_path / "frozen.onnx"
    _write_model(model)
    config = tmp_path / "frozen.json"
    _write(config, {
        "schema_version": 1,
        "classes": CLASSES,
        "model_sha256": _sha(model),
        "development_manifest_sha256": _sha(development_path),
        "policy_digest": load_policy()[1],
        "preprocess": {"input_name": "pixels", "target_width": 32, "target_height": 32},
        "provenance": "Hand-built ONNX test model and simulated development inventory for wiring only.",
    })
    args = [
        "evaluate", "--image-root", str(images), "--development-manifest", str(development_path),
        "--development-root", str(development), "--model", str(model), "--frozen-config", str(config),
    ]
    return args, holdout_path, payload, images, development


def _run(cohort, capsys, *extra, manifest: Path | None = None):
    args, path, *_ = cohort
    code = main([*args, "--holdout-manifest", str(manifest or path), *extra])
    return code, json.loads(capsys.readouterr().out)


def test_cli_scores_external_inputs_without_fitting_or_calibrating(cohort, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("Holdout must not enter the fixture, model fitting, or calibration paths")

    monkeypatch.setattr(evaluate, "evaluate_protocol", forbidden)
    monkeypatch.setattr(pipeline.MissionRunner, "run_mission", forbidden)
    monkeypatch.setattr(pipeline.LogisticRegression, "fit", forbidden)
    monkeypatch.setattr(pipeline, "fit_temperature", forbidden)
    monkeypatch.setattr(calibration, "fit_temperature", forbidden)

    with monkeypatch.context() as preflight_only:
        preflight_only.setattr(holdout.ort, "InferenceSession", forbidden)
        code, checked = _run(cohort, capsys, "--check-holdout")
    assert code == 0, checked
    assert checked["status"] == "preflight_passed" and checked["metrics"] is None
    assert checked["holdout_manifest_sha256"] == _sha(cohort[1])
    assert checked["counts"]["train"]["images"] == checked["counts"]["calibration"]["images"] == 1
    assert checked["counts"]["evaluation"]["groups"] == 4
    assert checked["counts"]["evaluation"]["by_class"]["Grass"] == {"images": 2, "groups": 2}
    assert checked["counts"]["evaluation"]["by_group"]["scene-a"] == {
        "images": 2, "by_class": {"Building-non-flooded": 1, "Grass": 1},
    }
    assert checked["overlap"]["development_images_checked"] == 2
    assert checked["overlap"]["exact_and_perceptual_matches"] == []

    out = cohort[1].with_name("result.json")
    code, result = _run(cohort, capsys, "--approve-holdout", checked["approval_sha256"], "--out", str(out))
    assert code == 0, result
    assert result == json.loads(out.read_text())
    assert result["status"] == "scored"
    assert result["exclusions"] == {"ambiguous label": 2}
    assert result["policy"]["applied_to_scores"] is False
    metrics = result["metrics"]
    assert metrics["overall"] == {"correct": 4, "images": 5, "accuracy": 0.8}
    assert metrics["by_class"]["Grass"] == metrics["by_group"]["scene-a"] == {
        "correct": 1, "images": 2, "accuracy": 0.5,
    }
    assert metrics["confusion"]["Grass"]["Road-non-flooded"] == 1
    assert not metrics["uncertainty"]["available"]
    assert metrics["calibration_metrics"] is metrics["attack_detector_metrics"] is None


@pytest.mark.parametrize(("reference", "kind"), [("calibration", "exact"), ("train", "review_perceptual_match")])
def test_cli_rejects_development_overlap(cohort, capsys, reference, kind):
    _, manifest, payload, images, development = cohort
    source = development / f"{reference}.jpg"
    entry = payload["samples"][0]
    target = images / entry["path"]
    if kind == "exact":
        target.write_bytes(source.read_bytes())
    else:
        with Image.open(source) as image:
            image.save(target, quality=75)
        assert _sha(target) != _sha(source)
    entry["sha256"] = _sha(target)
    _write(manifest, payload)

    code, result = _run(cohort, capsys, "--check-holdout")
    assert code == 1
    assert "Holdout preflight blocked" in result["error"]
    assert kind in result["error"] and f"{reference}.jpg ({reference})" in result["error"]


@pytest.mark.parametrize(("change", "error"), [
    ({"sha256": "0" * 64}, "SHA-256 differs"),
    ({"label": "Flooded"}, "Unmapped classifier label"),
    ({"group": "unknown"}, "Missing flight, scene or event evidence"),
    ({"group": "calibration-scene"}, "crosses split boundaries"),
    ({"label_evidence": ""}, "requires label_evidence"),
    ({"split": "train"}, "must all use split 'evaluation'"),
])
def test_cli_rejects_invalid_holdout_rows(cohort, capsys, change, error):
    _, manifest, payload, *_ = cohort
    payload["samples"][0].update(change)
    _write(manifest, payload)
    code, result = _run(cohort, capsys, "--check-holdout")
    assert code == 1
    assert error in result["error"]


def test_cli_rejects_committed_empty_candidate_and_unsupported_schema(cohort, capsys):
    candidate = ROOT / "docs/evaluation/floodnet-supervised-v1.0.manifest.json"
    code, result = _run(cohort, capsys, "--check-holdout", manifest=candidate)
    assert code == 1
    assert "holdout manifest is empty" in result["error"]

    _, manifest, payload, *_ = cohort
    _write(manifest, {**payload, "schema_version": 2})
    code, result = _run(cohort, capsys, "--check-holdout")
    assert code == 1
    assert "schema_version" in result["error"]


def test_cli_requires_current_preflight_without_mixing_modes(cohort, capsys):
    code, result = _run(cohort, capsys, "--check-holdout", "--corpus", str(cohort[3]))
    assert code == 1
    assert "separately from --fixture and --corpus" in result["error"]

    code, result = _run(cohort, capsys, "--approve-holdout", "0" * 64)
    assert code == 1
    assert "does not match this preflight" in result["error"]


def test_cli_rejects_incompatible_frozen_model_preprocessing(cohort, capsys):
    args, *_ = cohort
    config = Path(args[args.index("--frozen-config") + 1])
    payload = json.loads(config.read_bytes())
    payload["preprocess"]["target_width"] = 64
    _write(config, payload)

    code, result = _run(cohort, capsys, "--check-holdout")
    assert code == 1
    assert "Model input must accept a float32 image tensor of shape (1, 3, 32, 64)" in result["error"]
