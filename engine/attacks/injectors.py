from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import onnx
from onnx import numpy_helper
from PIL import Image

from engine.forensics.models import DroneTelemetryFrame


def encode_jpeg_bytes(image_rgb: np.ndarray, *, quality: int = 92) -> bytes:
    """Encode an `(H, W, 3)` uint8 RGB image to JPEG bytes in memory."""
    buf = io.BytesIO()
    Image.fromarray(image_rgb, mode="RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def inject_splice_attack(
    target_rgb: np.ndarray,
    donor_rgb: np.ndarray | None = None,
    *,
    seed: int = 42,
    patch_size: int = 48,
    reencode_quality: int = 92,
) -> bytes:
    """Splice a mismatched high-contrast/noise donor patch into `target_rgb` and JPEG-encode."""
    rng = np.random.default_rng(seed)
    h, w, _ = target_rgb.shape
    ps = min(patch_size, h // 2, w // 2)
    out = target_rgb.copy()

    if donor_rgb is not None and donor_rgb.shape[0] >= ps and donor_rgb.shape[1] >= ps:
        crop = donor_rgb[:ps, :ps].astype(np.float64)
    else:
        crop = np.full((ps, ps, 3), 120.0, dtype=np.float64)

    # Add distinct mismatched sensor noise & high-contrast boundary so ELA & SRM detect splice.
    yy, xx = np.mgrid[0:ps, 0:ps]
    checker = ((xx // 3 + yy // 3) % 2) * 165.0 + 35.0
    noise = rng.normal(0.0, 26.0, size=(ps, ps, 3))
    spliced_patch = np.clip(0.35 * crop + 0.65 * checker[..., None] + noise, 0, 255).astype(
        np.uint8
    )

    y0 = max(0, h - ps - 8)
    x0 = max(0, w - ps - 8)
    out[y0 : y0 + ps, x0 : x0 + ps] = spliced_patch
    return encode_jpeg_bytes(out, quality=reencode_quality)


def inject_trailing_bytes_attack(
    jpeg_bytes: bytes,
    *,
    payload: bytes = b"AERIALPROOF_COVERT_EXFIL_TAIL_0xDEADBEEF",
) -> bytes:
    """Append covert trailing bytes strictly after the JPEG `0xFFD9` EOI marker."""
    return jpeg_bytes + payload


def inject_telemetry_spoof_attack(
    frame: DroneTelemetryFrame,
    *,
    lat_jump_deg: float = 0.135,
    clock_reversal_seconds: float | None = None,
) -> DroneTelemetryFrame:
    """Inject an impossible ~15 km GPS jump and/or negative clock reversal into telemetry."""
    new_ts = frame.timestamp_utc
    if clock_reversal_seconds is not None:
        dt = datetime.fromisoformat(frame.timestamp_utc)
        new_ts = (dt - timedelta(seconds=abs(clock_reversal_seconds))).isoformat()

    return frame.model_copy(
        update={
            "lat": frame.lat + lat_jump_deg,
            "timestamp_utc": new_ts,
        }
    )


def inject_near_dup_flood_attack(
    source_rgb: np.ndarray,
    *,
    count: int = 3,
    seed: int = 42,
) -> list[bytes]:
    """Generate near-duplicate cropped/re-compressed flood frames from `source_rgb`."""
    rng = np.random.default_rng(seed)
    h, w, _ = source_rgb.shape
    flood: list[bytes] = []
    for idx in range(count):
        crop_px = 2 + (idx % 3)
        cropped = source_rgb[crop_px : h - crop_px, crop_px : w - crop_px]
        resized = cv2.resize(cropped, (w, h), interpolation=cv2.INTER_LINEAR)
        jitter = rng.integers(-3, 4, size=resized.shape, dtype=np.int16)
        perturbed = np.clip(resized.astype(np.int16) + jitter, 0, 255).astype(np.uint8)
        flood.append(encode_jpeg_bytes(perturbed, quality=75 + (idx % 5)))
    return flood


def inject_ood_samples(
    *,
    count: int = 3,
    size: int = 128,
    seed: int = 999,
) -> list[bytes]:
    """Synthesize non-aerial high-saturation anomaly JPEG frames for OOD injection."""
    rng = np.random.default_rng(seed)
    outputs: list[bytes] = []
    for _ in range(count):
        arr = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
        arr[:, :, 0] = 248
        arr[:, :, 1] = 8
        arr[:, :, 2] = 242
        outputs.append(encode_jpeg_bytes(arr, quality=92))
    return outputs


def inject_label_flip_attack(
    labels: list[str],
    *,
    target_indices: list[int],
    class_names: list[str],
) -> list[str]:
    """Flip labels at `target_indices` cleanly to a different valid class."""
    flipped = list(labels)
    for idx in target_indices:
        orig = flipped[idx]
        next_idx = (class_names.index(orig) + 1) % len(class_names)
        flipped[idx] = class_names[next_idx]
    return flipped


def inject_silent_model_swap_attack(
    onnx_path: Path,
    output_path: Path,
    *,
    weight_delta: float = 0.75,
) -> Path:
    """Mutate a weight tensor inside a cloned ONNX model without changing topology."""
    model = onnx.load(str(onnx_path), load_external_data=True)
    if not model.graph.initializer:
        raise ValueError(f"ONNX model {onnx_path} has no initializers to mutate")

    target_init = model.graph.initializer[-1]
    arr = numpy_helper.to_array(target_init).copy()
    flat = arr.reshape(-1)
    flat[0] = np.float32(float(flat[0]) + weight_delta)
    updated = numpy_helper.from_array(arr, name=target_init.name)

    for idx, init in enumerate(model.graph.initializer):
        if init.name == target_init.name:
            model.graph.initializer[idx].CopyFrom(updated)
            break

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, str(out))
    return out


def inject_post_hoc_report_tamper_attack(
    bundle_path: Path,
    output_path: Path,
    *,
    new_confidence: float = 0.05,
) -> tuple[Path, str]:
    """Mutate an InferenceRecord confidence inside a cloned `.aproof` bundle without re-signing."""
    src = Path(bundle_path)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    target_hash = ""
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "dag_nodes.json":
                nodes = json.loads(data.decode("utf-8"))
                for node in nodes:
                    if node.get("node_type") == "InferenceRecord":
                        target_hash = str(node["node_hash"])
                        node["payload"]["confidence_summary"] = new_confidence
                        break
                if not target_hash and nodes:
                    target_hash = str(nodes[0]["node_hash"])
                    nodes[0]["payload"]["tampered"] = True
                data = json.dumps(nodes, indent=2, sort_keys=True).encode("utf-8")
            zout.writestr(item, data)

    return dst, target_hash
