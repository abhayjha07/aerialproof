"""Run the descriptive benign-edit JPEG benchmark on local photos."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image, features
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from engine.crypto.jcs import strict_json_loads
from engine.forensics.analyzer import ForensicsEngine
from engine.forensics.models import SRM_ADVISORY_CODES, FlagSeverity
from engine.policy.evaluator import PolicyEngine, SamplePolicyInput

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "assets/demo_uav"
TRAILING_FLAG = "JPEG_TRAILING_BYTES"
UNAVAILABLE_CONTEXT = {
    "near_duplicate_search": "No reference index. Related edits are kept out of the BK-Trees.",
    "flight_and_telemetry": "No flight sequence or telemetry supplied.",
    "dataset_and_contributor": "No OOD reference, batch shift, label audit, or contributor history supplied.",
    "model_reliability": "No model audit or predictions supplied.",
    "signed_evidence": "No signed bundle, DAG, or custody ledger supplied.",
    "c2pa_trust": "The JPEG marker check runs. SDK trust validation is disabled for these runs.",
}


@dataclass(frozen=True)
class Transform:
    name: str
    quality: int | None = None
    half_size: bool = False
    strip_headers: bool = False


TRANSFORMS = (
    Transform("untouched"),
    Transform("resize_half_export_q95", quality=95, half_size=True),
    *(Transform(f"recompress_q{quality}", quality=quality) for quality in (60, 80, 95)),
    Transform("remove_header_metadata", strip_headers=True),
    Transform("resize_half_recompress_q80", quality=80, half_size=True),
)
ENCODE_SETTINGS = {
    "resampling": "Pillow Lanczos",
    "resize": "floor each dimension / 2, minimum 1",
    "color_mode": "RGB, stored orientation",
    "subsampling": 2,
    "optimize": False,
    "progressive": False,
    "metadata": "Carry EXIF, XMP, and comments when supplied by Pillow, and ICC for RGB inputs. "
                "EXIF dimensions are carried unchanged. Other application segments may be dropped.",
}
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Photo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Text
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source: Text
    attribution: Text
    permission: Text
    source_category: Literal["documented_camera_original", "published_jpeg"]
    origin_evidence: Text


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    photos: list[Photo] = Field(min_length=1)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _baseline() -> Iterator[tuple[str, Photo, bytes]]:
    """Read the repository's existing attribution table for its aerial JPEGs."""
    for line in (DEMO / "ATTRIBUTION.md").read_text(encoding="utf-8").splitlines():
        columns = line.removeprefix("|").removesuffix("|").split("|")
        if not line.startswith("|") or len(columns) != 6:
            continue
        filename, category, license_text, attribution, _, source = (part.strip() for part in columns)
        if category not in ("`aerial_flood`", "`aerial_urban`", "`aerial_water`"):
            continue
        filename = filename.strip("`")
        raw = (DEMO / filename).read_bytes()
        yield "repository_aerial", Photo(
            path=filename, sha256=_sha(raw), source=source, attribution=attribution,
            permission=license_text, source_category="published_jpeg",
            origin_evidence="Published Wikimedia Commons JPEG normalized for the repository demo.",
        ), raw


def _additional(manifest_path: Path) -> Iterator[tuple[str, Photo, bytes]]:
    manifest = Manifest.model_validate(strict_json_loads(manifest_path.read_bytes()))
    root = manifest_path.resolve().parent
    for photo in manifest.photos:
        path = (root / photo.path).resolve()
        if Path(photo.path).is_absolute() or not path.is_relative_to(root):
            raise ValueError(f"{photo.path}: use a path within the manifest directory")
        raw = path.read_bytes()
        if _sha(raw) != photo.sha256:
            raise ValueError(f"{photo.path}: SHA-256 does not match the manifest")
        yield "local_manifest", photo, raw


def _remove_header_metadata(raw: bytes) -> bytes:
    """Remove APP1, APP13, and COM before the first scan and preserve the rest."""
    if not raw.startswith(b"\xff\xd8"):
        raise ValueError("Expected a JPEG start marker")
    output = bytearray(raw[:2])
    offset = 2
    while offset < len(raw) and raw[offset] == 0xFF:
        start = offset
        while offset < len(raw) and raw[offset] == 0xFF:
            offset += 1
        if offset == len(raw):
            break
        marker = raw[offset]
        offset += 1
        if marker in (0xDA, 0xD9):
            return bytes(output) + raw[start:]
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            output.extend(raw[start:offset])
            continue
        size = int.from_bytes(raw[offset:offset + 2], "big")
        if marker == 0 or size < 2 or offset + size > len(raw):
            break
        end = offset + size
        if marker not in (0xE1, 0xED, 0xFE):
            output.extend(raw[start:end])
        offset = end
    raise ValueError("Cannot remove metadata from a malformed JPEG header")


