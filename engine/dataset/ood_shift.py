from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy import linalg
from scipy.spatial.distance import cdist
from sklearn.covariance import LedoitWolf
from sklearn.model_selection import KFold, StratifiedKFold

from engine.dataset.models import SampleOODScore, ShiftReport


def _validate_2d_embeddings(arr: np.ndarray, *, name: str = "embeddings", min_rows: int = 1) -> np.ndarray:
    mat = np.asarray(arr, dtype=np.float64)
    if mat.ndim != 2:
        raise ValueError(f"{name} must be a 2D array, got shape {mat.shape}")
    if mat.shape[0] < min_rows or mat.shape[1] < 1:
        raise ValueError(
            f"{name} must have at least ({min_rows}, 1) shape, got {mat.shape}"
        )
    if not np.all(np.isfinite(mat)):
        raise ValueError(f"{name} contains non-finite values (NaN or Inf)")
    return mat


def _normalize_rows(mat: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    return mat / np.maximum(norms, 1e-12)


class OODDetector:
    """Dual Mahalanobis (Ledoit-Wolf shrinkage) + k-NN cosine OOD detector."""

    def __init__(
        self,
        *,
        knn_k: int = 5,
        threshold_quantile: float = 0.95,
        z_threshold: float = 2.5,
        jitter: float = 1e-6,
    ) -> None:
        if knn_k < 1:
            raise ValueError(f"knn_k must be >= 1, got {knn_k}")
        if not 0.0 < threshold_quantile <= 1.0:
            raise ValueError(f"threshold_quantile must be in (0, 1], got {threshold_quantile}")
        if z_threshold <= 0.0:
            raise ValueError(f"z_threshold must be > 0, got {z_threshold}")
        if jitter < 0.0:
            raise ValueError(f"jitter must be >= 0, got {jitter}")

        self._knn_k = knn_k
        self._threshold_quantile = threshold_quantile
        self._z_threshold = z_threshold
        self._jitter = jitter

        self._fitted = False
        self._dim: int = 0
        self._X_ref_norm: np.ndarray = np.empty((0, 0), dtype=np.float64)
        self._centroids: dict[str, np.ndarray] = {}
        self._precision: np.ndarray = np.empty((0, 0), dtype=np.float64)
        self._maha_mean: float = 0.0
        self._maha_std: float = 1.0
        self._knn_mean: float = 0.0
        self._knn_std: float = 1.0
        self._threshold: float = 2.0

    @property
    def threshold(self) -> float:
        if not self._fitted:
            raise RuntimeError("OODDetector must be fitted before accessing threshold")
        return self._threshold

    def _compute_mahalanobis(self, X: np.ndarray) -> tuple[np.ndarray, list[str | None]]:
        class_names = list(self._centroids.keys())
        dists_per_class = np.empty((X.shape[0], len(class_names)), dtype=np.float64)
        for col_idx, cls_name in enumerate(class_names):
            diff = X - self._centroids[cls_name]
            sq = np.sum((diff @ self._precision) * diff, axis=1)
            dists_per_class[:, col_idx] = np.sqrt(np.maximum(0.0, sq))

        best_idx = np.argmin(dists_per_class, axis=1)
        min_dists = dists_per_class[np.arange(X.shape[0]), best_idx]
        nearest = [
            None if class_names[i] == "__global__" else class_names[i]
            for i in best_idx
        ]
        return min_dists, nearest

    def fit(self, X_ref: np.ndarray, y_ref: Sequence[str] | None = None) -> OODDetector:
        """Fit tied class-conditional (or global) Ledoit-Wolf covariance and k-NN reference."""
        X = _validate_2d_embeddings(X_ref, name="X_ref", min_rows=2)
        n_ref, dim = X.shape
        self._dim = dim
        self._X_ref_norm = _normalize_rows(X)

        self._centroids = {}
        if y_ref is not None:
            if len(y_ref) != n_ref:
                raise ValueError(
                    f"Length of y_ref ({len(y_ref)}) does not match X_ref rows ({n_ref})"
                )
            labels = list(y_ref)
            unique_classes = sorted(set(labels))
            residuals = np.empty_like(X)
            for cls in unique_classes:
                mask = np.array([lbl == cls for lbl in labels], dtype=bool)
                centroid = np.mean(X[mask], axis=0)
                self._centroids[cls] = centroid
                residuals[mask] = X[mask] - centroid
            lw = LedoitWolf(assume_centered=True).fit(residuals)
        else:
            self._centroids["__global__"] = np.mean(X, axis=0)
            lw = LedoitWolf(assume_centered=False).fit(X)

        cov = lw.covariance_
        diag_scale = max(float(np.mean(np.diag(cov))), 1e-6)
        reg = max(self._jitter, 0.05 * diag_scale)
        cov = cov + reg * np.eye(dim, dtype=np.float64)
        self._precision = linalg.pinvh(cov)

        # Out-of-fold cross-fitted calibration on reference distribution to eliminate D > N bias.
        ref_maha = self._cross_fit_mahalanobis(X, y_ref)

        cos_dists_ref = np.clip(1.0 - (self._X_ref_norm @ self._X_ref_norm.T), 0.0, 2.0)
        np.fill_diagonal(cos_dists_ref, np.inf)
        k_eff = min(self._knn_k, n_ref - 1)
        part = np.partition(cos_dists_ref, k_eff - 1, axis=1)[:, :k_eff]
        ref_knn = np.mean(part, axis=1)

        self._maha_mean = float(np.mean(ref_maha))
        self._maha_std = max(
            float(np.std(ref_maha)),
            0.25 * abs(self._maha_mean),
            1e-4,
        )
        self._knn_mean = float(np.mean(ref_knn))
        self._knn_std = max(
            float(np.std(ref_knn)),
            0.25 * abs(self._knn_mean),
            1e-4,
        )

        z_maha = np.maximum(0.0, (ref_maha - self._maha_mean) / self._maha_std)
        z_knn = np.maximum(0.0, (ref_knn - self._knn_mean) / self._knn_std)
        ref_combined = 0.5 * z_maha + 0.5 * z_knn

        q_thresh = float(np.quantile(ref_combined, self._threshold_quantile))
        z_thresh = float(np.mean(ref_combined) + self._z_threshold * np.std(ref_combined))
        self._threshold = max(q_thresh, z_thresh, 2.5)
        self._fitted = True
        return self

    def _cross_fit_mahalanobis(
        self, X: np.ndarray, y_ref: Sequence[str] | None
    ) -> np.ndarray:
        n_ref, dim = X.shape
        if n_ref < 3:
            maha, _ = self._compute_mahalanobis(X)
            return maha

        labels_arr = np.array(list(y_ref)) if y_ref is not None else None
        if labels_arr is not None:
            _, counts = np.unique(labels_arr, return_counts=True)
            min_cls = int(np.min(counts))
            if min_cls >= 2:
                n_splits = min(5, min_cls)
                splits = list(
                    StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42).split(
                        X, labels_arr
                    )
                )
            else:
                n_splits = min(5, n_ref)
                splits = list(
                    KFold(n_splits=n_splits, shuffle=True, random_state=42).split(X)
                )
        else:
            n_splits = min(5, n_ref)
            splits = list(KFold(n_splits=n_splits, shuffle=True, random_state=42).split(X))

        oof_maha = np.empty(n_ref, dtype=np.float64)
        for train_idx, val_idx in splits:
            X_tr = X[train_idx]
            X_va = X[val_idx]
            if labels_arr is not None:
                y_tr = labels_arr[train_idx]
                tr_centroids: list[np.ndarray] = []
                residuals = np.empty_like(X_tr)
                for cls in sorted(set(y_tr.tolist())):
                    mask = y_tr == cls
                    mu = np.mean(X_tr[mask], axis=0)
                    tr_centroids.append(mu)
                    residuals[mask] = X_tr[mask] - mu
                lw_fold = LedoitWolf(assume_centered=True).fit(residuals)
            else:
                tr_centroids = [np.mean(X_tr, axis=0)]
                lw_fold = LedoitWolf(assume_centered=False).fit(X_tr)

            cov_f = lw_fold.covariance_
            diag_f = max(float(np.mean(np.diag(cov_f))), 1e-6)
            cov_f = cov_f + max(self._jitter, 0.05 * diag_f) * np.eye(dim, dtype=np.float64)
            prec_f = linalg.pinvh(cov_f)

            d_cols = np.empty((X_va.shape[0], len(tr_centroids)), dtype=np.float64)
            for c_i, mu in enumerate(tr_centroids):
                diff = X_va - mu
                sq = np.sum((diff @ prec_f) * diff, axis=1)
                d_cols[:, c_i] = np.sqrt(np.maximum(0.0, sq))
            oof_maha[val_idx] = np.min(d_cols, axis=1)

        return oof_maha

    def score(
        self,
        X: np.ndarray,
        *,
        sample_ids: Sequence[str] | None = None,
        contributor_ids: Sequence[str] | None = None,
    ) -> list[SampleOODScore]:
        """Score candidate embeddings for Mahalanobis, k-NN cosine, and combined OOD status."""
        if not self._fitted:
            raise RuntimeError("OODDetector must be fitted before calling score()")
        X_mat = _validate_2d_embeddings(X, name="X", min_rows=1)
        if X_mat.shape[1] != self._dim:
            raise ValueError(
                f"Embedding dimension mismatch: expected {self._dim}, got {X_mat.shape[1]}"
            )
        n = X_mat.shape[0]
        s_ids = list(sample_ids) if sample_ids is not None else [f"sample-{i:04d}" for i in range(n)]
        c_ids = list(contributor_ids) if contributor_ids is not None else ["unknown"] * n
        if len(s_ids) != n or len(c_ids) != n:
            raise ValueError("sample_ids and contributor_ids must match number of embedding rows")

        maha_dists, nearest_classes = self._compute_mahalanobis(X_mat)
        X_norm = _normalize_rows(X_mat)
        cos_dists = np.clip(1.0 - (X_norm @ self._X_ref_norm.T), 0.0, 2.0)
        k_eff = min(self._knn_k, self._X_ref_norm.shape[0])
        knn_dists = np.mean(np.partition(cos_dists, k_eff - 1, axis=1)[:, :k_eff], axis=1)

        z_maha = np.maximum(0.0, (maha_dists - self._maha_mean) / self._maha_std)
        z_knn = np.maximum(0.0, (knn_dists - self._knn_mean) / self._knn_std)
        combined = 0.5 * z_maha + 0.5 * z_knn

        results: list[SampleOODScore] = []
        for idx in range(n):
            score_val = float(combined[idx])
            results.append(
                SampleOODScore(
                    sample_id=s_ids[idx],
                    contributor_id=c_ids[idx],
                    mahalanobis_distance=float(maha_dists[idx]),
                    knn_cosine_distance=float(knn_dists[idx]),
                    combined_ood_score=score_val,
                    is_ood=bool(score_val > self._threshold),
                    nearest_class=nearest_classes[idx],
                )
            )
        return results


