"""Embedded JPEG APP11 indicators and optional local C2PA reader integration."""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict


class C2PAAssertion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    status: Literal["absent", "present_unvalidated", "invalid", "validated"]
    detail: str


def inspect_c2pa(data: bytes) -> C2PAAssertion:
    if not data.startswith(b"\xff\xd8"):
        return C2PAAssertion(status="absent", detail="JPEG APP11 detection does not cover this format")
    offset = 2
    detected = False
    while offset < len(data):
        if data[offset] != 255:
            return C2PAAssertion(status="invalid", detail="Malformed JPEG marker boundary")
        while offset < len(data) and data[offset] == 255:
            offset += 1
        if offset == len(data):
            return C2PAAssertion(status="invalid", detail="Truncated JPEG marker")
        marker = data[offset]
        offset += 1
        if marker == 0xd9:
            break
        if marker == 1 or 0xd0 <= marker <= 0xd7:
            continue
        size = int.from_bytes(data[offset:offset+2], "big")
        if size < 2 or offset + size > len(data):
            return C2PAAssertion(status="invalid", detail="Invalid JPEG segment length")
        if marker == 0xda:
            break
        if marker == 0xeb and data[offset+2:offset+4] == b"JP":
            segment = data[offset+2:offset+size]
            if len(segment) < 16:
                return C2PAAssertion(status="invalid", detail="Truncated JPEG XT box header")
            detected |= segment[12:16] == b"jumb"
        offset += size
    else:
        return C2PAAssertion(status="invalid", detail="JPEG header ended before scan or EOI")
    if not detected:
        return C2PAAssertion(status="absent", detail="No APP11 JUMBF indicator before the first scan")
    pending = C2PAAssertion(status="present_unvalidated", detail="Embedded JUMBF indicator only")
    trust = os.environ.get("AERIALPROOF_C2PA_CA")
    if not trust:
        return pending
    try:
        from c2pa import Context, Reader
    except (ImportError, OSError):
        return pending
    try:
        anchors = Path(trust).read_text("ascii")
        if "-----BEGIN CERTIFICATE-----" not in anchors:
            return pending
        with Context.from_dict({
            "verify": {"verify_after_reading": True, "verify_cert_anchors": True,
                       "remote_manifest_fetch": False, "ocsp_fetch": False},
            "trust": {"trust_anchors": anchors},
        }) as context, Reader("image/jpeg", io.BytesIO(data), context=context) as reader:
            state = reader.get_validation_state()
            if state == "Trusted" and reader.is_embedded() and reader.get_active_manifest():
                return C2PAAssertion(status="validated", detail="SDK verified embedded active manifest under configured trust policy")
            if state == "Invalid":
                return C2PAAssertion(status="invalid", detail="C2PA reader reported invalid manifest")
            if state == "Valid" and reader.is_embedded() and reader.get_active_manifest():
                return C2PAAssertion(
                    status="present_unvalidated",
                    detail="SDK validated the embedded manifest, but did not establish signer trust under the configured policy",
                )
    except Exception:
        return C2PAAssertion(status="present_unvalidated", detail="C2PA reader could not establish validation")
    return pending
