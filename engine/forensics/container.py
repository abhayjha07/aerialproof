from __future__ import annotations

import io
from typing import Any

import numpy as np
from PIL import ExifTags, Image, ImageFile

from engine.forensics.models import (
    ContainerAnalysisResult,
    DroneTelemetryFrame,
    FlagSeverity,
    ForensicFlag,
    QuantizationTableInfo,
)
from engine.forensics.qtables import lookup_nearest_dqt

try:
    import cv2
except ImportError:  # Pyodide may omit the optional OpenCV wheel on constrained hosts.
    cv2 = None  # type: ignore[assignment]

# Ensure Pillow rejects truncated streams rather than silently zero-padding them.
ImageFile.LOAD_TRUNCATED_IMAGES = False

# Standard JPEG Zig-Zag scan index mapping (row-major 8x8 -> zig-zag position).
_ZIGZAG_ORDER: tuple[int, ...] = (
    0, 1, 5, 6, 14, 15, 27, 28,
    2, 4, 7, 13, 16, 26, 29, 42,
    3, 8, 12, 17, 25, 30, 41, 43,
    9, 11, 18, 24, 31, 40, 44, 53,
    10, 19, 23, 32, 39, 45, 52, 54,
    20, 22, 33, 38, 46, 51, 55, 60,
    21, 34, 37, 47, 50, 56, 59, 61,
    35, 36, 48, 49, 57, 58, 62, 63,
)

# Inverse mapping: zig-zag index -> row-major 8x8 flat index.
_ZIGZAG_TO_NATURAL: tuple[int, ...] = tuple(
    idx for idx, _ in sorted(enumerate(_ZIGZAG_ORDER), key=lambda pair: pair[1])
)

# Standard IJG Annex K.1 Luminance quantization table (row-major 8x8).
_IJG_STD_LUM_ROW_MAJOR: tuple[int, ...] = (
    16, 11, 10, 16, 24, 40, 51, 61,
    12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56,
    14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77,
    24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101,
    72, 92, 95, 98, 112, 100, 103, 99,
)

# Standard IJG Annex K.2 Chrominance quantization table (row-major 8x8).
_IJG_STD_CHR_ROW_MAJOR: tuple[int, ...] = (
    17, 18, 24, 47, 99, 99, 99, 99,
    18, 21, 26, 66, 99, 99, 99, 99,
    24, 26, 56, 99, 99, 99, 99, 99,
    47, 66, 99, 99, 99, 99, 99, 99,
    99, 99, 99, 99, 99, 99, 99, 99,
    99, 99, 99, 99, 99, 99, 99, 99,
    99, 99, 99, 99, 99, 99, 99, 99,
    99, 99, 99, 99, 99, 99, 99, 99,
)


