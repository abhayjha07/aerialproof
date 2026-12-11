from __future__ import annotations

import numpy as np
import pytest

from engine.provenance.tensor_binding import hash_inference_feed


def test_feed_encoding_binds_values_shape_dtype_byte_order_and_layout():
    tensor = np.arange(4, dtype="<i4")
    layouts = {"input": "N"}
    encoding, baseline = hash_inference_feed({"input": tensor}, layouts=layouts)
    assert encoding.inputs[0].byte_order == "little"

    changed_values = tensor.copy()
    changed_values[0] = 27
    for changed in (
        changed_values,
        tensor.reshape(2, 2),
        tensor.view("<f4"),
        tensor.view(">i4"),
    ):
        _, digest = hash_inference_feed({"input": changed}, layouts=layouts)
        assert digest.sha256 != baseline.sha256
        assert digest.blake3 != baseline.blake3
    assert hash_inference_feed({"input": tensor}, layouts={"input": "C"})[1] != baseline


def test_named_inputs_are_sorted_and_noncontiguous_feeds_are_rejected():
    image = np.zeros((1, 3, 2, 2), dtype=np.float32)
    mask = np.ones((1, 2, 2), dtype=np.uint8)
    layouts = {"image": "NCHW", "mask": "NHW"}
    encoding, digest = hash_inference_feed({"mask": mask, "image": image}, layouts=layouts)
    assert [item.name for item in encoding.inputs] == ["image", "mask"]
    assert encoding.inputs[1].byte_order == "not_applicable"
    assert hash_inference_feed({"image": image, "mask": mask}, layouts=layouts) == (encoding, digest)
    _, renamed = hash_inference_feed(
        {"image": image, "weight": mask}, layouts={"image": "NCHW", "weight": "NHW"},
    )
    assert renamed != digest
    with pytest.raises(ValueError, match="must be C-contiguous"):
        hash_inference_feed({"image": image[:, :, :, ::-1]}, layouts={"image": "NCHW"})
