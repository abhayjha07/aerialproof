"""Freeze candidate by validation macro F1, fit calibration and check CPU ONNX parity."""

import json
import resource
import time
from copy import deepcopy

import numpy as np
import onnx
import onnxruntime as ort
import torch

from training.data import CLASSES, ROOT, manifest, read, sha, write
from training.metrics import calibrate, report
from training.train import model, preprocess

RUN = ROOT / "run"


def session(data):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    sess = ort.InferenceSession(
        data, sess_options=opts, providers=["CPUExecutionProvider"]
    )
    if (
        sess.get_inputs()[0].name != "images"
        or sess.get_inputs()[0].shape[1:] != [3, 224, 224]
        or sess.get_outputs()[0].name != "logits"
        or sess.get_outputs()[0].shape[1:] != [4]
        or sess.get_modelmeta().custom_metadata_map.get("classes")
        != json.dumps(CLASSES)
    ):
        raise ValueError("Classifier contract mismatch")
    return sess


def infer(sess, inputs):
    if (
        inputs.ndim != 4
        or inputs.shape[1:] != (3, 224, 224)
        or inputs.dtype != np.float32
        or not np.isfinite(inputs).all()
    ):
        raise ValueError("Invalid input tensor")
    (z,) = sess.run(["logits"], {"images": inputs})
    if z.shape != (len(inputs), 4) or not np.isfinite(z).all():
        raise ValueError("Invalid logits")
    return z


def benchmark(fn):
    samples = []
    for i in range(105):
        start = time.perf_counter_ns()
        fn()
        if i >= 5:
            samples.append((time.perf_counter_ns() - start) / 1e6)
    return {
        "median_ms": float(np.median(samples)),
        "p95_ms": float(np.percentile(samples, 95)),
    }


def export(run=RUN, arm=None):
    torch.set_num_threads(3)
    if arm:
        from training.data_v3 import chip, inventory
        from training.sites_v3 import REPORT

        rows, digest = inventory()
        lock = json.loads((REPORT / "experiments.json").read_bytes())
        if lock["winner"] != arm:
            raise ValueError("Only export selected candidate")

        def load(row):
            return chip(row, arm == "D")
    else:
        rows, digest = manifest()
        load = read
    state = torch.load(run / "last.pt", map_location="cpu", weights_only=True)
    if not state["done"] or state["config"]["manifest"] != digest:
        raise ValueError("No completed training for this manifest")
    selected = state["best"] + 1
    net = model(arm=arm)
    checkpoint = run / f"epoch-{selected}.pt"
    if arm and sha(checkpoint.read_bytes()) != lock["runs"][arm]["checkpoint"]:
        raise ValueError("Checkpoint changed")
    net.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
    net.eval()
    path = run / "candidate.onnx"
    with torch.inference_mode():
        torch.onnx.export(
            net,
            torch.zeros(1, 3, 224, 224),
            path,
            input_names=["images"],
            output_names=["logits"],
            opset_version=17,
            dynamo=False,
            dynamic_axes={"images": {0: "N"}, "logits": {0: "N"}},
        )
    graph = onnx.load(path)
    onnx.helper.set_model_props(
        graph,
        {
            "classes": json.dumps(CLASSES),
            "preprocessing": "RGB ImageNet 224",
            "manifest": digest,
        },
    )
    onnx.checker.check_model(graph)
    onnx.save(graph, path)
    data = path.read_bytes()
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    start = time.perf_counter()
    sess = session(data)
    info = {
        "epoch": selected,
        "sha256": sha(data),
        "bytes": len(data),
        "init_ms": (time.perf_counter() - start) * 1000,
        "manifest": digest,
        "checkpoint": sha(checkpoint.read_bytes()),
        "ort": ort.__version__,
        "prior_peak": before,
    }
    val, cal = (
        [r for r in rows if r["split"] == s] for s in ("validation", "calibration")
    )
    probes = []
    for k in range(4):
        probes.extend([r for r in val if r["label"] == k][:8])
    batch = torch.stack([preprocess(load(r)) for r in probes])
    x = batch[:1].numpy()
    info["warm"] = benchmark(lambda: infer(sess, x))
    info["peak_rss"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rgb = load(probes[0])
    info["preprocess"] = benchmark(lambda: preprocess(rgb))
    batch.numpy().tofile(run / "inputs.bin")
    write(
        run / "probe.json",
        {"sha256": sha(data), "logits": infer(sess, batch.numpy()).tolist()},
    )
    delta, calls = 0.0, 0
    reference = deepcopy(net).double()
    checked = []
    outputs = []
    for group in (val, cal):
        scores = []
        for i in range(0, len(group), 16):
            t = torch.stack([preprocess(load(r)) for r in group[i : i + 16]])
            with torch.no_grad():
                original = net(t).numpy()
            z = infer(sess, t.numpy())
            # Adjudicate float32 kernel discrepancies using the same weights
            # in float64. Keep the original tolerance and require exact argmax.
            bad = ~np.isclose(z, original, atol=2e-4, rtol=1e-4)
            for j in np.where(bad.any(1))[0]:
                with torch.no_grad():
                    ref = reference(t[j : j + 1].double()).numpy()[0]
                np.testing.assert_allclose(z[j], ref, atol=2e-4, rtol=1e-4)
                np.testing.assert_equal(z[j].argmax(), ref.argmax())
                checked.append(
                    {
                        "path": group[i + j]["path"],
                        "pytorch32": original[j].tolist(),
                        "pytorch64": ref.tolist(),
                        "onnx": z[j].tolist(),
                    }
                )
            delta = max(delta, float(np.max(np.abs(z - original))))
            calls += int(np.sum(z.argmax(1) == original.argmax(1)))
            scores.append(z)
        outputs.append(np.concatenate(scores))
    if calls != len(val) + len(cal):
        raise ValueError("ONNX argmax disagreement")
    temp, cutoff = calibrate(cal, outputs[1])
    info.update(
        matched=calls,
        float64_checks=checked,
        max_logit_delta=delta,
        temperature=temp,
        threshold=cutoff,
        calibration_raw=report(cal, outputs[1]),
        calibration_scaled=report(cal, outputs[1] / temp),
    )
    if arm:
        info["arm"] = arm
        info["footprint_m"] = state["config"]["footprint_m"]
        np.save(run / "calibration.npy", outputs[1])
        np.save(run / "validation.npy", outputs[0])
    write(run / "selection.json", info)
    print(selected, info["sha256"], calls, delta, temp, cutoff)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--v3", action="store_true")
    if parser.parse_args().v3:
        from training.sites_v3 import MODELS, REPORT

        winner = json.loads((REPORT / "experiments.json").read_bytes())["winner"]
        export(MODELS / winner, winner)
    else:
        export()
