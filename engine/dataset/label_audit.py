from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from engine.dataset.models import LabelAuditItem, LabelAuditSummary


def audit_labels(
    sample_ids: Sequence[str],
    contributor_ids: Sequence[str],
    y_obs: Sequence[str],
    P_pred: np.ndarray,
    *,
    class_names: Sequence[str] | None = None,
) -> LabelAuditSummary:
    """Audit observed labels against out-of-sample predicted probabilities via Confident Learning."""
    n = len(sample_ids)
    if n == 0:
        raise ValueError("audit_labels requires at least one sample")
    if len(contributor_ids) != n or len(y_obs) != n:
        raise ValueError("sample_ids, contributor_ids, and y_obs must have identical length")

    probs = np.asarray(P_pred, dtype=np.float64)
    if probs.ndim != 2 or probs.shape[0] != n or probs.shape[1] < 2:
        raise ValueError(
            f"P_pred must be 2D array of shape ({n}, C>=2), got {probs.shape}"
        )
    if not np.all(np.isfinite(probs)) or np.any(probs < 0.0):
        raise ValueError("P_pred must contain finite non-negative probabilities")
    row_sums = np.sum(probs, axis=1, keepdims=True)
    if np.any(row_sums <= 0.0):
        raise ValueError("Each row of P_pred must have positive probability mass")
    probs = probs / row_sums

    n_classes = probs.shape[1]
    resolved_classes = (
        list(class_names) if class_names is not None else sorted(set(y_obs))
    )
    if len(resolved_classes) != n_classes:
        raise ValueError(
            f"Number of class_names ({len(resolved_classes)}) does not match P_pred columns ({n_classes})"
        )
    class_to_idx = {name: idx for idx, name in enumerate(resolved_classes)}
    for lbl in y_obs:
        if lbl not in class_to_idx:
            raise ValueError(f"Observed label {lbl!r} missing from class_names {resolved_classes}")

    obs_indices = np.array([class_to_idx[lbl] for lbl in y_obs], dtype=np.int64)

    # Compute Confident Learning per-class self-confidence thresholds t_c.
    thresholds = np.full(n_classes, 1.0 / float(n_classes), dtype=np.float64)
    for c_idx in range(n_classes):
        mask = obs_indices == c_idx
        if np.any(mask):
            thresholds[c_idx] = float(np.mean(probs[mask, c_idx]))

    # Construct Confident Joint C_{y_obs, y*} counts matrix.
    cj_counts = np.zeros((n_classes, n_classes), dtype=np.int64)
    suspected_flags: list[bool] = [False] * n
    suggested_labels: list[str] = [""] * n
    quality_scores: list[float] = [0.0] * n

    for i in range(n):
        u = int(obs_indices[i])
        row = probs[i]
        quality_scores[i] = float(min(1.0, max(0.0, row[u])))

        confident_candidates = [v for v in range(n_classes) if row[v] >= thresholds[v]]
        if confident_candidates:
            v_star = max(confident_candidates, key=lambda v: float(row[v]))
            cj_counts[u, v_star] += 1
            suggested_labels[i] = resolved_classes[v_star]
            suspected_flags[i] = bool(v_star != u)
        else:
            best_v = int(np.argmax(row))
            suggested_labels[i] = resolved_classes[best_v]
            suspected_flags[i] = False

    total_joint = int(np.sum(cj_counts))
    cj_norm = (
        (cj_counts.astype(np.float64) / float(total_joint)).tolist()
        if total_joint > 0
        else cj_counts.astype(np.float64).tolist()
    )

    items = [
        LabelAuditItem(
            sample_id=sample_ids[i],
            contributor_id=contributor_ids[i],
            given_label=y_obs[i],
            suggested_label=suggested_labels[i],
            label_quality_score=quality_scores[i],
            suspected_flip=suspected_flags[i],
            confident_joint=cj_norm,
        )
        for i in range(n)
    ]

    # Dataset-level class-imbalance Shannon entropy (bits) and estimated label noise rate.
    class_counts = np.bincount(obs_indices, minlength=n_classes).astype(np.float64)
    class_probs = class_counts / float(n)
    nz = class_probs[class_probs > 0.0]
    entropy_bits = float(-np.sum(nz * np.log2(nz)))

    off_diag = int(total_joint - np.trace(cj_counts))
    noise_rate = float(off_diag / float(total_joint)) if total_joint > 0 else 0.0
    suspected_flip_count = sum(1 for flag in suspected_flags if flag)

    return LabelAuditSummary(
        class_names=resolved_classes,
        class_thresholds={
            resolved_classes[c]: float(thresholds[c]) for c in range(n_classes)
        },
        confident_joint=cj_norm,
        confident_joint_counts=cj_counts.tolist(),
        class_imbalance_entropy_bits=entropy_bits,
        estimated_label_noise_rate=noise_rate,
        suspected_flip_count=suspected_flip_count,
        items=items,
    )