def variants(raw: bytes) -> Iterator[tuple[str, bytes]]:
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != "JPEG":
            raise ValueError("Expected a JPEG input")
        image.load()
        rgb = image.convert("RGB")
        metadata = {key: image.info[key] for key in ("exif", "xmp", "comment") if image.info.get(key)}
        if image.mode == "RGB" and image.info.get("icc_profile"):
            metadata["icc_profile"] = image.info["icc_profile"]
    for transform in TRANSFORMS:
        if transform.strip_headers:
            payload = _remove_header_metadata(raw)
        elif transform.quality is None:
            payload = raw
        else:
            rendered = rgb
            if transform.half_size:
                size = (max(1, rgb.width // 2), max(1, rgb.height // 2))
                rendered = rgb.resize(size, Image.Resampling.LANCZOS)
            output = io.BytesIO()
            rendered.save(output, format="JPEG", quality=transform.quality, subsampling=2,
                          optimize=False, progressive=False, **metadata)
            payload = output.getvalue()
        yield transform.name, payload


def _exif_status(raw: bytes) -> str:
    # Expose availability only. Do not write camera identifiers or coordinates.
    try:
        with Image.open(io.BytesIO(raw)) as image:
            return "present" if image.getexif() else "absent"
    except (OSError, ValueError, SyntaxError):
        return "unreadable"


def _inspect(raw: bytes, sample_id: str, engine: ForensicsEngine, policy: PolicyEngine) -> dict:
    report = engine.analyze_image(raw, frame_id=sample_id, register_hash=False)
    decision, _ = policy.evaluate_sample(SamplePolicyInput(
        sample_id=sample_id, contributor_id="unprofiled", forensics=report,
    ))
    review_flags = [flag for flag in report.flags if flag.severity != FlagSeverity.INFO]
    by_layer = {
        "container": True,
        "spatial": report.spatial_tampering is not None,
        "quality": report.patch_quality is not None,
    }
    other_checks = {
        f"{layer}_review": (
            any(flag.layer == layer and flag.code != TRAILING_FLAG for flag in review_flags)
            if available else None
        )
        for layer, available in by_layer.items()
    }
    container = report.container
    return {
        "output_sha256": _sha(raw),
        "exif": _exif_status(raw),
        "dimensions": [container.width, container.height],
        "jpeg_end_offset": container.eoi_offset,
        "trailing_bytes": container.trailing_bytes_count if container.eoi_offset is not None else None,
        "c2pa": report.c2pa.model_dump(mode="json") if report.c2pa else None,
        "perceptual_fingerprints_computed": report.perceptual_hashes is not None,
        "checks": {
            "jpeg_trailing_data": (
                any(flag.code == TRAILING_FLAG for flag in report.flags)
                if container.is_jpeg and container.eoi_offset is not None else None
            ),
            "srm_hint": (
                any(flag.code in SRM_ADVISORY_CODES for flag in report.flags)
                if by_layer["spatial"] else None
            ),
            "other_forensic_review": any(other_checks.values()),
            **other_checks,
            "policy_escalation": decision.decision != "VERIFIED_FOR_REVIEW",
        },
        "forensic_flags": [flag.model_dump(mode="json", exclude={"metrics"}) for flag in report.flags],
        "policy": {
            "decision": decision.decision,
            "hard_gates": decision.hard_gate_failures,
            "review_gates": decision.review_triggers,
            "triggered_axes": {
                axis: {"gates": assessment.triggered_gates, "reasons": assessment.reasons}
                for axis, assessment in decision.axes.items() if assessment.triggered_gates
            },
        },
    }


def _pair_status(before: bool | None, after: bool | None) -> str:
    if before is None or after is None:
        return "unavailable"
    if before == after:
        return "retained_flag" if before else "retained_clear"
    return "introduced" if after else "removed"


def _flag_codes(row: dict) -> set[str]:
    return {flag["code"] for flag in row["forensic_flags"] if flag["severity"] != FlagSeverity.INFO}


def _gates(row: dict) -> set[str]:
    return set(row["policy"]["hard_gates"] + row["policy"]["review_gates"])


def _pair(control: dict, variant: dict) -> dict:
    comparable_layers = {
        layer for layer in ("container", "spatial", "quality")
        if all(row["checks"][f"{layer}_review"] is not None for row in (control, variant))
    }

    def comparable_flags(row: dict) -> set[str]:
        return {
            flag["code"] for flag in row["forensic_flags"]
            if flag["severity"] != FlagSeverity.INFO and flag["layer"] in comparable_layers
            and flag["code"] != TRAILING_FLAG
        }

    before, after = comparable_flags(control), comparable_flags(variant)
    return {
        "checks": {key: _pair_status(value, variant["checks"][key]) for key, value in control["checks"].items()},
        "other_flags_introduced": sorted(after - before),
        "other_flags_removed": sorted(before - after),
        "policy_gates_observed_only_in_variant": sorted(_gates(variant) - _gates(control)),
        "policy_gates_observed_only_in_control": sorted(_gates(control) - _gates(variant)),
    }


def summarize(rows: Sequence[dict]) -> list[dict]:
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["source_category"], row["transform"]].append(row)
    summaries = []
    for (category, transform), members in sorted(groups.items()):
        checks = {}
        for key in members[0]["checks"]:
            values = [row["checks"][key] for row in members]
            checked = sum(value is not None for value in values)
            flagged = sum(value is True for value in values)
            checks[key] = {"flagged": flagged, "checked": checked, "rate": flagged / checked if checked else None}
        summaries.append({
            "source_category": category,
            "transform": transform,
            "sources": len({row["source_sha256"] for row in members}),
            "checks": checks,
            "other_review_flag_counts": dict(sorted(Counter(
                code for row in members for code in _flag_codes(row) - {TRAILING_FLAG}
            ).items())),
            "policy_gate_counts": dict(sorted(Counter(gate for row in members for gate in _gates(row)).items())),
            "paired_counts": {
                key: dict(sorted(Counter(row["paired_to_control"]["checks"][key] for row in members).items()))
                for key in checks
            } if transform != "untouched" else None,
        })
    return summaries


def run_benchmark(manifest_path: Path | None = None) -> dict:
    if os.environ.get("AERIALPROOF_C2PA_CA"):
        raise ValueError("Unset AERIALPROOF_C2PA_CA for the fixed marker-only benchmark")
    engine, policy = ForensicsEngine(), PolicyEngine()
    sources: dict[str, dict] = {}
    rows: list[dict] = []
    baseline = list(_baseline())
    if not baseline:
        raise ValueError("No attributed aerial JPEGs found in the repository baseline")
    cohorts = [baseline]
    if manifest_path is not None:
        cohorts.append(_additional(manifest_path))
    for cohort in cohorts:
        for origin, photo, raw in cohort:
            if photo.sha256 in sources:
                raise ValueError(f"{photo.path}: duplicate original SHA-256")
            sources[photo.sha256] = {**photo.model_dump(), "cohort": origin, "exif": _exif_status(raw)}
            control = None
            try:
                for name, payload in variants(raw):
                    observed = _inspect(payload, f"{photo.sha256}:{name}", engine, policy)
                    pair = _pair(control, observed) if control is not None else None
                    rows.append({
                        "source_sha256": photo.sha256,
                        "source_category": photo.source_category,
                        "transform": name,
                        **observed,
                        "paired_to_control": pair,
                    })
                    if control is None:
                        control = observed
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                raise ValueError(f"{photo.path}: {exc}") from exc

    return {
        "protocol_version": "benign-jpeg.v1",
        "runtime": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "pillow": version("Pillow"),
            "libjpeg": features.version("jpg"),
            "libjpeg_turbo": features.version("libjpeg_turbo"),
            "numpy": version("numpy"),
            "scipy": version("scipy"),
            "opencv": version("opencv-python-headless"),
        },
        "transforms": [asdict(transform) for transform in TRANSFORMS],
        "encode_settings": ENCODE_SETTINGS,
        "metadata_removal": "Remove pre-scan APP1 (EXIF/XMP), APP13, and COM. Preserve compressed scans, other segments and trailing data.",
        "forensics_settings": engine.config.model_dump(mode="json"),
        "policy_settings": policy.policy.model_dump(mode="json"),
        "policy_digest": policy.policy_digest,
        "unavailable_context": UNAVAILABLE_CONTEXT,
        "uncertainty": {
            "available": False,
            "reason": "No defensible capture-group sampling design. Related variants share the original source unit.",
        },
        "counts": {"originals": len(sources), "derived_variants": len(rows) - len(sources)},
        "sources": sources,
        "rows": rows,
        "by_source_category_and_transform": summarize(rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, help="Optional manifest of permissioned local JPEGs.")
    parser.add_argument("--out", type=Path, help="Write the JSON report to this path. Defaults to stdout.")
    args = parser.parse_args()
    try:
        rendered = json.dumps(run_benchmark(args.manifest), indent=2, allow_nan=False) + "\n"
        if args.out is None:
            print(rendered, end="")
        else:
            args.out.write_text(rendered, encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Benign JPEG benchmark failed: {exc}\n")


if __name__ == "__main__":
    main()