def _scale_ijg_table(base_row_major: tuple[int, ...], quality: int) -> list[int]:
    scale = (5000 // quality) if quality < 50 else (200 - 2 * quality)
    scaled_natural = [
        max(1, min(255, (val * scale + 50) // 100)) for val in base_row_major
    ]
    return [scaled_natural[idx] for idx in _ZIGZAG_TO_NATURAL]


_IJG_LUM_ZIGZAG_BY_Q: dict[int, list[int]] = {
    q: _scale_ijg_table(_IJG_STD_LUM_ROW_MAJOR, q) for q in range(1, 101)
}
_IJG_CHR_ZIGZAG_BY_Q: dict[int, list[int]] = {
    q: _scale_ijg_table(_IJG_STD_CHR_ROW_MAJOR, q) for q in range(1, 101)
}

_MARKER_NAMES: dict[int, str] = {
    0xC0: "SOF0",
    0xC1: "SOF1",
    0xC2: "SOF2",
    0xC3: "SOF3",
    0xC4: "DHT",
    0xC5: "SOF5",
    0xC6: "SOF6",
    0xC7: "SOF7",
    0xC9: "SOF9",
    0xCA: "SOF10",
    0xCB: "SOF11",
    0xCC: "DAC",
    0xCD: "SOF13",
    0xCE: "SOF14",
    0xCF: "SOF15",
    0xD8: "SOI",
    0xD9: "EOI",
    0xDA: "SOS",
    0xDB: "DQT",
    0xDC: "DNL",
    0xDD: "DRI",
    0xDE: "DHP",
    0xDF: "EXP",
    0xFE: "COM",
}


def _marker_label(marker: int) -> str:
    if marker in _MARKER_NAMES:
        return _MARKER_NAMES[marker]
    if 0xE0 <= marker <= 0xEF:
        return f"APP{marker - 0xE0}"
    if 0xD0 <= marker <= 0xD7:
        return f"RST{marker - 0xD0}"
    return f"0xFF{marker:02X}"


def _evaluate_dqt_profile(
    table_id: int, precision_bits: int, values: list[int]
) -> QuantizationTableInfo:
    if len(values) != 64 or any(v <= 0 for v in values):
        return QuantizationTableInfo(
            table_id=table_id,
            precision_bits=precision_bits,
            values=values,
            estimated_quality=0.0,
            matches_standard_ijg=False,
            max_abs_diff_from_standard=255,
        )

    ref_map = _IJG_LUM_ZIGZAG_BY_Q if table_id == 0 else _IJG_CHR_ZIGZAG_BY_Q
    best_q = 50
    best_max_diff = 1 << 30
    best_l1 = 1 << 30

    for q, ref in ref_map.items():
        diffs = [abs(a - b) for a, b in zip(values, ref, strict=True)]
        m_diff = max(diffs)
        l1 = sum(diffs)
        if m_diff < best_max_diff or (m_diff == best_max_diff and l1 < best_l1):
            best_max_diff = m_diff
            best_l1 = l1
            best_q = q
            if m_diff == 0:
                break

    natural = [0] * 64
    for zigzag_idx, natural_idx in enumerate(_ZIGZAG_TO_NATURAL):
        natural[natural_idx] = values[zigzag_idx]
    nearest = lookup_nearest_dqt(natural) if table_id == 0 else None
    return QuantizationTableInfo(
        table_id=table_id,
        precision_bits=precision_bits,
        values=values,
        estimated_quality=float(best_q),
        matches_standard_ijg=(best_max_diff == 0),
        max_abs_diff_from_standard=best_max_diff,
        nearest_table=nearest.nearest_table if nearest else None,
        distance=nearest.distance if nearest else None,
        exact_match=nearest.exact_match if nearest else None,
    )


def _parse_dqt_segment(payload: bytes) -> tuple[list[QuantizationTableInfo], bool]:
    """Parse one or more quantization tables from a JPEG DQT payload."""
    tables: list[QuantizationTableInfo] = []
    offset = 0
    malformed = False
    n = len(payload)

    while offset < n:
        pq_tq = payload[offset]
        offset += 1
        pq = (pq_tq >> 4) & 0x0F
        tq = pq_tq & 0x0F
        if pq not in (0, 1) or tq > 3:
            malformed = True
            break
        precision_bits = 8 if pq == 0 else 16
        elem_size = 1 if pq == 0 else 2
        needed = 64 * elem_size
        if offset + needed > n:
            malformed = True
            break
        values: list[int] = []
        for i in range(64):
            start = offset + i * elem_size
            val = (
                payload[start]
                if elem_size == 1
                else int.from_bytes(payload[start : start + 2], "big")
            )
            values.append(val)
        offset += needed
        tables.append(_evaluate_dqt_profile(tq, precision_bits, values))

    if not tables:
        malformed = True
    return tables, malformed


def _parse_jpeg_structure(
    raw: bytes,
) -> tuple[list[str], int | None, int, list[QuantizationTableInfo], bool, bool]:
    """Walk top-level JPEG markers, extract DQT tables, and detect EOI / truncation / trailing bytes."""
    n = len(raw)
    markers: list[str] = []
    dqt_tables: list[QuantizationTableInfo] = []
    eoi_offset: int | None = None
    trailing_bytes = 0
    truncated = False
    dqt_malformed = False

    if n < 2 or raw[0] != 0xFF or raw[1] != 0xD8:
        return markers, eoi_offset, trailing_bytes, dqt_tables, True, True

    markers.append("SOI")
    pos = 2

    while pos < n:
        if raw[pos] != 0xFF:
            truncated = True
            break
        marker_start = pos
        while pos < n and raw[pos] == 0xFF:
            pos += 1
        if pos >= n:
            truncated = True
            break

        marker = raw[pos]
        pos += 1
        if marker == 0x00:
            truncated = True
            break

        markers.append(_marker_label(marker))

        if marker == 0xD9:  # EOI
            eoi_offset = marker_start
            trailing_bytes = n - pos
            break

        if marker == 0xD8 or marker == 0x01 or (0xD0 <= marker <= 0xD7):
            continue

        if pos + 2 > n:
            truncated = True
            break
        seg_len = int.from_bytes(raw[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > n:
            truncated = True
            break

        payload = raw[pos + 2 : pos + seg_len]
        if marker == 0xDB:  # DQT
            parsed_tables, bad = _parse_dqt_segment(payload)
            dqt_tables.extend(parsed_tables)
            if bad:
                dqt_malformed = True

        pos += seg_len

        if marker == 0xDA:  # SOS -> scan entropy-coded bitstream until next marker
            while pos < n:
                ff_idx = raw.find(b"\xff", pos)
                if ff_idx == -1:
                    truncated = True
                    pos = n
                    break
                j = ff_idx + 1
                while j < n and raw[j] == 0xFF:
                    j += 1
                if j >= n:
                    truncated = True
                    pos = n
                    break
                next_m = raw[j]
                if next_m == 0x00 or (0xD0 <= next_m <= 0xD7):
                    pos = j + 1
                    continue
                pos = j - 1
                break
            if truncated:
                break

    if eoi_offset is None:
        truncated = True

    return markers, eoi_offset, trailing_bytes, dqt_tables, truncated, dqt_malformed


def _extract_declared_dimensions(
    pil_img: Image.Image,
    telemetry: DroneTelemetryFrame | None,
) -> tuple[int | None, int | None, int | None]:
    """Extract declared width, height, and orientation from EXIF and telemetry metadata."""
    declared_w: int | None = None
    declared_h: int | None = None
    orientation: int | None = None

    try:
        exif = pil_img.getexif()
    except Exception:
        exif = None

    if exif:
        named = {ExifTags.TAGS.get(tag, str(tag)): val for tag, val in exif.items()}
        for key in ("ExifImageWidth", "ImageWidth"):
            if key in named and isinstance(named[key], int):
                declared_w = named[key]
                break
        for key in ("ExifImageHeight", "ImageLength"):
            if key in named and isinstance(named[key], int):
                declared_h = named[key]
                break
        if isinstance(named.get("Orientation"), int):
            orientation = named["Orientation"]

    if telemetry is not None and telemetry.exif_xmp:
        meta = telemetry.exif_xmp
        for key in ("width", "image_width", "ExifImageWidth", "ImageWidth"):
            val = meta.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                declared_w = val
                break
        for key in ("height", "image_height", "ExifImageHeight", "ImageLength"):
            val = meta.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                declared_h = val
                break
        if isinstance(meta.get("Orientation"), int):
            orientation = meta["Orientation"]

    return declared_w, declared_h, orientation


def inspect_container(
    image_bytes: bytes,
    *,
    telemetry: DroneTelemetryFrame | None = None,
) -> tuple[ContainerAnalysisResult, np.ndarray | None]:
    """Inspect image container bytes, decode integrity, JPEG markers/DQTs, and dimensions."""
    if not isinstance(image_bytes, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like image payload, got {type(image_bytes).__name__}")
    raw = bytes(image_bytes)
    byte_size = len(raw)
    flags: list[ForensicFlag] = []

    if byte_size < 8:
        flags.append(
            ForensicFlag(
                code="IMAGE_DECODE_ERROR",
                severity=FlagSeverity.CRITICAL,
                layer="container",
                message=f"Image byte stream too short ({byte_size} bytes)",
                metrics={"byte_size": byte_size},
            )
        )
        return (
            ContainerAnalysisResult(
                decode_ok=False,
                byte_size=byte_size,
                truncated=True,
                flags=flags,
            ),
            None,
        )

    is_jpeg = raw[:2] == b"\xff\xd8"
    markers: list[str] = []
    eoi_offset: int | None = None
    trailing_bytes_count = 0
    dqt_tables: list[QuantizationTableInfo] = []
    jpeg_truncated = False
    dqt_malformed = False

    if is_jpeg:
        (
            markers,
            eoi_offset,
            trailing_bytes_count,
            dqt_tables,
            jpeg_truncated,
            dqt_malformed,
        ) = _parse_jpeg_structure(raw)

        if jpeg_truncated:
            flags.append(
                ForensicFlag(
                    code="JPEG_TRUNCATED_STREAM",
                    severity=FlagSeverity.CRITICAL,
                    layer="container",
                    message="JPEG stream truncated or missing valid 0xFFD9 EOI marker",
                    metrics={
                        "byte_size": byte_size,
                        "markers_count": len(markers),
                    },
                )
            )

        if trailing_bytes_count > 0 and eoi_offset is not None:
            flags.append(
                ForensicFlag(
                    code="JPEG_TRAILING_BYTES",
                    severity=FlagSeverity.CRITICAL,
                    layer="container",
                    message=(
                        f"Detected {trailing_bytes_count} trailing bytes after JPEG EOI "
                        f"(0xFFD9) at offset {eoi_offset}"
                    ),
                    metrics={
                        "eoi_offset": eoi_offset,
                        "trailing_bytes_count": trailing_bytes_count,
                        "total_bytes": byte_size,
                    },
                )
            )

        if not dqt_tables or dqt_malformed:
            flags.append(
                ForensicFlag(
                    code="JPEG_DQT_ANOMALY",
                    severity=FlagSeverity.CRITICAL,
                    layer="container",
                    message="Missing or malformed JPEG Define Quantization Table (DQT)",
                    metrics={"table_count": len(dqt_tables)},
                )
            )
        else:
            non_std = [t for t in dqt_tables if not t.matches_standard_ijg]
            if non_std:
                worst = max(non_std, key=lambda t: t.max_abs_diff_from_standard)
                flags.append(
                    ForensicFlag(
                        code="JPEG_DQT_ANOMALY",
                        severity=FlagSeverity.INFO,
                        layer="container",
                        message=(
                            f"Unlisted DQT reference on table_id={worst.table_id}; nearest informational profile "
                            f"{worst.nearest_table or 'unknown'} at distance {worst.distance if worst.distance is not None else worst.max_abs_diff_from_standard}"
                        ),
                        metrics={
                            "table_id": worst.table_id,
                            "estimated_quality": worst.estimated_quality,
                            "max_abs_diff": worst.max_abs_diff_from_standard,
                            "nearest_table": worst.nearest_table or "unknown",
                            "distance": worst.distance if worst.distance is not None else worst.max_abs_diff_from_standard,
                        },
                    )
                )

    # Decode via Pillow (strict truncation check) and OpenCV.
    pil_ok = False
    pil_format: str | None = None
    pil_rgb: np.ndarray | None = None
    width: int | None = None
    height: int | None = None
    channels: int | None = None
    declared_w: int | None = None
    declared_h: int | None = None
    orientation: int | None = None

    try:
        with Image.open(io.BytesIO(raw)) as pil_img:
            pil_format = pil_img.format
            pil_img.load()
            declared_w, declared_h, orientation = _extract_declared_dimensions(
                pil_img, telemetry
            )
            mode = pil_img.mode
            if mode == "L":
                channels = 1
            elif mode == "RGB":
                channels = 3
            elif mode == "RGBA":
                channels = 4
            else:
                # Unexpected channel mode (e.g., CMYK, LA, P, 1) — flag and convert.
                channels = len(pil_img.getbands())
                if channels not in (1, 3, 4):
                    flags.append(
                        ForensicFlag(
                            code="UNEXPECTED_CHANNELS",
                            severity=FlagSeverity.WARNING,
                            layer="container",
                            message=f"Unexpected Pillow color mode {mode!r} ({channels} channels)",
                            metrics={"channels": channels, "mode": mode},
                        )
                    )
            rgb_img = pil_img.convert("RGB")
            pil_rgb = np.asarray(rgb_img, dtype=np.uint8)
            height, width = pil_rgb.shape[:2]
            pil_ok = True
    except Exception as exc:
        flags.append(
            ForensicFlag(
                code="IMAGE_DECODE_ERROR",
                severity=FlagSeverity.CRITICAL,
                layer="container",
                message=f"Pillow failed to decode image stream cleanly: {exc}",
                metrics={"byte_size": byte_size},
            )
        )

    cv2_ok = bool(pil_ok and cv2 is None)
    try:
        if cv2 is None:
            raise RuntimeError("OpenCV unavailable; Pillow decode used as the deterministic fallback")
        buf = np.frombuffer(raw, dtype=np.uint8)
        cv_img = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
        if cv_img is not None and cv_img.size > 0:
            cv_h, cv_w = cv_img.shape[:2]
            cv_channels = 1 if cv_img.ndim == 2 else int(cv_img.shape[2])
            if cv_channels not in (1, 3, 4):
                flags.append(
                    ForensicFlag(
                        code="UNEXPECTED_CHANNELS",
                        severity=FlagSeverity.WARNING,
                        layer="container",
                        message=f"OpenCV decoded unexpected channel count: {cv_channels}",
                        metrics={"channels": cv_channels},
                    )
                )
            if pil_ok and (cv_w != width or cv_h != height):
                flags.append(
                    ForensicFlag(
                        code="DIMENSION_MISMATCH",
                        severity=FlagSeverity.CRITICAL,
                        layer="container",
                        message=(
                            f"Decoder dimension disagreement: Pillow=({width}x{height}) "
                            f"vs OpenCV=({cv_w}x{cv_h})"
                        ),
                        metrics={"pil_w": int(width or 0), "cv_w": int(cv_w)},
                    )
                )
            cv2_ok = True
        else:
            flags.append(
                ForensicFlag(
                    code="IMAGE_DECODE_ERROR",
                    severity=FlagSeverity.CRITICAL,
                    layer="container",
                    message="OpenCV cv2.imdecode returned empty/None buffer (corrupt or truncated)",
                    metrics={"byte_size": byte_size},
                )
            )
    except Exception as exc:
        if cv2 is None and pil_ok:
            cv2_ok = True
        else:
            flags.append(
                ForensicFlag(
                    code="IMAGE_DECODE_ERROR",
                    severity=FlagSeverity.CRITICAL,
                    layer="container",
                    message=f"OpenCV decode exception: {exc}",
                    metrics={"byte_size": byte_size},
                )
            )

    decode_ok = bool(pil_ok and cv2_ok and pil_rgb is not None and width and height)
    invalid_dims = bool(width is None or height is None or width <= 0 or height <= 0)
    if decode_ok and (width < 8 or height < 8):
        flags.append(
            ForensicFlag(
                code="INVALID_DIMENSIONS",
                severity=FlagSeverity.WARNING,
                layer="container",
                message=f"Image dimensions too small for reliable forensic patch analysis ({width}x{height})",
                metrics={"width": int(width), "height": int(height)},
            )
        )

    aspect_ratio: float | None = (
        round(float(width) / float(height), 6) if (width and height and height > 0) else None
    )

    # Check declared EXIF/telemetry dimensions and aspect ratio.
    metadata_mismatch = False
    if width and height and (declared_w is not None or declared_h is not None):
        expected_w, expected_h = width, height
        if orientation in (5, 6, 7, 8):
            # Allow rotated orientation match as valid too.
            matches_direct = (declared_w in (None, expected_w)) and (
                declared_h in (None, expected_h)
            )
            matches_rot = (declared_w in (None, expected_h)) and (
                declared_h in (None, expected_w)
            )
            mismatch_dims = not (matches_direct or matches_rot)
        else:
            mismatch_dims = (
                (declared_w is not None and declared_w != expected_w)
                or (declared_h is not None and declared_h != expected_h)
            )
        if mismatch_dims:
            metadata_mismatch = True
            flags.append(
                ForensicFlag(
                    code="DIMENSION_MISMATCH",
                    severity=FlagSeverity.WARNING,
                    layer="container",
                    message=(
                        f"Decoded dimensions ({width}x{height}) conflict with metadata "
                        f"({declared_w}x{declared_h})"
                    ),
                    metrics={
                        "decoded_width": width,
                        "decoded_height": height,
                        "declared_width": declared_w if declared_w is not None else -1,
                        "declared_height": declared_h if declared_h is not None else -1,
                    },
                )
            )

    if telemetry is not None and telemetry.exif_xmp and aspect_ratio is not None:
        decl_ar = telemetry.exif_xmp.get("aspect_ratio")
        if isinstance(decl_ar, (int, float)) and not isinstance(decl_ar, bool):
            if abs(float(decl_ar) - aspect_ratio) > 0.02:
                metadata_mismatch = True
                flags.append(
                    ForensicFlag(
                        code="ASPECT_RATIO_MISMATCH",
                        severity=FlagSeverity.WARNING,
                        layer="container",
                        message=(
                            f"Decoded aspect ratio {aspect_ratio:.4f} differs from metadata "
                            f"{float(decl_ar):.4f}"
                        ),
                        metrics={
                            "decoded_aspect_ratio": aspect_ratio,
                            "declared_aspect_ratio": float(decl_ar),
                        },
                    )
                )

    dqt_anomaly = is_jpeg and (
        not dqt_tables
        or dqt_malformed
    )
    truncated = bool(jpeg_truncated or (not decode_ok) or invalid_dims)

    result = ContainerAnalysisResult(
        decode_ok=decode_ok,
        format_detected=pil_format,
        width=width,
        height=height,
        channels=channels,
        byte_size=byte_size,
        is_jpeg=is_jpeg,
        truncated=truncated,
        jpeg_markers_found=markers,
        eoi_offset=eoi_offset,
        trailing_bytes_count=trailing_bytes_count,
        dqt_tables=dqt_tables,
        dqt_anomaly=dqt_anomaly,
        aspect_ratio=aspect_ratio,
        metadata_dimension_mismatch=metadata_mismatch,
        flags=flags,
    )
    return result, (pil_rgb if decode_ok else None)


def analyze_container(
    image_bytes: bytes,
    *,
    telemetry: DroneTelemetryFrame | None = None,
) -> ContainerAnalysisResult:
    """Public wrapper returning only `ContainerAnalysisResult`."""
    result, _ = inspect_container(image_bytes, telemetry=telemetry)
    return result
