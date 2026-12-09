from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from typing import Literal

Split = Literal["train", "calibration", "evaluation"]
MIN_HOLDOUT_SOURCES_PER_CLASS = 2


def partition_model_sources(
    sources: Iterable[tuple[str, str]], classes: Sequence[str], seed: int
) -> tuple[dict[str, Split], str | None]:
    """Assign original content IDs before generating any model inputs."""
    labels_by_source: dict[str, str] = {}
    for source_id, label in sources:
        if label not in classes:
            raise ValueError(f"Unknown model source class: {label}")
        if labels_by_source.setdefault(source_id, label) != label:
            raise ValueError("The same source image has conflicting class labels")

    grouped = {
        label: [source_id for source_id, assigned in labels_by_source.items() if assigned == label]
        for label in classes
    }
    # Keep one or more training originals, plus two independent originals in
    # each holdout partition per class. Derived views never satisfy this floor.
    required = 1 + 2 * MIN_HOLDOUT_SOURCES_PER_CLASS
    if any(len(ids) < required for ids in grouped.values()):
        return dict.fromkeys(labels_by_source, "train"), (
            f"At least {required} distinct originals per class are required "
            "for training and two class-covered holdout groups."
        )

    result: dict[str, Split] = {}
    for label, ids in grouped.items():
        ordered = sorted(ids, key=lambda source_id: (
            hashlib.sha256(f"{seed}:{label}:{source_id}".encode()).digest(), source_id
        ))
        n_holdout = max(MIN_HOLDOUT_SOURCES_PER_CLASS, len(ordered) // 5)
        for i, source_id in enumerate(ordered):
            result[source_id] = (
                "evaluation" if i < n_holdout else "calibration" if i < 2 * n_holdout else "train"
            )
    return result, None
