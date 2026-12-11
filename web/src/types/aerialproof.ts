export type TamperType =
  | 'flip_raw_byte'
  | 'mutate_confidence'
  | 'swap_model_hash'
  | 'alter_timestamp';

export type AuditDecision =
  | 'VERIFIED_FOR_REVIEW'
  | 'MANUAL_REVIEW_REQUIRED'
  | 'INSUFFICIENT_EVIDENCE';

export type AxisName =
  | 'data_integrity'
  | 'metadata_quality'
  | 'image_quality'
  | 'model_reliability'
  | 'provenance';

export type AxisStatus = 'PASS' | 'REVIEW' | 'FAIL';

export type FlagSeverity = 'INFO' | 'WARNING' | 'CRITICAL';

export interface ForensicFlag {
  code: string;
  severity: FlagSeverity;
  layer: 'container' | 'spatial' | 'quality' | 'perceptual' | 'kinematics';
  message: string;
  metrics: Record<string, number | string | boolean>;
}

export interface DroneTelemetryFrame {
  frame_id: string;
  uav_id: string;
  contributor_id: string;
  timestamp_utc: string;
  lat: number;
  lon: number;
  alt_m: number;
  gimbal_pitch_deg: number;
  gimbal_yaw_deg: number;
  gimbal_roll_deg: number;
  iso: number;
  shutter_s: number;
  exif_xmp: Record<string, unknown> | null;
}

export interface QuantizationTableInfo {
  table_id: number;
  precision_bits: number;
  values: number[];
  estimated_quality: number;
  matches_standard_ijg: boolean;
  max_abs_diff_from_standard: number;
}

export interface ContainerAnalysisResult {
  decode_ok: boolean;
  format_detected: string | null;
  width: number | null;
  height: number | null;
  channels: number | null;
  byte_size: number;
  is_jpeg: boolean;
  truncated: boolean;
  jpeg_markers_found: string[];
  eoi_offset: number | null;
  trailing_bytes_count: number;
  dqt_tables: QuantizationTableInfo[];
  dqt_anomaly: boolean;
  aspect_ratio: number | null;
  metadata_dimension_mismatch: boolean;
  flags: ForensicFlag[];
}

export interface ELAResult {
  quality: number;
  grid_size: number;
  mean_error: number;
  max_error: number;
  cell_means: number[][];
  cell_maxes: number[][];
  ela_block_max_to_median_ratio: number;
  ela_cell_mean_max_to_median_ratio: number;
}

export interface SRMNoiseResult {
  block_size: number;
  global_noise_std: number;
  block_noise_stds: number[];
  min_block_noise_std: number;
  max_block_noise_std: number;
  median_block_noise_std: number;
  noise_inconsistency_ratio: number;
  residual_excess_kurtosis: number;
}

export interface SpatialTamperingResult {
  ela: ELAResult;
  srm: SRMNoiseResult;
  anomaly_score: number;
  flags: ForensicFlag[];
}

export interface PatchQualityMetrics {
  row: number;
  col: number;
  laplacian_var: number;
  tenengrad_energy: number;
  fft_high_freq_ratio: number;
}

export interface PatchQualityResult {
  grid_size: number;
  mean_laplacian_var: number;
  p90_laplacian_var: number;
  mean_tenengrad_energy: number;
  p90_tenengrad_energy: number;
  mean_fft_high_freq_ratio: number;
  p90_fft_high_freq_ratio: number;
  shadow_clip_fraction: number;
  highlight_clip_fraction: number;
  luminance_entropy_bits: number;
  patches: PatchQualityMetrics[];
  flags: ForensicFlag[];
}

export interface PerceptualMatch {
  item_id: string;
  hash_hex: string;
  distance: number;
  hash_type: 'dhash' | 'phash';
}

export interface PerceptualHashResult {
  dhash: string;
  dhash_hex: string;
  phash: string;
  phash_hex: string;
  near_duplicates: PerceptualMatch[];
  flags: ForensicFlag[];
}

export interface KinematicTransition {
  uav_id: string;
  from_frame_id: string;
  to_frame_id: string;
  dt_seconds: number;
  distance_meters: number;
  altitude_delta_meters: number;
  horiz_speed_mps: number | null;
  vert_speed_mps: number | null;
  plausible: boolean;
  violation_reasons: string[];
}

