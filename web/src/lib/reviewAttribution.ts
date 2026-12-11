import type { AuditDecision, EvidenceConfidenceMap } from '../types/aerialproof';

export const DATASET_SHIFT_GATE = 'RG_DATASET_SHIFT';
export const UNKNOWN_REVIEW_REASON = 'Review reason unknown in this report.';
export const BATCH_REVIEW_REASON = 'Batch review: the mission batch triggered the dataset shift rule.';

export function reviewAttribution(decision: AuditDecision, map?: EvidenceConfidenceMap) {
  if (decision === 'VERIFIED_FOR_REVIEW') {
    return { batchShift: false, batchOnly: false, unknown: false };
  }

  const reviews = map?.review_triggers;
  const hard = map?.hard_gate_failures;
  const batchShift = map?.decision === decision && Array.isArray(reviews) && reviews.includes(DATASET_SHIFT_GATE);
  const complete = map?.decision === decision && Array.isArray(reviews) && Array.isArray(hard)
    && (decision === 'INSUFFICIENT_EVIDENCE' ? hard.length > 0 : hard.length === 0 && reviews.length > 0);
  return {
    batchShift,
    batchOnly: complete && decision === 'MANUAL_REVIEW_REQUIRED' && batchShift
      && reviews.every(gate => gate === DATASET_SHIFT_GATE),
    unknown: !complete,
  };
}

// Older snapshots store these explanations as free text. Use the gate IDs for
// attribution and only match the known producer message to avoid repeating it.
export function isBatchShiftExplanation(reason: string) {
  return reason.startsWith('Batch distribution shift detected:');
}
