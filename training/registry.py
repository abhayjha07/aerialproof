"""Local-only scene inference. This module never changes signed mission registrations."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps
from scipy.special import softmax

from engine.model_audit.canary import apply_preprocess
from engine.model_audit.models import PreprocessSpec
from training.data import CLASSES, DOCS, sha
from training.sites_v3 import ARMS, MODELS, REPORT

BASE = Path(".local-models")
VERSIONS = ("baseline", "v2", "v3")


def resolve(version):
    if version == "baseline":
        info = json.loads((DOCS.parent / "naip-ap19.v1.frozen.json").read_bytes())
        return BASE / "baseline.onnx", {
            "sha256": info["model_sha256"],
            "threshold": None,
            "temperature": 1.0,
            "footprint_m": None,
        }
    if version not in VERSIONS:
        raise ValueError("Unknown model")
    record = json.loads(
        ((REPORT if version == "v3" else DOCS) / "selection.json").read_bytes()
    )
    if version == "v2":
        record["footprint_m"] = 8
        return BASE / "v2/run/candidate.onnx", record
    arm = record["arm"]
    if arm not in ARMS or record["footprint_m"] != (16 if arm == "D" else 8):
        raise ValueError("Invalid V3 registry entry")
    return MODELS / arm / "candidate.onnx", record


def tensor(image, version):
    im = ImageOps.exif_transpose(image).convert("RGB")
    if version == "baseline":
        arr = cv2.resize(np.array(im), (64, 64), interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(
            arr.transpose(2, 0, 1)[None], dtype=np.float32
        ) * np.float32(1 / 255)
    # Match torchvision/Pillow interpolation first. The product normalizer then
    # receives an already resized RGB image, avoiding a second OpenCV resize.
    spec = PreprocessSpec(
        input_name="images",
        target_width=224,
        target_height=224,
        channel_order="RGB",
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225],
        interpolation="bilinear",
        scale_factor=1 / 255,
        layout="NCHW",
    )
    return apply_preprocess(
        np.asarray(im.resize((224, 224), Image.Resampling.BILINEAR)), spec
    )


def load(version):
    path, info = resolve(version)
    graph = path.read_bytes()
    if sha(graph) != info["sha256"]:
        raise ValueError("Unregistered graph")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = opt.inter_op_num_threads = 1
    sess = ort.InferenceSession(
        graph, sess_options=opt, providers=["CPUExecutionProvider"]
    )
    if version != "baseline" and json.loads(
        sess.get_modelmeta().custom_metadata_map["classes"]
    ) != list(CLASSES):
        raise ValueError("Unexpected model classes")
    return sess, info


def predict(im, version, *, orthophoto_gsd_m=None):
    session, info = load(version)
    result = {
        "version": version,
        "sha256": info["sha256"],
        "decision": "inconclusive",
        "footprint_m": info["footprint_m"],
        "task": "Experimental scene cover only",
    }
    if version == "v3":
        result["warning"] = (
            "Dutch research model. Scores are not reliable probabilities outside the study. "
            "Do not use for decisions or water detection."
        )
        if im.size != (128, 128) or im.mode != "RGB" or orthophoto_gsd_m != 0.125:
            result["reason"] = (
                "Requires a declared north-up 128 x 128 RGB orthophoto at 0.125 m/pixel "
                "(16 m view, central 8 m target). Unknown scale or unsupported input."
            )
            return result
    if version != "baseline" and (
        im.width != im.height
        or im.width < info["footprint_m"] * 8
        or np.asarray(im.convert("RGB")).std(axis=(0, 1)).max() < 2
    ):
        result["reason"] = "Unsupported dimensions or insufficient image detail."
        return result
    z = session.run(["logits"], {"images": tensor(im, version)})[0][0]
    if z.shape != (4,) or not np.isfinite(z).all():
        raise ValueError("Invalid classifier output")
    score = softmax(z / info["temperature"])
    cutoff = info["threshold"]
    if cutoff is not None and score.max() >= cutoff:
        result["decision"] = CLASSES[score.argmax()]
    result.update(
        top_class=CLASSES[z.argmax()],
        scores=dict(zip(CLASSES, score.tolist(), strict=True)),
        threshold=cutoff,
    )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=VERSIONS)
    parser.add_argument("image", type=Path)
    parser.add_argument(
        "--orthophoto-gsd-m",
        type=float,
        help="For V3 only, declare a north-up orthophoto and its actual metres per pixel.",
    )
    args = parser.parse_args()
    with Image.open(args.image) as im:
        print(
            json.dumps(
                predict(im, args.version, orthophoto_gsd_m=args.orthophoto_gsd_m),
                indent=2,
            )
        )
