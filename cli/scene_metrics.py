"""Descriptive four-class metrics. Never fit or tune against evaluation labels."""
from __future__ import annotations

import numpy as np
from scipy.special import log_softmax

from engine.model_audit.calibration import softmax_logits


def validate(y, logits):
    y, scores = np.asarray(y), np.asarray(logits, dtype=np.float64)
    if y.ndim != 1 or not len(y) or y.dtype.kind not in "iu" or np.any((y < 0) | (y >= 4)):
        raise ValueError("Expected nonempty class indices in [0,3]")
    if scores.shape != (len(y), 4) or not np.isfinite(scores).all():
        raise ValueError("Expected four finite logits per label")
    return y, scores


def decision(scores, rgb, threshold):
    """Optional selective decision for experiments only. Reject constant images."""
    scores = np.asarray(scores)
    if not 0 <= threshold <= 1 or scores.shape != (4,) or not np.isfinite(scores).all():
        raise ValueError("Invalid score or threshold")
    if rgb.ndim != 3 or rgb.shape[-1] != 3 or min(rgb.shape) < 1:
        raise ValueError("Expected HWC RGB")
    if not np.any(rgb != rgb[0, 0]):
        return None
    prob = softmax_logits(scores[None])[0]
    return int(prob.argmax()) if prob.max() >= threshold else None


def summarize(labels, logits, *, allow_missing=False):
    """Use supported truths for macro averages only in explicit partial-label studies."""
    y, z = validate(labels, logits)
    probs = softmax_logits(z)
    order = np.argsort(-z, axis=1, kind="stable")
    pred, confidence = order[:, 0], probs.max(axis=1)
    correct = pred == y
    cm = np.bincount(4*y.astype(int) + pred, minlength=16).reshape(4, 4)
    tp, support, calls = cm.diagonal(), cm.sum(1), cm.sum(0)
    if not allow_missing and not support.all():
        raise ValueError("Every class needs support")
    observed = support > 0
    recall = tp / np.maximum(support, 1)
    f1 = 2*tp/np.maximum(support+calls, 1)
    per_class = [dict(support=int(n), predicted=int(c), precision=float(t/c) if c else None,
                      recall=float(r) if n else None, f1=float(f) if n else None) for n,c,t,r,f in zip(support,calls,tp,recall,f1)]
    bins = []
    indices = np.minimum((confidence*10).astype(int), 9)
    ece = 0.
    for i in range(10):
        mask = indices == i
        n = int(mask.sum())
        acc = float(correct[mask].mean()) if n else None
        conf = float(confidence[mask].mean()) if n else None
        if n:
            ece += n*abs(conf-acc)/len(y)
        bins.append(dict(lower=i/10, count=n, correct=int(correct[mask].sum()), accuracy=acc, confidence=conf))
    curve = []
    for threshold in (0, .5, .6, .7, .8, .9, .95, .99):
        keep = confidence >= threshold
        curve.append(dict(threshold=threshold, coverage=float(keep.mean()), count=int(keep.sum()),
                          accuracy=float(correct[keep].mean()) if keep.any() else None))
    return dict(n=len(y), correct=int(correct.sum()), accuracy=float(correct.mean()),
                balanced_accuracy=float(recall[observed].mean()), macro_f1=float(f1[observed].mean()),
                weighted_f1=float(np.average(f1, weights=support)), confusion=cm.tolist(),
                top2=float((order[:, :2] == y[:, None]).any(1).mean()), per_class=per_class,
                log_loss=float(-log_softmax(z, axis=1)[np.arange(len(y)), y].mean()),
                brier=float(np.square(probs-np.eye(4)[y]).sum(1).mean()), ece=ece,
                mean_confidence=float(confidence.mean()), bins=bins, thresholds=curve)


def cluster_interval(correct, groups, seed, repeats=5000):
    """Percentile interval for crop accuracy, resampling whole clusters."""
    if len(correct) != len(groups) or not len(groups) or any(not g.strip() for g in groups):
        raise ValueError("Provide one cluster ID per observation")
    names, idx = np.unique(groups, return_inverse=True)
    result = dict(groups=len(names), seed=seed, replicates=repeats, accuracy_95=None)
    if len(names) < 2:
        return result
    counts = np.bincount(idx)
    hits = np.bincount(idx, weights=correct)
    draw = np.random.default_rng(seed).integers(len(names), size=(repeats, len(names)))
    accuracy = hits[draw].sum(1)/counts[draw].sum(1)
    result["accuracy_95"] = np.quantile(accuracy, [.025, .975]).tolist()
    return result