export interface KinematicsAuditResult {
  valid: boolean;
  frames_checked: number;
  transitions_checked: number;
  max_observed_horiz_speed_mps: number;
  max_observed_vert_speed_mps: number;
  max_observed_jump_meters: number;
  transitions: KinematicTransition[];
  flags: ForensicFlag[];
}

export interface RiskSummary {
  overall_risk_score: number;
  verdict: 'PASS' | 'WARN' | 'FAIL';
  critical_flag_count: number;
  warning_flag_count: number;
  info_flag_count: number;
}

export interface ImageForensicsReport {
  c2pa?: {status: "validated" | "invalid" | "absent" | "present_unvalidated"; detail: string} | null;
  frame_id: string | null;
  container: ContainerAnalysisResult;
  spatial_tampering: SpatialTamperingResult | null;
  patch_quality: PatchQualityResult | null;
  perceptual_hashes: PerceptualHashResult | null;
  kinematics: KinematicsAuditResult | null;
  risk_summary: RiskSummary;
  flags: ForensicFlag[];
}

export interface SampleVisualMaps {
  rgb_b64: string;
  ela_b64: string;
  srm_b64: string;
}

export interface AxisAssessment {
  axis: AxisName;
  status: AxisStatus;
  score: number;
  triggered_gates: string[];
  reasons: string[];
}

export interface PolicyThresholds {
  ela_ratio_review: number;
  srm_ratio_review: number;
  srm_kurtosis_review: number;
  ood_review_score: number;
  ood_hard_score: number;
  psi_shift_review: number;
  blur_p90_laplacian_min: number;
  max_exposure_clip_fraction: number;
  min_luminance_entropy_bits: number;
  max_horiz_speed_mps: number;
  max_vert_speed_mps: number;
  max_jump_meters: number;
  label_quality_review_min: number;
  contributor_quarantine_threshold: number;
  canary_tolerance: number;
  ece_review_max: number;
  stability_review_min: number;
  patch_flip_rate_review: number;
  target_hijack_review: number;
  spectral_outlier_review: number;
  triage_weight_entropy: number;
  triage_weight_ood: number;
  triage_weight_forensic: number;
  triage_weight_contributor: number;
}

export interface PolicyConfig {
  policy_version: string;
  policy_name: string;
  audit_status_notice: string;
  thresholds: PolicyThresholds;
  hard_gates: string[];
  review_gates: string[];
  known_limitations: string[];
}

export interface EvidenceConfidenceMap {
  sample_id: string;
  contributor_id: string;
  decision: AuditDecision;
  audit_status_notice: string;
  policy_version: string;
  policy_digest: string;
  axes: Record<AxisName, AxisAssessment>;
  hard_gate_failures: string[];
  review_triggers: string[];
}

export interface TriageQueueItem {
  rank: number;
  sample_id: string;
  contributor_id: string;
  decision: AuditDecision;
  triage_priority_score: number;
  predictive_entropy: number;
  ood_score: number;
  contributor_risk_posterior: number;
  explanations: string[];
}

export interface AssuranceScopeLedger {
  policy_version: string;
  policy_digest: string;
  checks_executed: string[];
  active_thresholds_summary: Record<string, unknown>;
  known_limitations: string[];
}

export interface AxisSummaryStats {
  pass_count: number;
  review_count: number;
  fail_count: number;
  mean_diagnostic_score: number;
}

export interface MissionPolicyReport {
  policy_version: string;
  policy_digest: string;
  audit_status_notice: string;
  total_samples: number;
  decision_counts: Record<string, number>;
  axis_summary: Record<AxisName, AxisSummaryStats>;
  sample_maps: EvidenceConfidenceMap[];
  triage_queue: TriageQueueItem[];
  quarantined_contributors: string[];
  scope_ledger: AssuranceScopeLedger;
}

export interface SampleOODScore {
  sample_id: string;
  contributor_id: string;
  mahalanobis_distance: number;
  knn_cosine_distance: number;
  combined_ood_score: number;
  is_ood: boolean;
  nearest_class: string | null;
}

