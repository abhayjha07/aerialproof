"""Score a reviewed external cohort with a frozen ONNX classifier."""

from __future__ import annotations

import argparse
import hashlib
import io
from collections import defaultdict
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
import onnxruntime as ort
from onnx import TensorProto
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field

from cli.evaluation_manifest import Manifest, inspect_manifest, original_path
from engine.attacks.pipeline import MISSION_CLASSES
from engine.crypto.jcs import canonicalize, strict_json_loads
from engine.model_audit.canary import apply_preprocess
from engine.model_audit.identity import inspect_onnx_model
from engine.model_audit.models import PreprocessSpec, TensorSpec
from engine.policy.loader import load_policy

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class FrozenClassifier(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    model_sha256: Sha256
    development_manifest_sha256: Sha256
    policy_digest: Sha256
    classes: list[str]
    preprocess: PreprocessSpec
    provenance: str = Field(min_length=1)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _manifest(raw: bytes, description: str) -> Manifest:
    manifest = Manifest.model_validate(strict_json_loads(raw))
    if not manifest.samples:
        raise ValueError(f"The {description} manifest is empty. Add reviewed labeled images and source groups.")
    if any(not field.strip() for field in (
        manifest.dataset, manifest.version, manifest.source, manifest.license, manifest.attribution,
    )):
        raise ValueError(f"The {description} manifest requires dataset, version, source, license and attribution.")
    if any(not reason.strip() or count < 0 for reason, count in manifest.exclusions.items()):
        raise ValueError(f"The {description} exclusions require nonempty reasons and nonnegative counts.")
    return manifest


def _accepts_shape(tensor: TensorSpec, expected: tuple[int, ...]) -> bool:
    return len(tensor.shape) == len(expected) and all(
        isinstance(actual, str) or actual == size for actual, size in zip(tensor.shape, expected)
    )


def add_holdout_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--holdout-manifest", type=Path, help="Evaluate an external cohort with a frozen model.")
    parser.add_argument("--image-root", type=Path, help="Holdout image root.")
    parser.add_argument("--development-manifest", type=Path, help="Actual training and calibration inputs for the frozen model.")
    parser.add_argument("--development-root", type=Path, help="Development image root.")
    parser.add_argument("--model", type=Path, help="Frozen self-contained ONNX classifier.")
    parser.add_argument("--frozen-config", type=Path, help="JSON with model, development inventory and policy digests and preprocessing.")
    parser.add_argument("--policy", type=Path, help="Frozen policy YAML. Defaults to the repository policy.")
    approval = parser.add_mutually_exclusive_group()
    approval.add_argument("--check-holdout", action="store_true", help="Run offline preflight and print the approval SHA-256 without scoring.")
    approval.add_argument("--approve-holdout", metavar="SHA256", help="Score with the SHA-256 from a reviewed preflight.")


HOLDOUT_OPTIONS = (
    "image_root", "development_manifest", "development_root", "model", "frozen_config",
    "policy", "check_holdout", "approve_holdout",
)


def run_holdout(args: argparse.Namespace) -> dict:
    if args.fixture is not None or args.corpus is not None:
        raise ValueError("Use --holdout-manifest separately from --fixture and --corpus.")
    required = ("image_root", "development_manifest", "development_root", "model", "frozen_config")
    if missing := ["--" + key.replace("_", "-") for key in required if getattr(args, key) is None]:
        raise ValueError("Holdout mode requires " + ", ".join(missing))
    if not (args.check_holdout or args.approve_holdout):
        raise ValueError("Run with --check-holdout first, then supply the reviewed digest with --approve-holdout.")

    manifest_raw = args.holdout_manifest.read_bytes()
    manifest = _manifest(manifest_raw, "holdout")
    if any(entry.split != "evaluation" for entry in manifest.samples):
        raise ValueError("Holdout manifest rows must all use split 'evaluation'. Put fit inputs in --development-manifest.")
    if any(not (entry.label_evidence or "").strip() for entry in manifest.samples):
        raise ValueError("Every holdout row requires label_evidence for its approved classifier label.")

    config_raw = args.frozen_config.read_bytes()
    config = FrozenClassifier.model_validate(strict_json_loads(config_raw))
    if config.classes != list(MISSION_CLASSES):
        raise ValueError("The frozen classifier must declare the supported output class order: " + ", ".join(MISSION_CLASSES))
    if not config.provenance.strip():
        raise ValueError("Record how the frozen model and its complete development inventory were established.")
    development_raw = args.development_manifest.read_bytes()
    if _sha256(development_raw) != config.development_manifest_sha256:
        raise ValueError("Development manifest SHA-256 differs from the frozen configuration.")
    development = _manifest(development_raw, "development")
    if not any(entry.split == "train" for entry in development.samples) or any(
        entry.split == "evaluation" for entry in development.samples
    ):
        raise ValueError("The development manifest must enumerate training inputs and any validation or calibration inputs only.")

    policy, policy_digest = load_policy(args.policy)
    if policy_digest != config.policy_digest:
        raise ValueError("Policy digest differs from the frozen configuration. Supply the frozen YAML with --policy.")
    model = args.model.read_bytes()
    if _sha256(model) != config.model_sha256:
        raise ValueError("Model SHA-256 differs from the frozen configuration.")
    identity = inspect_onnx_model(args.model, config.preprocess)
    if identity.file_sha256 != config.model_sha256:
        raise ValueError("Model bytes changed during preflight.")
    if len(identity.inputs) != 1 or identity.inputs[0].name != config.preprocess.input_name or len(identity.outputs) != 1:
        raise ValueError("Expected one image input named by preprocessing and one classifier output.")
    image_input, = identity.inputs
    classifier_output, = identity.outputs
    height, width = config.preprocess.target_height, config.preprocess.target_width
    image_shape = (1, 3, height, width) if config.preprocess.layout == "NCHW" else (1, height, width, 3)
    if image_input.elem_type != TensorProto.FLOAT or not _accepts_shape(image_input, image_shape):
        raise ValueError(f"Model input must accept a float32 image tensor of shape {image_shape}.")
    if classifier_output.elem_type not in (TensorProto.FLOAT16, TensorProto.FLOAT, TensorProto.DOUBLE) or not (
        _accepts_shape(classifier_output, (1, len(config.classes)))
    ):
        raise ValueError("Model output must declare one floating-point score for each class, with batch size one supported.")

    preflight = inspect_manifest(
        manifest, args.image_root, args.development_root, development_manifest=development,
    )
    if preflight["blockers"]:
        context = "; ".join(preflight["blockers"])
        # Limit error size while identifying the files that need review.
        for pair in preflight["overlap_pairs"][:3]:
            context += f" {pair['kind']}: {pair['left']} ({pair['left_split']}) and {pair['right']} ({pair['right_split']})."
        raise ValueError(f"Holdout preflight blocked: {context}")

    digests = {
        "holdout_manifest_sha256": _sha256(manifest_raw),
        "frozen_config_sha256": _sha256(config_raw),
        "model_sha256": config.model_sha256,
        "preprocessing_sha256": identity.preprocess_digest,
        "development_manifest_sha256": config.development_manifest_sha256,
        "policy_digest": policy_digest,
    }
    approval = _sha256(canonicalize({"protocol_version": "ap19.holdout.v1", **digests}))
    report = {
        "protocol_version": "ap19.holdout.v1",
        "status": "preflight_passed",
        "approval_sha256": approval,
        **digests,
        "dataset": manifest.model_dump(exclude={"samples", "exclusions"}),
        "model_provenance": config.provenance,
        "classes": config.classes,
        "preprocessing": config.preprocess.model_dump(),
        "policy": {"applied_to_scores": False, "configuration": policy.model_dump(mode="json")},
        "counts": preflight["splits"],
        "exclusions": manifest.exclusions,
        "overlap": {
            "development_images_checked": preflight["reference_images"],
            "exact_and_perceptual_matches": preflight["overlap_pairs"],
            "phash_review_distance": preflight["phash_review_distance"],
            "scope": "Candidate inputs and the frozen producer-supplied development inventory",
            "limits": "File hashes and pHash can miss crops, changed viewpoints and some re-encodings. "
                      "Group identities, label evidence and inventory completeness rely on the supplied provenance.",
        },
        "metrics": None,
    }
    if args.check_holdout:
        return report
    if args.approve_holdout != approval:
        raise ValueError("Approved SHA-256 does not match this preflight. Review the current inputs with --check-holdout.")

    report["metrics"] = _score(model, config, manifest, args.image_root)
    report["runtime"] = {"onnxruntime": ort.__version__, "provider": "CPUExecutionProvider"}
    report["status"] = "scored"
    return report


def _score(model: bytes, config: FrozenClassifier, manifest: Manifest, image_root: Path) -> dict:
    # The scoring path only runs inference. It never invokes MissionRunner,
    # the model auditor, policy evaluation, or any fitting method.
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(model, sess_options=options, providers=["CPUExecutionProvider"])
    labels = config.classes
    confusion = {actual: dict.fromkeys(labels, 0) for actual in labels}
    by_group = defaultdict(lambda: {"correct": 0, "images": 0})
    for entry in sorted(manifest.samples, key=lambda row: row.path):
        raw = original_path(image_root, entry).read_bytes()
        if _sha256(raw) != entry.sha256:
            raise ValueError(f"SHA-256 changed before scoring {entry.path}. Rerun preflight.")
        with Image.open(io.BytesIO(raw)) as image:
            rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
        result, = session.run(None, {config.preprocess.input_name: apply_preprocess(rgb, config.preprocess)})
        logits = np.asarray(result)
        if logits.shape != (1, len(labels)) or not np.issubdtype(logits.dtype, np.floating) or not np.isfinite(logits).all():
            raise ValueError("Expected one finite floating-point classifier score for each declared class.")
        predicted = labels[int(np.argmax(logits[0]))]
        confusion[entry.label][predicted] += 1
        group = by_group[entry.group.strip()]
        group["correct"] += int(entry.label == predicted)
        group["images"] += 1

    def accuracy(correct: int, images: int) -> dict:
        return {"correct": correct, "images": images, "accuracy": correct / images}

    return {
        "interpretation": "Descriptive image-level classification on the supplied cohort",
        "decision_rule": "Argmax in frozen class order using CPU inference. No calibration or thresholds applied.",
        "overall": accuracy(sum(confusion[label][label] for label in labels), len(manifest.samples)),
        "by_class": {label: accuracy(confusion[label][label], sum(confusion[label].values())) for label in labels},
        "by_group": {name: accuracy(row["correct"], row["images"]) for name, row in sorted(by_group.items())},
        "confusion": confusion,
        "uncertainty": {"available": False, "reason": "The manifest does not specify a validated sampling design across independent groups."},
        "calibration_metrics": None,
        "attack_detector_metrics": None,
    }
