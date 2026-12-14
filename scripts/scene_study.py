"""Frozen-model study. Run from the checkout root with python -m scripts.scene_study."""
import argparse
import hashlib
import io
import json
import platform
from pathlib import Path
from time import perf_counter_ns

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from cli.evaluation_manifest import Manifest, original_path
from cli.holdout import FrozenClassifier, run_holdout
from cli.scene_metrics import cluster_interval, summarize
from engine.model_audit.calibration import softmax_logits
from engine.model_audit.canary import apply_preprocess

DOCS = Path("docs/evaluation")
NAIP = Path("dist/evaluation/naip-ap19-v1")
ROOTS = {"naip-ap19": NAIP/"prepared", "floodnet-challenge": Path("dist/floodnet-v1")}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def session_for(data, digest):
    if sha(data) != digest:
        raise ValueError("Unexpected classifier digest")
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    return ort.InferenceSession(data, sess_options=options, providers=["CPUExecutionProvider"])


def transform(im, name):
    if name in ("jpeg75", "png"):
        buf = io.BytesIO()
        im.save(buf, "JPEG" if name == "jpeg75" else "PNG", quality=75)
        return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    w, h = im.size
    operations = {
        "bilinear": lambda: im,
        "resize_half": lambda: im.resize((w//2, h//2), Image.Resampling.BILINEAR).resize(
            (w, h), Image.Resampling.BILINEAR),
        "brightness_1.15": lambda: ImageEnhance.Brightness(im).enhance(1.15),
        "contrast_0.85": lambda: ImageEnhance.Contrast(im).enhance(.85),
        "rotate90": lambda: im.transpose(Image.Transpose.ROTATE_90),
        "center_80": lambda: im.crop((round(.1*w), round(.1*h), round(.9*w), round(.9*h))),
        "blur_1": lambda: im.filter(ImageFilter.GaussianBlur(1)),
    }
    return operations[name]()


def tensor(im, spec, direct=False):
    rgb = np.asarray(im)
    if not direct:
        rgb = cv2.resize(rgb, (spec.target_width, spec.target_height), interpolation=cv2.INTER_AREA)
    return apply_preprocess(rgb, spec)


def duration(fn, runs=100):
    elapsed = []
    for _ in range(runs):
        start = perf_counter_ns()
        fn()
        elapsed.append((perf_counter_ns()-start)/1e6)
    return dict(median_ms=float(np.median(elapsed)), p95_ms=float(np.percentile(elapsed, 95)), runs=runs)


def bench(data, config, image):
    spec = config.preprocess
    feed = {spec.input_name: tensor(image, spec)}
    start = perf_counter_ns()
    sess = session_for(data, config.model_sha256)
    init_ms = (perf_counter_ns()-start)/1e6
    first = sess.run(None, feed)[0]
    duration(lambda: np.testing.assert_array_equal(sess.run(None, feed)[0], first), 5)
    # Time only inference, without assertions or preprocessing.
    warm = duration(lambda: sess.run(None, feed), 200)
    batch = np.repeat(feed[spec.input_name], 32, axis=0)
    np.testing.assert_allclose(sess.run(None, {spec.input_name:batch})[0], np.repeat(first, 32, axis=0),
                               rtol=1e-5, atol=1e-5)
    return dict(bytes=len(data), input_pixels=image.size, init_ms=init_ms,
                preprocess=duration(lambda: tensor(image, spec)), warm=warm,
                batch32=duration(lambda: sess.run(None, {spec.input_name:batch})),
                environment=[platform.system(), platform.machine(), ort.__version__])


def study(name, approval, protocol, model_path, benchmark=False, out=None):
    root = ROOTS[name]
    args = argparse.Namespace(fixture=None, corpus=None, image_root=root, policy=None,
        holdout_manifest=DOCS/f"{name}.v1.manifest.json", development_root=Path("assets/demo_uav"),
        development_manifest=DOCS/"shipped-demo.development.manifest.json",
        frozen_config=DOCS/"naip-ap19.v1.frozen.json", model=model_path, check_holdout=True)
    checked = run_holdout(args)
    if checked["approval_sha256"] != approval:
        raise ValueError("Cohort approval mismatch")
    raw = args.holdout_manifest.read_bytes()
    cfg = args.frozen_config.read_bytes()
    if sha(raw) != checked["holdout_manifest_sha256"] or sha(cfg) != checked["frozen_config_sha256"]:
        raise ValueError("Study inputs changed after review")
    config = FrozenClassifier.model_validate_json(cfg)
    data = model_path.read_bytes()
    entries = sorted(Manifest.model_validate_json(raw).samples, key=lambda row: row.path)
    sess = session_for(data, config.model_sha256)
    images = []
    for entry in entries:
        payload = original_path(root, entry).read_bytes()
        if sha(payload) != entry.sha256:
            raise ValueError(f"Image changed after review: {entry.path}")
        with Image.open(io.BytesIO(payload)) as im:
            images.append(ImageOps.exif_transpose(im).convert("RGB"))
    if benchmark:
        if name == "floodnet-challenge":
            tensors = np.concatenate([tensor(im, config.preprocess) for im in images])
            tensors.astype("<f4").tofile(out/"inputs.bin")
        return bench(data, config, images[0])

    def predict(variant=None):
        inputs = [tensor(transform(im, variant) if variant else im, config.preprocess, variant=="bilinear")
                  for im in images]
        result, = sess.run(None, {config.preprocess.input_name:np.concatenate(inputs)})
        if result.shape != (len(entries), 4) or not np.isfinite(result).all():
            raise ValueError("Invalid classifier output")
        return result

    y = np.array([config.classes.index(r.label) for r in entries])
    z = predict()
    pred = z.argmax(1)
    prob = softmax_logits(z)
    stats = summarize(y, z)
    changes = {}
    for variant in protocol["sensitivity"]:
        other = predict(variant)
        calls = other.argmax(1)
        changes[variant] = dict(accuracy=float((calls == y).mean()),
            accuracy_delta=float((calls == y).mean()-stats["accuracy"]),
            agreement=float((pred == calls).mean()),
            confidence_delta=float((softmax_logits(other).max(1)-prob.max(1)).mean()),
            flip_rate_by_class=[float((pred[y==k] != calls[y==k]).mean()) for k in range(4)])
    def interval(groups):
        return cluster_interval(pred == y, groups, protocol["seed"], protocol["replicates"])

    # 30 fit views per class. Resolve the four-way prior tie by registered order.
    return dict(dataset=checked["dataset"], approval_sha256=approval, sha256=config.model_sha256,
        classes=config.classes, protocol=protocol["protocol"], runtime=dict(ort=ort.__version__, cv=cv2.__version__),
        scores=stats, transformations=changes, geographic_bootstrap=interval([r.group for r in entries]),
        parent_bootstrap=interval([r.parent or r.group for r in entries]),
        baselines=dict(training_majority_first_accuracy=float((y==0).mean()),
                       uniform_expected_accuracy=.25, uniform_log_loss=float(np.log(4)), uniform_brier=.75),
        predictions=[dict(path=row.path, truth=int(y[i]), prediction=int(pred[i]),
                          confidence=float(prob[i].max()), logits=z[i].tolist()) for i,row in enumerate(entries)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=NAIP/"frozen.onnx")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--cohort", choices=ROOTS)
    parser.add_argument("--out", type=Path, default=Path("dist/scene-study"))
    args = parser.parse_args()
    protocol = json.loads((DOCS/"scene-study.v1.json").read_bytes())
    args.out.mkdir(exist_ok=True, parents=True)
    for name, approval in protocol["cohorts"].items():
        if args.cohort and name != args.cohort:
            continue
        report = study(name, approval, protocol, args.model, args.benchmark, args.out)
        suffix = "timing" if args.benchmark else "scores"
        (args.out/f"{name}.{suffix}.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
        print(name, report if args.benchmark else report["scores"]["confusion"])


if __name__ == "__main__":
    main()
