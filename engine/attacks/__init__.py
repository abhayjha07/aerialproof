from __future__ import annotations

from engine.attacks.benchmark import run_adversarial_benchmark
from engine.attacks.injectors import (
    encode_jpeg_bytes,
    inject_label_flip_attack,
    inject_near_dup_flood_attack,
    inject_ood_samples,
    inject_post_hoc_report_tamper_attack,
    inject_silent_model_swap_attack,
    inject_splice_attack,
    inject_telemetry_spoof_attack,
    inject_trailing_bytes_attack,
)
from engine.attacks.models import (
    AttackName,
    AttackScenarioResult,
    BenchmarkReport,
    MissionRunArtifact,
    MissionSampleArtifact,
    SampleVisualMaps,
    StageLatencyMetrics,
)
from engine.attacks.pipeline import (
    MISSION_CLASSES,
    MissionRunner,
    build_calibrated_floodnet_onnx,
    build_real_aerial_floodnet_onnx,
    train_real_aerial_floodnet_onnx,
)

__all__ = [
    "AttackName",
    "AttackScenarioResult",
    "BenchmarkReport",
    "MISSION_CLASSES",
    "MissionRunArtifact",
    "MissionRunner",
    "MissionSampleArtifact",
    "SampleVisualMaps",
    "StageLatencyMetrics",
    "build_calibrated_floodnet_onnx",
    "build_real_aerial_floodnet_onnx",
    "encode_jpeg_bytes",
    "inject_label_flip_attack",
    "inject_near_dup_flood_attack",
    "inject_ood_samples",
    "inject_post_hoc_report_tamper_attack",
    "inject_silent_model_swap_attack",
    "inject_splice_attack",
    "inject_telemetry_spoof_attack",
    "inject_trailing_bytes_attack",
    "train_real_aerial_floodnet_onnx",
    "run_adversarial_benchmark",
]
