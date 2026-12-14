"""Optional CPU regression checks in the torch environment. No downloads."""

import json
import tempfile
from pathlib import Path

import numpy as np
import onnx
import torch
from onnxruntime.capi.onnxruntime_pybind11_state import InvalidProtobuf
from PIL import Image

from training.data import CLASSES
from training.export import infer, session
from training.train import model, preprocess


def main():
    torch.set_num_threads(2)
    torch.manual_seed(42)
    x = preprocess(Image.new("RGB", (64, 64), (255, 128, 0)))
    assert x.shape == (3, 224, 224) and x.dtype == torch.float32
    np.testing.assert_allclose(
        x[:, 3, 7],
        [(1 - 0.485) / 0.229, (128 / 255 - 0.456) / 0.224, -0.406 / 0.225],
        atol=1e-6,
    )
    net = model().eval()
    batch = torch.stack([x, -x])
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "smoke.onnx"
        torch.onnx.export(
            net,
            batch[:1],
            path,
            input_names=["images"],
            output_names=["logits"],
            opset_version=17,
            dynamo=False,
            dynamic_axes={"images": {0: "N"}, "logits": {0: "N"}},
        )
        graph = onnx.load(path)
        for invalid in [b"broken", graph.SerializeToString()]:
            try:
                session(invalid)
            except (ValueError, InvalidProtobuf) as exc:
                assert "protobuf" in str(exc).lower() or "contract" in str(exc)
            else:
                raise AssertionError("Unexpected graph accepted")
        onnx.helper.set_model_props(graph, {"classes": json.dumps(CLASSES)})
        sess = session(graph.SerializeToString())
        z = infer(sess, batch.numpy())
        ref = net(batch).detach().numpy()
        np.testing.assert_allclose(z, ref, atol=1e-5)
        np.testing.assert_array_equal(z.argmax(1), ref.argmax(1))
        try:
            infer(sess, np.full(batch.shape, np.nan, np.float32))
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid inputs accepted")
    print(
        "PASS: normalization, export, class contract, dynamic batch, CPU parity, malformed graph and NaNs"
    )


if __name__ == "__main__":
    main()
