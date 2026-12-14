"""Calibration fit is only called on dedicated calibration rows."""

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import log_softmax, softmax

from cli.scene_metrics import cluster_interval, summarize, validate
from training.data import SEED


def selective(labels, logits, cutoff):
    y, z = validate(labels, logits)
    keep = (
        softmax(z, axis=1).max(1) >= cutoff
        if cutoff is not None
        else np.zeros(len(y), bool)
    )
    return {
        "accepted": int(keep.sum()),
        "inconclusive": int((~keep).sum()),
        "coverage": float(keep.mean()),
        "accuracy": float((z.argmax(1)[keep] == y[keep]).mean())
        if keep.any()
        else None,
    }


def calibrate(rows, z):
    if any(r["split"] != "calibration" for r in rows):
        raise ValueError("Only use calibration groups")
    y, z = validate([r["label"] for r in rows], z)
    if min(np.bincount(y, minlength=4)) < 30 or len({r["town"] for r in rows}) < 3:
        raise ValueError("Insufficient calibration coverage")

    def loss(t):
        return -log_softmax(z / t, axis=1)[np.arange(len(y)), y].mean()

    result = minimize_scalar(loss, bounds=(0.25, 5), method="bounded")
    if not result.success:
        raise ValueError("Calibration failed")
    temp = float(result.x)
    for cutoff in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99):
        report = selective(y, z / temp, cutoff)
        if report["coverage"] >= 0.5 and report["accuracy"] >= 0.95:
            return temp, cutoff
    return temp, None


def report(rows, logits):
    y = np.array([r["label"] for r in rows])
    summary = summarize(y, logits)
    correct = logits.argmax(1) == y
    towns = np.array([r["town"] for r in rows])
    summary["interval"] = cluster_interval(correct, towns, SEED)
    summary["regions"] = {
        str(t): {
            "n": int(sum(towns == t)),
            "accuracy": float(correct[towns == t].mean()),
        }
        for t in np.unique(towns)
    }
    return summary


def paired(rows, new, old):
    y = np.array([r["label"] for r in rows])
    towns = np.array([r["town"] for r in rows])

    def matrices(z):
        return np.array(
            [
                np.bincount((y * 4 + z.argmax(1))[towns == t], minlength=16).reshape(
                    4, 4
                )
                for t in np.unique(towns)
            ]
        )

    a, b = matrices(new), matrices(old)
    draw = np.random.default_rng(SEED).integers(len(a), size=(5000, len(a)))

    def scores(m):
        cm = m[draw].sum(1)
        tp = cm.diagonal(axis1=1, axis2=2)
        den = cm.sum(1) + cm.sum(2)
        return np.stack(
            [tp.sum(1) / cm.sum((1, 2)), (2 * tp / np.maximum(den, 1)).mean(1)], axis=1
        )

    lo, hi = np.quantile(scores(a) - scores(b), [0.025, 0.975], axis=0)
    return {
        "accuracy": [float(lo[0]), float(hi[0])],
        "macro_f1": [float(lo[1]), float(hi[1])],
    }
