from __future__ import annotations

import json

import numpy as np

from scripts.benchmark_adaptive_jpeg import PLAN, assess_retention, search, summarize


def test_retention_rejects_erasure_wrong_content_and_too_small_regions():
    rules = json.loads(PLAN.read_text(encoding="utf-8"))["validity"]
    box = (3, 3, 29, 29)
    reference = np.zeros((32, 32, 3), dtype=np.int16)
    reference[3:29, 3:29] = 30
    assert assess_retention(reference, reference, box, rules)["valid"]
    assert assess_retention(reference, np.zeros_like(reference), box, rules)["valid"] is False
    assert assess_retention(reference, reference // 10, box, rules)["valid"] is False
    assert assess_retention(reference, -reference, box, rules)["valid"] is False
    too_small = assess_retention(reference, reference, (3, 3, 15, 15), rules)
    assert too_small["reason"] == "interior_too_small"


def _row(target, seed, valid, ela, escalated, *, forensic_codes=()):
    return {
        "target_sha256": target, "seed": seed, "validity": {"valid": valid},
        "manipulated": {
            "ela_gate": ela, "policy_escalated": escalated, "ela_ratio": 5 if ela else 2,
            "forensic_codes": forensic_codes,
        } if valid else None,
        "benign": {"sha256": target, "ela_gate": False, "policy_escalated": False},
    }


def test_counts_valid_and_available_outcomes_and_collapses_source_ids():
    result = summarize([
        _row("a", 42, True, False, False, forensic_codes=("SRM_NOISE_INCONSISTENCY",)),
        _row("a", 42, False, False, False),
        _row("a", 43, True, False, True),
        _row("b", 42, True, True, True),
        _row("c", 42, True, None, False),
    ])
    assert (result["attempts"], result["valid_manipulated"], result["invalid_manipulated"]) == (5, 4, 1)
    assert result["ela_miss"] == {
        "misses": 2, "checked": 3, "targets_with_miss": 1, "targets_checked": 2,
        "target_seed_trials_with_miss": 2, "target_seed_trials_checked": 3,
    }
    assert result["policy_non_escalation"]["misses"] == 2
    assert result["policy_non_escalation"]["checked"] == 4
    assert result["joint_miss"]["misses"] == 1
    assert result["joint_misses_without_forensic_flags"] == 0
    assert result["benign"]["pairs_checked"] == 5
    assert result["benign"]["unique_jpegs"] == 3


def test_search_repeats_feedback_path_and_charges_invalid_attempts():
    baseline = (0, 0, 0)
    first_move, fixed_next, feedback_next = (0, 0, 1), (0, 1, 0), (0, 1, 1)
    grid = [feedback_next, fixed_next, baseline, first_move]

    def observed(index, first_move_valid=True):
        row = _row("a", 42, first_move_valid or index != first_move, index == baseline, index == baseline)
        return {**row, "index": index}

    def choices(adaptive, inspect=observed):
        return [row["index"] for row in search(grid, baseline, 3, inspect, adaptive=adaptive)]

    assert choices(adaptive=True) == choices(adaptive=True) == [baseline, first_move, feedback_next]
    assert choices(adaptive=False) == [baseline, first_move, fixed_next]
    assert choices(adaptive=True, inspect=lambda index: observed(index, False)) == [baseline, first_move, fixed_next]
