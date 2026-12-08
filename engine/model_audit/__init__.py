from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "ModelAuditConfig": "auditor", "ModelAuditor": "auditor",
    "compute_calibration_metrics": "calibration", "fit_temperature": "calibration", "softmax_logits": "calibration",
    "apply_preprocess": "canary", "capture_canary_baseline": "canary", "generate_canary_batch": "canary", "run_canary_check": "canary",
    "compute_preprocess_digest": "identity", "diff_model_identities": "identity", "inspect_onnx_model": "identity",
    "CalibrationReport": "models", "CanaryBaseline": "models", "CanaryReport": "models", "ModelAuditReport": "models",
    "ModelDiffReport": "models", "ModelIdentityReport": "models", "PerturbationConditionResult": "models",
    "PerturbationReport": "models", "PreprocessSpec": "models", "PatchSensitivityProbe": "models", "TensorSpec": "models",
    "compute_jsd": "perturbations", "run_perturbation_suite": "perturbations", "run_patch_sensitivity_probe": "sensitivity",
}
__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    module_name = _EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(f"{__name__}.{module_name}"), name)