export interface ShiftReport {
  mmd_squared: number;
  permutation_p_value: number;
  psi_scores: Record<string, number>;
  max_psi: number;
  shift_detected: boolean;
  bandwidth_gamma: number;
  n_reference: number;
  n_candidate: number;
}

export interface LabelAuditItem {
  sample_id: string;
  contributor_id: string;
  given_label: string;
  suggested_label: string;
  label_quality_score: number;
  suspected_flip: boolean;
  confident_joint: number[][];
}

export interface LabelAuditSummary {
  class_names: string[];
  class_thresholds: Record<string, number>;
  confident_joint: number[][];
  confident_joint_counts: number[][];
  class_imbalance_entropy_bits: number;
  estimated_label_noise_rate: number;
  suspected_flip_count: number;
  items: LabelAuditItem[];
}

export interface ContributorTrustProfile {
  contributor_id: string;
  alpha: number;
  beta: number;
  posterior_risk_mean: number;
  posterior_variance: number;
  total_samples: number;
  flagged_samples: number;
  quarantined: boolean;
}

export interface DatasetAuditReport {
  total_reference_samples: number;
  total_candidate_samples: number;
  ood_scores: SampleOODScore[];
  ood_count: number;
  ood_rate: number;
  shift_report: ShiftReport;
  label_audit: LabelAuditSummary | null;
  contributor_profiles: ContributorTrustProfile[];
  quarantined_contributors: string[];
  overall_verdict: 'PASS' | 'WARN' | 'FAIL';
  summary_flags: string[];
}

export interface TensorSpec {
  name: string;
  elem_type: number;
  shape: Array<number | string>;
}

export interface ModelIdentityReport {
  file_sha256: string;
  file_blake3: string;
  ir_version: number;
  opset_imports: Record<string, number>;
  producer_name: string;
  graph_ast_digest: string;
  weights_merkle_or_digest: string;
  initializer_digests: Record<string, string>;
  initializer_shapes: Record<string, number[]>;
  initializer_dtypes: Record<string, number>;
  op_histogram: Record<string, number>;
  node_count: number;
  parameter_count: number;
  inputs: TensorSpec[];
  outputs: TensorSpec[];
  preprocess_digest: string;
  composite_model_id: string;
}

export interface ModelDiffReport {
  identical: boolean;
  file_hash_changed: boolean;
  graph_ast_changed: boolean;
  weights_changed: boolean;
  preprocess_changed: boolean;
  opset_changed: boolean;
  changed_initializers: string[];
  added_initializers: string[];
  removed_initializers: string[];
  shape_or_dtype_changed_initializers: string[];
  op_histogram_delta: Record<string, number>;
  summary: string;
}

export interface CanaryReport {
  canary_set_digest: string;
  passed: boolean;
  max_abs_logit_diff: number;
  mean_abs_logit_diff: number;
  cosine_similarity_min: number;
  tolerance: number;
  per_canary_max_diff: number[];
  top1_agreement_rate: number;
}

export interface CalibrationReport {
  ece: number;
  ace: number;
  brier_score: number;
  nll_before: number;
  nll_after: number | null;
  optimal_temperature: number | null;
  ece_after_scaling: number | null;
  bin_accuracies: number[];
  bin_confidences: number[];
  bin_counts: number[];
  overconfidence_gap: number;
}

export interface PerturbationConditionResult {
  condition_name: string;
  severity_level: number;
  severity_param: string;
  flip_rate: number;
  mean_jsd: number;
  p95_jsd: number;
  max_jsd: number;
  mean_confidence_drop: number;
  mean_iou: number | null;
  stability_score: number;
}

export interface PerturbationReport {
  overall_stability_score: number;
  auc_stability: number;
  worst_condition: string;
  max_flip_rate: number;
  max_jsd: number;
  conditions: PerturbationConditionResult[];
}

export interface PatchSensitivityProbe {
  patch_positions_tested: number;
  patch_max_logit_shift: number;
  patch_mean_logit_shift: number;
  patch_max_flip_rate: number;
  target_hijack_concentration: number;
  spectral_signature_max_score: number;
  activation_bimodality_score: number;
  anomalous_sample_indices: number[];
  flagged_suspicious: boolean;
  caveat: string;
}

