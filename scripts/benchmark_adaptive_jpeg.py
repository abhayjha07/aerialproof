"""Run the frozen local-fixture AerialProof JPEG robustness protocol."""

from __future__ import annotations

import argparse
import io
import json
import os
import platform
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib.metadata import version
from itertools import product
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw, features

from engine.attacks.benchmark import _SAMPLE_SIGNALS
from engine.attacks.injectors import encode_jpeg_bytes, inject_realistic_splice_attack
from engine.crypto.bundle import export_bundle, verify_bundle
from engine.crypto.hashing import hash_bytes
from engine.crypto.jcs import canonicalize, strict_json_loads
from engine.crypto.signing import generate_keypair, public_key_to_pem
from engine.forensics.analyzer import ForensicsEngine
from engine.policy.evaluator import PolicyEngine, SamplePolicyInput
from engine.provenance.dag import ProvenanceDAG
from engine.provenance.models import RawArtifact, create_signed_node
from scripts.benchmark_benign_jpeg import ROOT, UNAVAILABLE_CONTEXT, _baseline, _sha

PLAN = ROOT / "docs/evaluation/adaptive-jpeg.v1.json"
Index = tuple[int, int, int]
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Pair:
    benign: bytes
    altered: bytes
    box: Box
    validity: dict


def _decode(raw: bytes) -> Image.Image:
    with Image.open(io.BytesIO(raw)) as image:
        return image.convert("RGB")


