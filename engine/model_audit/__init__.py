from __future__ import annotations

from engine.model_audit.auditor import ModelAuditConfig, ModelAuditor
from engine.model_audit.calibration import (
    compute_calibration_metrics,
    fit_temperature,
    softmax_logits,
)
from engine.model_audit.canary import (
    apply_preprocess,
    capture_canary_baseline,
    generate_canary_batch,
    run_canary_check,
)
from engine.model_audit.identity import (
    compute_preprocess_digest,
    diff_model_identities,
    inspect_onnx_model,
)
from engine.model_audit.models import (
    CalibrationReport,
    CanaryBaseline,
    CanaryReport,
    ModelAuditReport,
    ModelDiffReport,
    ModelIdentityReport,
    PerturbationConditionResult,
    PerturbationReport,
    PreprocessSpec,
    PatchSensitivityProbe,
    TensorSpec,
)
from engine.model_audit.perturbations import compute_jsd, run_perturbation_suite
from engine.model_audit.sensitivity import run_patch_sensitivity_probe

__all__ = [
    "CalibrationReport",
    "CanaryBaseline",
    "CanaryReport",
    "ModelAuditConfig",
    "ModelAuditReport",
    "ModelAuditor",
    "ModelDiffReport",
    "ModelIdentityReport",
    "PerturbationConditionResult",
    "PerturbationReport",
    "PreprocessSpec",
    "PatchSensitivityProbe",
    "TensorSpec",
    "apply_preprocess",
    "capture_canary_baseline",
    "compute_calibration_metrics",
    "compute_jsd",
    "compute_preprocess_digest",
    "diff_model_identities",
    "fit_temperature",
    "generate_canary_batch",
    "inspect_onnx_model",
    "run_canary_check",
    "run_perturbation_suite",
    "run_patch_sensitivity_probe",
    "softmax_logits",
]