export interface ModelSplitCounts {
  source_count: number;
  sample_count: number;
  sources_by_class: Record<string, number>;
}

export interface ModelAuditReport {
  identity: ModelIdentityReport;
  diff_vs_baseline: ModelDiffReport | null;
  canary: CanaryReport | null;
  calibration: CalibrationReport | null;
  evaluation_population?: {
    splits: Record<string, {source_count: number; sample_count: number; sources_by_class: Record<string, number>}>;
    unavailable_reason: string | null;
    stress_population: 'held_out' | 'in_sample' | 'synthetic';
  } | null;
  perturbation: PerturbationReport | null;
  sensitivity: PatchSensitivityProbe | null;
  model_reliability_score: number;
  flags: string[];
}

export type VerificationCheckStatus = 'pass' | 'fail' | 'not_run' | 'unavailable';
export type SignerKeySource = 'embedded' | 'trusted_file' | 'not_checked' | 'unavailable';
export type SignerTrustStatus =
  | 'trusted_key_matched'
  | 'trusted_key_mismatch'
  | 'signer_identity_unconfirmed'
  | 'signature_failed'
  | 'key_invalid'
  | 'policy_accepted'
  | 'policy_not_allowlisted'
  | 'policy_key_revoked'
  | 'policy_invalid'
  | 'not_checked'
  | 'unavailable';

export interface BundleVerificationChecks {
  archive_safety?: VerificationCheckStatus;
  bundle_signature?: VerificationCheckStatus;
  payload_inventory?: VerificationCheckStatus;
  dag_integrity?: VerificationCheckStatus;
  node_hashes?: VerificationCheckStatus;
  node_signatures?: VerificationCheckStatus;
  signed_tree_head?: VerificationCheckStatus;
  merkle_proofs?: VerificationCheckStatus;
  timestamp_anchor?: VerificationCheckStatus;
  signer_trust_policy?: VerificationCheckStatus;
}

export interface BundleVerificationFailure {
  layer: 'archive' | 'signature' | 'dag' | 'merkle' | 'trust';
  reason: string;
  node_hash: string | null;
  proof_index: number | null;
}

export interface BundleVerificationReport {
  anchor_status?: string;
  status: 'VERIFIED' | 'TAMPERED' | 'INVALID' | 'UNTRUSTED';
  verified: boolean;
  bundle_path: string;
  bundle_id: string | null;
  signer_key_id: string | null;
  signer_fingerprint?: string | null;
  trusted_key_fingerprint?: string | null;
  signer_key_source?: SignerKeySource | null;
  signer_trust_status?: SignerTrustStatus | null;
  signer_trust_label?: string | null;
  merkle_root: string | null;
  node_count: number;
  bundle_signature_valid: boolean;
  dag_integrity_valid: boolean;
  merkle_proofs_valid: boolean;
  hashes_verified?: number | null;
  hashes_total?: number | null;
  signatures_verified?: number | null;
  signatures_total?: number | null;
  merkle_proofs_verified?: number | null;
  merkle_proofs_total?: number | null;
  checks?: BundleVerificationChecks;
  failed_node_hashes: string[];
  failed_proof_indices: number[];
  failures: BundleVerificationFailure[];
}

export interface BundleUploadResponse {
  report: BundleVerificationReport;
  nodes: ProvenanceNode[];
}

export interface ProofStep {
  sibling_hash: string;
  is_left_sibling: boolean;
}

export interface MerkleProof {
  leaf_index: number;
  tree_size: number;
  leaf_hash: string;
  steps: ProofStep[];
}

export interface ProvenanceNode {
  node_type:
    | 'RawArtifact'
    | 'ForensicAudit'
    | 'PreprocessTransform'
    | 'ModelRegistration'
    | 'ModelAudit'
    | 'InferenceRecord'
    | 'HumanReview'
    | 'FinalReport';
  parent_hashes: string[];
  payload: Record<string, unknown>;
  timestamp_utc: string;
  actor_id: string;
  key_id: string;
  node_hash: string;
  signature: string;
}

