import { ArrowRight, ArrowUpDown, ChevronDown, ChevronRight, Info, ShieldAlert, ShieldCheck } from 'lucide-react';
import { useMemo, useState } from 'react';
import type {
  AuditDecision,
  AxisName,
  ContributorTrustProfile,
  EvidenceConfidenceMap,
  MissionDetailResponse,
  SampleDetailResponse,
  TriageQueueItem,
} from '../../types/aerialproof';
import { EvidenceFilmstrip } from '../EvidenceFilmstrip';
import { TacticalFlightMap } from '../TacticalFlightMap';
import type {
  MissionSampleBundleVerification,
  SnapshotLoadChecks,
} from '../../lib/dataClient';
import { isBatchShiftExplanation, reviewAttribution, UNKNOWN_REVIEW_REASON } from '../../lib/reviewAttribution';
import {
  formatSignerFingerprintDisplay,
  formatSignerKeySource,
  formatVerifiedCountRow,
} from '../../lib/verificationDisplay';
import {
  AXIS_LABELS,
  AXIS_ORDER,
  AxisStatusDot,
  DecisionBadge,
  MetricTile,
  TruncatedHash,
} from '../StatusBadges';

type SortField = 'rank' | 'sample_id' | 'priority' | 'entropy' | 'ood' | 'risk';

const DECISION_LABELS = {
  ALL: 'All decisions',
  INSUFFICIENT_EVIDENCE: 'Insufficient evidence',
  MANUAL_REVIEW_REQUIRED: 'Manual review required',
  VERIFIED_FOR_REVIEW: 'Verified for review',
} satisfies Record<'ALL' | AuditDecision, string>;

const textCollator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

