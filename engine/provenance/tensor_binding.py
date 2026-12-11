"""Versioned commitments to the named arrays passed to ONNX Runtime."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.hashing import DualDigest, hash_bytes
from engine.crypto.jcs import canonicalize


class TensorInputMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    dtype: str
    shape: tuple[int, ...]
    byte_order: Literal["little", "big", "not_applicable"]
    layout: str


class TensorFeedEncoding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: Literal["aerialproof.onnx-feed/v1"] = "aerialproof.onnx-feed/v1"
    memory_order: Literal["C"] = "C"
    inputs: tuple[TensorInputMetadata, ...] = Field(min_length=1)


class TensorBinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    encoding: TensorFeedEncoding
    batch_index: int = Field(ge=0)


def hash_inference_feed(
    feed: Mapping[str, np.ndarray], *, layouts: Mapping[str, str],
) -> tuple[TensorFeedEncoding, DualDigest]:
    """Hash a framed JCS header followed by the exact C-contiguous input bytes."""
    if not feed or feed.keys() != layouts.keys():
        raise ValueError("Each runtime input needs a layout and a unique name")
    inputs = []
    buffers = []
    for name in sorted(feed):
        tensor = feed[name]
        dtype = tensor.dtype
        if dtype.kind not in "biuf" or dtype.itemsize not in (1, 2, 4, 8):
            raise ValueError(f"Unsupported runtime tensor dtype for {name}: {dtype}")
        if not tensor.flags.c_contiguous:
            raise ValueError(f"Runtime tensor {name} must be C-contiguous")
        byte_order = {"=": sys.byteorder, "<": "little", ">": "big", "|": "not_applicable"}
        inputs.append(TensorInputMetadata(
            name=name,
            dtype=dtype.name,
            shape=tensor.shape,
            byte_order=byte_order[dtype.byteorder],
            layout=layouts[name],
        ))
        buffers.append(tensor.tobytes(order="C"))
    encoding = TensorFeedEncoding(inputs=tuple(inputs))
    header = canonicalize(encoding.model_dump(mode="json"))
    return encoding, hash_bytes(b"".join([len(header).to_bytes(8, "big"), header, *buffers]))