export interface DAGEdge {
  source: string;
  target: string;
  label: string;
}

export interface DAGResponse {
  mission_id: string;
  nodes: ProvenanceNode[];
  edges: DAGEdge[];
  merkle_proofs: MerkleProof[];
  bundle_verification: BundleVerificationReport;
  ledger_verified: boolean;
  ledger_event_count: number;
  public_key_pem: string;
  key_manifest?: unknown;
  signed_tree_heads?: Array<{ tree_size: number; root_hash: string; timestamp_utc: string; key_id: string; signature: string }>;
  consistency_proofs?: string[][];
  custody_tree_heads?: Array<{ sth: { tree_size: number; root_hash: string; timestamp_utc: string; key_id: string; signature: string }; consistency_proof: string[] }>;
  custody_leaf_hashes?: string[];
}

export interface HealthResponse {
  status: string;
  engine_pure_python: boolean;
  policy_version: string;
  policy_digest: string;
  mission_count: number;
  timestamp_verification?: { runtime_available: boolean; trusted_ca_configured: boolean };
}

export interface PolicyResponse {
  policy: PolicyConfig;
  policy_digest: string;
}

export interface MissionSummary {
  mission_id: string;
  mission_name: string;
  seed: number;
  enabled_attacks: string[];
  total_samples: number;
  decision_counts: Record<string, number>;
  bundle_status: string;
  ledger_verified: boolean;
  quarantined_contributors: string[];
  model_reliability_score: number;
}

export interface MissionSampleOverview {
  sample_id: string;
  contributor_id: string;
  uav_id: string;
  label: string | null;
  predicted_label: string;
  predicted_probs: number[];
  is_attacked: boolean;
  attack_tag: string | null;
  decision: AuditDecision;
  thumbnail_rgb_b64: string;
}

export interface MissionDetailResponse {
  mission_id: string;
  mission_name: string;
  seed: number;
  enabled_attacks: string[];
  policy_report: MissionPolicyReport;
  dataset_audit: DatasetAuditReport;
  bundle_verification: BundleVerificationReport;
  ledger_verified: boolean;
  ledger_event_count: number;
  stage_timings_ms: Record<string, number>;
  samples_overview: MissionSampleOverview[];
}

export interface SampleDetailResponse {
  mission_id: string;
  sample_id: string;
  contributor_id: string;
  uav_id: string;
  label: string | null;
  predicted_label: string;
  predicted_probs: number[];
  is_attacked: boolean;
  attack_tag: string | null;
  telemetry: DroneTelemetryFrame;
  forensics: ImageForensicsReport;
  visuals: SampleVisualMaps;
  ood_score: SampleOODScore | null;
  label_audit_item: LabelAuditItem | null;
  confidence_map: EvidenceConfidenceMap;
  lineage_nodes: ProvenanceNode[];
}

export interface TamperSimulationResponse {
  mission_id: string;
  tamper_type: TamperType;
  target_node_hash: string | null;
  mutation_description: string;
  before_report: BundleVerificationReport;
  after_report: BundleVerificationReport;
  diff_summary: Record<string, unknown>;
}

export interface ConfusionMatrix {
  true_positives: number;
  false_positives: number;
  false_negatives: number;
  true_negatives: number;
  precision: number | null;
  recall: number | null;
  f1: number | null;
}

export interface AttackScenarioResult {
  attack_name: string;
  target_layer: string;
  detector_signals: string[];
  detector: ConfusionMatrix | null;
  policy_escalation: ConfusionMatrix | null;
  integrity_check: {
    signal: string;
    injected_rejections: number;
    injected_total: number;
    clean_rejections: number;
    clean_total: number;
  } | null;
  batch_shift_detected: boolean | null;
  latency_ms: number;
}

export interface StageLatencyMetrics {
  stage_name: string;
  p50_ms: number;
  p95_ms: number;
  mean_ms: number;
}

export interface BenchmarkReport {
  scoring_version: 2;
  seed: number;
  total_samples: number;
  clean_water_escalations: number;
  clean_water_total: number;
  clean_batch_shift_detected: boolean;
  deterministic_checks: AttackScenarioResult[];
  statistical_detection: AttackScenarioResult[];
  scenarios: AttackScenarioResult[];
  stage_latencies: StageLatencyMetrics[];
  markdown_table: string;
}

