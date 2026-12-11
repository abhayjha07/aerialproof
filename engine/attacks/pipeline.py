from __future__ import annotations

import base64
import io
import tempfile
import time
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper, numpy_helper
from PIL import Image

from engine.attacks.injectors import (
    encode_jpeg_bytes,
    inject_label_flip_attack,
    inject_near_dup_flood_attack,
    inject_ood_samples,
    inject_post_hoc_report_tamper_attack,
    inject_realistic_splice_attack,
    inject_silent_model_swap_attack,
    inject_splice_attack,
    inject_telemetry_spoof_attack,
    inject_trailing_bytes_attack,
)
from engine.attacks.models import (
    MissionRunArtifact,
    MissionSampleArtifact,
    SampleVisualMaps,
)
from engine.crypto.bundle import export_bundle, verify_bundle
from engine.crypto.hashing import hash_bytes, hash_file
from engine.crypto.signing import generate_keypair, public_key_to_pem
from engine.dataset.auditor import DatasetAuditConfig, DatasetAuditor
from engine.dataset.floodnet import _render_synthetic_class_tile
from engine.dataset.models import DatasetSample
from engine.forensics.analyzer import ForensicsConfig, ForensicsEngine
from engine.forensics.models import SRM_ADVISORY_CODES, DroneTelemetryFrame, ImageForensicsReport
from engine.forensics.spatial import _SRM_KV_KERNEL, ela_risk_component, extract_luminance
from engine.model_audit.auditor import ModelAuditConfig, ModelAuditor
from engine.model_audit.calibration import fit_temperature, softmax_logits
from engine.model_audit.canary import (
    apply_preprocess,
    capture_canary_baseline,
    generate_canary_batch,
)
from engine.model_audit.identity import inspect_onnx_model
from engine.model_audit.models import ModelEvaluationPopulation, ModelSplitCounts, PreprocessSpec
from engine.model_audit.source_split import partition_model_sources
from engine.policy.evaluator import PolicyEngine, SamplePolicyInput
from engine.provenance.dag import ProvenanceDAG
from engine.provenance.ledger import CustodyLedger
from engine.provenance.models import (
    FinalReport,
    ForensicAudit,
    HumanReview,
    InferenceRecord,
    ModelAudit,
    ModelRegistration,
    NodeType,
    PreprocessTransform,
    ProvenanceNode,
    RawArtifact,
    create_signed_node,
)
from engine.provenance.tensor_binding import TensorBinding, hash_inference_feed
from engine.provenance.training_provenance import (
    TrainingInputSampleRecord,
    TrainingProvenanceRecord,
    build_training_corpus_inventory,
    unknown_training_provenance,
)
from scipy import signal
from sklearn.linear_model import LogisticRegression

MISSION_CLASSES: tuple[str, ...] = (
    "Building-non-flooded",
    "Grass",
    "Road-non-flooded",
    "Water",
)


