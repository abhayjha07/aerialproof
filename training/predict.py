"""Experimental local inference for a single 8 m square RGB orthophoto patch."""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from scipy.special import softmax

from training.data import CLASSES, sha
from training.export import RUN, infer, session
from training.train import preprocess


def predict(image, run=RUN):
    selection = json.loads((run / "selection.json").read_bytes())
    data = (run / "candidate.onnx").read_bytes()
    if sha(data) != selection["sha256"]:
        raise ValueError("Candidate and calibration record differ")
    temperature = selection["temperature"]
    threshold = selection["threshold"]
    if not 0.25 <= temperature <= 5 or (
        threshold is not None and not 0.5 <= threshold <= 1
    ):
        raise ValueError("Invalid calibration")
    rgb = ImageOps.exif_transpose(image).convert("RGB")
    result = {
        "scope": "Experimental Dutch 8 m orthophoto patch",
        "decision": "inconclusive",
        "threshold": threshold,
        "model": selection["sha256"],
    }
    if rgb.width != rgb.height or min(rgb.size) < 64:
        return {**result, "reason": "Requires square patch at least 64 px wide"}
    if np.asarray(rgb).std(axis=(0, 1)).max() < 2:
        return {**result, "reason": "Insufficient detail"}
    logits = infer(session(data), preprocess(rgb)[None].numpy())[0]
    scores = softmax(logits / temperature)
    if threshold is not None and scores.max() >= threshold:
        result["decision"] = CLASSES[scores.argmax()]
    return {
        **result,
        "raw_logits": dict(zip(CLASSES, logits.tolist(), strict=True)),
        "temperature_scaled_scores": dict(zip(CLASSES, scores.tolist(), strict=True)),
        "warning": "Map-cover estimate only. No authentication or flood-state inference.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patch", type=Path)
    with Image.open(parser.parse_args().patch) as im:
        print(json.dumps(predict(im), indent=2))
