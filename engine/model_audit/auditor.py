from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import onnxruntime as ort
from pydantic import BaseModel, ConfigDict, Field

from engine.model_audit.calibration import compute_calibration_metrics, softmax_logits
from engine.model_audit.canary import (
    apply_preprocess,
    generate_canary_batch,
    run_canary_check,
)
from engine.model_audit.identity import diff_model_identities, inspect_onnx_model
from engine.model_audit.models import (
    CalibrationReport,
    CanaryReport,
    ModelAuditReport,
    ModelDiffReport,
    ModelIdentityReport,
    PerturbationReport,
    PreprocessSpec,
    PatchSensitivityProbe,
)
from engine.model_audit.perturbations import run_perturbation_suite
from engine.model_audit.sensitivity import run_patch_sensitivity_probe


class ModelAuditConfig(BaseModel):
    """Configurable thresholds for Milestone 4 ONNX model auditing."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    canary_tolerance: float = Field(default=1e-4, ge=0.0)
    calibration_bins: int = Field(default=10, ge=2)
    ece_warn_threshold: float = Field(default=0.10, ge=0.0, le=1.0)
    stability_warn_threshold: float = Field(default=0.70, ge=0.0, le=1.0)
    patch_size: int = Field(default=10, ge=2)
    random_seed: int = 42


def _make_ort_session(onnx_path: Path) -> ort.InferenceSession:
    available = set(ort.get_available_providers())
    providers = [
        p for p in ("CoreMLExecutionProvider", "CPUExecutionProvider") if p in available
    ] or ["CPUExecutionProvider"]
    try:
        return ort.InferenceSession(str(onnx_path), providers=providers)
    except Exception:
        return ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])


def _raw_to_probs(raw_outputs: np.ndarray) -> np.ndarray:
    arr = np.asarray(raw_outputs, dtype=np.float64)
    if arr.ndim not in (2, 4) or arr.shape[1] < 2:
        raise ValueError(f"Expected model output shape (N, C>=2[, H, W]), got {arr.shape}")
    if np.all(arr >= 0.0) and np.allclose(np.sum(arr, axis=1), 1.0, atol=1e-3):
        return arr / np.maximum(np.sum(arr, axis=1, keepdims=True), 1e-12)
    return softmax_logits(arr, temperature=1.0)


class ModelAuditor:
    """High-level Milestone 4 orchestrator for ONNX model verification and stress-testing."""

    def __init__(self, config: ModelAuditConfig | None = None) -> None:
        self._config = config or ModelAuditConfig()

    @property
    def config(self) -> ModelAuditConfig:
        return self._config

    def audit(
        self,
        onnx_path: Path,
        *,
        preprocess: PreprocessSpec | None = None,
        baseline_identity: ModelIdentityReport | None = None,
        canary_images_rgb: np.ndarray | None = None,
        expected_canary_outputs: np.ndarray | None = None,
        eval_images_rgb: np.ndarray | None = None,
        eval_labels: np.ndarray | None = None,
        eval_logits: np.ndarray | None = None,
        eval_probs: np.ndarray | None = None,
        calibration_temperature: float | None = None,
        predict_probs_fn: Callable[[np.ndarray], np.ndarray] | None = None,
        extract_features_fn: Callable[[np.ndarray], np.ndarray] | None = None,
        run_perturbations: bool = True,
        run_sensitivity: bool = True,
    ) -> ModelAuditReport:
        """Execute ONNX identity, diff, canary, calibration, perturbation, and patch-sensitivity diagnostics."""
        path = Path(onnx_path)
        identity = inspect_onnx_model(path, preprocess=preprocess)
        flags: list[str] = []

        diff_report: ModelDiffReport | None = None
        if baseline_identity is not None:
            diff_report = diff_model_identities(baseline_identity, identity)
            if diff_report.weights_changed:
                flags.append("MODEL_WEIGHTS_MUTATED")
            if diff_report.graph_ast_changed:
                flags.append("MODEL_GRAPH_AST_CHANGED")
            if diff_report.preprocess_changed:
                flags.append("PREPROCESS_SPEC_DRIFT")

        session: ort.InferenceSession | None = None
        if preprocess is not None and (
            canary_images_rgb is not None
            or expected_canary_outputs is not None
            or (predict_probs_fn is None and eval_images_rgb is not None)
        ):
            session = _make_ort_session(path)

        canary_report: CanaryReport | None = None
        if preprocess is not None and session is not None and (
            canary_images_rgb is not None or expected_canary_outputs is not None
        ):
            canary_imgs = (
                canary_images_rgb
                if canary_images_rgb is not None
                else generate_canary_batch(
                    count=8,
                    height=preprocess.target_height,
                    width=preprocess.target_width,
                    seed=self._config.random_seed,
                )
            )
            canary_report = run_canary_check(
                session,
                preprocess,
                canary_imgs,
                expected_outputs=expected_canary_outputs,
                tolerance=self._config.canary_tolerance,
            )
            if not canary_report.passed:
                flags.append("CANARY_DIVERGENCE")

        resolved_predict_fn = predict_probs_fn
        if resolved_predict_fn is None and session is not None and preprocess is not None:
            input_name = preprocess.input_name

            def _ort_predict_probs(batch_rgb: np.ndarray) -> np.ndarray:
                tensor = apply_preprocess(batch_rgb, preprocess)
                out = session.run(None, {input_name: tensor})[0]
                return _raw_to_probs(out)

            resolved_predict_fn = _ort_predict_probs

        # Calibration audit
        calibration_report: CalibrationReport | None = None
        if eval_labels is not None:
            if eval_probs is not None:
                probs_for_cal = np.asarray(eval_probs, dtype=np.float64)
                logits_for_cal = eval_logits
            elif eval_logits is not None:
                logits_for_cal = np.asarray(eval_logits, dtype=np.float64)
                probs_for_cal = softmax_logits(logits_for_cal, temperature=1.0)
            elif eval_images_rgb is not None and session is not None and preprocess is not None:
                tensor = apply_preprocess(eval_images_rgb, preprocess)
                raw_out = np.asarray(session.run(None, {preprocess.input_name: tensor})[0], dtype=np.float64)
                if raw_out.ndim == 2:
                    already_probs = np.all(raw_out >= 0.0) and np.allclose(
                        np.sum(raw_out, axis=1), 1.0, atol=1e-3
                    )
                    logits_for_cal = None if already_probs else raw_out
                    probs_for_cal = _raw_to_probs(raw_out)
                else:
                    logits_for_cal = None
                    probs_for_cal = _raw_to_probs(raw_out)
            elif eval_images_rgb is not None and resolved_predict_fn is not None:
                probs_for_cal = np.asarray(resolved_predict_fn(eval_images_rgb), dtype=np.float64)
                logits_for_cal = eval_logits
            else:
                raise ValueError(
                    "eval_labels provided without eval_probs, eval_logits, or eval_images_rgb + predictor"
                )

            if probs_for_cal.ndim == 2:
                calibration_report = compute_calibration_metrics(
                    probs_for_cal,
                    eval_labels,
                    logits=logits_for_cal,
                    n_bins=self._config.calibration_bins,
                    temperature=calibration_temperature,
                )
                if calibration_report.ece > self._config.ece_warn_threshold:
                    flags.append("POOR_CALIBRATION_HIGH_ECE")

        # Perturbation stress suite
        perturbation_report: PerturbationReport | None = None
        if run_perturbations and eval_images_rgb is not None and resolved_predict_fn is not None:
            perturbation_report = run_perturbation_suite(
                resolved_predict_fn,
                eval_images_rgb,
                seed=self._config.random_seed,
            )
            if (
                perturbation_report.overall_stability_score
                < self._config.stability_warn_threshold
            ):
                flags.append("PERTURBATION_INSTABILITY")

        # Sensitivity & spectral patch-sensitivity probe
        sensitivity_report: PatchSensitivityProbe | None = None
        if run_sensitivity and eval_images_rgb is not None and resolved_predict_fn is not None:
            sensitivity_report = run_patch_sensitivity_probe(
                resolved_predict_fn,
                extract_features_fn,
                eval_images_rgb,
                patch_size=self._config.patch_size,
                seed=self._config.random_seed,
            )
            if (
                sensitivity_report.patch_max_flip_rate >= 0.35
                and sensitivity_report.target_hijack_concentration >= 0.75
            ):
                flags.append("PATCH_HIJACK_SENSITIVITY")
            if (
                sensitivity_report.spectral_signature_max_score >= 4.0
                or sensitivity_report.activation_bimodality_score >= 0.88
                or len(sensitivity_report.anomalous_sample_indices) > 0
            ):
                flags.append("SPECTRAL_REPRESENTATION_OUTLIERS")

        # Compute deterministic model reliability score in [0, 1] from measured signals.
        components: list[float] = []
        if diff_report is not None:
            drift_pen = 0.0
            if diff_report.weights_changed:
                drift_pen += 0.5
            if diff_report.graph_ast_changed:
                drift_pen += 0.5
            if diff_report.preprocess_changed:
                drift_pen += 0.3
            components.append(max(0.0, 1.0 - drift_pen))

        if canary_report is not None:
            canary_score = (
                1.0
                if canary_report.passed
                else max(0.0, min(1.0, canary_report.top1_agreement_rate * max(0.0, canary_report.cosine_similarity_min)))
            )
            components.append(canary_score)

        if calibration_report is not None:
            components.append(float(np.clip(1.0 - calibration_report.ece, 0.0, 1.0)))

        if perturbation_report is not None:
            components.append(perturbation_report.overall_stability_score)

        if sensitivity_report is not None:
            sens_score = 1.0 - (
                0.5 * sensitivity_report.patch_max_flip_rate * sensitivity_report.target_hijack_concentration
                + (0.4 if sensitivity_report.flagged_suspicious else 0.0)
            )
            components.append(float(np.clip(sens_score, 0.0, 1.0)))

        reliability = float(np.mean(components)) if components else 1.0

        return ModelAuditReport(
            identity=identity,
            diff_vs_baseline=diff_report,
            canary=canary_report,
            calibration=calibration_report,
            perturbation=perturbation_report,
            sensitivity=sensitivity_report,
            model_reliability_score=round(float(np.clip(reliability, 0.0, 1.0)), 6),
            flags=flags,
        )