export interface BenchmarkResponse {
  report: BenchmarkReport;
}

export interface UncertaintyEstimate {
  available: boolean;
  metric_name: string;
  sampling_unit: string;
  method: string | null;
  independent_units: number;
  total_observations: number;
  repeated_outcomes_rule: string;
  descriptive_only: boolean;
  lower: number | null;
  upper: number | null;
  unavailable_reason: string | null;
}

export interface HeldOutPredictiveMetrics {
  source_count: number;
  sample_count: number;
  accuracy: number | null;
  ece: number | null;
  ace: number | null;
  brier_score: number | null;
  nll_before: number | null;
  nll_after: number | null;
  optimal_temperature: number | null;
  ece_after_scaling: number | null;
  accuracy_uncertainty: UncertaintyEstimate;
}

export interface HeldOutEvaluationSummary {
  available: boolean;
  unavailable_reason: string | null;
  stress_population: 'held_out' | 'in_sample' | 'synthetic';
  splits: Record<string, ModelSplitCounts>;
  metrics: HeldOutPredictiveMetrics | null;
}

export interface ScenarioDenominators {
  positive_denominator: number | null;
  negative_denominator: number | null;
  precision_denominator: number | null;
  recall_denominator: number | null;
}

export interface AggregatedScenarioResult {
  attack_name: string;
  target_layer: string;
  kind: 'statistical_detection' | 'deterministic_check';
  detector_signals: string[];
  aggregation_rule: string;
  aggregation_note: string;
  descriptive_counts_label: string;
  detector: ConfusionMatrix | null;
  detector_denominators: ScenarioDenominators | null;
  policy_escalation: ConfusionMatrix | null;
  policy_denominators: ScenarioDenominators | null;
  integrity_check: AttackScenarioResult['integrity_check'];
  integrity_denominators: ScenarioDenominators | null;
  batch_shift_triggered_seeds: number | null;
  batch_shift_total_seeds: number | null;
  uncertainty: UncertaintyEstimate;
}

export interface SeedEvaluationResult {
  seed: number;
  total_samples: number;
  clean_water_escalations: number;
  clean_water_total: number;
  clean_batch_shift_detected: boolean;
  evaluation_population: HeldOutEvaluationSummary;
  statistical_detection: AttackScenarioResult[];
  deterministic_checks: AttackScenarioResult[];
  stage_latencies: StageLatencyMetrics[];
}

export interface FixturePopulationSummary {
  benchmark_label: string;
  fixture_mode: 'curated_corpus' | 'synthetic_rng';
  corpus_path: string | null;
  independent_source_count: number;
  independent_aerial_source_count: number;
  independent_ood_source_count: number;
  independent_aerial_sources_by_class: Record<string, number>;
  derived_model_train_views_per_seed: number;
  derived_mission_candidates_per_seed: number;
  total_derived_samples_across_seeds: number;
  source_counting_note: string;
}

export interface EvaluationProtocolReport {
  protocol_version: 'ap19.v1';
  benchmark_label: string;
  descriptive_counts_label: string;
  seeds: number[];
  population: FixturePopulationSummary;
  held_out_summary: HeldOutEvaluationSummary;
  aggregation_rule: string;
  aggregation_note: string;
  clean_water_escalations_total: number;
  clean_water_total: number;
  clean_water_escalation_rate: number | null;
  clean_water_uncertainty: UncertaintyEstimate;
  clean_batch_shift_triggered_seeds: number;
  statistical_detection: AggregatedScenarioResult[];
  deterministic_checks: AggregatedScenarioResult[];
  per_seed: SeedEvaluationResult[];
  limitations: string[];
}

export interface StaticDemoSnapshot {
  schema_version: string;
  policy: PolicyConfig;
  policy_digest: string;
  mission_summary: MissionSummary;
  mission_detail: MissionDetailResponse;
  samples: Record<string, SampleDetailResponse>;
  dag: DAGResponse;
  model_audit: ModelAuditReport;
  benchmark: BenchmarkReport;
  bundle_filename: string;
  public_key_filename: string;
}
