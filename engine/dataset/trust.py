from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from engine.dataset.models import ContributorTrustProfile


class ContributorTrustTracker:
    """Conjugate Beta-Binomial contributor risk tracker with deterministic quarantine."""

    def __init__(
        self,
        *,
        alpha_prior: float = 1.0,
        beta_prior: float = 9.0,
        quarantine_threshold: float = 0.35,
        min_samples_for_quarantine: int = 5,
    ) -> None:
        if alpha_prior <= 0.0 or beta_prior <= 0.0:
            raise ValueError(
                f"Beta priors must be strictly positive, got alpha={alpha_prior}, beta={beta_prior}"
            )
        if not 0.0 < quarantine_threshold < 1.0:
            raise ValueError(
                f"quarantine_threshold must be in (0, 1), got {quarantine_threshold}"
            )
        if min_samples_for_quarantine < 1:
            raise ValueError(
                f"min_samples_for_quarantine must be >= 1, got {min_samples_for_quarantine}"
            )

        self._alpha_prior = float(alpha_prior)
        self._beta_prior = float(beta_prior)
        self._quarantine_threshold = float(quarantine_threshold)
        self._min_samples = int(min_samples_for_quarantine)

        self._flagged_counts: dict[str, int] = defaultdict(int)
        self._total_counts: dict[str, int] = defaultdict(int)

    def record(self, contributor_id: str, *, flagged: bool, count: int = 1) -> None:
        """Record `count` clean or flagged sample outcomes for `contributor_id`."""
        if count < 0:
            raise ValueError(f"count must be non-negative, got {count}")
        if count == 0:
            return
        self._total_counts[contributor_id] += count
        if flagged:
            self._flagged_counts[contributor_id] += count

    def record_many(self, outcomes: Sequence[tuple[str, bool]]) -> None:
        """Record a batch of `(contributor_id, flagged)` outcomes."""
        for contributor_id, flagged in outcomes:
            self.record(contributor_id, flagged=flagged)

    def get_profile(self, contributor_id: str) -> ContributorTrustProfile:
        """Compute exact closed-form Beta-Binomial posterior mean, variance, and quarantine status."""
        total = self._total_counts.get(contributor_id, 0)
        flagged = self._flagged_counts.get(contributor_id, 0)
        clean = total - flagged

        alpha = self._alpha_prior + float(flagged)
        beta = self._beta_prior + float(clean)
        total_weight = alpha + beta
        posterior_mean = alpha / total_weight
        posterior_var = (alpha * beta) / ((total_weight ** 2) * (total_weight + 1.0))
        quarantined = (total >= self._min_samples) and (
            posterior_mean >= self._quarantine_threshold
        )

        return ContributorTrustProfile(
            contributor_id=contributor_id,
            alpha=alpha,
            beta=beta,
            posterior_risk_mean=posterior_mean,
            posterior_variance=posterior_var,
            total_samples=total,
            flagged_samples=flagged,
            quarantined=quarantined,
        )

    def all_profiles(self) -> list[ContributorTrustProfile]:
        """Return trust profiles for all tracked contributors sorted by contributor_id."""
        return [self.get_profile(cid) for cid in sorted(self._total_counts)]