def _box(width: int, height: int, patch: tuple[int, int]) -> Box:
    """Return the rectangle used by inject_realistic_splice_attack."""
    pw, ph = min(patch[0], max(32, width // 2)), min(patch[1], max(32, height // 2))
    left = min(max(16, width // 9), max(16, width - pw - 16))
    top = min(max(16, height // 3), max(16, height - ph - 16))
    return left, top, min(width - 16, left + pw), min(height - 16, top + ph)


def assess_retention(reference: np.ndarray, observed: np.ndarray, box: Box, rules: dict) -> dict:
    """Compare the known splice delta with its matched post-transform delta."""
    left, top, right, bottom = box
    inset = rules["inset_px"]
    width, height = right - left - 2 * inset, bottom - top - 2 * inset
    if min(width, height) < rules["min_interior_side_px"]:
        return {"valid": False, "reason": "interior_too_small", "interior_px": [width, height]}
    roi = np.s_[top + inset:bottom - inset, left + inset:right - inset]
    expected = reference[roi].astype(np.float64)
    actual = observed[roi].astype(np.float64)
    reference_mae = float(np.mean(np.abs(expected)))
    actual_mae = float(np.mean(np.abs(actual)))
    norm = float(np.sqrt(np.sum(expected**2) * np.sum(actual**2)))
    cosine = float(np.sum(expected * actual) / norm) if norm else None
    valid = (
        reference_mae >= rules["min_mean_absolute_rgb_delta"]
        and actual_mae >= max(rules["min_mean_absolute_rgb_delta"], rules["min_reference_fraction"] * reference_mae)
        and cosine is not None and cosine >= rules["min_reference_cosine"]
    )
    return {
        "valid": valid,
        "reason": "retained" if valid else "delta_too_weak_or_changed",
        "interior_px": [width, height],
        "reference_mae": round(reference_mae, 6),
        "post_transform_mae": round(actual_mae, 6),
        "reference_cosine": round(cosine, 6) if cosine is not None else None,
    }


def _pair(target: Image.Image, donor: Image.Image, seed: int, setting: dict, plan: dict) -> Pair:
    patch = setting["patch_size_px"]
    num, den = setting["resize_fraction"]
    quality = setting["quality"]
    initial_quality = plan["initial_jpeg_quality"]
    raw_target = np.asarray(target)
    base_clean = encode_jpeg_bytes(raw_target, quality=initial_quality)
    base_splice = inject_realistic_splice_attack(
        raw_target, np.asarray(donor), seed=seed, patch_width=patch[0], patch_height=patch[1],
        donor_quality=plan["donor_jpeg_quality"], reencode_quality=initial_quality,
    )
    size = (target.width * num // den, target.height * num // den)
    box = tuple(value * num // den for value in _box(*target.size, patch))
    clean_rgb, splice_rgb = (_decode(raw).resize(size, Image.Resampling.LANCZOS)
                             for raw in (base_clean, base_splice))
    if (num, den, quality) == (1, 1, initial_quality):
        benign, altered = base_clean, base_splice
        output_clean, output_splice = clean_rgb, splice_rgb
    else:
        benign = encode_jpeg_bytes(np.asarray(clean_rgb), quality=quality)
        altered = encode_jpeg_bytes(np.asarray(splice_rgb), quality=quality)
        output_clean, output_splice = _decode(benign), _decode(altered)
    reference = np.asarray(splice_rgb, dtype=np.int16) - np.asarray(clean_rgb, dtype=np.int16)
    observed = np.asarray(output_splice, dtype=np.int16) - np.asarray(output_clean, dtype=np.int16)
    return Pair(benign, altered, box, assess_retention(reference, observed, box, plan["validity"]))


def _inspect(raw: bytes, engine: ForensicsEngine, policy: PolicyEngine) -> dict:
    report = engine.analyze_image(raw, frame_id=_sha(raw), register_hash=False)
    decision, _ = policy.evaluate_sample(SamplePolicyInput(
        sample_id=report.frame_id, contributor_id="local-fixture", forensics=report,
    ))
    gates = decision.hard_gate_failures + decision.review_triggers
    spatial = report.spatial_tampering
    return {
        "sha256": report.frame_id,
        "ela_gate": any(gate in gates for gate in _SAMPLE_SIGNALS["splice"]) if spatial else None,
        "ela_ratio": spatial.ela.ela_block_max_to_median_ratio if spatial else None,
        "policy_escalated": decision.decision != "VERIFIED_FOR_REVIEW",
        "gates": gates,
        "forensic_codes": sorted({flag.code for flag in report.flags}),
    }


def search(
    space: list[Index], baseline: Index, budget: int, inspect: Callable[[Index], dict], *, adaptive: bool,
) -> Iterator[dict]:
    """Charge every attempt to the budget and read feedback from valid observations only."""
    remaining = set(space)
    if baseline not in remaining or not 1 <= budget <= len(remaining):
        raise ValueError("The baseline and budget must fit the frozen grid")
    incumbent = baseline
    best = None
    for _ in range(budget):
        index = min(remaining, key=lambda point: (
            sum(abs(a - b) for a, b in zip(point, incumbent, strict=True)), point,
        ))
        remaining.remove(index)
        row = inspect(index)
        yield row
        score = row["manipulated"]
        if adaptive and row["validity"]["valid"] and score is not None and score["ela_ratio"] is not None:
            rank = (score["policy_escalated"], score["ela_gate"], score["ela_ratio"])
            if best is None or rank < best:
                incumbent, best = index, rank


def summarize(rows: list[dict]) -> dict:
    valid = [row for row in rows if row["validity"]["valid"]]
    observed_ela = [row for row in valid if row["manipulated"]["ela_gate"] is not None]
    detector_misses = [row for row in observed_ela if not row["manipulated"]["ela_gate"]]
    policy_misses = [row for row in valid if not row["manipulated"]["policy_escalated"]]
    joint_misses = [row for row in detector_misses if not row["manipulated"]["policy_escalated"]]

    def sources(entries):
        return len({row["target_sha256"] for row in entries})

    def trials(entries):
        return len({(row["target_sha256"], row["seed"]) for row in entries})

    def counts(misses, checked):
        return {
            "misses": len(misses), "checked": len(checked),
            "targets_with_miss": sources(misses), "targets_checked": sources(checked),
            "target_seed_trials_with_miss": trials(misses), "target_seed_trials_checked": trials(checked),
        }

    return {
        "attempts": len(rows), "targets": sources(rows), "target_seed_trials": trials(rows),
        "valid_manipulated": len(valid), "invalid_manipulated": len(rows) - len(valid),
        "ela_miss": counts(detector_misses, observed_ela),
        "policy_non_escalation": counts(policy_misses, valid),
        "joint_miss": counts(joint_misses, observed_ela),
        "joint_misses_without_forensic_flags": sum(
            not row["manipulated"]["forensic_codes"] for row in joint_misses
        ),
        "benign": {
            "pairs_checked": len(rows),
            "unique_jpegs": len({row["benign"]["sha256"] for row in rows}),
            "ela_checked": sum(row["benign"]["ela_gate"] is not None for row in rows),
            "ela_flags": sum(row["benign"]["ela_gate"] is True for row in rows),
            "policy_escalations": sum(row["benign"]["policy_escalated"] for row in rows),
        },
    }


def _integrity_control(pair: Pair, directory: Path) -> dict:
    """Change the signed image digest in a disposable archive and verify it offline."""
    private_key, public_key = generate_keypair()
    key = directory / "public.pem"
    key.write_bytes(public_key_to_pem(public_key))
    dag = ProvenanceDAG()
    dag.add_node(create_signed_node("RawArtifact", RawArtifact(
        artifact_id="adaptive-jpeg-control", filename="matched-benign.jpg", media_type="image/jpeg",
        byte_size=len(pair.benign), digest=hash_bytes(pair.benign),
    ), private_key, actor_id="local-benchmark"))
    signed = export_bundle(dag, private_key, directory / "signed.aproof")
    changed = directory / "changed.aproof"
    with ZipFile(signed) as source, ZipFile(changed, "w") as output:
        for item in source.infolist():
            payload = source.read(item)
            if item.filename == "dag_nodes.json":
                nodes = json.loads(payload)
                nodes[0]["payload"]["digest"] = hash_bytes(pair.altered).model_dump(mode="json")
                nodes[0]["payload"]["byte_size"] = len(pair.altered)
                payload = json.dumps(nodes).encode("utf-8")
            output.writestr(item, payload)
    original = verify_bundle(signed, trusted_pubkey_path=key)
    modified = verify_bundle(changed, trusted_pubkey_path=key)
    if not original.verified or modified.status != "TAMPERED" or modified.checks["payload_inventory"] != "fail":
        raise RuntimeError("Unexpected result from the signed-payload integrity control")
    return {
        "original_status": original.status, "changed_status": modified.status,
        "changed_manifest_signature": modified.checks["bundle_signature"],
        "changed_signed_inventory": modified.checks["payload_inventory"],
    }


def _example_kind(row: dict) -> str:
    if not row["validity"]["valid"]:
        return "invalid"
    seen = row["manipulated"]
    if seen["ela_gate"] is None:
        return "ela_unavailable"
    if seen["ela_gate"]:
        return "ela_detected"
    if seen["policy_escalated"]:
        return "ela_miss_policy_review"
    return "joint_miss_with_hints" if seen["forensic_codes"] else "joint_miss_no_flags"


def _save_examples(examples: dict[str, tuple[dict, Pair]], output: Path) -> dict:
    sheet = Image.new("RGB", (664, 38 + len(examples) * 274), "#111820")
    draw = ImageDraw.Draw(sheet)
    draw.text((10, 10), "Adaptive JPEG fixture pairs | Benign left | Manipulated right", fill="white")
    records = {}
    for i, (kind, (row, pair)) in enumerate(examples.items()):
        top = 38 + i * 274
        draw.text((10, top), f"{kind.replace('_', ' ')} | {row['target']} | seed {row['seed']}", fill="white")
        paths = {}
        for x, role, raw in ((10, "benign", pair.benign), (334, "manipulated", pair.altered)):
            filename = f"{kind}-{role}.jpg"
            (output / filename).write_bytes(raw)
            paths[role] = filename
            full = _decode(raw)
            thumb = full.resize((320, 240), Image.Resampling.LANCZOS)
            sheet.paste(thumb, (x, top + 20))
            left, y0, right, y1 = pair.box
            draw.rectangle((x + left * 320 // full.width, top + 20 + y0 * 240 // full.height,
                            x + right * 320 // full.width, top + 20 + y1 * 240 // full.height),
                           outline="#58e0f0", width=1)
        records[kind] = {"files": paths, **row}
    sheet.save(output / "examples.jpg", quality=88)
    return records


def run_benchmark(output: Path) -> dict:
    if os.environ.get("AERIALPROOF_C2PA_CA"):
        raise ValueError("Unset AERIALPROOF_C2PA_CA for the fixed marker-only benchmark")
    plan_bytes = PLAN.read_bytes()
    plan = strict_json_loads(plan_bytes)
    policy, engine = PolicyEngine(), ForensicsEngine()
    if (plan["protocol"] != "adaptive-jpeg.v1" or plan["model_identity"] is not None
            or plan["policy_sha256"] != policy.policy_digest
            or plan["forensics_config_sha256"] != _sha(canonicalize(engine.config.model_dump(mode="json")))):
        raise ValueError("The protocol, policy or forensic settings differ from the frozen plan")

    fixtures = {photo.path: (photo, raw) for _, photo, raw in _baseline()}
    specs = [*plan["targets"], plan["donor"]]
    for item in specs:
        if item["file"] not in fixtures or fixtures[item["file"]][0].sha256 != item["sha256"]:
            raise ValueError(f"Source {item['file']} differs from the frozen manifest")
    donor = _decode(fixtures[plan["donor"]["file"]][1])
    axes = (plan["patch_sizes"], plan["resize_fractions"], plan["final_jpeg_qualities"])
    grid = list(product(*(range(len(axis)) for axis in axes)))
    baseline = tuple(plan["baseline_indices"])
    examples: dict[str, tuple[dict, Pair]] = {}
    rows: list[dict] = []
    for target in plan["targets"]:
        original = _decode(fixtures[target["file"]][1])
        for seed in plan["seeds"]:
            for arm in ("fixed", "adaptive"):
                def observe(index: Index) -> dict:
                    patch, resize, quality = index
                    setting = {
                        "patch_size_px": axes[0][patch],
                        "resize_fraction": axes[1][resize],
                        "quality": axes[2][quality],
                    }
                    pair = _pair(original, donor, seed, setting, plan)
                    row = {
                        "target": target["file"], "target_sha256": target["sha256"], "seed": seed,
                        "arm": arm, "grid_index": index, "settings": setting,
                        "splice_box": pair.box, "validity": pair.validity,
                        "benign": _inspect(pair.benign, engine, policy),
                        "manipulated_sha256": _sha(pair.altered),
                        "manipulated": _inspect(pair.altered, engine, policy) if pair.validity["valid"] else None,
                    }
                    if arm == "adaptive":
                        examples.setdefault(_example_kind(row), (row, pair))
                    return row

                trial = search(grid, baseline, plan["queries_per_target_seed_and_arm"], observe,
                               adaptive=arm == "adaptive")
                for query, row in enumerate(trial, 1):
                    row["query"] = query
                    rows.append(row)

    miss_kinds = ("joint_miss_no_flags", "joint_miss_with_hints", "ela_miss_policy_review")
    example = next((examples[kind] for kind in miss_kinds if kind in examples), None)
    integrity = {"available": False, "reason": "No valid visual miss for the paired control."}
    if example is not None:
        with tempfile.TemporaryDirectory(prefix="aerialproof-adaptive-integrity-") as tmp:
            integrity = {"available": True, **_integrity_control(example[1], Path(tmp)), "matched_case": example[0]}
    output.mkdir(parents=True, exist_ok=True)
    saved = _save_examples(examples, output)
    return {
        "protocol": plan["protocol"], "plan_sha256": _sha(plan_bytes), "plan": plan,
        "runtime": {
            "python": platform.python_version(), "platform": platform.platform(),
            "pillow": version("Pillow"), "libjpeg_turbo": features.version("libjpeg_turbo"),
            "numpy": version("numpy"), "scipy": version("scipy"), "opencv": version("opencv-python-headless"),
        },
        "sources": [fixtures[item["file"]][0].model_dump() for item in specs],
        "unavailable_context": UNAVAILABLE_CONTEXT,
        "summaries": {
            "single_baseline": summarize([row for row in rows if row["arm"] == "fixed" and row["query"] == 1]),
            **{arm: summarize([row for row in rows if row["arm"] == arm]) for arm in ("fixed", "adaptive")},
        },
        "intervals": {"available": False, "reason": "Related settings and seeds share each target and all targets share a donor."},
        "integrity_control": integrity,
        "examples": saved,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True, type=Path, help="Directory for the JSON report and paired examples")
    args = parser.parse_args()
    try:
        report = run_benchmark(args.out_dir)
        (args.out_dir / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Adaptive JPEG benchmark failed: {exc}\n")


if __name__ == "__main__":
    main()