def _resolve_symmetric_gamma(X: np.ndarray, Y: np.ndarray, gamma: float | None) -> float:
    if gamma is not None:
        if gamma <= 0.0 or not np.isfinite(gamma):
            raise ValueError(f"RBF gamma must be positive and finite, got {gamma}")
        return float(gamma)
    pooled = np.vstack([X, Y])
    if pooled.shape[0] < 2:
        return 1.0
    sq_dists = cdist(pooled, pooled, metric="sqeuclidean")
    iu = np.triu_indices(pooled.shape[0], k=1)
    upper = sq_dists[iu]
    pos = upper[upper > 0.0]
    median_sq = float(np.median(pos)) if pos.size > 0 else 1.0
    return 1.0 / max(median_sq, 1e-6)


def compute_mmd_rbf(
    X: np.ndarray,
    Y: np.ndarray,
    *,
    gamma: float | None = None,
) -> float:
    """Compute symmetric, non-negative V-statistic RBF-kernel Maximum Mean Discrepancy (MMD²)."""
    X_mat = _validate_2d_embeddings(X, name="X", min_rows=1)
    Y_mat = _validate_2d_embeddings(Y, name="Y", min_rows=1)
    if X_mat.shape[1] != Y_mat.shape[1]:
        raise ValueError(
            f"Feature dimension mismatch: X has {X_mat.shape[1]}, Y has {Y_mat.shape[1]}"
        )

    eff_gamma = _resolve_symmetric_gamma(X_mat, Y_mat, gamma)
    k_xx = np.exp(-eff_gamma * cdist(X_mat, X_mat, metric="sqeuclidean"))
    k_yy = np.exp(-eff_gamma * cdist(Y_mat, Y_mat, metric="sqeuclidean"))
    k_xy = np.exp(-eff_gamma * cdist(X_mat, Y_mat, metric="sqeuclidean"))
    mmd2 = float(np.mean(k_xx) + np.mean(k_yy) - 2.0 * np.mean(k_xy))
    return max(0.0, mmd2)


