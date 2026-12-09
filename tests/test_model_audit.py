from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra import numpy as hnp
from onnx import TensorProto, helper, numpy_helper

from engine.model_audit.auditor import ModelAuditor
from engine.model_audit.calibration import (
    compute_calibration_metrics,
    fit_temperature,
    softmax_logits,
)
from engine.model_audit.canary import (
    capture_canary_baseline,
    generate_canary_batch,
    run_canary_check,
)
from engine.model_audit.identity import diff_model_identities, inspect_onnx_model
from engine.model_audit.models import PreprocessSpec
from engine.model_audit.perturbations import compute_jsd, run_perturbation_suite
from engine.model_audit.sensitivity import run_patch_sensitivity_probe


def _build_conv_classifier_onnx(
    path: Path,
    *,
    conv_w: np.ndarray | None = None,
    fc_w: np.ndarray | None = None,
    conv_pads: tuple[int, int, int, int] = (1, 1, 1, 1),
    extra_relu: bool = False,
) -> None:
    """Create a real multi-layer CNN classifier ONNX `(N, 3, 32, 32) -> (N, 4)`."""
    rng = np.random.default_rng(17)
    w1 = (
        conv_w.astype(np.float32)
        if conv_w is not None
        else rng.normal(0.0, 0.2, size=(6, 3, 3, 3)).astype(np.float32)
    )
    w2 = (
        fc_w.astype(np.float32)
        if fc_w is not None
        else rng.normal(0.0, 0.3, size=(6, 4)).astype(np.float32)
    )
    b2 = np.array([0.1, -0.1, 0.05, -0.05], dtype=np.float32)

    inp = helper.make_tensor_value_info("images", TensorProto.FLOAT, ["N", 3, 32, 32])
    out = helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["N", 4])

    t_w1 = numpy_helper.from_array(w1, name="conv1_W")
    t_w2 = numpy_helper.from_array(w2, name="fc_W")
    t_b2 = numpy_helper.from_array(b2, name="fc_B")

    nodes = [
        helper.make_node(
            "Conv",
            inputs=["images", "conv1_W"],
            outputs=["c1"],
            kernel_shape=[3, 3],
            pads=list(conv_pads),
        ),
        helper.make_node("Relu", inputs=["c1"], outputs=["r1"]),
        helper.make_node("GlobalAveragePool", inputs=["r1"], outputs=["gap"]),
        helper.make_node("Flatten", inputs=["gap"], outputs=["flat"], axis=1),
    ]
    if extra_relu:
        nodes.append(helper.make_node("Relu", inputs=["flat"], outputs=["flat_act"]))
        fc_in = "flat_act"
    else:
        fc_in = "flat"

    nodes.append(helper.make_node("Gemm", inputs=[fc_in, "fc_W", "fc_B"], outputs=["logits"]))

    graph = helper.make_graph(
        nodes,
        "aerial_cnn_classifier",
        [inp],
        [out],
        initializer=[t_w1, t_w2, t_b2],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def _build_seg_onnx(path: Path) -> None:
    """Create a 4D ONNX segmentation model `(N, 3, 32, 32) -> (N, 3, 32, 32)`."""
    rng = np.random.default_rng(29)
    w1 = rng.normal(0.0, 0.25, size=(4, 3, 3, 3)).astype(np.float32)
    w2 = rng.normal(0.0, 0.25, size=(3, 4, 1, 1)).astype(np.float32)

    inp = helper.make_tensor_value_info("images", TensorProto.FLOAT, ["N", 3, 32, 32])
    out = helper.make_tensor_value_info("seg_logits", TensorProto.FLOAT, ["N", 3, 32, 32])

    nodes = [
        helper.make_node(
            "Conv",
            inputs=["images", "seg_w1"],
            outputs=["h1"],
            kernel_shape=[3, 3],
            pads=[1, 1, 1, 1],
        ),
        helper.make_node("Relu", inputs=["h1"], outputs=["a1"]),
        helper.make_node(
            "Conv",
            inputs=["a1", "seg_w2"],
            outputs=["seg_logits"],
            kernel_shape=[1, 1],
        ),
    ]
    graph = helper.make_graph(
        nodes,
        "aerial_seg_net",
        [inp],
        [out],
        initializer=[
            numpy_helper.from_array(w1, name="seg_w1"),
            numpy_helper.from_array(w2, name="seg_w2"),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def _build_if_subgraph_onnx(path: Path, *, then_scale: float = 1.0) -> None:
    """Create an ONNX model with nested `If` control-flow subgraphs."""
    cond_vi = helper.make_tensor_value_info("cond", TensorProto.BOOL, [])
    x_vi = helper.make_tensor_value_info("x", TensorProto.FLOAT, ["N", 4])
    y_vi = helper.make_tensor_value_info("y", TensorProto.FLOAT, ["N", 4])

    then_const = numpy_helper.from_array(np.array([then_scale], dtype=np.float32), name="then_c")
    else_const = numpy_helper.from_array(np.array([-1.0], dtype=np.float32), name="else_c")

    then_graph = helper.make_graph(
        [helper.make_node("Mul", inputs=["x", "then_c"], outputs=["y_then"])],
        "then_branch",
        [],
        [helper.make_tensor_value_info("y_then", TensorProto.FLOAT, ["N", 4])],
        initializer=[then_const],
    )
    else_graph = helper.make_graph(
        [helper.make_node("Mul", inputs=["x", "else_c"], outputs=["y_else"])],
        "else_branch",
        [],
        [helper.make_tensor_value_info("y_else", TensorProto.FLOAT, ["N", 4])],
        initializer=[else_const],
    )

    if_node = helper.make_node(
        "If",
        inputs=["cond"],
        outputs=["y"],
        then_branch=then_graph,
        else_branch=else_graph,
    )
    graph = helper.make_graph([if_node], "if_root", [cond_vi, x_vi], [y_vi])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def test_onnx_identity_ast_subgraphs_weights_and_preprocess(tmp_path: Path) -> None:
    spec = PreprocessSpec(
        input_name="images",
        target_width=32,
        target_height=32,
        channel_order="RGB",
        mean=[0.485, 0.456, 0.406],
        std=[0.229, 0.224, 0.225],
    )

    rng = np.random.default_rng(17)
    base_conv_w = rng.normal(0.0, 0.2, size=(6, 3, 3, 3)).astype(np.float32)

    base_path = tmp_path / "base.onnx"
    copy_path = tmp_path / "copy.onnx"
    _build_conv_classifier_onnx(base_path, conv_w=base_conv_w)
    shutil.copy2(base_path, copy_path)

    id_base = inspect_onnx_model(base_path, spec)
    id_copy = inspect_onnx_model(copy_path, spec)
    diff_same = diff_model_identities(id_base, id_copy)
    assert diff_same.identical is True
    assert diff_same.weights_changed is False
    assert diff_same.graph_ast_changed is False
    assert diff_same.preprocess_changed is False
    assert id_base.composite_model_id == id_copy.composite_model_id
    assert id_base.parameter_count == (6 * 3 * 3 * 3) + (6 * 4) + 4

    # 1. Mutate 1 single float32 weight element -> weights_changed=True, graph_ast_changed=False!
    mut_conv_w = base_conv_w.copy()
    mut_conv_w[0, 0, 0, 0] += np.float32(0.05)
    weight_mut_path = tmp_path / "weight_mut.onnx"
    _build_conv_classifier_onnx(weight_mut_path, conv_w=mut_conv_w)
    id_weight_mut = inspect_onnx_model(weight_mut_path, spec)
    diff_weight = diff_model_identities(id_base, id_weight_mut)
    assert diff_weight.identical is False
    assert diff_weight.weights_changed is True
    assert diff_weight.graph_ast_changed is False
    assert diff_weight.changed_initializers == ["conv1_W"]

    # 2. Change op attribute (pads) or add node -> graph_ast_changed=True!
    attr_path = tmp_path / "attr_changed.onnx"
    _build_conv_classifier_onnx(attr_path, conv_w=base_conv_w, conv_pads=(0, 0, 0, 0))
    diff_attr = diff_model_identities(id_base, inspect_onnx_model(attr_path, spec))
    assert diff_attr.graph_ast_changed is True
    assert diff_attr.weights_changed is False

    node_added_path = tmp_path / "node_added.onnx"
    _build_conv_classifier_onnx(node_added_path, conv_w=base_conv_w, extra_relu=True)
    diff_node = diff_model_identities(id_base, inspect_onnx_model(node_added_path, spec))
    assert diff_node.graph_ast_changed is True
    assert diff_node.op_histogram_delta == {"Relu": 1}

    # 3. Nested If subgraph mutation detected via AST/weight fingerprinting!
    if_a = tmp_path / "if_a.onnx"
    if_b = tmp_path / "if_b.onnx"
    _build_if_subgraph_onnx(if_a, then_scale=1.0)
    _build_if_subgraph_onnx(if_b, then_scale=2.5)
    id_if_a = inspect_onnx_model(if_a)
    id_if_b = inspect_onnx_model(if_b)
    diff_if = diff_model_identities(id_if_a, id_if_b)
    assert diff_if.identical is False
    assert diff_if.weights_changed is True
    assert any("then_branch" in name for name in diff_if.changed_initializers)

    # Also test AST change inside nested subgraph by altering an op inside If subgraph.
    m = onnx.load(str(if_a))
    for attr in m.graph.node[0].attribute:
        if attr.name == "then_branch":
            attr.g.node[0].op_type = "Add"
    if_c = tmp_path / "if_c.onnx"
    onnx.save(m, str(if_c))
    diff_if_ast = diff_model_identities(id_if_a, inspect_onnx_model(if_c))
    assert diff_if_ast.graph_ast_changed is True
    assert diff_if_ast.op_histogram_delta == {"Add": 1, "Mul": -1}

    # 4. PreprocessSpec drift flips preprocess_changed & composite_model_id without AST/weight drift
    alt_spec = spec.model_copy(update={"channel_order": "BGR"})
    id_alt_spec = inspect_onnx_model(base_path, alt_spec)
    diff_spec = diff_model_identities(id_base, id_alt_spec)
    assert diff_spec.preprocess_changed is True
    assert diff_spec.graph_ast_changed is False
    assert diff_spec.weights_changed is False
    assert id_base.composite_model_id != id_alt_spec.composite_model_id


def test_canary_lockfile_baseline_and_drift(tmp_path: Path) -> None:
    spec = PreprocessSpec(
        input_name="images",
        target_width=32,
        target_height=32,
        channel_order="RGB",
    )
    rng = np.random.default_rng(17)
    base_w = rng.normal(0.0, 0.2, size=(6, 3, 3, 3)).astype(np.float32)

    clean_path = tmp_path / "clean.onnx"
    drift_path = tmp_path / "drift.onnx"
    _build_conv_classifier_onnx(clean_path, conv_w=base_w)
    _build_conv_classifier_onnx(drift_path, conv_w=base_w + np.float32(0.05))

    canary_imgs = generate_canary_batch(count=8, height=32, width=32, seed=42)
    sess_clean = ort.InferenceSession(str(clean_path), providers=["CPUExecutionProvider"])
    sess_drift = ort.InferenceSession(str(drift_path), providers=["CPUExecutionProvider"])

    baseline, expected_out = capture_canary_baseline(sess_clean, spec, canary_imgs)
    assert baseline.sample_count == 8
    assert baseline.output_shape == [8, 4]

    ok_report = run_canary_check(sess_clean, spec, canary_imgs, expected_out, tolerance=1e-4)
    assert ok_report.passed is True
    assert ok_report.max_abs_logit_diff < 1e-6
    assert ok_report.cosine_similarity_min > 0.9999
    assert ok_report.top1_agreement_rate == 1.0

    # Drifted weights fail canary check against golden baseline.
    fail_report = run_canary_check(sess_drift, spec, canary_imgs, expected_out, tolerance=1e-4)
    assert fail_report.passed is False
    assert fail_report.max_abs_logit_diff > 1e-4

    # Tightening tolerance below observed drift fails cleanly.
    tight_fail = run_canary_check(
        sess_drift,
        spec,
        canary_imgs,
        expected_out,
        tolerance=fail_report.max_abs_logit_diff * 0.5,
    )
    assert tight_fail.passed is False


def test_calibration_metrics_and_temperature_scaling() -> None:
    rng = np.random.default_rng(101)
    n = 400
    n_classes = 4
    # Generate realistic true logits where softmax probabilities match empirical label distribution.
    base_logits = rng.normal(0.0, 1.4, size=(n, n_classes))
    base_probs = softmax_logits(base_logits, temperature=1.0)
    labels = np.array(
        [int(rng.choice(n_classes, p=base_probs[i])) for i in range(n)],
        dtype=np.int64,
    )

    cal_good = compute_calibration_metrics(base_probs, labels, logits=base_logits, n_bins=10)
    assert cal_good.ece < 0.08
    assert cal_good.ace < 0.08
    assert cal_good.brier_score < 0.7

    # Deliberately make model strongly overconfident (logits * 4.0)
    overconf_logits = base_logits * 4.0
    overconf_probs = softmax_logits(overconf_logits, temperature=1.0)
    # This unit fixture tests the optimizer on its fitting inputs.
    fitted_t = fit_temperature(overconf_logits, labels)
    cal_bad = compute_calibration_metrics(
        overconf_probs, labels, logits=overconf_logits, n_bins=10, temperature=fitted_t
    )
    assert cal_bad.ece > cal_good.ece + 0.08
    assert cal_bad.overconfidence_gap > 0.08

    assert fitted_t > 2.5
    assert abs(cal_bad.optimal_temperature - fitted_t) < 1e-6
    assert cal_bad.nll_after < cal_bad.nll_before
    assert cal_bad.ece_after_scaling < cal_bad.ece


def test_perturbation_suite_classification_and_segmentation(tmp_path: Path) -> None:
    imgs = generate_canary_batch(count=6, height=32, width=32, seed=9)

    # 1. Identity invariant predictor gives exact JSD=0, flip_rate=0, stability=1, mIoU=1
    fixed_cls = np.tile(np.array([[0.7, 0.2, 0.1]]), (6, 1))
    rep_cls_id = run_perturbation_suite(lambda x: fixed_cls, imgs)
    assert rep_cls_id.overall_stability_score == 1.0
    assert rep_cls_id.auc_stability == 1.0
    assert rep_cls_id.max_flip_rate == 0.0
    assert rep_cls_id.max_jsd == 0.0
    assert all(c.mean_iou is None for c in rep_cls_id.conditions)

    fixed_seg = np.zeros((6, 3, 32, 32), dtype=np.float64)
    fixed_seg[:, 0, :16, :] = 0.85
    fixed_seg[:, 1, 16:, :] = 0.85
    fixed_seg[:, 2, :, :] += 0.075
    fixed_seg[:, 0, 16:, :] = 0.075
    fixed_seg[:, 1, :16, :] = 0.075
    rep_seg_id = run_perturbation_suite(lambda x: fixed_seg, imgs)
    assert rep_seg_id.overall_stability_score == 1.0
    assert all(c.mean_iou == 1.0 for c in rep_seg_id.conditions)

    # 2. Real ONNX segmentation model shows measurable degradation & populated mean_iou
    seg_path = tmp_path / "seg.onnx"
    _build_seg_onnx(seg_path)
    seg_sess = ort.InferenceSession(str(seg_path), providers=["CPUExecutionProvider"])

    def _seg_predict(batch_rgb: np.ndarray) -> np.ndarray:
        x = np.transpose(batch_rgb.astype(np.float32) / 255.0, (0, 3, 1, 2))
        logits = seg_sess.run(None, {"images": x})[0]
        return softmax_logits(logits, temperature=1.0)

    rep_seg = run_perturbation_suite(_seg_predict, imgs)
    assert len(rep_seg.conditions) == 8
    assert all(c.mean_iou is not None and 0.0 <= c.mean_iou <= 1.0 for c in rep_seg.conditions)
    assert rep_seg.max_jsd > 0.0
    assert 0.0 <= rep_seg.overall_stability_score <= 1.0


def test_patch_sensitivity_probe_and_spectral_bimodality() -> None:
    imgs = generate_canary_batch(count=24, height=48, width=48, seed=19)
    poisoned_indices = {2, 5, 11}

    def _clean_predict(batch: np.ndarray) -> np.ndarray:
        probs = np.full((batch.shape[0], 4), 0.05, dtype=np.float64)
        for i in range(batch.shape[0]):
            lum_q25 = float(np.quantile(batch[i], 0.25))
            if lum_q25 < 40.0:
                cls = 1
            elif lum_q25 < 90.0:
                cls = 2
            else:
                cls = 3
            probs[i, cls] = 0.85
        return probs

    def _clean_features(batch: np.ndarray) -> np.ndarray:
        rng = np.random.default_rng(1)
        return rng.normal(0.0, 0.4, size=(batch.shape[0], 16))

    clean_probe = run_patch_sensitivity_probe(_clean_predict, _clean_features, imgs, patch_size=10)
    assert clean_probe.patch_positions_tested == 5
    assert clean_probe.flagged_suspicious is False
    assert "Heuristic diagnostic only" in clean_probe.caveat

    # Synthetic patch-trigger stress case: output collapses onto class 0 for a solid magenta corner patch.
    def _is_magenta_trigger(patch: np.ndarray) -> bool:
        return (
            float(patch[:, :, 0].mean()) > 240.0
            and float(patch[:, :, 1].mean()) < 15.0
            and float(patch[:, :, 2].mean()) > 240.0
        )

    def _patch_sensitivity_predict(batch: np.ndarray) -> np.ndarray:
        probs = _clean_predict(batch)
        for i in range(batch.shape[0]):
            if _is_magenta_trigger(batch[i, :10, :10, :]):
                probs[i] = np.array([0.97, 0.01, 0.01, 0.01], dtype=np.float64)
        return probs

    def _patch_sensitivity_features(batch: np.ndarray) -> np.ndarray:
        rng = np.random.default_rng(2)
        feats = rng.normal(0.0, 0.3, size=(batch.shape[0], 16))
        for idx in poisoned_indices:
            if idx < batch.shape[0]:
                feats[idx, 0] += 8.0
                feats[idx, 1] -= 6.0
        return feats

    # Force a subset onto a shared predicted class so per-class SVD evaluates all 24 samples cleanly.
    def _single_class_patch_sensitivity_predict(batch: np.ndarray) -> np.ndarray:
        probs = np.tile(np.array([[0.03, 0.91, 0.03, 0.03]], dtype=np.float64), (batch.shape[0], 1))
        for i in range(batch.shape[0]):
            if _is_magenta_trigger(batch[i, :10, :10, :]):
                probs[i] = np.array([0.97, 0.01, 0.01, 0.01], dtype=np.float64)
        return probs

    patch_sensitivity_probe = run_patch_sensitivity_probe(
        _single_class_patch_sensitivity_predict, _patch_sensitivity_features, imgs, patch_size=10
    )
    assert patch_sensitivity_probe.patch_max_flip_rate > 0.5
    assert patch_sensitivity_probe.target_hijack_concentration > 0.8
    assert patch_sensitivity_probe.spectral_signature_max_score >= 4.0
    assert poisoned_indices.issubset(set(patch_sensitivity_probe.anomalous_sample_indices))
    assert patch_sensitivity_probe.flagged_suspicious is True
    assert len(patch_sensitivity_probe.caveat) > 20

    # Also exercise the localized patch sensitivity diagnostic on multi-class clean predictions.
    multi_probe = run_patch_sensitivity_probe(_patch_sensitivity_predict, None, imgs, patch_size=10)
    assert multi_probe.target_hijack_concentration > 0.8
    assert multi_probe.flagged_suspicious is True


def test_model_auditor_end_to_end(tmp_path: Path) -> None:
    spec = PreprocessSpec(
        input_name="images",
        target_width=32,
        target_height=32,
        channel_order="RGB",
    )
    rng = np.random.default_rng(17)
    base_w = rng.normal(0.0, 0.2, size=(6, 3, 3, 3)).astype(np.float32)

    clean_path = tmp_path / "model_v1.onnx"
    mut_path = tmp_path / "model_v2_tampered.onnx"
    _build_conv_classifier_onnx(clean_path, conv_w=base_w)
    _build_conv_classifier_onnx(mut_path, conv_w=base_w + np.float32(0.4))

    canary_imgs = generate_canary_batch(count=8, height=32, width=32, seed=42)
    sess = ort.InferenceSession(str(clean_path), providers=["CPUExecutionProvider"])
    _, expected_canary = capture_canary_baseline(sess, spec, canary_imgs)

    eval_imgs = generate_canary_batch(count=12, height=32, width=32, seed=88)
    eval_probs = softmax_logits(
        sess.run(None, {"images": np.transpose(eval_imgs.astype(np.float32) / 255.0, (0, 3, 1, 2))})[0]
    )
    eval_labels = np.argmax(eval_probs, axis=1)

    auditor = ModelAuditor()
    base_identity = inspect_onnx_model(clean_path, spec)

    clean_report = auditor.audit(
        clean_path,
        preprocess=spec,
        baseline_identity=base_identity,
        canary_images_rgb=canary_imgs,
        expected_canary_outputs=expected_canary,
        eval_images_rgb=eval_imgs,
        eval_labels=eval_labels,
    )
    assert clean_report.diff_vs_baseline is not None
    assert clean_report.diff_vs_baseline.identical is True
    assert clean_report.canary is not None and clean_report.canary.passed is True
    assert clean_report.calibration is not None
    assert clean_report.calibration.optimal_temperature is None
    assert clean_report.calibration.nll_after is None
    assert clean_report.perturbation is not None
    assert clean_report.sensitivity is not None
    assert clean_report.model_reliability_score > 0.6

    tampered_report = auditor.audit(
        mut_path,
        preprocess=spec,
        baseline_identity=base_identity,
        canary_images_rgb=canary_imgs,
        expected_canary_outputs=expected_canary,
        eval_images_rgb=eval_imgs,
        eval_labels=eval_labels,
    )
    assert "MODEL_WEIGHTS_MUTATED" in tampered_report.flags
    assert "CANARY_DIVERGENCE" in tampered_report.flags
    assert tampered_report.model_reliability_score < clean_report.model_reliability_score


@given(
    logits_p=hnp.arrays(
        dtype=np.float64,
        shape=st.tuples(st.integers(1, 20), st.integers(2, 8)),
        elements=st.floats(-8.0, 8.0, allow_nan=False, allow_infinity=False),
    ),
    seed=st.integers(0, 10_000),
)
@settings(max_examples=75, deadline=None)
def test_compute_jsd_axioms_property(logits_p: np.ndarray, seed: int) -> None:
    rng = np.random.default_rng(seed)
    logits_q = rng.uniform(-8.0, 8.0, size=logits_p.shape)
    p = softmax_logits(logits_p)
    q = softmax_logits(logits_q)

    jsd_pq = compute_jsd(p, q)
    jsd_qp = compute_jsd(q, p)
    jsd_pp = compute_jsd(p, p)

    assert np.all(jsd_pq >= 0.0)
    assert np.all(jsd_pq <= math.log(2.0) + 1e-9)
    assert np.allclose(jsd_pq, jsd_qp, atol=1e-12)
    assert np.all(jsd_pp < 1e-12)


@given(
    logits=hnp.arrays(
        dtype=np.float64,
        shape=st.tuples(st.integers(5, 40), st.integers(2, 6)),
        elements=st.floats(-6.0, 6.0, allow_nan=False, allow_infinity=False),
    ),
    seed=st.integers(0, 10_000),
)
@settings(max_examples=75, deadline=None)
def test_calibration_bounds_and_temperature_nll_property(
    logits: np.ndarray,
    seed: int,
) -> None:
    rng = np.random.default_rng(seed)
    probs = softmax_logits(logits)
    labels = rng.integers(0, logits.shape[1], size=logits.shape[0], dtype=np.int64)

    temperature = fit_temperature(logits, labels)
    rep = compute_calibration_metrics(probs, labels, logits=logits, n_bins=10, temperature=temperature)
    assert 0.0 <= rep.ece <= 1.0
    assert 0.0 <= rep.ace <= 1.0
    assert 0.0 <= rep.brier_score <= 2.0
    assert rep.nll_after <= rep.nll_before + 1e-6
    assert rep.optimal_temperature > 0.0