export function MissionTriageTab({
  mission,
  samplesById = {},
  onInspectSample,
  snapshotLoadChecks,
  bundleCheck = null,
  verifyingBundle = false,
  onVerifySampleBundle,
}: {
  mission: MissionDetailResponse;
  samplesById?: Record<string, SampleDetailResponse>;
  onInspectSample: (sampleId: string) => void;
  snapshotLoadChecks?: SnapshotLoadChecks;
  bundleCheck?: MissionSampleBundleVerification | null;
  verifyingBundle?: boolean;
  onVerifySampleBundle?: () => void;
}) {
  const { policy_report: policyReport, dataset_audit: dsAudit } = mission;

  const [decisionFilter, setDecisionFilter] = useState<'ALL' | AuditDecision>('ALL');
  const [sortField, setSortField] = useState<SortField>('rank');
  const [sortDir, setSortDir] = useState<'ascending' | 'descending'>('ascending');
  const [scopeOpen, setScopeOpen] = useState(true);

  const mapsBySampleId = useMemo(() => {
    const out = new Map<string, EvidenceConfidenceMap>();
    for (const m of policyReport.sample_maps) {
      out.set(m.sample_id, m);
    }
    return out;
  }, [policyReport.sample_maps]);

  const overviewBySampleId = useMemo(() => {
    const out = new Map<string, (typeof mission.samples_overview)[number]>();
    for (const s of mission.samples_overview) {
      out.set(s.sample_id, s);
    }
    return out;
  }, [mission.samples_overview]);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((prev) => (prev === 'ascending' ? 'descending' : 'ascending'));
    } else {
      setSortField(field);
      setSortDir(field === 'rank' || field === 'sample_id' ? 'ascending' : 'descending');
    }
  };

  const filteredAndSortedQueue = useMemo(() => {
    const rows = policyReport.triage_queue.filter(
      (row) => decisionFilter === 'ALL' || row.decision === decisionFilter,
    );
    const factor = sortDir === 'ascending' ? 1 : -1;
    return [...rows].sort((a: TriageQueueItem, b: TriageQueueItem) => {
      switch (sortField) {
        case 'rank':
          return factor * (a.rank - b.rank);
        case 'sample_id':
          return factor * textCollator.compare(a.sample_id, b.sample_id);
        case 'priority':
          return factor * (a.triage_priority_score - b.triage_priority_score);
        case 'entropy':
          return factor * (a.predictive_entropy - b.predictive_entropy);
        case 'ood':
          return factor * (a.ood_score - b.ood_score);
        case 'risk':
          return factor * (a.contributor_risk_posterior - b.contributor_risk_posterior);
        default:
          return 0;
      }
    });
  }, [policyReport.triage_queue, decisionFilter, sortField, sortDir]);

  const verifiedCount = policyReport.decision_counts.VERIFIED_FOR_REVIEW ?? 0;
  const reviewCount = policyReport.decision_counts.MANUAL_REVIEW_REQUIRED ?? 0;
  const insufficientCount = policyReport.decision_counts.INSUFFICIENT_EVIDENCE ?? 0;
  const quarantinedCount = policyReport.quarantined_contributors.length;
  const batchReviewCount = [...mapsBySampleId.values()].filter(map => reviewAttribution(map.decision, map).batchShift).length;
  const featuredFrame = mission.samples_overview.map(({ sample_id }) => samplesById[sample_id]).find(detail =>
    detail?.confidence_map.decision === 'INSUFFICIENT_EVIDENCE'
      && detail.confidence_map.hard_gate_failures?.includes('HG_TRAILING_EOI_PAYLOAD')
      && detail.forensics.container.trailing_bytes_count > 0
      && detail.forensics.flags.some(flag => flag.code === 'JPEG_TRAILING_BYTES'),
  );

  const recordedVerdict = mission.bundle_verification;
  const recordedFingerprint = formatSignerFingerprintDisplay(
    recordedVerdict.signer_fingerprint,
    recordedVerdict.signer_key_id,
  );
  const recordedTrustSummary =
    recordedVerdict.signer_key_source && recordedVerdict.signer_trust_label
      ? `${formatSignerKeySource(recordedVerdict.signer_key_source)} · ${recordedVerdict.signer_trust_label}`
      : 'Trust source not recorded in export';

  const matchedSessionResult =
    bundleCheck?.status === 'verified' && bundleCheck.association === 'matched' && bundleCheck.result
      ? bundleCheck.result
      : null;

  const bundleTileLabel = matchedSessionResult
    ? 'Verified this session'
    : 'Recorded bundle verdict';
  const bundleTileValue = matchedSessionResult
    ? matchedSessionResult.status
    : `${recordedVerdict.status} (recorded)`;
  const bundleTileSublabel = matchedSessionResult
    ? `${matchedSessionResult.signer_trust_label} · Custody: ${mission.ledger_event_count} events (${mission.ledger_verified ? 'OK' : 'FAIL'})`
    : bundleCheck?.status === 'unavailable'
      ? `Session check: Unavailable · Custody: ${mission.ledger_event_count} events (${mission.ledger_verified ? 'OK' : 'FAIL'})`
      : bundleCheck?.association === 'standalone'
        ? `Session check: Standalone (${bundleCheck.result?.status ?? bundleCheck.status}) · Custody: ${mission.ledger_event_count} events (${mission.ledger_verified ? 'OK' : 'FAIL'})`
        : `Not verified this session · Custody: ${mission.ledger_event_count} events (${mission.ledger_verified ? 'OK' : 'FAIL'})`;
  const bundleTileTone: 'emerald' | 'amber' | 'crimson' | 'sky' = matchedSessionResult
    ? !mission.ledger_verified
      ? 'crimson'
      : matchedSessionResult.signer_trust_status === 'trusted_key_matched'
        ? 'emerald'
        : 'amber'
    : recordedVerdict.verified && mission.ledger_verified
      ? 'sky'
      : 'crimson';

  const sortedContributors = useMemo(
    () =>
      [...dsAudit.contributor_profiles].sort(
        (a: ContributorTrustProfile, b: ContributorTrustProfile) =>
          b.posterior_risk_mean - a.posterior_risk_mean,
      ),
    [dsAudit.contributor_profiles],
  );

  return (
    <div className="space-y-6">
      {featuredFrame && (
        <section aria-labelledby="featured-frame-title" className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-lg border border-[#9CC8F1]/30 bg-[#111E2D] p-4">
          <div className="min-w-0">
            <p className="text-xs font-semibold text-[#9CC8F1]">Frame-specific finding</p>
            <h2 id="featured-frame-title" className="mt-1 font-display text-xl font-semibold">Extra data after the JPEG ends</h2>
            <p className="mt-1 text-sm text-[#B9C8D8]">
              Frame <span className="font-mono-tech text-[#DCEAF2]">{featuredFrame.sample_id}</span> was queued because{' '}
              {featuredFrame.forensics.container.trailing_bytes_count} extra bytes follow its JPEG end marker.
              {featuredFrame.attack_tag === 'trailing_bytes' && ' This was injected for the demo.'}
            </p>
          </div>
          <button
            type="button"
            className="inline-flex min-h-11 items-center gap-2 rounded-md border border-[#9CC8F1]/45 bg-[#9CC8F1]/10 px-3 py-2 text-left text-sm font-semibold text-[#D0E7FF] hover:bg-[#9CC8F1]/20"
            onClick={() => onInspectSample(featuredFrame.sample_id)}
          >
            Inspect frame {featuredFrame.sample_id} <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />
          </button>
        </section>
      )}
      {/* AP-02 & AP-03: Provenance of Verdicts & Session Bundle Check */}
      <section
        aria-label="Evidence Provenance and Session Verification"
        className="ws-panel ws-corner-ticks min-w-0 rounded-lg p-4 [overflow-wrap:anywhere]"
      >
        <p role="status" aria-atomic="true" className="sr-only">
          {verifyingBundle
            ? 'Verifying the sample bundle.'
            : bundleCheck?.status === 'unavailable'
              ? `Sample bundle verification unavailable. ${bundleCheck.errorMessage ?? ''} Try Verify sample bundle again.`
              : bundleCheck?.result
                ? `Sample bundle check complete. ${bundleCheck.result.status}. ${bundleCheck.association === 'matched'
                  ? 'Matches this mission.' : 'Review the standalone verification result.'}`
                : ''}
        </p>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              Sample bundle verification
            </h2>
            <p className="text-xs text-[#8194A5]">
              Check the archive now and compare this session’s result with the recorded verdict.
            </p>
          </div>
          {onVerifySampleBundle ? (
            <button
              type="button"
              onClick={() => { if (!verifyingBundle) onVerifySampleBundle(); }}
              aria-disabled={verifyingBundle}
              className="inline-flex min-h-11 items-center gap-2 rounded-md border border-[#13C8E8]/50 bg-[#13C8E8]/10 px-3 py-2 text-sm font-semibold text-[#83E8F8] hover:bg-[#13C8E8]/20 aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
            >
              <ShieldCheck className="h-4 w-4 shrink-0" aria-hidden="true" /> Verify sample bundle
            </button>
          ) : null}
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <div className="rounded border border-white/10 bg-[#05090E]/75 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#DCEAF2]">Recorded at export</span>
              <span className="rounded border border-[#13C8E8]/30 bg-[#13C8E8]/10 px-1.5 py-0.5 font-mono-tech text-[10px] text-[#13C8E8]">
                RECORDED
              </span>
            </div>
            <p className="mt-2 font-mono-tech text-xs text-[#DCEAF2]">
              Verdict: {recordedVerdict.status} (recorded at export)
            </p>
            <p className="mt-1 break-all font-mono-tech text-[11px] text-[#8194A5]">
              Signer print: {recordedFingerprint}
            </p>
            <p className="mt-1 text-[11px] text-[#8194A5]">
              Signer trust: {recordedTrustSummary}
            </p>
            <p className="mt-1 text-[11px] text-[#8194A5]">
              Anchor (recorded): {recordedVerdict.anchor_status} · Custody:{' '}
              {mission.ledger_event_count} events ({mission.ledger_verified ? 'OK' : 'FAIL'})
            </p>
          </div>

          <div className="rounded border border-white/10 bg-[#05090E]/75 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#DCEAF2]">
                Snapshot DAG checks on load
              </span>
              <span
                className={`rounded border px-1.5 py-0.5 font-mono-tech text-[10px] ${
                  snapshotLoadChecks?.status === 'passed'
                    ? 'border-[#18C29C]/40 bg-[#18C29C]/10 text-[#18C29C]'
                    : snapshotLoadChecks?.status === 'failed'
                      ? 'border-[#E35D5B]/40 bg-[#E35D5B]/10 text-[#E35D5B]'
                      : 'border-white/15 bg-white/5 text-[#8194A5]'
                }`}
              >
                {snapshotLoadChecks?.status === 'passed'
                  ? 'PASSED ON LOAD'
                  : snapshotLoadChecks?.status === 'failed'
                    ? 'FAILED ON LOAD'
                    : 'NOT REPORTED'}
              </span>
            </div>
            {snapshotLoadChecks?.status === 'passed' ? (
              <p className="mt-2 text-xs text-[#DCEAF2]">
                Checked {snapshotLoadChecks.nodesChecked} loaded nodes for parent links, DAG
                acyclicity, and canonical JCS SHA-256 node hashes on load.
              </p>
            ) : snapshotLoadChecks?.status === 'failed' ? (
              <p className="mt-2 text-xs text-[#E35D5B]">
                {snapshotLoadChecks.reason ?? 'Snapshot DAG checks failed on load.'}
              </p>
            ) : (
              <p className="mt-2 text-xs text-[#8194A5]">
                Snapshot load check metadata not supplied to this view.
              </p>
            )}
            <p className="mt-1 text-[11px] text-[#8194A5]">
              Does not verify Ed25519 signatures, Merkle inclusion proofs, or external .aproof
              archives.
            </p>
          </div>

          <div className="rounded border border-white/10 bg-[#05090E]/75 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#DCEAF2]">
                Bundle verification this session
              </span>
              <span
                className={`rounded border px-1.5 py-0.5 font-mono-tech text-[10px] ${
                  verifyingBundle
                    ? 'border-[#13C8E8]/40 bg-[#13C8E8]/10 text-[#13C8E8]'
                    : !bundleCheck
                      ? 'border-white/15 bg-white/5 text-[#8194A5]'
                      : bundleCheck.status === 'unavailable'
                        ? 'border-[#E6A74B]/40 bg-[#E6A74B]/10 text-[#E6A74B]'
                        : bundleCheck.association === 'matched' &&
                            bundleCheck.result?.signer_trust_status === 'trusted_key_matched'
                          ? 'border-[#18C29C]/40 bg-[#18C29C]/10 text-[#18C29C]'
                          : bundleCheck.association === 'matched'
                            ? 'border-[#E6A74B]/40 bg-[#E6A74B]/10 text-[#E6A74B]'
                            : 'border-[#E35D5B]/40 bg-[#E35D5B]/10 text-[#E35D5B]'
                }`}
              >
                {verifyingBundle
                  ? 'VERIFYING'
                  : !bundleCheck
                    ? 'NOT RUN THIS SESSION'
                    : bundleCheck.status === 'unavailable'
                      ? 'UNAVAILABLE'
                      : bundleCheck.association === 'matched'
                        ? 'VERIFIED THIS SESSION · MATCHED'
                        : 'STANDALONE RESULT'}
              </span>
            </div>

            {verifyingBundle ? (
              <p className="mt-2 text-xs text-[#13C8E8]">
                Fetching and verifying the associated .aproof bundle…
              </p>
            ) : !bundleCheck ? (
              <p className="mt-2 text-xs text-[#8194A5]">
                Opening the snapshot does not produce a fresh bundle verdict. Run &quot;Verify sample
                bundle&quot; to inspect the .aproof archive now.
              </p>
            ) : bundleCheck.status === 'unavailable' ? (
              <div className="mt-2 space-y-1 text-xs">
                <p className="text-[#E6A74B]">{bundleCheck.errorMessage}</p>
                <p className="break-all font-mono-tech text-[11px] text-[#8194A5]">
                  Target: {bundleCheck.bundleUrl}
                </p>
              </div>
            ) : bundleCheck.result ? (
              <div className="mt-2 space-y-1.5 text-xs">
                <p className="font-mono-tech text-[#DCEAF2]">
                  {bundleCheck.result.status} ·{' '}
                  {bundleCheck.verifierEngine === 'live_api'
                    ? 'Python API verifier'
                    : 'Browser WebCrypto + Ed25519'}
                </p>
                <p className="break-all font-mono-tech text-[11px] text-[#DCEAF2]">
                  Signer print:{' '}
                  {formatSignerFingerprintDisplay(
                    bundleCheck.result.signer_fingerprint,
                    bundleCheck.result.signer_key_id,
                  )}
                </p>
                <p className="text-[11px] text-[#DCEAF2]">
                  Key source: {formatSignerKeySource(bundleCheck.result.signer_key_source)} ·{' '}
                  Trust outcome:{' '}
                  <span
                    className={
                      bundleCheck.result.signer_trust_status === 'trusted_key_matched'
                        ? 'font-semibold text-[#18C29C]'
                        : bundleCheck.result.signer_trust_status === 'signer_identity_unconfirmed'
                          ? 'font-semibold text-[#E6A74B]'
                          : 'font-semibold text-[#E35D5B]'
                    }
                  >
                    {bundleCheck.result.signer_trust_label}
                  </span>
                </p>
                <p className="font-mono-tech text-[11px] text-[#8194A5]">
                  Hashes:{' '}
                  {formatVerifiedCountRow(
                    bundleCheck.result.checks.node_hashes,
                    bundleCheck.result.hashes_verified,
                    bundleCheck.result.hashes_total,
                    'verified',
                  )}{' '}
                  · Sigs:{' '}
                  {formatVerifiedCountRow(
                    bundleCheck.result.checks.node_signatures,
                    bundleCheck.result.signatures_verified,
                    bundleCheck.result.signatures_total,
                    'verified',
                  )}{' '}
                  · Proofs:{' '}
                  {formatVerifiedCountRow(
                    bundleCheck.result.checks.merkle_proofs,
                    bundleCheck.result.merkle_proofs_verified,
                    bundleCheck.result.merkle_proofs_total,
                    'fraction',
                  )}{' '}
                  · Anchor: {bundleCheck.result.anchor_status}
                </p>
                <p className="text-[11px] text-[#8194A5]">{bundleCheck.associationReason}</p>
                {bundleCheck.result.unsupported_profile ? (
                  <p className="rounded border border-[#E6A74B]/40 bg-[#E6A74B]/10 px-2 py-1 text-[11px] text-[#E6A74B]">
                    {bundleCheck.result.unsupported_profile.message}{' '}
                    <span className="font-mono-tech">
                      {bundleCheck.result.unsupported_profile.cli_instructions}
                    </span>
                  </p>
                ) : null}
                {bundleCheck.result.failures.length > 0 ? (
                  <p className="font-mono-tech text-[11px] text-[#E35D5B]">
                    Failure: {bundleCheck.result.failures[0]?.reason}
                  </p>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      </section>

      {/* KPI Strip */}
      <section aria-label="Mission Assurance Summary Metrics">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <MetricTile
            label="Total Samples"
            value={policyReport.total_samples}
            sublabel={`${mission.enabled_attacks.length} active attacks`}
            tone="sky"
          />
          <MetricTile
            label={DECISION_LABELS.VERIFIED_FOR_REVIEW}
            value={verifiedCount}
            sublabel="All 5 axes PASS"
            tone="emerald"
          />
          <MetricTile
            label={DECISION_LABELS.MANUAL_REVIEW_REQUIRED}
            value={reviewCount}
            sublabel="Review gate triggered"
            tone={reviewCount > 0 ? 'amber' : 'neutral'}
          />
          <MetricTile
            label={DECISION_LABELS.INSUFFICIENT_EVIDENCE}
            value={insufficientCount}
            sublabel="Hard gate failed"
            tone={insufficientCount > 0 ? 'crimson' : 'neutral'}
          />
          <MetricTile
            label="Quarantined Contributors"
            value={quarantinedCount}
            sublabel={
              quarantinedCount > 0
                ? policyReport.quarantined_contributors.join(', ')
                : 'No quarantine triggered'
            }
            tone={quarantinedCount > 0 ? 'crimson' : 'neutral'}
          />
          <MetricTile
            label={bundleTileLabel}
            value={bundleTileValue}
            sublabel={bundleTileSublabel}
            tone={bundleTileTone}
          />
        </div>
      </section>

      {batchReviewCount > 0 && (
        <section aria-labelledby="mission-batch-review" className="rounded-lg border border-[#E6A74B]/35 p-4 text-sm">
          <h2 id="mission-batch-review" className="font-semibold text-[#E6A74B]">Batch dataset shift</h2>
          <p className="mt-1 text-[#A9B8C5]">
            The mission batch triggered the dataset shift rule for {batchReviewCount} of {policyReport.total_samples} frames.
            Batch review records a shared distribution change. Frame-specific findings are listed separately.
          </p>
        </section>
      )}

      {/* Visual Reconnaissance Upgrades: Tactical UAV Trajectory Plot + Evidence Filmstrip */}
      <TacticalFlightMap
        samples={mission.samples_overview}
        samplesById={samplesById}
        onInspectSample={onInspectSample}
      />

      <EvidenceFilmstrip
        samples={mission.samples_overview}
        samplesById={samplesById}
        onInspectSample={onInspectSample}
      />

      {/* Independent 5-Axis Mission Breakdown */}
      <section className="ws-panel ws-corner-ticks rounded-lg p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              5-Axis Evidence Confidence Breakdown (Uncoupled Axes)
            </h2>
            <p className="text-xs text-[#8194A5]">
              Each assurance axis evaluates independent failure modes and is never collapsed into a
              single blended scalar score.
            </p>
          </div>
          <span className="font-mono-tech text-[11px] text-[#8194A5]">
            Policy v{policyReport.policy_version}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-5">
          {AXIS_ORDER.map((axis: AxisName) => {
            const stats = policyReport.axis_summary[axis];
            const meta = AXIS_LABELS[axis];
            const total = stats.pass_count + stats.review_count + stats.fail_count || 1;
            const passPct = (stats.pass_count / total) * 100;
            const revPct = (stats.review_count / total) * 100;
            const failPct = (stats.fail_count / total) * 100;

            return (
              <div
                key={axis}
                className="ws-inset flex flex-col justify-between rounded-md p-3"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-[#DCEAF2]">{meta.label}</span>
                    <span className="rounded border border-[rgba(19,200,232,0.2)] bg-[#0E1722] px-1.5 py-0.5 font-mono-tech text-[10px] text-[#13C8E8]">
                      {meta.short}
                    </span>
                  </div>
                  <div className="mt-2 flex items-baseline justify-between">
                    <span className="font-mono-tech text-lg font-semibold text-[#DCEAF2]">
                      {(stats.mean_diagnostic_score * 100).toFixed(1)}%
                    </span>
                    <span className="font-mono-tech text-[11px] text-[#8194A5]">
                      mean axis health
                    </span>
                  </div>
                </div>

                <div className="mt-3">
                  <div
                    className="flex h-2 w-full overflow-hidden rounded-full bg-[#0E1722]"
                    role="img"
                    aria-label={`${meta.label}: ${stats.pass_count} PASS, ${stats.review_count} REVIEW, ${stats.fail_count} FAIL`}
                  >
                    <div className="bg-[#18C29C]" style={{ width: `${passPct}%` }} />
                    <div className="bg-[#E6A74B]" style={{ width: `${revPct}%` }} />
                    <div className="bg-[#E35D5B]" style={{ width: `${failPct}%` }} />
                  </div>
                  <div className="mt-2 flex justify-between font-mono-tech text-[11px]">
                    <span className="text-[#18C29C]">P:{stats.pass_count}</span>
                    <span className="text-[#E6A74B]">R:{stats.review_count}</span>
                    <span className="text-[#E35D5B]">F:{stats.fail_count}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Risk-Prioritized Human Triage Queue */}
      <section className="ws-panel rounded-lg p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              Risk-Prioritized Human Triage Queue
            </h2>
            <p className="text-xs text-[#8194A5]">
              Ranked by entropy, OOD score, forensic anomalies, and contributor posterior risk.
              Click any sample row to inspect RGB / ELA / SRM heatmaps.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Decision filter">
            {(['ALL', 'INSUFFICIENT_EVIDENCE', 'MANUAL_REVIEW_REQUIRED', 'VERIFIED_FOR_REVIEW'] as const).map(
              (opt) => (
                <button
                  key={DECISION_LABELS[opt]}
                  type="button"
                  onClick={() => setDecisionFilter(opt)}
                  aria-pressed={decisionFilter === opt}
                  className={`rounded border px-2.5 py-1 font-mono-tech text-[11px] font-medium transition-colors ${
                    decisionFilter === opt
                      ? 'border-[#13C8E8]/60 bg-[#13C8E8]/15 text-[#DCEAF2]'
                      : 'border-[rgba(220,234,242,0.08)] bg-[#05090E] text-[#8194A5] hover:text-[#DCEAF2]'
                  }`}
                >
                  {DECISION_LABELS[opt]}
                </button>
              ),
            )}
          </div>
        </div>

        <div
          tabIndex={0}
          role="region"
          aria-labelledby="triage-table-caption"
          className="max-h-[460px] overflow-auto rounded-md border border-[rgba(220,234,242,0.08)]"
        >
          <table className="min-w-[980px] w-full border-separate border-spacing-0 text-left text-xs">
            <caption id="triage-table-caption" className="visually-hidden">
              Risk-prioritized analyst triage queue across mission samples
            </caption>
            <thead className="sticky top-0 z-10 bg-[#0E1722] text-[11px] uppercase tracking-wider text-[#8194A5]">
              <tr>
                <th
                  scope="col"
                  aria-sort={sortField === 'rank' ? sortDir : undefined}
                  className="border-b border-[rgba(220,234,242,0.08)]"
                >
                  <button
                    type="button"
                    aria-description="Sortable"
                    onClick={() => handleSort('rank')}
                    className="flex w-full items-center gap-1 px-3 py-2.5 text-left font-semibold hover:text-[#13C8E8]"
                  >
                    Rank <ArrowUpDown className="h-3 w-3 opacity-70" aria-hidden="true" />
                  </button>
                </th>
                <th
                  scope="col"
                  aria-sort={sortField === 'sample_id' ? sortDir : undefined}
                  className="border-b border-[rgba(220,234,242,0.08)]"
                >
                  <button
                    type="button"
                    aria-description="Sortable"
                    onClick={() => handleSort('sample_id')}
                    className="flex w-full items-center gap-1 px-3 py-2.5 text-left font-semibold hover:text-[#13C8E8]"
                  >
                    Sample <ArrowUpDown className="h-3 w-3 opacity-70" aria-hidden="true" />
                  </button>
                </th>
                <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2.5 font-semibold">
                  Contributor
                </th>
                <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2.5 font-semibold">
                  Decision
                </th>
                <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2.5 font-semibold">
                  5 Axes
                </th>
                <th
                  scope="col"
                  aria-sort={sortField === 'priority' ? sortDir : undefined}
                  className="border-b border-[rgba(220,234,242,0.08)]"
                >
                  <button
                    type="button"
                    aria-description="Sortable"
                    onClick={() => handleSort('priority')}
                    className="flex w-full items-center gap-1 px-3 py-2.5 text-left font-semibold hover:text-[#13C8E8]"
                  >
                    Priority <ArrowUpDown className="h-3 w-3 opacity-70" aria-hidden="true" />
                  </button>
                </th>
                <th
                  scope="col"
                  aria-sort={sortField === 'entropy' ? sortDir : undefined}
                  className="border-b border-[rgba(220,234,242,0.08)]"
                >
                  <button
                    type="button"
                    aria-description="Sortable"
                    onClick={() => handleSort('entropy')}
                    className="flex w-full items-center gap-1 px-3 py-2.5 text-left font-semibold hover:text-[#13C8E8]"
                  >
                    Entropy <ArrowUpDown className="h-3 w-3 opacity-70" aria-hidden="true" />
                  </button>
                </th>
                <th
                  scope="col"
                  aria-sort={sortField === 'ood' ? sortDir : undefined}
                  className="border-b border-[rgba(220,234,242,0.08)]"
                >
                  <button
                    type="button"
                    aria-description="Sortable"
                    onClick={() => handleSort('ood')}
                    className="flex w-full items-center gap-1 px-3 py-2.5 text-left font-semibold hover:text-[#13C8E8]"
                  >
                    OOD <ArrowUpDown className="h-3 w-3 opacity-70" aria-hidden="true" />
                  </button>
                </th>
                <th
                  scope="col"
                  aria-sort={sortField === 'risk' ? sortDir : undefined}
                  className="border-b border-[rgba(220,234,242,0.08)]"
                >
                  <button
                    type="button"
                    aria-description="Sortable"
                    onClick={() => handleSort('risk')}
                    className="flex w-full items-center gap-1 px-3 py-2.5 text-left font-semibold hover:text-[#13C8E8]"
                  >
                    Contrib Risk <ArrowUpDown className="h-3 w-3 opacity-70" aria-hidden="true" />
                  </button>
                </th>
                <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2.5 font-semibold">
                  Threshold Explanations
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[rgba(220,234,242,0.06)] bg-[#05090E]">
              {filteredAndSortedQueue.map((row) => {
                const smap = mapsBySampleId.get(row.sample_id);
                const overview = overviewBySampleId.get(row.sample_id);
                const attribution = reviewAttribution(row.decision, smap);
                const explanations = attribution.batchShift
                  ? row.explanations.filter(reason => !isBatchShiftExplanation(reason))
                  : row.explanations;
                return (
                  <tr
                    key={row.sample_id}
                    className="transition-colors hover:bg-[#0E1722]"
                  >
                    <td className="px-3 py-2.5 font-mono-tech text-[#8194A5]">#{row.rank}</td>
                    <th scope="row" className="px-3 py-2.5 font-normal">
                      <button
                        type="button"
                        onClick={() => onInspectSample(row.sample_id)}
                        className="group flex items-center gap-2 text-left"
                      >
                        <span className="font-mono-tech font-semibold text-[#13C8E8] group-hover:underline">
                          {row.sample_id}
                        </span>
                        {overview?.attack_tag ? (
                          <span className="rounded border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-1.5 py-0.5 font-mono-tech text-[10px] text-[#E35D5B]">
                            {overview.attack_tag}
                          </span>
                        ) : null}
                      </button>
                    </th>
                    <td className="px-3 py-2.5 font-mono-tech text-[#8194A5]">
                      {row.contributor_id}
                    </td>
                    <td className="px-3 py-2.5">
                      <DecisionBadge decision={row.decision} batchOnly={attribution.batchOnly} />
                    </td>
                    <td className="px-3 py-2.5">
                      {smap ? (
                        <div className="flex items-center gap-1">
                          {AXIS_ORDER.map((ax) => (
                            <AxisStatusDot
                              key={ax}
                              axis={ax}
                              status={smap.axes[ax]?.status ?? 'PASS'}
                            />
                          ))}
                        </div>
                      ) : null}
                    </td>
                    <td className="px-3 py-2.5 font-mono-tech font-medium text-[#DCEAF2]">
                      {row.triage_priority_score.toFixed(3)}
                    </td>
                    <td className="px-3 py-2.5 font-mono-tech text-[#8194A5]">
                      {row.predictive_entropy.toFixed(3)}
                    </td>
                    <td className="px-3 py-2.5 font-mono-tech text-[#8194A5]">
                      {row.ood_score.toFixed(2)}
                    </td>
                    <td className="px-3 py-2.5 font-mono-tech text-[#8194A5]">
                      {(row.contributor_risk_posterior * 100).toFixed(1)}%
                    </td>
                    <td className="max-w-md px-3 py-2.5 text-[11px] text-[#DCEAF2]">
                      {attribution.batchShift && (
                        <p className="text-[#E6A74B]">Shared batch rule · see mission summary</p>
                      )}
                      {attribution.unknown && <p>{UNKNOWN_REVIEW_REASON}</p>}
                      {explanations.length > 0 ? (
                        <ul className="space-y-0.5">
                          {explanations.map((ex, i) => (
                            <li key={i} className="truncate font-mono-tech text-[#DCEAF2]" title={ex}>
                              • {ex}
                            </li>
                          ))}
                        </ul>
                      ) : row.decision === 'VERIFIED_FOR_REVIEW' ? (
                        <span className="font-mono-tech text-[#8194A5]">All gates clear</span>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Bottom 2-column split: Contributor Trust Matrix & Scope Ledger */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="ws-panel rounded-lg p-4 lg:col-span-6">
          <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
            Contributor Beta-Binomial Trust Matrix
          </h2>
          <p className="mb-3 text-xs text-[#8194A5]">
            Conjugate Beta(α, β) posterior updated per OOD / label-flip finding against quarantine
            threshold {(policyReport.scope_ledger.active_thresholds_summary.contributor_quarantine_threshold as number | undefined)?.toFixed(2) ?? '0.35'}.
          </p>
          <div className="overflow-x-auto rounded-md border border-[rgba(220,234,242,0.08)]">
            <table className="w-full border-collapse text-left text-xs">
              <caption className="visually-hidden">Contributor Bayesian risk trust profiles</caption>
              <thead className="bg-[#0E1722] text-[11px] uppercase tracking-wider text-[#8194A5]">
                <tr>
                  <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Contributor</th>
                  <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Beta(α, β)</th>
                  <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Posterior Risk</th>
                  <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Flagged</th>
                  <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[rgba(220,234,242,0.06)] bg-[#05090E]">
                {sortedContributors.map((c) => (
                  <tr key={c.contributor_id}>
                    <th scope="row" className="px-3 py-2 font-mono-tech font-medium text-[#DCEAF2]">
                      {c.contributor_id}
                    </th>
                    <td className="px-3 py-2 font-mono-tech text-[#8194A5]">
                      ({c.alpha.toFixed(1)}, {c.beta.toFixed(1)})
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-20 overflow-hidden rounded-full bg-[#0E1722]">
                          <div
                            className={c.quarantined ? 'h-full bg-[#E35D5B]' : 'h-full bg-[#18C29C]'}
                            style={{ width: `${Math.min(100, c.posterior_risk_mean * 100)}%` }}
                          />
                        </div>
                        <span className="font-mono-tech text-[#DCEAF2]">
                          {c.posterior_risk_mean.toFixed(3)}
                        </span>
                      </div>
                    </td>
                    <td className="px-3 py-2 font-mono-tech text-[#8194A5]">
                      {c.flagged_samples}/{c.total_samples}
                    </td>
                    <td className="px-3 py-2">
                      {c.quarantined ? (
                        <span className="inline-flex items-center gap-1 rounded border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-2 py-0.5 font-mono-tech text-[10px] font-semibold text-[#E35D5B]">
                          <ShieldAlert className="h-3 w-3" /> QUARANTINED
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded border border-[#18C29C]/45 bg-[#18C29C]/10 px-2 py-0.5 font-mono-tech text-[10px] font-semibold text-[#18C29C]">
                          <ShieldCheck className="h-3 w-3" /> ACTIVE
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="ws-panel rounded-lg p-4 lg:col-span-6">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
                Assurance Scope Ledger &amp; Known Limitations
              </h2>
              <p className="text-xs text-[#8194A5]">
                Cryptographic policy digest:{' '}
                <TruncatedHash value={policyReport.scope_ledger.policy_digest} chars={12} label="policy digest" />
              </p>
            </div>
            <button
              type="button"
              onClick={() => setScopeOpen((prev) => !prev)}
              aria-expanded={scopeOpen}
              className="inline-flex items-center gap-1 rounded border border-[rgba(220,234,242,0.1)] bg-[#05090E] px-2.5 py-1 font-mono-tech text-xs text-[#8194A5] hover:border-[#13C8E8]/50 hover:text-[#DCEAF2]"
            >
              {scopeOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              {scopeOpen ? 'Collapse' : 'Expand'}
            </button>
          </div>

          {scopeOpen ? (
            <div className="mt-3 space-y-3">
              <div>
                <h3 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#8194A5]">
                  Checks Executed ({policyReport.scope_ledger.checks_executed.length})
                </h3>
                <ul className="flex flex-wrap gap-1.5">
                  {policyReport.scope_ledger.checks_executed.map((chk) => (
                    <li
                      key={chk}
                      className="rounded border border-[rgba(19,200,232,0.16)] bg-[#05090E] px-2 py-1 font-mono-tech text-[11px] text-[#DCEAF2]"
                    >
                      {chk}
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <h3 className="mb-1.5 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#E6A74B]">
                  <Info className="h-3.5 w-3.5" /> Explicit Analytical Limitations
                </h3>
                <ul className="space-y-1.5 rounded-md border border-[#E6A74B]/25 bg-[#E6A74B]/5 p-3 text-xs text-[#DCEAF2]/90">
                  {policyReport.scope_ledger.known_limitations.map((lim, idx) => (
                    <li key={idx} className="leading-relaxed">
                      {idx + 1}. {lim}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}
