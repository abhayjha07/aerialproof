import {
  ArrowRight,
  Cpu,
  Download,
  FileSearch,
  GitBranch,
  ShieldCheck,
  TableProperties,
} from 'lucide-react';
import type { ActiveWorkspaceData } from '../lib/dataClient';
import { AXIS_LABELS, AXIS_ORDER } from './StatusBadges';
import type { WorkbenchTabId } from './WorkbenchHeader';
import Lightfall from './backgrounds/Lightfall';

export function HeroLanding({
  workspace,
  onEnterWorkspace,
  onSelectMission,
}: {
  workspace: ActiveWorkspaceData;
  onEnterWorkspace: (initialTab?: WorkbenchTabId) => void;
  onSelectMission: (missionId: string) => void;
}) {
  const { missionDetail, modelAudit, benchmark, dag, policy, policyDigest } = workspace;
  const policyReport = missionDetail.policy_report;

  const verifiedCount = policyReport.decision_counts.VERIFIED_FOR_REVIEW ?? 0;
  const reviewCount = policyReport.decision_counts.MANUAL_REVIEW_REQUIRED ?? 0;
  const insufficientCount = policyReport.decision_counts.INSUFFICIENT_EVIDENCE ?? 0;
  const quarantinedCount = policyReport.quarantined_contributors.length;

  return (
    <div className="relative min-h-screen overflow-hidden bg-[#05090E] text-[#DCEAF2]">
      {/* Single isolated Lightfall WebGL 2 shader background — Hero View ONLY */}
      <div className="pointer-events-none absolute inset-0 z-0">
        <Lightfall
          colors={['#13C8E8', '#087F9B', '#DCEAF2', '#E6A74B']}
          backgroundColor="#05090E"
          backgroundGlow={0.06}
          bloom={0.18}
          density={0.6}
          depth={0.65}
          fade={0.15}
          glow={0.55}
          headGlow={0.35}
          holdToWarp={false}
          intro={true}
          mouseInteraction={false}
          opacity={0.45}
          paused={false}
          speed={0.15}
          streakCount={3}
          streakLength={1.1}
          streakWidth={0.65}
          twinkle={0.12}
          zoom={3}
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-gradient-to-b from-[#05090E]/45 via-[#05090E]/75 to-[#05090E]"
        />
      </div>

      {/* Foreground Content */}
      <div className="relative z-10 mx-auto flex min-h-screen max-w-[1440px] flex-col justify-between px-4 py-6 sm:px-8 sm:py-8">
        {/* Top Workstation Telemetry Bar */}
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[rgba(220,234,242,0.08)] pb-4">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-mono-tech text-xs font-semibold tracking-wider text-[#13C8E8]">
              AERIALPROOF // EVIDENCE WORKSTATION
            </span>
            {workspace.mode === 'LIVE ENGINE' ? (
              <span className="inline-flex items-center gap-1.5 rounded border border-[#18C29C]/40 bg-[#18C29C]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#18C29C]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#18C29C]" aria-hidden="true" />
                LIVE ENGINE
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded border border-[#13C8E8]/40 bg-[#13C8E8]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#13C8E8]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#13C8E8]" aria-hidden="true" />
                STATIC DEMO
              </span>
            )}
            <span className="rounded border border-[rgba(220,234,242,0.08)] bg-[#0A1119] px-2 py-0.5 font-mono-tech text-[11px] text-[#8194A5]">
              policy v{policy.policy_version} · {policyDigest.slice(0, 12)}…
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="hero-mission-select" className="visually-hidden">
              Active Mission
            </label>
            <select
              id="hero-mission-select"
              value={workspace.currentMissionId}
              onChange={(e) => onSelectMission(e.target.value)}
              className="h-8 rounded border border-[rgba(19,200,232,0.18)] bg-[#0A1119] px-2.5 font-mono-tech text-xs text-[#DCEAF2]"
            >
              {workspace.missions.map((m) => (
                <option key={m.mission_id} value={m.mission_id}>
                  {m.mission_id} · {m.mission_name}
                </option>
              ))}
            </select>

            <a
              href={workspace.bundleDownloadUrl}
              download={`${workspace.currentMissionId}.aproof`}
              className="inline-flex h-8 items-center gap-1.5 rounded border border-[rgba(19,200,232,0.22)] bg-[#0A1119] px-3 font-mono-tech text-xs font-medium text-[#DCEAF2] hover:border-[#13C8E8] hover:bg-[#0E1722]"
            >
              <Download className="h-3.5 w-3.5 text-[#13C8E8]" aria-hidden="true" />
              Download .aproof
            </a>
          </div>
        </header>

        {/* Central Hero Briefing & Live Mission Telemetry */}
        <main className="my-auto py-8">
          <div className="max-w-4xl">
            <div className="mb-3 inline-flex items-center gap-2 rounded border border-[rgba(19,200,232,0.22)] bg-[#0A1119]/90 px-2.5 py-1 font-mono-tech text-[11px] text-[#8194A5]">
              <span className="text-[#13C8E8]">MISSION LOADED</span>
              <span>·</span>
              <span className="text-[#DCEAF2]">{missionDetail.mission_id}</span>
              <span>·</span>
              <span>{missionDetail.mission_name}</span>
            </div>

            <h1 className="font-display text-3xl font-bold leading-tight text-[#DCEAF2] sm:text-5xl">
              Tamper-Evident Evidence Integrity &amp; Cryptographic Provenance
            </h1>

            <p className="mt-4 max-w-3xl text-sm leading-relaxed text-[#8194A5] sm:text-base">
              Deterministic 6-stage assurance across sensor JPEG/ELA/SRM forensics, UAV trajectory
              kinematics, Ledoit-Wolf OOD &amp; Confident Learning dataset audits, ONNX model identity
              verification, and client-side RFC 8785 JCS + Ed25519 + RFC 6962 Merkle chain validation.
            </p>

            {/* Action Bar */}
            <div className="mt-7 flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={() => onEnterWorkspace('triage')}
                className="inline-flex h-10 items-center gap-2 rounded border border-[#13C8E8] bg-[#13C8E8]/15 px-5 font-mono-tech text-xs font-semibold uppercase tracking-wide text-[#DCEAF2] transition-colors hover:bg-[#13C8E8]/25"
              >
                Enter Analysis Workspace
                <ArrowRight className="h-4 w-4 text-[#13C8E8]" aria-hidden="true" />
              </button>

              <button
                type="button"
                onClick={() => onEnterWorkspace('forensics')}
                className="inline-flex h-10 items-center gap-1.5 rounded border border-[rgba(220,234,242,0.12)] bg-[#0A1119] px-3.5 font-mono-tech text-xs text-[#DCEAF2] transition-colors hover:border-[#13C8E8]/50 hover:bg-[#0E1722]"
              >
                <FileSearch className="h-3.5 w-3.5 text-[#13C8E8]" aria-hidden="true" />
                Forensics Canvas
              </button>

              <button
                type="button"
                onClick={() => onEnterWorkspace('provenance')}
                className="inline-flex h-10 items-center gap-1.5 rounded border border-[rgba(220,234,242,0.12)] bg-[#0A1119] px-3.5 font-mono-tech text-xs text-[#DCEAF2] transition-colors hover:border-[#13C8E8]/50 hover:bg-[#0E1722]"
              >
                <GitBranch className="h-3.5 w-3.5 text-[#18C29C]" aria-hidden="true" />
                Provenance &amp; Tamper Lab
              </button>

              <button
                type="button"
                onClick={() => onEnterWorkspace('model')}
                className="inline-flex h-10 items-center gap-1.5 rounded border border-[rgba(220,234,242,0.12)] bg-[#0A1119] px-3.5 font-mono-tech text-xs text-[#DCEAF2] transition-colors hover:border-[#13C8E8]/50 hover:bg-[#0E1722]"
              >
                <Cpu className="h-3.5 w-3.5 text-[#13C8E8]" aria-hidden="true" />
                ONNX Audit
              </button>

              <button
                type="button"
                onClick={() => onEnterWorkspace('benchmark')}
                className="inline-flex h-10 items-center gap-1.5 rounded border border-[rgba(220,234,242,0.12)] bg-[#0A1119] px-3.5 font-mono-tech text-xs text-[#DCEAF2] transition-colors hover:border-[#13C8E8]/50 hover:bg-[#0E1722]"
              >
                <TableProperties className="h-3.5 w-3.5 text-[#E6A74B]" aria-hidden="true" />
                Benchmark Suites
              </button>
              <button
                type="button"
                onClick={() => onEnterWorkspace('live-inspect')}
                className="inline-flex h-10 items-center gap-1.5 rounded border border-[#13C8E8]/55 bg-[#13C8E8]/15 px-3.5 font-mono-tech text-xs font-semibold text-[#DCEAF2] transition-colors hover:bg-[#13C8E8]/25"
              >
                <FileSearch className="h-3.5 w-3.5 text-[#13C8E8]" aria-hidden="true" />
                Inspect Your File
              </button>
            </div>
          </div>

          {/* Grounded Real Mission Telemetry Panel (100% real data from workspace) */}
          <section
            aria-label="Loaded Mission Cryptographic & Assurance Telemetry"
            className="ws-corner-ticks mt-10 rounded-lg border border-[rgba(19,200,232,0.18)] bg-[#0A1119]/92 p-4 sm:p-5"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[rgba(220,234,242,0.08)] pb-2.5">
              <div className="flex items-center gap-2 font-mono-tech text-xs font-semibold text-[#DCEAF2]">
                <ShieldCheck className="h-4 w-4 text-[#18C29C]" aria-hidden="true" />
                Loaded Mission Telemetry Snapshot
              </div>
              <div className="font-mono-tech text-[11px] text-[#8194A5]">
                Vectors injected ({missionDetail.enabled_attacks.length}):{' '}
                <span className="text-[#DCEAF2]">
                  {missionDetail.enabled_attacks.length > 0
                    ? missionDetail.enabled_attacks.join(', ')
                    : 'none (clean baseline)'}
                </span>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <div className="ws-inset rounded p-3">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#8194A5]">
                  Mission Samples
                </div>
                <div className="mt-1 font-mono-tech text-xl font-semibold text-[#13C8E8]">
                  {policyReport.total_samples}
                </div>
                <div className="mt-0.5 font-mono-tech text-[11px] text-[#8194A5]">
                  V:{verifiedCount} · R:{reviewCount} · F:{insufficientCount}
                </div>
              </div>

              <div className="ws-inset rounded p-3">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#8194A5]">
                  Bundle Custody
                </div>
                <div
                  className={`mt-1 font-mono-tech text-xl font-semibold ${
                    dag.bundle_verification.verified ? 'text-[#18C29C]' : 'text-[#E35D5B]'
                  }`}
                >
                  {dag.bundle_verification.status}
                </div>
                <div className="mt-0.5 font-mono-tech text-[11px] text-[#8194A5]">
                  {dag.bundle_verification.node_count} signed DAG nodes
                </div>
              </div>

              <div className="ws-inset rounded p-3">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#8194A5]">
                  Signed custody ledger
                </div>
                <div
                  className={`mt-1 font-mono-tech text-xl font-semibold ${
                    missionDetail.ledger_verified ? 'text-[#18C29C]' : 'text-[#E35D5B]'
                  }`}
                >
                  {missionDetail.ledger_verified ? 'CHAIN OK' : 'BROKEN'}
                </div>
                <div className="mt-0.5 font-mono-tech text-[11px] text-[#8194A5]">
                  {missionDetail.ledger_event_count} hash-chained rows
                </div>
              </div>

              <div className="ws-inset rounded p-3">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#8194A5]">
                  Quarantined Contribs
                </div>
                <div
                  className={`mt-1 font-mono-tech text-xl font-semibold ${
                    quarantinedCount > 0 ? 'text-[#E35D5B]' : 'text-[#18C29C]'
                  }`}
                >
                  {quarantinedCount}
                </div>
                <div className="mt-0.5 truncate font-mono-tech text-[11px] text-[#8194A5]">
                  {quarantinedCount > 0
                    ? policyReport.quarantined_contributors.join(', ')
                    : '0 flagged ≥ threshold'}
                </div>
              </div>

              <div className="ws-inset rounded p-3">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#8194A5]">
                  ONNX Reliability
                </div>
                <div className="mt-1 font-mono-tech text-xl font-semibold text-[#18C29C]">
                  {(modelAudit.model_reliability_score * 100).toFixed(1)}%
                </div>
                <div className="mt-0.5 truncate font-mono-tech text-[11px] text-[#8194A5]">
                  ID {modelAudit.identity.composite_model_id.slice(0, 12)}…
                </div>
              </div>

              <div className="ws-inset rounded p-3">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#8194A5]">
                  Adversarial Harness
                </div>
                <div className="mt-1 font-mono-tech text-xl font-semibold text-[#13C8E8]">
                  {benchmark.deterministic_guarantees.length} deterministic checks
                </div>
                <div className="mt-0.5 font-mono-tech text-[11px] text-[#8194A5]">
                  {benchmark.statistical_detection.length} single-seed statistical scenarios
                </div>
              </div>
            </div>

            {/* 5 Uncoupled Axes Quick Strip */}
            <div className="mt-3 grid grid-cols-1 gap-2 border-t border-[rgba(220,234,242,0.08)] pt-3 sm:grid-cols-5">
              {AXIS_ORDER.map((axis) => {
                const stats = policyReport.axis_summary[axis];
                const meta = AXIS_LABELS[axis];
                return (
                  <div
                    key={axis}
                    className="flex items-center justify-between rounded border border-[rgba(220,234,242,0.06)] bg-[#05090E]/90 px-2.5 py-1.5 font-mono-tech text-[11px]"
                  >
                    <span className="truncate text-[#8194A5]" title={meta.label}>
                      [{meta.short}] {meta.label}
                    </span>
                    <span className="ml-2 text-[#DCEAF2]">
                      {(stats.mean_diagnostic_score * 100).toFixed(0)}%
                    </span>
                  </div>
                );
              })}
            </div>
          </section>
        </main>

        {/* Bottom Notice */}
        <footer className="border-t border-[rgba(220,234,242,0.08)] pt-3 font-mono-tech text-[11px] text-[#8194A5]">
          {policy.audit_status_notice} · Deterministic RFC 8785 JCS + Ed25519 + RFC 6962 Merkle
          audit · WebGL 2 background active only in Hero briefing.
        </footer>
      </div>
    </div>
  );
}