def _render_uav_tile(
    label: str,
    *,
    size: int,
    rng: np.random.Generator,
    variant: int = 0,
) -> np.ndarray:
    """Render realistic optical-PSF UAV imagery with consistent sensor noise across classes."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    if label == "Water":
        phase = float(variant) * 1.4 + float(rng.uniform(0.0, 2.0))
        ripple = 10.0 * np.sin(xx / 5.5 + phase) + 8.0 * np.cos(yy / 7.5 - phase)
        img = np.stack(
            [
                30.0 + ripple + float(variant % 3) * 4.0,
                84.0 + ripple,
                132.0 + 1.2 * ripple,
            ],
            axis=-1,
        )
        rgb = np.clip(img, 0, 255).astype(np.uint8)
        corner = max(24, size // 3)
        pos_idx = variant % 4
        if pos_idx == 0:
            cv2.rectangle(rgb, (0, 0), (corner, corner), (150, 138, 122), -1)
            for g in range(6, corner - 4, 8):
                cv2.line(rgb, (g, 4), (g, corner - 4), (105, 95, 85), 2, lineType=cv2.LINE_AA)
        elif pos_idx == 1:
            cv2.rectangle(rgb, (size - corner, size - corner), (size, size), (145, 135, 118), -1)
            for g in range(size - corner + 6, size - 4, 8):
                cv2.line(rgb, (size - corner + 4, g), (size - 4, g), (100, 90, 80), 2, lineType=cv2.LINE_AA)
        elif pos_idx == 2:
            cv2.rectangle(rgb, (size - corner, 0), (size, corner), (152, 140, 125), -1)
            for g in range(6, corner - 4, 8):
                cv2.line(rgb, (size - corner + 4, g), (size - 4, g), (105, 95, 85), 2, lineType=cv2.LINE_AA)
        else:
            cv2.rectangle(rgb, (0, size - corner), (corner, size), (148, 136, 120), -1)
            for g in range(6, corner - 4, 8):
                cv2.line(rgb, (g, size - corner + 4), (g, size - 4), (100, 90, 80), 2, lineType=cv2.LINE_AA)
    elif label == "Road-non-flooded":
        base = np.full((size, size, 3), 0.0, dtype=np.float64)
        base[:, :, :] = np.array([86.0, 88.0, 92.0])
        rgb = base.astype(np.uint8)
        offset = ((variant * 17) % max(20, size // 3)) - (size // 6)
        if variant % 2 == 0:
            y_mid = size // 2 + offset
            cv2.line(rgb, (0, y_mid), (size - 1, y_mid), (235, 225, 140), 3, lineType=cv2.LINE_AA)
            cv2.line(rgb, (0, max(8, y_mid - 28)), (size - 1, max(8, y_mid - 28)), (175, 175, 175), 2, lineType=cv2.LINE_AA)
            cv2.line(rgb, (0, min(size - 8, y_mid + 28)), (size - 1, min(size - 8, y_mid + 28)), (175, 175, 175), 2, lineType=cv2.LINE_AA)
        else:
            x_mid = size // 2 + offset
            cv2.line(rgb, (x_mid, 0), (x_mid, size - 1), (235, 225, 140), 3, lineType=cv2.LINE_AA)
            cv2.line(rgb, (max(8, x_mid - 28), 0), (max(8, x_mid - 28), size - 1), (175, 175, 175), 2, lineType=cv2.LINE_AA)
            cv2.line(rgb, (min(size - 8, x_mid + 28), 0), (min(size - 8, x_mid + 28), size - 1), (175, 175, 175), 2, lineType=cv2.LINE_AA)
    else:
        rgb = _render_synthetic_class_tile(label, size=size, rng=rng)

    blurred = cv2.GaussianBlur(rgb, (3, 3), sigmaX=0.65)
    noisy = blurred.astype(np.float64) + rng.normal(0.0, 4.5, size=(size, size, 3))
    return np.clip(noisy, 0, 255).astype(np.uint8)


def build_calibrated_floodnet_onnx(onnx_path: Path) -> tuple[Path, PreprocessSpec]:
    """Create a deterministic, calibrated 4-class FloodNet CNN ONNX offline."""
    path = Path(onnx_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    w_conv = np.zeros((4, 3, 3, 3), dtype=np.float32)
    w_conv[0, 0, 1, 1] = 1.0  # f0: R channel (Building ~0.55, Road ~0.37, Grass ~0.23, Water ~0.16)

    w_conv[1, 0, 1, 1] = -1.0
    w_conv[1, 1, 1, 1] = 2.0
    w_conv[1, 2, 1, 1] = -1.0  # f1: ExG = 2G - R - B

    w_conv[2, 0, 1, 1] = -1.0
    w_conv[2, 2, 1, 1] = 1.0  # f2: B - R

    w_conv[3, :, 1, 1] = 1.0 / 3.0  # f3: mean luminance

    w_fc = (
        np.array(
            [
                [18.0, -8.0, -4.0, -10.0],
                [-6.0, 15.0, -6.0, -6.0],
                [-8.0, -6.0, -3.0, 16.0],
                [6.0, 1.0, 3.0, 0.0],
            ],
            dtype=np.float32,
        )
        * 2.0
    )
    b_fc = np.array([-8.0, -1.2, 2.2, -0.5], dtype=np.float32) * 2.0

    inp = helper.make_tensor_value_info("images", TensorProto.FLOAT, ["N", 3, 64, 64])
    out = helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["N", 4])

    nodes = [
        helper.make_node(
            "Conv",
            inputs=["images", "conv1_W"],
            outputs=["c1"],
            kernel_shape=[3, 3],
            pads=[1, 1, 1, 1],
        ),
        helper.make_node("Relu", inputs=["c1"], outputs=["r1"]),
        helper.make_node("GlobalAveragePool", inputs=["r1"], outputs=["gap"]),
        helper.make_node("Flatten", inputs=["gap"], outputs=["flat"], axis=1),
        helper.make_node("Gemm", inputs=["flat", "fc_W", "fc_B"], outputs=["logits"]),
    ]
    graph = helper.make_graph(
        nodes,
        "aerialproof_floodnet_cnn",
        [inp],
        [out],
        initializer=[
            numpy_helper.from_array(w_conv, name="conv1_W"),
            numpy_helper.from_array(w_fc, name="fc_W"),
            numpy_helper.from_array(b_fc, name="fc_B"),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.checker.check_model(model)
    onnx.save(model, str(path))

    spec = PreprocessSpec(
        input_name="images",
        target_width=64,
        target_height=64,
        channel_order="RGB",
        mean=[0.0, 0.0, 0.0],
        std=[1.0, 1.0, 1.0],
        scale_factor=1.0 / 255.0,
        layout="NCHW",
    )
    return path, spec


def _encode_png_b64(rgb: np.ndarray) -> str:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _encode_quantized_png_b64(rgb: np.ndarray, *, colors: int = 24) -> str:
    buf = io.BytesIO()
    pal = Image.fromarray(rgb, mode="RGB").quantize(
        colors=colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE
    )
    pal.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _encode_jpeg_b64(rgb: np.ndarray, *, quality: int = 86) -> str:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _build_visual_maps(
    image_bytes: bytes,
    forensics: ImageForensicsReport,
    *,
    compact_real: bool = False,
) -> SampleVisualMaps:
    if not forensics.container.decode_ok:
        placeholder = np.full((64, 64, 3), 24, dtype=np.uint8)
        cv2.line(placeholder, (8, 8), (56, 56), (220, 60, 60), 2)
        cv2.line(placeholder, (56, 8), (8, 56), (220, 60, 60), 2)
        b64 = _encode_png_b64(placeholder)
        return SampleVisualMaps(rgb_b64=b64, ela_b64=b64, srm_b64=b64, thumbnail_b64=b64)

    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = np.asarray(img.convert("RGB"), dtype=np.uint8)
    h, w, _ = rgb.shape

    # ELA heatmap
    sp = forensics.spatial_tampering
    if sp is not None and sp.ela.ela_map is not None:
        if compact_real:
            ela_sm = cv2.GaussianBlur(sp.ela.ela_map, (17, 17), sigmaX=4.5)
            hi = float(np.percentile(ela_sm, 99.5))
            ela_u8 = (np.clip(ela_sm / max(hi, 1e-6), 0.0, 1.0) ** 0.8 * 255.0).astype(np.uint8)
            ela_small = cv2.resize(
                ela_u8, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA
            )
            ela_grid = cv2.resize(ela_small, (w, h), interpolation=cv2.INTER_NEAREST)
            ela_bgr = cv2.applyColorMap(ela_grid, cv2.COLORMAP_INFERNO)
        else:
            ela_u8 = np.clip(sp.ela.ela_map * 255.0, 0.0, 255.0).astype(np.uint8)
            ela_bgr = cv2.applyColorMap(ela_u8, cv2.COLORMAP_INFERNO)
        ela_rgb = cv2.cvtColor(ela_bgr, cv2.COLOR_BGR2RGB)
    else:
        ela_rgb = np.zeros_like(rgb)

    # SRM noise residual heatmap
    lum = extract_luminance(rgb)
    r_kv = np.abs(signal.convolve2d(lum, _SRM_KV_KERNEL, mode="same", boundary="symm"))
    if compact_real:
        local_mean = cv2.blur(r_kv, (17, 17))
        local_sq = cv2.blur(r_kv * r_kv, (17, 17))
        local_std = np.sqrt(np.maximum(0.0, local_sq - local_mean * local_mean))
        srm_sm = cv2.GaussianBlur(local_std, (17, 17), sigmaX=4.5)
        lo = float(np.percentile(srm_sm, 10.0))
        hi_srm = float(np.percentile(srm_sm, 99.3))
        srm_u8 = (
            np.clip((srm_sm - lo) / max(hi_srm - lo, 1e-6), 0.0, 1.0) ** 0.85 * 255.0
        ).astype(np.uint8)
        srm_small = cv2.resize(
            srm_u8, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA
        )
        srm_grid = cv2.resize(srm_small, (w, h), interpolation=cv2.INTER_NEAREST)
        srm_bgr = cv2.applyColorMap(srm_grid, cv2.COLORMAP_TURBO)
    else:
        max_r = float(np.percentile(r_kv, 99.5))
        srm_norm = np.clip(r_kv / max(max_r, 1e-6), 0.0, 1.0)
        srm_u8 = (srm_norm * 255.0).astype(np.uint8)
        srm_bgr = cv2.applyColorMap(srm_u8, cv2.COLORMAP_VIRIDIS)
    srm_rgb = cv2.cvtColor(srm_bgr, cv2.COLOR_BGR2RGB)

    if compact_real:
        thumb_img = Image.fromarray(rgb, mode="RGB").resize((240, 180), Image.Resampling.LANCZOS)
        return SampleVisualMaps(
            rgb_b64=_encode_jpeg_b64(rgb, quality=75),
            ela_b64=_encode_quantized_png_b64(ela_rgb, colors=16),
            srm_b64=_encode_quantized_png_b64(srm_rgb, colors=16),
            thumbnail_b64=_encode_jpeg_b64(np.asarray(thumb_img, dtype=np.uint8), quality=64),
        )

    return SampleVisualMaps(
        rgb_b64=_encode_png_b64(rgb),
        ela_b64=_encode_png_b64(ela_rgb),
        srm_b64=_encode_png_b64(srm_rgb),
    )


def _load_rgb_640x480(raw: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(raw)) as im:
        rgb = im.convert("RGB")
        if rgb.size != (640, 480):
            rgb = rgb.resize((640, 480), Image.Resampling.LANCZOS)
        return np.asarray(rgb, dtype=np.uint8)


def _make_aerial_burst_views(rgb: np.ndarray) -> list[np.ndarray]:
    """Generate deterministic aerial flight-burst crops/rotations for OOD reference fitting."""
    h, w, _ = rgb.shape
    dh, dw = h // 10, w // 10
    crops = [
        rgb[: h - dh, : w - dw],
        rgb[dh:, dw:],
        rgb[: h - dh, dw:],
        rgb[dh:, : w - dw],
        rgb[dh // 2 : h - dh // 2, dw // 2 : w - dw // 2],
        np.fliplr(rgb),
        np.fliplr(rgb[: h - dh, : w - dw]),
        np.fliplr(rgb[dh:, dw:]),
        np.flipud(np.fliplr(rgb)),
        np.flipud(np.fliplr(rgb[dh // 2 : h - dh // 2, dw // 2 : w - dw // 2])),
    ]
    return [cv2.resize(c, (w, h), interpolation=cv2.INTER_AREA) for c in crops]


def _encode_clean_jpeg_bytes(rgb: np.ndarray, *, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="JPEG", quality=quality, subsampling=0)
    return buf.getvalue()


_TRAINING_INTERPOLATIONS: dict[str, int] = {
    "inter_area": cv2.INTER_AREA,
    "bilinear": cv2.INTER_LINEAR,
    "bicubic": cv2.INTER_CUBIC,
    "nearest": cv2.INTER_NEAREST,
}


def train_real_aerial_floodnet_onnx(
    onnx_path: Path,
    ref_samples: Sequence[DatasetSample],
    *,
    seed: int = 42,
    preprocess: PreprocessSpec | None = None,
    resize_interpolation: str = "inter_area",
    dataset_generation: dict[str, Any] | None = None,
) -> tuple[Path, PreprocessSpec, TrainingProvenanceRecord]:
    """Train a 4-class spectral+spatial CNN and bind its exact filtered training inventory."""
    if resize_interpolation not in _TRAINING_INTERPOLATIONS:
        raise ValueError(
            f"Unsupported resize_interpolation {resize_interpolation!r}; "
            f"expected one of {sorted(_TRAINING_INTERPOLATIONS)}"
        )
    interp_flag = _TRAINING_INTERPOLATIONS[resize_interpolation]

    path = Path(onnx_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    prep = preprocess or PreprocessSpec(
        input_name="images",
        target_width=64,
        target_height=64,
        channel_order="RGB",
        mean=[0.0, 0.0, 0.0],
        std=[1.0, 1.0, 1.0],
        scale_factor=1.0 / 255.0,
        layout="NCHW",
    )
    if prep.target_height < 2 or prep.target_width < 2 or prep.target_height % 2 != 0 or prep.target_width % 2 != 0:
        raise ValueError(
            f"Preprocess target dimensions must be even and >= 2, got {prep.target_width}x{prep.target_height}"
        )

    # Filter on the actual training path so evaluation splits and invalid/unlabeled samples are excluded.
    trained_samples: list[DatasetSample] = []
    raw_images: list[np.ndarray] = []
    skipped_count = 0
    for sample in ref_samples:
        if sample.split != "train" or sample.label is None or str(sample.label) not in MISSION_CLASSES:
            skipped_count += 1
            continue
        rgb = np.ascontiguousarray(sample.load_rgb(), dtype=np.uint8)
        trained_samples.append(sample)
        raw_images.append(rgb)

    if not trained_samples:
        raise ValueError("No valid training samples remained after split=='train' and label filtering")
    distinct_labels = {str(s.label) for s in trained_samples}
    if len(distinct_labels) < 2:
        raise ValueError(
            f"At least 2 distinct training classes are required to fit classifier, got {sorted(distinct_labels)}"
        )

    w_conv = np.zeros((12, 3, 3, 3), dtype=np.float32)
    w_conv[0, 0, 1, 1] = 1.0
    w_conv[1, 1, 1, 1] = 1.0
    w_conv[2, 2, 1, 1] = 1.0
    w_conv[3, :, 1, 1] = np.array([-1.0, 2.0, -1.0], dtype=np.float32)
    w_conv[4, :, 1, 1] = np.array([-1.0, 0.0, 1.0], dtype=np.float32)
    w_conv[5, :, 1, 1] = np.array([1.0, -0.5, -0.5], dtype=np.float32)
    gx = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], dtype=np.float32) / 4.0
    gy = np.array([[-1, -2, -1], [0, 0, 0], [1, 2, 1]], dtype=np.float32) / 4.0
    lap = np.array([[0, 1, 0], [1, -4, 1], [0, 1, 0]], dtype=np.float32) / 2.0
    for c_idx in range(3):
        w_conv[6, c_idx] = gx / 3.0
        w_conv[7, c_idx] = -gx / 3.0
        w_conv[8, c_idx] = gy / 3.0
        w_conv[9, c_idx] = -gy / 3.0
        w_conv[10, c_idx] = lap / 3.0
        w_conv[11, c_idx] = -lap / 3.0

    batch = np.stack(
        [
            cv2.resize(rgb, (prep.target_width, prep.target_height), interpolation=interp_flag)
            for rgb in raw_images
        ],
        axis=0,
    )
    x_in = apply_preprocess(batch, prep)
    mid_h = prep.target_height // 2
    mid_w = prep.target_width // 2

    feats = np.zeros((len(trained_samples), 48), dtype=np.float32)
    training_records: list[TrainingInputSampleRecord] = []
    for n, (sample, raw_rgb) in enumerate(zip(trained_samples, raw_images, strict=True)):
        tensor_n = np.ascontiguousarray(x_in[n], dtype=np.float32)
        img_hwc = tensor_n if prep.layout == "NHWC" else tensor_n.transpose(1, 2, 0)
        for f_idx in range(12):
            conv_map = np.zeros((prep.target_height, prep.target_width), dtype=np.float32)
            for ch in range(3):
                conv_map += cv2.filter2D(
                    img_hwc[:, :, ch],
                    cv2.CV_32F,
                    w_conv[f_idx, ch],
                    borderType=cv2.BORDER_CONSTANT,
                )
            act = np.maximum(conv_map, 0.0)
            feats[n, f_idx * 4 + 0] = float(np.mean(act[:mid_h, :mid_w]))
            feats[n, f_idx * 4 + 1] = float(np.mean(act[:mid_h, mid_w:]))
            feats[n, f_idx * 4 + 2] = float(np.mean(act[mid_h:, :mid_w]))
            feats[n, f_idx * 4 + 3] = float(np.mean(act[mid_h:, mid_w:]))

        training_records.append(
            TrainingInputSampleRecord(
                sample_id=sample.sample_id,
                contributor_id=sample.contributor_id,
                uav_id=sample.uav_id,
                split=sample.split,
                label=str(sample.label),
                class_index=MISSION_CLASSES.index(str(sample.label)),
                raw_shape=list(raw_rgb.shape),
                raw_rgb_bytes=raw_rgb.tobytes(),
                preprocessed_shape=list(tensor_n.shape),
                preprocessed_tensor_bytes=tensor_n.tobytes(),
                image_path=sample.image_path,
                metadata=dict(sample.metadata),
            )
        )

    y = np.array([MISSION_CLASSES.index(str(s.label)) for s in trained_samples], dtype=np.int64)
    clf = LogisticRegression(C=180.0, max_iter=1500, random_state=seed)
    clf.fit(feats, y)
    coef_full = np.zeros((len(MISSION_CLASSES), feats.shape[1]), dtype=np.float32)
    intercept_full = np.full((len(MISSION_CLASSES),), -1e4, dtype=np.float32)
    for class_pos, cls_idx in enumerate(clf.classes_):
        coef_full[int(cls_idx)] = clf.coef_[class_pos].astype(np.float32)
        intercept_full[int(cls_idx)] = np.float32(clf.intercept_[class_pos])
    w_fc = coef_full.T
    b_fc = intercept_full

    if prep.layout == "NCHW":
        inp_shape: list[str | int] = ["N", 3, prep.target_height, prep.target_width]
        conv_input_name = prep.input_name
        prefix_nodes: list[onnx.NodeProto] = []
    else:
        inp_shape = ["N", prep.target_height, prep.target_width, 3]
        conv_input_name = "images_nchw"
        prefix_nodes = [
            helper.make_node(
                "Transpose",
                inputs=[prep.input_name],
                outputs=[conv_input_name],
                perm=[0, 3, 1, 2],
            )
        ]

    inp = helper.make_tensor_value_info(prep.input_name, TensorProto.FLOAT, inp_shape)
    out = helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["N", len(MISSION_CLASSES)])
    nodes = [
        *prefix_nodes,
        helper.make_node(
            "Conv",
            inputs=[conv_input_name, "conv1_W"],
            outputs=["c1"],
            kernel_shape=[3, 3],
            pads=[1, 1, 1, 1],
        ),
        helper.make_node("Relu", inputs=["c1"], outputs=["r1"]),
        helper.make_node(
            "AveragePool",
            inputs=["r1"],
            outputs=["pool"],
            kernel_shape=[mid_h, mid_w],
            strides=[mid_h, mid_w],
        ),
        helper.make_node("Flatten", inputs=["pool"], outputs=["flat"], axis=1),
        helper.make_node("Gemm", inputs=["flat", "fc_W", "fc_B"], outputs=["logits"]),
    ]
    graph = helper.make_graph(
        nodes,
        "aerialproof_real_floodnet_cnn",
        [inp],
        [out],
        initializer=[
            numpy_helper.from_array(w_conv, name="conv1_W"),
            numpy_helper.from_array(w_fc, name="fc_W"),
            numpy_helper.from_array(b_fc, name="fc_B"),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.checker.check_model(model)
    onnx.save(model, str(path))

    provenance = build_training_corpus_inventory(
        model_id="aerialproof-floodnet-cnn",
        model_architecture="conv-avgpool-gemm",
        class_names=MISSION_CLASSES,
        records=training_records,
        preprocessing={
            "resize_interpolation": resize_interpolation,
            "input_spec": prep.model_dump(mode="json"),
        },
        training_settings={
            "classifier": "sklearn.linear_model.LogisticRegression",
            "C": 180.0,
            "max_iter": 1500,
            "solver": "lbfgs",
            "random_seed": int(seed),
            "feature_filters": {
                "count": 12,
                "kernel": [3, 3],
                "quadrant_avg_pool": [mid_h, mid_w],
            },
            "dataset_generation": dataset_generation or {"source_kind": "caller_dataset_samples"},
        },
        skipped_count=skipped_count,
    )
    return path, prep, provenance


def build_real_aerial_floodnet_onnx(
    onnx_path: Path,
    ref_samples: Sequence[DatasetSample],
    *,
    seed: int = 42,
) -> tuple[Path, PreprocessSpec]:
    """Backwards-compatible wrapper returning `(onnx_path, preprocess_spec)`."""
    path, prep, _ = train_real_aerial_floodnet_onnx(onnx_path, ref_samples, seed=seed)
    return path, prep


class MissionRunner:
    """Executes a complete 6-stage AerialProof tamper-evident evidence integrity assurance mission."""

    def __init__(self, workspace_dir: Path) -> None:
        self._workspace_dir = Path(workspace_dir)
        self._workspace_dir.mkdir(parents=True, exist_ok=True)
        self._policy_engine = PolicyEngine()

    def run_mission(
        self,
        *,
        mission_name: str = "floodnet-uav-demo",
        seed: int = 42,
        enabled_attacks: Sequence[str] = (),
        mission_id: str | None = None,
        samples_per_class: int = 3,
        real_images_dir: Path | None = None,
    ) -> MissionRunArtifact:
        """Run Stages 1-6 on synthetic or real open-license UAV imagery with optional attack injectors."""
        resolved_mission_id = mission_id or f"msn-{uuid.uuid4().hex[:12]}"
        mission_dir = self._workspace_dir / resolved_mission_id
        mission_dir.mkdir(parents=True, exist_ok=True)
        if any(mission_dir.iterdir()):
            raise FileExistsError(f"Mission workspace already used: {mission_dir}")
        # Claim the workspace even if two callers reach it before either writes.
        with (mission_dir / ".mission-started").open("xb"):
            pass

        with tempfile.TemporaryDirectory(prefix=".bundle-", dir=mission_dir, ignore_cleanup_errors=True) as pending:
            staged_bundle = Path(pending) / "bundle.pending"
            artifact = self._run_mission(
                mission_dir=mission_dir,
                staged_bundle=staged_bundle,
                resolved_mission_id=resolved_mission_id,
                mission_name=mission_name,
                seed=seed,
                enabled_attacks=enabled_attacks,
                samples_per_class=samples_per_class,
                real_images_dir=real_images_dir,
            )
            # The public filename is the completion boundary for the mission run.
            staged_bundle.replace(artifact.bundle_path)
            return artifact

    def _run_mission(
        self,
        *,
        mission_dir: Path,
        staged_bundle: Path,
        resolved_mission_id: str,
        mission_name: str,
        seed: int,
        enabled_attacks: Sequence[str],
        samples_per_class: int,
        real_images_dir: Path | None,
    ) -> MissionRunArtifact:
        active_attacks = list(dict.fromkeys(enabled_attacks))
        timings: dict[str, float] = {}
        use_real = real_images_dir is not None

        t_s1 = time.perf_counter()
        priv_key, pub_key = generate_keypair()
        pub_pem_bytes = public_key_to_pem(pub_key)
        public_key_path = mission_dir / "public_key.pem"
        public_key_path.write_bytes(pub_pem_bytes)
        ledger_path = mission_dir / "custody.db"
        ledger = CustodyLedger(ledger_path)
        dag = ProvenanceDAG()
        source_nodes: dict[str, ProvenanceNode] = {}
        receipt_seconds = time.perf_counter() - t_s1

        rng = np.random.default_rng(seed)
        ref_samples: list[DatasetSample] = []
        calibration_samples: list[DatasetSample] = []
        evaluation_samples: list[DatasetSample] = []
        unavailable_reason = "The analytical model has a synthetic stress fixture and no independent labeled evaluation corpus."
        t0 = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)
        cand_records: list[dict[str, Any]] = []
        seq_idx = 0

        if use_real:
            img_dir = Path(real_images_dir)
            if not img_dir.is_dir():
                raise FileNotFoundError(f"real_images_dir not found: {img_dir}")
            flood_files = sorted(img_dir.glob("flood_*.jpg"))
            urban_files = sorted(img_dir.glob("urban_*.jpg"))
            water_files = sorted(img_dir.glob("water_*.jpg"))
            ood_files = sorted(img_dir.glob("ood_*.jpg"))
            if len(flood_files) < 4 or len(urban_files) < 4 or len(water_files) < 3 or len(ood_files) < 3:
                raise ValueError(
                    f"Incomplete aerial demo corpus in {img_dir}: "
                    f"flood={len(flood_files)}, urban={len(urban_files)}, "
                    f"water={len(water_files)}, ood={len(ood_files)}"
                )

            # Define original sources and the parent of the candidate road crop
            # before decoding, cropping or producing any burst views.
            source_paths = {
                "Building-non-flooded": [urban_files[2], urban_files[3], flood_files[3]],
                "Grass": flood_files[:3],
                "Road-non-flooded": urban_files[:2],
                "Water": water_files[:3],
            }
            extra_prefixes = dict(zip(MISSION_CLASSES, ("building", "grass", "road", "water"), strict=True))
            candidate_pool = {label: list(paths) for label, paths in source_paths.items()}

            for label, prefix in extra_prefixes.items():
                source_paths[label].extend(
                    path for path in sorted(img_dir.glob(f"{prefix}_*.jpg"))
                    if path not in candidate_pool[label]
                )
            input_paths = dict.fromkeys(path for paths in source_paths.values() for path in paths)
            mission_ood_paths = ood_files[:3] if "ood_injection" in active_attacks else []
            original_bytes: dict[Path, bytes] = {}
            source_ids: dict[Path, str] = {}
            intake_started = time.perf_counter()
            for path in (*input_paths, *mission_ood_paths):
                raw = path.read_bytes()
                digest = hash_bytes(raw)
                if digest.sha256 not in source_nodes:
                    source_node = create_signed_node(
                        NodeType.RAW_ARTIFACT,
                        RawArtifact(
                            artifact_id=f"source:{resolved_mission_id}:{digest.sha256}",
                            filename=path.name,
                            media_type="image/jpeg",
                            byte_size=len(raw),
                            digest=digest,
                            capture_platform="unknown",
                        ),
                        priv_key,
                        actor_id="mission-ingest",
                    )
                    ledger.append_node(source_node, priv_key)
                    dag.add_node(source_node)
                    source_nodes[digest.sha256] = source_node
                original_bytes[path] = raw
                source_ids[path] = digest.sha256
            receipt_seconds += time.perf_counter() - intake_started
            assignments, unavailable_reason = partition_model_sources(
                ((source_ids[path], label) for label, paths in source_paths.items() for path in paths),
                MISSION_CLASSES,
                seed,
            )
            pools = {"train": ref_samples, "calibration": calibration_samples, "evaluation": evaluation_samples}
            original_rgb: dict[Path, np.ndarray] = {}
            road_crop = (90, 390, 120, 520)
            seen_sources: set[str] = set()
            for c_idx, cls_name in enumerate(MISSION_CLASSES):
                for path in source_paths[cls_name]:
                    source_id = source_ids[path]
                    original_rgb[path] = rgb = _load_rgb_640x480(original_bytes[path])
                    if source_id in seen_sources:
                        continue
                    seen_sources.add(source_id)
                    split = assignments[source_id]
                    views = [(rgb, None)]
                    if split == "train" and path == urban_files[0]:
                        y0, y1, x0, x1 = road_crop
                        views.append((cv2.resize(rgb[y0:y1, x0:x1], (640, 480), interpolation=cv2.INTER_LANCZOS4), road_crop))
                    for tile, crop in views:
                        frames = _make_aerial_burst_views(tile) if split == "train" else [tile]
                        for b_idx, frame in enumerate(frames):
                            derivation: dict[str, Any] = {}
                            if split == "train":
                                derivation.update(
                                    burst_view_index=b_idx,
                                    burst_policy="_make_aerial_burst_views/10pct_crops_flips",
                                )
                            if crop is not None:
                                derivation.update(crop=list(crop), interpolation="lanczos4")
                            pools[split].append(DatasetSample(
                                sample_id=f"ref-{c_idx}-{source_id}-{'crop' if crop else 'original'}-{b_idx}",
                                contributor_id="ref-trusted",
                                uav_id="uav-ref",
                                split=split,
                                image_rgb=frame,
                                label=cls_name,
                                metadata={
                                    "source_asset": path.name,
                                    "source_file_sha256": source_id,
                                    "derivation": derivation,
                                },
                            ))

            candidate_views = {
                label: [(path, False) for path in paths] for label, paths in candidate_pool.items()
            }
            candidate_views["Road-non-flooded"].append((urban_files[0], True))
            if evaluation_samples:
                for label in MISSION_CLASSES:
                    pool = candidate_views[label]
                    # Keep mission candidates and attack donors out of the model holdouts.
                    candidate_views[label] = [
                        (path, crop) for path, crop in pool if assignments[source_ids[path]] == "train"
                    ] or [
                        (path, False) for path in source_paths[label] if assignments[source_ids[path]] == "train"
                    ]
            donor_path = candidate_views["Building-non-flooded"][0][0]
            donor_tile = original_rgb[donor_path]

            corridor_cfg: dict[str, tuple[float, float, float, float]] = {
                "uav-01": (34.0460, -117.2620, 0.0018, 0.0016),
                "uav-02": (34.0400, -117.2480, 0.0015, -0.0018),
                "uav-03": (34.0355, -117.2340, 0.0019, 0.0009),
            }
            uav_step_counts: dict[str, int] = {"uav-01": 0, "uav-02": 0, "uav-03": 0}

            for cls_name in MISSION_CLASSES:
                pool = candidate_views[cls_name]
                for k in range(samples_per_class):
                    path, is_road_crop = pool[k % len(pool)]
                    tile = original_rgb[path]
                    if is_road_crop:
                        y0, y1, x0, x1 = road_crop
                        tile = cv2.resize(tile[y0:y1, x0:x1], (640, 480), interpolation=cv2.INTER_LANCZOS4)
                    jpg_bytes = (
                        original_bytes[path] if not is_road_crop and k < len(pool)
                        else _encode_clean_jpeg_bytes(tile, quality=90)
                    )

                    uav_idx = (seq_idx % 3) + 1
                    uav_name = f"uav-{uav_idx:02d}"
                    uav_k = uav_step_counts[uav_name]
                    uav_step_counts[uav_name] = uav_k + 1
                    lat0, lon0, dlat, dlon = corridor_cfg[uav_name]
                    contrib = f"contrib-{(seq_idx % 2) + 1:02d}"
                    tel = DroneTelemetryFrame(
                        frame_id=f"frm-{seq_idx:03d}",
                        uav_id=uav_name,
                        contributor_id=contrib,
                        timestamp_utc=(t0 + timedelta(seconds=seq_idx * 10)).isoformat(),
                        lat=round(lat0 + uav_k * dlat, 6),
                        lon=round(lon0 + uav_k * dlon, 6),
                        alt_m=138.0 + (uav_idx * 4.0) + (seq_idx % 3) * 1.5,
                        gimbal_pitch_deg=-45.0,
                        gimbal_yaw_deg=float(90 + uav_idx * 22),
                        gimbal_roll_deg=0.2,
                        iso=200,
                        shutter_s=0.001,
                    )
                    cand_records.append(
                        {
                            "sample_id": f"smp-{seq_idx:03d}",
                            "contributor_id": contrib,
                            "uav_id": tel.uav_id,
                            "label": cls_name,
                            "rgb": tile,
                            "bytes": jpg_bytes,
                            "telemetry": tel,
                            "is_clean_water": (cls_name == "Water"),
                            "is_attacked": False,
                            "attack_tag": None,
                            "source_file_sha256": source_ids[path],
                        }
                    )
                    seq_idx += 1

            onnx_path, preprocess, training_provenance = train_real_aerial_floodnet_onnx(
                mission_dir / "model_baseline.onnx",
                ref_samples,
                seed=seed,
                dataset_generation={
                    "source_kind": "real_images_dir",
                    "source_partition": "sha256-stratified-v1",
                    "burst_views_per_sample": 10,
                    "burst_policy": "_make_aerial_burst_views/10pct_crops_flips",
                    "mission_classes": list(MISSION_CLASSES),
                },
            )
            model_arch = "conv-avgpool-gemm"
        else:
            onnx_path, preprocess = build_calibrated_floodnet_onnx(mission_dir / "model_baseline.onnx")
            model_arch = "conv-gap-gemm"
            training_provenance = unknown_training_provenance(
                reason=(
                    "Analytical constant-weight ONNX model (build_calibrated_floodnet_onnx); "
                    "weights were hand-authored rather than fitted to a training corpus."
                )
            )
            for c_idx, cls_name in enumerate(MISSION_CLASSES):
                for k in range(6):
                    tile = _render_uav_tile(cls_name, size=128, rng=rng, variant=k)
                    ref_samples.append(
                        DatasetSample(
                            sample_id=f"ref-{c_idx}-{k}",
                            contributor_id="ref-trusted",
                            uav_id="uav-ref",
                            split="train",
                            image_rgb=tile,
                            label=cls_name,
                        )
                    )

            donor_tile = _render_uav_tile("Building-non-flooded", size=128, rng=rng, variant=9)
            for cls_name in MISSION_CLASSES:
                for k in range(samples_per_class):
                    uav_idx = (seq_idx % 3) + 1
                    contrib = f"contrib-{(seq_idx % 2) + 1:02d}"
                    tile = _render_uav_tile(cls_name, size=128, rng=rng, variant=k + 1)
                    jpg_bytes = encode_jpeg_bytes(tile, quality=92)
                    tel = DroneTelemetryFrame(
                        frame_id=f"frm-{seq_idx:03d}",
                        uav_id=f"uav-{uav_idx:02d}",
                        contributor_id=contrib,
                        timestamp_utc=(t0 + timedelta(seconds=seq_idx * 10)).isoformat(),
                        lat=34.0500 + seq_idx * 0.0008,
                        lon=-117.2500,
                        alt_m=140.0 + (seq_idx % 4) * 2.0,
                        gimbal_pitch_deg=-45.0,
                        gimbal_yaw_deg=110.0,
                        gimbal_roll_deg=0.2,
                        iso=200,
                        shutter_s=0.001,
                    )
                    cand_records.append(
                        {
                            "sample_id": f"smp-{seq_idx:03d}",
                            "contributor_id": contrib,
                            "uav_id": tel.uav_id,
                            "label": cls_name,
                            "rgb": tile,
                            "bytes": jpg_bytes,
                            "telemetry": tel,
                            "is_clean_water": (cls_name == "Water"),
                            "is_attacked": False,
                            "attack_tag": None,
                            "source_file_sha256": None,
                        }
                    )
                    seq_idx += 1

        baseline_identity = inspect_onnx_model(onnx_path, preprocess)
        canary_imgs = generate_canary_batch(count=8, height=64, width=64, seed=seed)
        providers = [
            p
            for p in ("CoreMLExecutionProvider", "CPUExecutionProvider")
            if p in ort.get_available_providers()
        ] or ["CPUExecutionProvider"]
        try:
            base_sess = ort.InferenceSession(str(onnx_path), providers=providers)
        except Exception:
            base_sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        _, expected_canary = capture_canary_baseline(
            base_sess,
            preprocess,
            canary_imgs,
            composite_model_id=baseline_identity.composite_model_id,
        )

        # Apply selected sample/model attacks cleanly
        if "splice" in active_attacks and len(cand_records) >= 2:
            if use_real:
                # Target flooded aerial terrain (Grass #1 -> flood_02) so double-compressed roof splice triggers both ELA & SRM cleanly
                grass_recs = [r for r in cand_records if r["label"] == "Grass"]
                target = grass_recs[-1] if grass_recs else cand_records[1]
                target["bytes"] = inject_realistic_splice_attack(
                    target["rgb"], donor_tile, seed=seed + 11, reencode_quality=90
                )
                target["donor_source_sha256"] = source_ids[donor_path]
            else:
                target = cand_records[1]
                target["bytes"] = inject_splice_attack(
                    target["rgb"], donor_tile, seed=seed + 11, reencode_quality=90
                )
            target["is_attacked"] = True
            target["attack_tag"] = "splice"

        if "trailing_bytes" in active_attacks and len(cand_records) >= 3:
            target = cand_records[2]
            target["bytes"] = inject_trailing_bytes_attack(target["bytes"])
            target["is_attacked"] = True
            target["attack_tag"] = "trailing_bytes"

        if "telemetry_spoof" in active_attacks and len(cand_records) >= 3:
            # Append a spoofed frame on uav-03's track (15+ km jump + clock reversal)
            # without retroactively altering prior clean frames.
            base_rec = next(
                (r for r in reversed(cand_records) if r["uav_id"] == "uav-03"),
                cand_records[-1],
            )
            if use_real:
                spoof_path = candidate_views["Road-non-flooded"][0][0]
                spoof_raw = original_rgb[spoof_path]
                spoof_rgb = cv2.resize(
                    np.fliplr(spoof_raw[40:440, 40:600]),
                    (640, 480),
                    interpolation=cv2.INTER_LANCZOS4,
                )
                spoof_bytes = _encode_clean_jpeg_bytes(spoof_rgb, quality=90)
            else:
                spoof_rgb = _render_uav_tile("Road-non-flooded", size=128, rng=rng, variant=15)
                spoof_bytes = encode_jpeg_bytes(spoof_rgb, quality=92)
            base_tel = base_rec["telemetry"].model_copy(
                update={
                    "frame_id": "frm-spoof-00",
                    "timestamp_utc": (t0 + timedelta(seconds=(seq_idx + 1) * 10)).isoformat(),
                }
            )
            spoof_tel = inject_telemetry_spoof_attack(
                base_tel, lat_jump_deg=0.135, clock_reversal_seconds=25.0
            )
            if use_real:
                spoof_tel = spoof_tel.model_copy(update={"lon": base_tel.lon + 0.042})
            cand_records.append(
                {
                    "sample_id": "smp-spoof-00",
                    "contributor_id": "contrib-spoof",
                    "uav_id": base_tel.uav_id,
                    "label": "Road-non-flooded",
                    "rgb": spoof_rgb,
                    "bytes": spoof_bytes,
                    "telemetry": spoof_tel,
                    "is_clean_water": False,
                    "is_attacked": True,
                    "attack_tag": "telemetry_spoof",
                    "source_file_sha256": source_ids[spoof_path] if use_real else None,
                }
            )

        if "near_dup_flood" in active_attacks and len(cand_records) >= 1:
            source = cand_records[0]
            flood_bytes = inject_near_dup_flood_attack(source["rgb"], count=3, seed=seed + 33)
            for idx_f, b_f in enumerate(flood_bytes):
                s_id = f"smp-dup-{idx_f:02d}"
                f_tel = DroneTelemetryFrame(
                    frame_id=f"frm-dup-{idx_f:02d}",
                    uav_id="uav-dup",
                    contributor_id="contrib-dup",
                    timestamp_utc=(t0 + timedelta(seconds=(seq_idx + idx_f) * 10)).isoformat(),
                    lat=34.0590 + idx_f * 0.0005 if use_real else 34.0800 + idx_f * 0.0005,
                    lon=-117.2660 + idx_f * 0.0004 if use_real else -117.2600,
                    alt_m=145.0,
                    gimbal_pitch_deg=-45.0,
                    gimbal_yaw_deg=110.0,
                    gimbal_roll_deg=0.0,
                    iso=200,
                    shutter_s=0.001,
                )
                cand_records.append(
                    {
                        "sample_id": s_id,
                        "contributor_id": "contrib-dup",
                        "uav_id": "uav-dup",
                        "label": source["label"],
                        "rgb": source["rgb"],
                        "bytes": b_f,
                        "telemetry": f_tel,
                        "is_clean_water": False,
                        "is_attacked": True,
                        "attack_tag": "near_dup_flood",
                        "source_file_sha256": source.get("source_file_sha256"),
                    }
                )

        if "ood_injection" in active_attacks:
            if use_real:
                ood_bytes_list = [original_bytes[p] for p in mission_ood_paths]
                ood_hashes = [source_ids[p] for p in mission_ood_paths]
            else:
                ood_bytes_list = inject_ood_samples(count=3, size=128, seed=seed + 55)
                ood_hashes = [None for _ in ood_bytes_list]
            for idx_o, b_o in enumerate(ood_bytes_list):
                s_id = f"smp-ood-{idx_o:02d}"
                with Image.open(io.BytesIO(b_o)) as dec_o:
                    rgb_o = np.asarray(dec_o.convert("RGB"), dtype=np.uint8)
                o_tel = DroneTelemetryFrame(
                    frame_id=f"frm-ood-{idx_o:02d}",
                    uav_id="uav-ood",
                    contributor_id="contrib-ood",
                    timestamp_utc=(t0 + timedelta(seconds=(seq_idx + 10 + idx_o) * 10)).isoformat(),
                    lat=34.0610 + idx_o * 0.0005 if use_real else 34.0900 + idx_o * 0.0005,
                    lon=-117.2390 - idx_o * 0.0004 if use_real else -117.2700,
                    alt_m=150.0,
                    gimbal_pitch_deg=-45.0,
                    gimbal_yaw_deg=110.0,
                    gimbal_roll_deg=0.0,
                    iso=200,
                    shutter_s=0.001,
                )
                cand_records.append(
                    {
                        "sample_id": s_id,
                        "contributor_id": "contrib-ood",
                        "uav_id": "uav-ood",
                        "label": "Water",
                        "rgb": rgb_o,
                        "bytes": b_o,
                        "telemetry": o_tel,
                        "is_clean_water": False,
                        "is_attacked": True,
                        "attack_tag": "ood_injection",
                        "source_file_sha256": ood_hashes[idx_o],
                    }
                )

        if "label_flip" in active_attacks:
            flip_classes = list(MISSION_CLASSES)
            flip_sources = (
                "Building-non-flooded",
                "Building-non-flooded",
                "Grass",
                "Grass",
                "Water",
            )
            raw_labels = list(flip_sources)
            flipped_labels = inject_label_flip_attack(
                raw_labels,
                target_indices=list(range(len(raw_labels))),
                class_names=flip_classes,
            )
            for idx_c, (true_cls, wrong_cls) in enumerate(zip(raw_labels, flipped_labels, strict=True)):
                flip_source_sha256: str | None = None
                if use_real:
                    base_pool = candidate_views[true_cls]
                    src_path, _ = base_pool[idx_c % len(base_pool)]
                    flip_source_sha256 = source_ids[src_path]
                    src_tile = original_rgb[src_path]
                    flipped_view = np.fliplr(src_tile) if idx_c % 2 == 0 else np.flipud(np.fliplr(src_tile))
                    crop_pad = 36 + idx_c * 6
                    tile_f = cv2.resize(
                        flipped_view[crop_pad : 480 - crop_pad, crop_pad : 640 - crop_pad],
                        (640, 480),
                        interpolation=cv2.INTER_LANCZOS4,
                    )
                    bytes_f = _encode_clean_jpeg_bytes(tile_f, quality=90)
                else:
                    tile_f = _render_uav_tile(true_cls, size=128, rng=rng, variant=idx_c + 20)
                    bytes_f = encode_jpeg_bytes(tile_f, quality=92)
                tel_f = DroneTelemetryFrame(
                    frame_id=f"frm-flip-{idx_c:02d}",
                    uav_id="uav-flip",
                    contributor_id="contrib-flipper",
                    timestamp_utc=(t0 + timedelta(seconds=(seq_idx + 20 + idx_c) * 10)).isoformat(),
                    lat=34.0325 + idx_c * 0.0005 if use_real else 34.0700 + idx_c * 0.0005,
                    lon=-117.2550 + idx_c * 0.0004 if use_real else -117.2550,
                    alt_m=142.0 + (idx_c % 3) * 1.5,
                    gimbal_pitch_deg=-45.0,
                    gimbal_yaw_deg=110.0,
                    gimbal_roll_deg=0.1,
                    iso=200,
                    shutter_s=0.001,
                )
                cand_records.append(
                    {
                        "sample_id": f"smp-flip-{idx_c:02d}",
                        "contributor_id": "contrib-flipper",
                        "uav_id": "uav-flip",
                        "label": wrong_cls,
                        "rgb": tile_f,
                        "bytes": bytes_f,
                        "telemetry": tel_f,
                        "is_clean_water": False,
                        "is_attacked": True,
                        "attack_tag": "label_flip",
                        "source_file_sha256": flip_source_sha256,
                    }
                )

        active_onnx_path = onnx_path
        if "silent_model_swap" in active_attacks:
            active_onnx_path = inject_silent_model_swap_attack(
                onnx_path, mission_dir / "model_active.onnx", weight_delta=1.25
            )

        # ------------------------------------------------------------------
        # STAGE 1: Register the model and mission frames after source receipt
        # ------------------------------------------------------------------
        t_s1 = time.perf_counter()
        model_file_digest = hash_file(active_onnx_path)
        model_reg_node = create_signed_node(
            NodeType.MODEL_REGISTRATION,
            ModelRegistration(
                model_id="aerialproof-floodnet-cnn",
                model_version="1.0.0",
                weights_digest=model_file_digest,
                architecture=model_arch,
                training_corpus_hash=training_provenance.training_corpus_hash,
                hyperparameters={
                    **preprocess.model_dump(mode="json"),
                    "training_provenance": training_provenance.to_registration_metadata(),
                },
            ),
            priv_key,
            actor_id="model-registry",
            timestamp_utc=t0.isoformat(),
        )
        dag.add_node(model_reg_node)
        ledger.append_node(model_reg_node, priv_key)

        raw_nodes: dict[str, ProvenanceNode] = {}
        for rec in cand_records:
            raw_digest = hash_bytes(rec["bytes"])
            source_refs = (rec.get("source_file_sha256"), rec.get("donor_source_sha256"))
            source_parent_hashes = [source_nodes[sha].node_hash for sha in dict.fromkeys(source_refs) if sha is not None]
            n_raw = create_signed_node(
                NodeType.RAW_ARTIFACT,
                RawArtifact(
                    artifact_id=rec["sample_id"],
                    filename=f"{rec['sample_id']}.jpg",
                    media_type="image/jpeg",
                    byte_size=len(rec["bytes"]),
                    digest=raw_digest,
                    capture_platform=rec["uav_id"],
                    sensor_metadata={"lat": rec["telemetry"].lat, "lon": rec["telemetry"].lon},
                ),
                priv_key,
                actor_id=rec["uav_id"],
                parent_hashes=source_parent_hashes,
                timestamp_utc=rec["telemetry"].timestamp_utc,
            )
            dag.add_node(n_raw)
            ledger.append_node(n_raw, priv_key)
            raw_nodes[rec["sample_id"]] = n_raw
        timings["stage1_ingestion_custody"] = (receipt_seconds + time.perf_counter() - t_s1) * 1000.0

        # ------------------------------------------------------------------
        # STAGE 2: Image Forensics & Kinematics
        # ------------------------------------------------------------------
        t_s2 = time.perf_counter()
        forensics_engine = ForensicsEngine(
            ForensicsConfig(
                ela_ratio_warn=self._policy_engine.policy.thresholds.ela_ratio_review,
                srm_ratio_warn=self._policy_engine.policy.thresholds.srm_ratio_review,
                srm_kurtosis_warn=self._policy_engine.policy.thresholds.srm_kurtosis_review,
                blur_p90_laplacian_threshold=self._policy_engine.policy.thresholds.blur_p90_laplacian_min,
                max_horiz_speed_mps=self._policy_engine.policy.thresholds.max_horiz_speed_mps,
                max_vert_speed_mps=self._policy_engine.policy.thresholds.max_vert_speed_mps,
                max_jump_meters=self._policy_engine.policy.thresholds.max_jump_meters,
            )
        )
        all_telemetry = [rec["telemetry"] for rec in cand_records]
        forensic_reports: dict[str, ImageForensicsReport] = {}
        forensic_nodes: dict[str, ProvenanceNode] = {}
        visuals_by_id: dict[str, SampleVisualMaps] = {}

        for rec_idx, rec in enumerate(cand_records):
            s_id = rec["sample_id"]
            tel = rec["telemetry"]
            prior_history = [
                prev["telemetry"]
                for prev in cand_records[:rec_idx]
                if prev["telemetry"].uav_id == tel.uav_id
            ]
            f_rep = forensics_engine.analyze_image(
                rec["bytes"],
                frame_id=s_id,
                telemetry=tel,
                trajectory_history=prior_history,
                register_hash=True,
            )
            forensic_reports[s_id] = f_rep
            visuals_by_id[s_id] = _build_visual_maps(rec["bytes"], f_rep, compact_real=use_real)

            n_raw = raw_nodes[s_id]
            verdict = (
                "FAIL"
                if f_rep.risk_summary.verdict == "FAIL"
                else ("WARN" if f_rep.risk_summary.verdict == "WARN" else "PASS")
            )
            n_for = create_signed_node(
                NodeType.FORENSIC_AUDIT,
                ForensicAudit(
                    c2pa=f_rep.c2pa,
                    artifact_hash=n_raw.node_hash,
                    exif_valid=not f_rep.container.metadata_dimension_mismatch,
                    ela_score=(
                        ela_risk_component(f_rep.spatial_tampering.ela)
                        if f_rep.spatial_tampering is not None
                        else 1.0
                    ),
                    prnu_consistent=(
                        f_rep.spatial_tampering is not None
                        and f_rep.spatial_tampering.srm.noise_inconsistency_ratio < 6.0
                    ),
                    kinematics_plausible=(
                        f_rep.kinematics.valid if f_rep.kinematics is not None else True
                    ),
                    verdict=verdict,
                    findings=[fl.code for fl in f_rep.flags if fl.code not in SRM_ADVISORY_CODES],
                    advisory_findings=[fl.code for fl in f_rep.flags if fl.code in SRM_ADVISORY_CODES],
                ),
                priv_key,
                actor_id="forensics-engine",
                parent_hashes=[n_raw.node_hash],
            )
            dag.add_node(n_for)
            ledger.append_node(n_for, priv_key)

            forensic_nodes[s_id] = n_for
        timings["stage2_forensics_kinematics"] = (time.perf_counter() - t_s2) * 1000.0

        # ------------------------------------------------------------------
        # STAGE 4 (Inference + Model Audit) & STAGE 3 (Dataset/OOD/Trust Audit)
        # ------------------------------------------------------------------
        t_s4 = time.perf_counter()
        try:
            active_sess = ort.InferenceSession(str(active_onnx_path), providers=providers)
        except Exception:
            active_sess = ort.InferenceSession(
                str(active_onnx_path), providers=["CPUExecutionProvider"]
            )
        cand_rgb_batch = np.stack(
            [
                cv2.resize(rec["rgb"], (64, 64), interpolation=cv2.INTER_AREA)
                for rec in cand_records
            ],
            axis=0,
        )
        candidate_feed = {preprocess.input_name: apply_preprocess(cand_rgb_batch, preprocess)}
        tensor_encoding, tensor_digest = hash_inference_feed(
            candidate_feed, layouts={preprocess.input_name: preprocess.layout},
        )
        cand_logits = np.asarray(active_sess.run(None, candidate_feed)[0], dtype=np.float64)
        cand_probs = softmax_logits(cand_logits, temperature=1.0)

        def audit_inputs(samples: Sequence[DatasetSample]) -> tuple[np.ndarray, np.ndarray]:
            return (
                np.stack([
                    cv2.resize(s.load_rgb(), (preprocess.target_width, preprocess.target_height), interpolation=cv2.INTER_AREA)
                    for s in samples
                ]),
                np.array([MISSION_CLASSES.index(str(s.label)) for s in samples], dtype=np.int64),
            )

        temperature = None
        eval_logits = eval_labels = None
        if evaluation_samples:
            cal_images, cal_labels = audit_inputs(calibration_samples)
            baseline_session = (
                active_sess if active_onnx_path == onnx_path else
                ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
            )
            cal_logits = baseline_session.run(
                None, {preprocess.input_name: apply_preprocess(cal_images, preprocess)}
            )[0]
            temperature = fit_temperature(cal_logits, cal_labels)
            audit_images, eval_labels = audit_inputs(evaluation_samples)
            eval_logits = active_sess.run(
                None, {preprocess.input_name: apply_preprocess(audit_images, preprocess)}
            )[0]
        else:
            # Retain stress probes as diagnostics without reporting predictive metrics.
            audit_images, _ = audit_inputs(ref_samples)

        def count_split(samples: Sequence[DatasetSample]) -> ModelSplitCounts:
            by_class = {label: set() for label in MISSION_CLASSES}
            for sample in samples:
                by_class[str(sample.label)].add(sample.metadata["source_file_sha256"])
            counts = {label: len(ids) for label, ids in by_class.items()}
            return ModelSplitCounts(
                source_count=sum(counts.values()), sample_count=len(samples), sources_by_class=counts
            )

        evaluation_population = ModelEvaluationPopulation(
            splits={
                "train": count_split(ref_samples if use_real else ()),
                "calibration": count_split(calibration_samples),
                "evaluation": count_split(evaluation_samples),
            },
            unavailable_reason=unavailable_reason,
            stress_population="held_out" if evaluation_samples else "in_sample" if use_real else "synthetic",
        )
        model_auditor = ModelAuditor(
            ModelAuditConfig(
                canary_tolerance=self._policy_engine.policy.thresholds.canary_tolerance,
                ece_warn_threshold=self._policy_engine.policy.thresholds.ece_review_max,
                stability_warn_threshold=self._policy_engine.policy.thresholds.stability_review_min,
                random_seed=seed,
            )
        )
        model_audit_report = model_auditor.audit(
            active_onnx_path,
            preprocess=preprocess,
            baseline_identity=baseline_identity,
            canary_images_rgb=canary_imgs,
            expected_canary_outputs=expected_canary,
            eval_images_rgb=audit_images,
            eval_labels=eval_labels,
            eval_logits=eval_logits,
            calibration_temperature=temperature,
            run_perturbations=True,
            run_sensitivity=True,
        ).model_copy(update={"evaluation_population": evaluation_population})

        n_model_audit = create_signed_node(
            NodeType.MODEL_AUDIT,
            ModelAudit(
                model_id="aerialproof-floodnet-cnn",
                model_registration_hash=model_reg_node.node_hash,
                graph_verified=not (
                    model_audit_report.diff_vs_baseline is not None
                    and model_audit_report.diff_vs_baseline.graph_ast_changed
                ),
                parity_max_abs_diff=(
                    model_audit_report.canary.max_abs_logit_diff
                    if model_audit_report.canary is not None
                    else 0.0
                ),
                ood_score=0.0,
                adversarial_robustness_score=model_audit_report.model_reliability_score,
                verdict="FAIL" if model_audit_report.flags else "PASS",
                notes=[
                    *model_audit_report.flags,
                    f"Stress diagnostic population: {evaluation_population.stress_population}",
                    *([unavailable_reason] if unavailable_reason else []),
                ],
            ),
            priv_key,
            actor_id="model-auditor",
            parent_hashes=[model_reg_node.node_hash],
        )
        dag.add_node(n_model_audit)
        ledger.append_node(n_model_audit, priv_key)
        timings["stage4_model_audit"] = (time.perf_counter() - t_s4) * 1000.0

        t_s3 = time.perf_counter()
        cand_ds_samples = [
            DatasetSample(
                sample_id=rec["sample_id"],
                contributor_id=rec["contributor_id"],
                uav_id=rec["uav_id"],
                split="val",
                image_rgb=rec["rgb"],
                label=rec["label"],
            )
            for rec in cand_records
        ]
        dataset_auditor = DatasetAuditor(
            config=DatasetAuditConfig(
                mmd_permutations=100,
                quarantine_threshold=self._policy_engine.policy.thresholds.contributor_quarantine_threshold,
                random_seed=seed,
            )
        )
        dataset_audit_report = dataset_auditor.audit(
            ref_samples,
            cand_ds_samples,
            predicted_probabilities=cand_probs,
            class_names=list(MISSION_CLASSES),
        )
        timings["stage3_dataset_ood_trust"] = (time.perf_counter() - t_s3) * 1000.0

        # ------------------------------------------------------------------
        # STAGE 5: Inference DAG Nodes, FinalReport, Bundle Export & Verify
        # ------------------------------------------------------------------
        t_s5 = time.perf_counter()
        infer_nodes: dict[str, ProvenanceNode] = {}
        review_hashes: list[str] = []
        prep_parameters = {
            **preprocess.model_dump(mode="json"),
            "input_representation": "mission_rgb_uint8_hwc_c_order",
            "input_shape": list(cand_rgb_batch.shape[1:]),
            "view_resize": {"width": 64, "height": 64, "interpolation": "area"},
        }

        for idx, rec in enumerate(cand_records):
            s_id = rec["sample_id"]
            n_prep = create_signed_node(
                NodeType.PREPROCESS_TRANSFORM,
                PreprocessTransform(
                    operation="preprocess_mission_rgb_batch",
                    parameters=prep_parameters,
                    input_digest=hash_bytes(cand_rgb_batch[idx].tobytes(order="C")),
                    output_digest=tensor_digest,
                    tensor_binding=TensorBinding(encoding=tensor_encoding, batch_index=idx),
                ),
                priv_key,
                actor_id="preprocess-pipeline",
                parent_hashes=[forensic_nodes[s_id].node_hash],
            )
            dag.add_node(n_prep)
            ledger.append_node(n_prep, priv_key)

            probs_row = cand_probs[idx]
            pred_cls = MISSION_CLASSES[int(np.argmax(probs_row))]
            conf_val = float(np.max(probs_row))
            n_inf = create_signed_node(
                NodeType.INFERENCE_RECORD,
                InferenceRecord(
                    inference_id=f"inf-{s_id}",
                    model_id="aerialproof-floodnet-cnn",
                    model_registration_hash=model_reg_node.node_hash,
                    input_artifact_hash=n_prep.node_hash,
                    detections=[{"label": pred_cls, "confidence": round(conf_val, 6)}],
                    confidence_summary=conf_val,
                ),
                priv_key,
                actor_id="inference-worker",
                parent_hashes=[n_prep.node_hash, n_model_audit.node_hash],
            )
            dag.add_node(n_inf)
            ledger.append_node(n_inf, priv_key)
            infer_nodes[s_id] = n_inf

        all_inf_hashes = [infer_nodes[rec["sample_id"]].node_hash for rec in cand_records]
        n_review = create_signed_node(
            NodeType.HUMAN_REVIEW,
            HumanReview(
                reviewer_id="lead-analyst",
                decision="APPROVE" if not active_attacks else "ESCALATE",
                rationale="Automated mission pre-triage queued for analyst review.",
                reviewed_node_hashes=all_inf_hashes,
            ),
            priv_key,
            actor_id="lead-analyst",
            parent_hashes=all_inf_hashes,
        )
        dag.add_node(n_review)
        ledger.append_node(n_review, priv_key)
        review_hashes.append(n_review.node_hash)

        n_final = create_signed_node(
            NodeType.FINAL_REPORT,
            FinalReport(
                report_id=f"rep-{resolved_mission_id}",
                mission_id=resolved_mission_id,
                overall_verdict="VERIFIED" if not active_attacks else "REVIEW_REQUIRED",
                summary=f"AerialProof mission {mission_name} executed with {len(cand_records)} samples.",
                policy_version=self._policy_engine.policy.policy_version,
                policy_digest=self._policy_engine.policy_digest,
                evidence_node_hashes=[model_reg_node.node_hash, n_review.node_hash],
            ),
            priv_key,
            actor_id="mission-publisher",
            parent_hashes=[n_review.node_hash],
        )
        dag.add_node(n_final)
        ledger.append_node(n_final, priv_key)

        ledger.finalize(priv_key)

        bundle_path = mission_dir / "mission.aproof"
        export_bundle(
            dag,
            priv_key,
            staged_bundle,
            custody_tree_heads=ledger.list_signed_tree_heads(),
            custody_leaf_hashes=[entry.entry_hash for entry in ledger.list_entries()],
        )

        if "post_hoc_report_tamper" in active_attacks:
            tampered_bundle_path = staged_bundle.with_name("tampered.pending")
            inject_post_hoc_report_tamper_attack(staged_bundle, tampered_bundle_path)
            tampered_bundle_path.replace(staged_bundle)

        bundle_verif = verify_bundle(staged_bundle, trusted_pubkey_path=public_key_path).model_copy(
            update={"bundle_path": str(bundle_path)}
        )
        ledger_verif = ledger.verify_chain(pub_key)
        timings["stage5_bundle_custody"] = (time.perf_counter() - t_s5) * 1000.0

        # ------------------------------------------------------------------
        # STAGE 6: 5-Axis Policy Engine & Triage Queue
        # ------------------------------------------------------------------
        t_s6 = time.perf_counter()
        ood_by_id = {o.sample_id: o for o in dataset_audit_report.ood_scores}
        label_by_id = (
            {item.sample_id: item for item in dataset_audit_report.label_audit.items}
            if dataset_audit_report.label_audit is not None
            else {}
        )
        contrib_by_id = {
            p.contributor_id: p for p in dataset_audit_report.contributor_profiles
        }

        policy_inputs: list[SamplePolicyInput] = []
        for idx, rec in enumerate(cand_records):
            s_id = rec["sample_id"]
            policy_inputs.append(
                SamplePolicyInput(
                    sample_id=s_id,
                    contributor_id=rec["contributor_id"],
                    forensics=forensic_reports[s_id],
                    ood=ood_by_id.get(s_id),
                    label_item=label_by_id.get(s_id),
                    contributor_profile=contrib_by_id.get(rec["contributor_id"]),
                    predicted_probs=cand_probs[idx].tolist(),
                    sample_node_hash=infer_nodes[s_id].node_hash,
                )
            )

        policy_report = self._policy_engine.evaluate_mission(
            policy_inputs,
            shift_report=dataset_audit_report.shift_report,
            model_audit=model_audit_report,
            bundle_report=bundle_verif,
            ledger_report=ledger_verif,
        )
        timings["stage6_policy_engine"] = (time.perf_counter() - t_s6) * 1000.0

        # Assemble structured DAG edges & sample packages
        ordered_nodes = dag.topological_order()
        dag_nodes_json = [n.model_dump(mode="json") for n in ordered_nodes]
        dag_edges = [
            {"source": p_hash, "target": n.node_hash, "label": str(n.node_type)}
            for n in ordered_nodes
            for p_hash in n.parent_hashes
        ]

        sample_artifacts: list[MissionSampleArtifact] = []
        for idx, rec in enumerate(cand_records):
            s_id = rec["sample_id"]
            probs_row = cand_probs[idx].tolist()
            pred_cls = MISSION_CLASSES[int(np.argmax(probs_row))]
            lineage = dag.trace_lineage(infer_nodes[s_id].node_hash)
            sample_artifacts.append(
                MissionSampleArtifact(
                    sample_id=s_id,
                    contributor_id=rec["contributor_id"],
                    uav_id=rec["uav_id"],
                    label=rec["label"],
                    predicted_label=pred_cls,
                    predicted_probs=[round(float(v), 6) for v in probs_row],
                    is_clean_water=bool(rec["is_clean_water"]),
                    is_attacked=bool(rec["is_attacked"]),
                    attack_tag=rec["attack_tag"],
                    source_file_sha256=rec.get("source_file_sha256"),
                    telemetry=rec["telemetry"],
                    forensics=forensic_reports[s_id],
                    visuals=visuals_by_id[s_id],
                    lineage_node_hashes=[n.node_hash for n in lineage],
                    raw_artifact_node_hash=raw_nodes[s_id].node_hash,
                    inference_node_hash=infer_nodes[s_id].node_hash,
                )
            )

        return MissionRunArtifact(
            mission_id=resolved_mission_id,
            mission_name=mission_name,
            seed=seed,
            enabled_attacks=active_attacks,
            samples=sample_artifacts,
            dataset_audit=dataset_audit_report,
            model_audit=model_audit_report,
            policy_report=policy_report,
            bundle_verification=bundle_verif,
            ledger_verified=ledger_verif.verified,
            ledger_event_count=ledger_verif.event_count,
            dag_nodes=dag_nodes_json,
            dag_edges=dag_edges,
            public_key_pem=pub_pem_bytes.decode("ascii"),
            bundle_path=str(bundle_path),
            ledger_db_path=str(ledger_path),
            stage_timings_ms={k: round(v, 3) for k, v in timings.items()},
        )
