import { ArrowUpDown, ChevronDown, ChevronRight, Info, ShieldAlert, ShieldCheck } from 'lucide-react';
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
}: {
  mission: MissionDetailResponse;
  samplesById?: Record<string, SampleDetailResponse>;
  onInspectSample: (sampleId: string) => void;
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
            label={mission.bundle_verification.verified ? 'Bundle integrity verified' : 'Bundle integrity'}
            value={mission.bundle_verification.verified ? 'Passed' : mission.bundle_verification.status}
            sublabel={`Custody chain: ${mission.ledger_event_count} events (${mission.ledger_verified ? 'OK' : 'FAIL'})`}
            tone={mission.bundle_verification.verified && mission.ledger_verified ? 'emerald' : 'crimson'}
          />
        </div>
      </section>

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
                      <DecisionBadge decision={row.decision} />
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
                      {row.explanations.length > 0 ? (
                        <ul className="space-y-0.5">
                          {row.explanations.map((ex, i) => (
                            <li key={i} className="truncate font-mono-tech text-[#DCEAF2]" title={ex}>
                              • {ex}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <span className="font-mono-tech text-[#8194A5]">All gates clear</span>
                      )}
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
