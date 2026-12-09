import { FileCode2, Info, Play, Timer } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { WorkbenchMode } from '../../lib/dataClient';
import type { BenchmarkReport, PolicyConfig } from '../../types/aerialproof';
import { MetricTile, TruncatedHash } from '../StatusBadges';

export function BenchmarkPolicyTab({
  mode,
  benchmark,
  policy,
  policyDigest,
  onRunBenchmark,
  busyAction,
}: {
  mode: WorkbenchMode;
  benchmark: BenchmarkReport;
  policy: PolicyConfig;
  policyDigest: string;
  onRunBenchmark: () => void;
  busyAction: string | null;
}) {
  const stageChartData = benchmark.stage_latencies.map((s) => ({
    stage: s.stage_name.replace(/^stage\d+_/, '').replace(/_/g, ' '),
    p50_ms: Number(s.p50_ms.toFixed(2)),
    p95_ms: Number(s.p95_ms.toFixed(2)),
    mean_ms: Number(s.mean_ms.toFixed(2)),
  }));
  const renderScores = (
    scenarios: BenchmarkReport['scenarios'],
    field: 'detector' | 'policy_escalation',
    caption: string,
  ) => (
    <div className="overflow-x-auto rounded-md border border-white/10">
      <table className="w-full min-w-[630px] border-collapse text-left font-mono-tech text-xs">
        <caption className="visually-hidden">{caption}</caption>
        <thead className="bg-[#0E1722] text-[#A9B8C5]">
          <tr>{['Scenario', 'TP', 'FP', 'FN', 'TN', 'Precision', 'Recall', 'F1'].map(label => (
            <th key={label} scope="col" className="px-3 py-2">{label}</th>
          ))}</tr>
        </thead>
        <tbody className="divide-y divide-white/10">
          {scenarios.map(scenario => {
            const score = scenario[field];
            return (
              <tr key={scenario.attack_name}>
                <th scope="row" className="px-3 py-2 text-[#DCEAF2]">
                  {scenario.attack_name}
                  {field === 'detector' && (
                    <span className="block font-normal text-[#A9B8C5]">
                      {scenario.detector_signals.join(', ') || 'No attributable signal defined'}
                    </span>
                  )}
                </th>
                {score ? (
                  <>
                    {[score.true_positives, score.false_positives, score.false_negatives, score.true_negatives].map((n, i) => (
                      <td key={i} className="px-3 py-2">{n}</td>
                    ))}
                    {[score.precision, score.recall, score.f1].map((value, i) => (
                      <td key={i} className="px-3 py-2">{value?.toFixed(3) ?? 'Unavailable'}</td>
                    ))}
                  </>
                ) : <td colSpan={7} className="px-3 py-2">Unavailable</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  return (
    <div className="space-y-6">
      {/* Synthetic Harness Disclosure + Summary KPIs */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[rgba(19,200,232,0.28)] bg-[#0A1119] px-4 py-3 text-xs text-[#DCEAF2]">
        <div className="flex items-start gap-2.5">
          <Info className="mt-0.5 h-4 w-4 flex-none text-[#13C8E8]" />
          <p>
            <strong>Adversarial Benchmark Scope:</strong> Per-scenario metrics below are measured on AerialProof&apos;s seeded{' '}
            <code className="font-mono-tech text-[#13C8E8]">seed={benchmark.seed}</code> synthetic
            FloodNet-style UAV evaluation harness. These are single-seed synthetic baseline checks; Phase 5 multi-seed curves, AUROC, and bootstrap 95% CIs are pending.
          </p>
        </div>

        <button
          type="button"
          aria-disabled={mode !== 'LIVE ENGINE' || busyAction !== null}
          onClick={() => {
            if (mode === 'LIVE ENGINE' && busyAction === null) {
              onRunBenchmark();
            }
          }}
          title={
            mode === 'LIVE ENGINE'
              ? 'Execute fresh benchmark on live Python engine'
              : 'Live benchmark re-execution requires a connected FastAPI backend'
          }
          className={`inline-flex h-8 flex-none items-center gap-1.5 rounded border px-3 font-mono-tech text-xs font-medium ${
            mode === 'LIVE ENGINE'
              ? 'border-[#13C8E8]/55 bg-[#13C8E8]/15 text-[#DCEAF2] hover:bg-[#13C8E8]/25'
              : 'cursor-not-allowed border-[rgba(220,234,242,0.08)] bg-[#05090E] text-[#8194A5]'
          }`}
        >
          <Play className="h-3.5 w-3.5" />
          {busyAction === 'run-benchmark'
            ? 'Benchmarking…'
            : mode === 'LIVE ENGINE'
              ? 'Run Live Benchmark'
              : 'Run Benchmark (Live Mode Only)'}
        </button>
      </div>

      {benchmark.scoring_version !== 2 ? (
        <p role="status">This benchmark uses legacy scoring. Run a fresh benchmark with the updated engine.</p>
      ) : <>
        <section aria-label="Benchmark summary" className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <MetricTile
            label="Clean calm-water policy escalations"
            value={benchmark.clean_water_total ? `${benchmark.clean_water_escalations}/${benchmark.clean_water_total}` : 'Unavailable'}
            sublabel="Escalated images out of all calm-water images in the clean run"
          />
          <MetricTile label="Image evaluations" value={benchmark.total_samples} sublabel="Across all synthetic runs" />
          <MetricTile label="Scenarios" value={benchmark.scenarios.length} sublabel={`seed=${benchmark.seed}`} />
        </section>

        <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
          <h2 className="font-display text-sm font-semibold">Per-image detector performance</h2>
          <p className="text-xs text-[#A9B8C5]">
            Only the listed signals count. Positives carry the scenario label. Negatives are the other images in that run.
            Precision uses flagged images, recall uses labeled positives, and F1 uses 2TP / (2TP + FP + FN).
            Rates with a zero denominator are unavailable.
          </p>
          {renderScores(benchmark.statistical_detection, 'detector', 'Synthetic per-image detector performance')}
        </section>
        <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
          <h2 className="font-display text-sm font-semibold">Per-image policy escalation</h2>
          <p className="text-xs text-[#A9B8C5]">
            Any decision other than Verified for Review counts on either class, including decisions affected by batch-wide flags.
            These counts describe review workload.
          </p>
          {renderScores(benchmark.scenarios.filter(s => s.batch_shift_detected !== null), 'policy_escalation', 'Synthetic per-image policy escalation')}
        </section>
        <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
          <h2 className="font-display text-sm font-semibold">Deterministic integrity checks</h2>
          <p className="text-xs text-[#A9B8C5]">How often each named check flagged the injected and clean cases in this run.</p>
          <ul className="space-y-2 text-xs">
            {benchmark.deterministic_checks.map(({attack_name, integrity_check: check}) => check && (
              <li key={attack_name}>
                <strong>{attack_name}</strong> ({check.signal}) ·
                Injected {check.injected_rejections}/{check.injected_total} flagged ·
                Clean {check.clean_rejections}/{check.clean_total} flagged
              </li>
            ))}
          </ul>
        </section>
        <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
          <h2 className="font-display text-sm font-semibold">Batch shift</h2>
          <p className="text-xs text-[#A9B8C5]">One shift outcome per synthetic run.</p>
          <ul className="space-y-1 text-xs">
            <li>Clean baseline · {benchmark.clean_batch_shift_detected ? 'Shift flagged' : 'No shift flagged'}</li>
            {benchmark.scenarios.filter(s => s.batch_shift_detected !== null).map(s => (
              <li key={s.attack_name}>{s.attack_name} · {s.batch_shift_detected ? 'Shift flagged' : 'No shift flagged'}</li>
            ))}
          </ul>
        </section>
      </>}

      {/* Stage Latencies + Active Policy-as-Code */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="ws-panel rounded-lg p-4 lg:col-span-6">
          <h2 className="mb-2 flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
            <Timer className="h-4 w-4 text-[#13C8E8]" />
            6-Stage Pipeline Latency Percentiles (ms)
          </h2>
          <div className="ws-inset h-72 w-full rounded-md p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={stageChartData} margin={{ top: 10, right: 16, bottom: 32, left: 4 }}>
                <CartesianGrid stroke="#0E1722" strokeDasharray="3 3" />
                <XAxis
                  dataKey="stage"
                  stroke="#8194A5"
                  tick={{ fill: '#8194A5', fontSize: 10 }}
                  angle={-15}
                  textAnchor="end"
                  height={52}
                />
                <YAxis stroke="#8194A5" tick={{ fill: '#8194A5', fontSize: 10 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#05090E',
                    borderColor: 'rgba(19, 200, 232, 0.25)',
                    color: '#DCEAF2',
                    fontSize: '11px',
                    fontFamily: 'monospace',
                  }}
                />
                <Legend wrapperStyle={{ fontSize: '11px', color: '#8194A5' }} />
                <Bar dataKey="p50_ms" name="p50 (ms)" fill="#13C8E8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="p95_ms" name="p95 (ms)" fill="#E6A74B" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="ws-panel rounded-lg p-4 lg:col-span-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
              <FileCode2 className="h-4 w-4 text-[#18C29C]" />
              Active Policy-as-Code ({policy.policy_name} v{policy.policy_version})
            </h2>
            <TruncatedHash value={policyDigest} chars={12} label="policy_digest" />
          </div>

          <div className="space-y-3 font-mono-tech text-xs">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="ws-inset rounded-md p-2.5">
                <div className="mb-1.5 text-[10px] font-semibold uppercase text-[#E35D5B]">
                  Hard Fail Gates ({policy.hard_gates.length})
                </div>
                <ul className="space-y-0.5 text-[11px] text-[#DCEAF2]">
                  {policy.hard_gates.map((g) => (
                    <li key={g}>• {g}</li>
                  ))}
                </ul>
              </div>
              <div className="ws-inset rounded-md p-2.5">
                <div className="mb-1.5 text-[10px] font-semibold uppercase text-[#E6A74B]">
                  Manual Review Gates ({policy.review_gates.length})
                </div>
                <ul className="space-y-0.5 text-[11px] text-[#DCEAF2]">
                  {policy.review_gates.map((g) => (
                    <li key={g}>• {g}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="ws-inset max-h-44 overflow-auto rounded-md p-2.5">
              <div className="mb-1 text-[10px] uppercase text-[#8194A5]">Canonical Thresholds</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px]">
                {Object.entries(policy.thresholds).map(([k, v]) => (
                  <div
                    key={k}
                    className="flex justify-between gap-2 border-b border-[rgba(220,234,242,0.06)] py-0.5"
                  >
                    <span className="truncate text-[#8194A5]">{k}</span>
                    <span className="text-[#13C8E8]">{String(v)}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
