from __future__ import annotations

import numpy as np
from scipy import optimize

from engine.model_audit.models import CalibrationReport


def softmax_logits(logits: np.ndarray, temperature: float = 1.0) -> np.ndarray:
    """Compute numerically stable softmax probabilities along `axis=1` with temperature scaling."""
    if temperature <= 0.0 or not np.isfinite(temperature):
        raise ValueError(f"temperature must be positive and finite, got {temperature}")
    arr = np.asarray(logits, dtype=np.float64)
    if arr.ndim < 2 or arr.shape[1] < 2:
        raise ValueError(f"logits must have >=2 dims and C>=2 classes, got {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("logits contain non-finite values")

    scaled = arr / float(temperature)
    shifted = scaled - np.max(scaled, axis=1, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=1, keepdims=True)


def _compute_nll(probs: np.ndarray, labels: np.ndarray) -> float:
    n = probs.shape[0]
    target_probs = probs[np.arange(n), labels]
    return float(-np.mean(np.log(np.clip(target_probs, 1e-12, 1.0))))


def _compute_ece(
    confidences: np.ndarray,
    accuracies: np.ndarray,
    n_bins: int,
) -> tuple[float, list[float], list[float], list[int]]:
    n = confidences.shape[0]
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    bin_accs: list[float] = []
    bin_confs: list[float] = []
    bin_counts: list[int] = []

    for b in range(n_bins):
        low = edges[b]
        high = edges[b + 1]
        if b == 0:
            mask = (confidences >= low) & (confidences <= high)
        else:
            mask = (confidences > low) & (confidences <= high)
        count = int(np.sum(mask))
        bin_counts.append(count)
        if count == 0:
            bin_accs.append(0.0)
            bin_confs.append(0.0)
        else:
            acc = float(np.mean(accuracies[mask]))
            conf = float(np.mean(confidences[mask]))
            bin_accs.append(acc)
            bin_confs.append(conf)
            ece += (count / float(n)) * abs(acc - conf)

    return float(min(1.0, max(0.0, ece))), bin_accs, bin_confs, bin_counts


def _compute_ace(confidences: np.ndarray, accuracies: np.ndarray, n_bins: int) -> float:
    n = confidences.shape[0]
    eff_bins = min(n_bins, n)
    order = np.argsort(confidences, kind="mergesort")
    chunks = np.array_split(order, eff_bins)
    ace = 0.0
    for chunk in chunks:
        if chunk.size == 0:
            continue
        acc = float(np.mean(accuracies[chunk]))
        conf = float(np.mean(confidences[chunk]))
        ace += (float(chunk.size) / float(n)) * abs(acc - conf)
    return float(min(1.0, max(0.0, ace)))


def fit_temperature(
    logits: np.ndarray,
    labels: np.ndarray,
    *,
    bounds: tuple[float, float] = (0.05, 15.0),
) -> float:
    """Fit scalar post-hoc temperature T* minimizing negative log-likelihood via Brent's method."""
    arr = np.asarray(logits, dtype=np.float64)
    lbl = np.asarray(labels, dtype=np.int64).ravel()
    if arr.ndim != 2 or arr.shape[0] != lbl.shape[0] or arr.shape[0] < 1:
        raise ValueError(
            f"Expected logits (N, C) and matching labels (N,), got {arr.shape} and {lbl.shape}"
        )
    if np.any(lbl < 0) or np.any(lbl >= arr.shape[1]):
        raise ValueError("labels contain out-of-range class indices")

    def objective(temp: float) -> float:
        return _compute_nll(softmax_logits(arr, temperature=temp), lbl)

    result = optimize.minimize_scalar(
        objective,
        bounds=bounds,
        method="bounded",
        options={"xatol": 1e-4},
    )
    cand_temp = float(result.x)
    # Guarantee NLL never worsens relative to T=1.0.
    if objective(1.0) <= objective(cand_temp):
        return 1.0
    return cand_temp


def compute_calibration_metrics(
    probs: np.ndarray,
    labels: np.ndarray,
    logits: np.ndarray | None = None,
    n_bins: int = 10,
    *,
    temperature: float | None = None,
) -> CalibrationReport:
    """Compute ECE, quantile ACE, Brier score, overconfidence gap, and temperature scaling."""
    if n_bins < 2:
        raise ValueError(f"n_bins must be >= 2, got {n_bins}")

    p = np.asarray(probs, dtype=np.float64)
    lbl = np.asarray(labels, dtype=np.int64).ravel()
    if p.ndim != 2 or p.shape[1] < 2:
        raise ValueError(f"probs must have shape (N, C>=2), got {p.shape}")
    if p.shape[0] < 1 or p.shape[0] != lbl.shape[0]:
        raise ValueError(f"Sample count mismatch: probs={p.shape[0]}, labels={lbl.shape[0]}")
    if not np.all(np.isfinite(p)) or np.any(p < 0.0):
        raise ValueError("probs must contain finite non-negative numbers")
    row_sums = np.sum(p, axis=1, keepdims=True)
    if np.any(row_sums <= 0.0):
        raise ValueError("Each probability row must have positive sum")
    p = p / row_sums

    if np.any(lbl < 0) or np.any(lbl >= p.shape[1]):
        raise ValueError(f"labels must be in [0, {p.shape[1] - 1}]")

    n, n_classes = p.shape
    confidences = np.max(p, axis=1)
    predictions = np.argmax(p, axis=1)
    accuracies = (predictions == lbl).astype(np.float64)

    ece, bin_accs, bin_confs, bin_counts = _compute_ece(confidences, accuracies, n_bins)
    ace = _compute_ace(confidences, accuracies, n_bins)

    one_hot = np.zeros((n, n_classes), dtype=np.float64)
    one_hot[np.arange(n), lbl] = 1.0
    brier = float(np.mean(np.sum((p - one_hot) ** 2, axis=1)))
    overconf_gap = float(max(0.0, float(np.mean(confidences)) - float(np.mean(accuracies))))

    if temperature is not None and logits is None:
        raise ValueError("A fitted temperature requires evaluation logits")
    nll_before = _compute_nll(p, lbl)
    nll_after = ece_after = None
    if logits is not None:
        l_arr = np.asarray(logits, dtype=np.float64)
        if l_arr.shape != p.shape:
            raise ValueError(f"logits shape {l_arr.shape} must match probs shape {p.shape}")
        nll_before = _compute_nll(softmax_logits(l_arr, temperature=1.0), lbl)
        if temperature is not None:
            scaled_probs = softmax_logits(l_arr, temperature=temperature)
            nll_after = _compute_nll(scaled_probs, lbl)
            ece_after, _, _, _ = _compute_ece(
                np.max(scaled_probs, axis=1),
                (np.argmax(scaled_probs, axis=1) == lbl).astype(np.float64),
                n_bins,
            )

    return CalibrationReport(
        ece=ece,
        ace=ace,
        brier_score=brier,
        nll_before=nll_before,
        nll_after=nll_after,
        optimal_temperature=temperature,
        ece_after_scaling=ece_after,
        bin_accuracies=bin_accs,
        bin_confidences=bin_confs,
        bin_counts=bin_counts,
        overconfidence_gap=overconf_gap,
    )