def compute_psi(
    expected: np.ndarray,
    actual: np.ndarray,
    *,
    n_bins: int = 10,
) -> float:
    """Compute Population Stability Index (PSI) between 1D reference and candidate distributions."""
    if n_bins < 2:
        raise ValueError(f"n_bins must be >= 2, got {n_bins}")
    exp_arr = np.asarray(expected, dtype=np.float64).ravel()
    act_arr = np.asarray(actual, dtype=np.float64).ravel()
    if exp_arr.size < 1 or act_arr.size < 1:
        raise ValueError("PSI requires non-empty expected and actual arrays")
    if not (np.all(np.isfinite(exp_arr)) and np.all(np.isfinite(act_arr))):
        raise ValueError("PSI inputs must be finite")

    eff_bins = min(n_bins, max(2, min(exp_arr.size, act_arr.size) // 12))
    quantiles = np.linspace(0.0, 1.0, eff_bins + 1)
    q_edges = np.quantile(exp_arr, quantiles)
    interior = np.unique(q_edges[1:-1])

    if interior.size == 0:
        center = float(exp_arr[0])
        edges = np.array([-np.inf, center - 1e-6, center + 1e-6, np.inf], dtype=np.float64)
    else:
        edges = np.concatenate([np.array([-np.inf]), interior, np.array([np.inf])])

    exp_counts, _ = np.histogram(exp_arr, bins=edges)
    act_counts, _ = np.histogram(act_arr, bins=edges)

    eps = 1e-4
    exp_props = (exp_counts.astype(np.float64) / float(exp_arr.size)) + eps
    act_props = (act_counts.astype(np.float64) / float(act_arr.size)) + eps
    exp_props /= float(np.sum(exp_props))
    act_props /= float(np.sum(act_props))

    psi = float(np.sum((act_props - exp_props) * np.log(act_props / exp_props)))
    return max(0.0, psi)


def detect_distribution_shift(
    X_ref: np.ndarray,
    X_cand: np.ndarray,
    *,
    ref_features: dict[str, np.ndarray] | None = None,
    cand_features: dict[str, np.ndarray] | None = None,
    gamma: float | None = None,
    n_permutations: int = 200,
    alpha: float = 0.05,
    mmd_min_effect: float = 0.015,
    psi_threshold: float = 0.25,
    n_bins: int = 10,
    seed: int = 42,
) -> ShiftReport:
    """Detect embedding & feature distribution shift via RBF MMD² permutation test and PSI."""
    X = _validate_2d_embeddings(X_ref, name="X_ref", min_rows=1)
    Y = _validate_2d_embeddings(X_cand, name="X_cand", min_rows=1)
    if X.shape[1] != Y.shape[1]:
        raise ValueError(
            f"Embedding dimension mismatch: X_ref has {X.shape[1]}, X_cand has {Y.shape[1]}"
        )
    if n_permutations < 1:
        raise ValueError(f"n_permutations must be >= 1, got {n_permutations}")

    eff_gamma = _resolve_symmetric_gamma(X, Y, gamma)
    pooled = np.vstack([X, Y])
    n_ref = X.shape[0]
    n_cand = Y.shape[0]
    K = np.exp(-eff_gamma * cdist(pooled, pooled, metric="sqeuclidean"))

    k_xx = K[:n_ref, :n_ref]
    k_yy = K[n_ref:, n_ref:]
    k_xy = K[:n_ref, n_ref:]
    mmd_obs = max(0.0, float(np.mean(k_xx) + np.mean(k_yy) - 2.0 * np.mean(k_xy)))

    rng = np.random.default_rng(seed)
    total = n_ref + n_cand
    ge_count = 0
    for _ in range(n_permutations):
        perm = rng.permutation(total)
        idx_x = perm[:n_ref]
        idx_y = perm[n_ref:]
        p_xx = K[np.ix_(idx_x, idx_x)]
        p_yy = K[np.ix_(idx_y, idx_y)]
        p_xy = K[np.ix_(idx_x, idx_y)]
        mmd_perm = max(0.0, float(np.mean(p_xx) + np.mean(p_yy) - 2.0 * np.mean(p_xy)))
        if mmd_perm >= mmd_obs - 1e-12:
            ge_count += 1
    p_value = float((1 + ge_count) / (1 + n_permutations))

    psi_scores: dict[str, float] = {}
    if ref_features is not None and cand_features is not None:
        shared_keys = sorted(set(ref_features.keys()) & set(cand_features.keys()))
        for key in shared_keys:
            psi_scores[key] = compute_psi(ref_features[key], cand_features[key], n_bins=n_bins)

    # Always include embedding centroid cosine distance & top-variance embedding axes PSI.
    ref_centroid = np.mean(_normalize_rows(X), axis=0)
    ref_centroid_norm = ref_centroid / max(float(np.linalg.norm(ref_centroid)), 1e-12)
    ref_cos = 1.0 - (_normalize_rows(X) @ ref_centroid_norm)
    cand_cos = 1.0 - (_normalize_rows(Y) @ ref_centroid_norm)
    psi_scores["embedding_centroid_cosine_dist"] = compute_psi(ref_cos, cand_cos, n_bins=n_bins)

    variances = np.var(X, axis=0)
    top_dims = np.argsort(variances)[::-1][: min(4, X.shape[1])]
    for dim_idx in top_dims:
        psi_scores[f"embedding_dim_{int(dim_idx)}"] = compute_psi(
            X[:, int(dim_idx)], Y[:, int(dim_idx)], n_bins=n_bins
        )

    max_psi = max(psi_scores.values()) if psi_scores else 0.0
    mmd_shift = (p_value <= alpha) and (mmd_obs >= mmd_min_effect)
    psi_shift = max_psi >= psi_threshold

    return ShiftReport(
        mmd_squared=mmd_obs,
        permutation_p_value=p_value,
        psi_scores=psi_scores,
        max_psi=max_psi,
        shift_detected=bool(mmd_shift or psi_shift),
        bandwidth_gamma=eff_gamma,
        n_reference=n_ref,
        n_candidate=n_cand,
    )
