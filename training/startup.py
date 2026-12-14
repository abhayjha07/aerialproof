"""Fresh CPU process benchmark independent of the training framework, on macOS."""

import json
import platform
import resource
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

from training.data import sha, write


def peak():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def main():
    if platform.system() != "Darwin":
        raise SystemExit("Expected macOS peak RSS bytes")
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--v3", choices="ABCD")
    arm = parser.parse_args().v3
    run = Path(".local-models/v3") / arm if arm else Path("dist/v2/run")
    data = (run / "candidate.onnx").read_bytes()
    if sha(data) != json.loads((run / "selection.json").read_bytes())["sha256"]:
        raise ValueError("Selection mismatch")
    x = np.fromfile(run / "inputs.bin", dtype="<f4", count=3 * 224 * 224).reshape(
        1, 3, 224, 224
    )
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = opt.inter_op_num_threads = 1
    before = peak()
    t = time.perf_counter_ns()
    sess = ort.InferenceSession(
        data, sess_options=opt, providers=["CPUExecutionProvider"]
    )
    init = (time.perf_counter_ns() - t) / 1e6
    high = peak()
    latencies = []
    for _ in range(101):
        t = time.perf_counter_ns()
        (z,) = sess.run(["logits"], {"images": x})
        latencies.append((time.perf_counter_ns() - t) / 1e6)
    reference = json.loads((run / "probe.json").read_bytes())["logits"][0]
    np.testing.assert_allclose(z[0], reference, atol=2e-4, rtol=1e-4)
    write(
        run / "startup.json",
        {
            "sha256": sha(data),
            "peak_before": before,
            "peak_init": high,
            "peak_inference": peak(),
            "init_ms": init,
            "first_ms": latencies[0],
            "median_ms": float(np.median(latencies[1:])),
            "p95_ms": float(np.percentile(latencies[1:], 95)),
        },
    )


if __name__ == "__main__":
    main()
