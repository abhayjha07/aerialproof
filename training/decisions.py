"""Publish auditable prediction rows and conditional coverage from frozen test outputs."""

import json

import numpy as np
from scipy.special import softmax

from training.data import CLASSES, DOCS, ROOT, manifest, write


def main():
    rows, digest = manifest()
    test = [r for r in rows if r["split"] == "test"]
    sel = json.loads((DOCS / "selection.json").read_bytes())
    if sel["manifest"] != digest:
        raise ValueError("Selection mismatch")
    scores = json.loads((DOCS / "comparison.json").read_bytes())["test"]
    predictions = np.load(ROOT / "run/test.npz")
    truth = np.array([r["label"] for r in test])
    calls = {k: predictions[k].argmax(1) for k in predictions.files}
    for k, y in calls.items():
        matrix = np.bincount(4 * truth + y, minlength=16).reshape(4, 4)
        np.testing.assert_array_equal(matrix, scores[k]["confusion"])
    prob = softmax(predictions["mobile"].astype(float) / sel["temperature"], axis=1)
    keep = (
        prob.max(1) >= sel["threshold"]
        if sel["threshold"] is not None
        else np.zeros(len(test), bool)
    )
    if keep.sum() != scores["selective"]["accepted"]:
        raise ValueError("Threshold mismatch")
    by_class = {}
    for i, name in enumerate(CLASSES):
        mask = (truth == i) & keep
        by_class[name] = {
            "support": int((truth == i).sum()),
            "accepted": int(mask.sum()),
            "correct_accepted": int((calls["mobile"][mask] == i).sum()),
        }
    write(DOCS / "acceptance.json", by_class)
    with (DOCS / "decisions.jsonl").open("w") as f:
        for j, r in enumerate(test):
            entry = {
                "path": r["path"],
                "truth": int(truth[j]),
                "accepted": bool(keep[j]),
                **{k: int(v[j]) for k, v in calls.items()},
                "logits": predictions["mobile"][j].tolist(),
            }
            print(json.dumps(entry, separators=(",", ":")), file=f)


if __name__ == "__main__":
    main()
