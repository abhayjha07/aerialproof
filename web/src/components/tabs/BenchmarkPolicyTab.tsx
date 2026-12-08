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
  const renderSuite = (scenarios: BenchmarkReport['scenarios'], caption: string) => (
    <div className="overflow-x-auto rounded-md border border-[rgba(220,234,242,0.08)]">
      <table className="min-w-[780px] w-full border-collapse text-left font-mono-tech text-xs">
        <caption className="visually-hidden">{caption}</caption>
        <thead className="bg-[#0E1722] text-[10px] uppercase tracking-wider text-[#8194A5]"><tr>
          <th className="px-3 py-2.5">Scenario</th><th className="px-3 py-2.5">Target Layer</th>
          <th className="px-3 py-2.5 text-right">n</th><th className="px-3 py-2.5 text-right">TP</th>
          <th className="px-3 py-2.5 text-right">FP</th><th className="px-3 py-2.5 text-right">FN</th>
          <th className="px-3 py-2.5 text-right">Precision</th><th className="px-3 py-2.5 text-right">Recall</th>
          <th className="px-3 py-2.5 text-right">Detection</th><th className="px-3 py-2.5 text-right">F1</th><th className="px-3 py-2.5 text-right">Latency (ms)</th>
        </tr></thead>
        <tbody className="divide-y divide-[rgba(220,234,242,0.06)] bg-[#05090E]">
          {scenarios.map((sc) => <tr key={sc.attack_name} className="hover:bg-[#0E1722]">
            <th scope="row" className="px-3 py-2 font-semibold text-[#13C8E8]">{sc.attack_name}</th>
            <td className="px-3 py-2 text-[#8194A5]">{sc.target_layer}</td>
            <td className="px-3 py-2 text-right text-[#DCEAF2]">{sc.n}</td>
            <td className="px-3 py-2 text-right text-[#18C29C]">{sc.true_positives}</td>
            <td className="px-3 py-2 text-right text-[#8194A5]">{sc.false_positives}</td>
            <td className="px-3 py-2 text-right text-[#8194A5]">{sc.false_negatives}</td>
            <td className="px-3 py-2 text-right text-[#DCEAF2]">{sc.precision.toFixed(3)}</td>
            <td className="px-3 py-2 text-right text-[#DCEAF2]">{sc.recall.toFixed(3)}</td>
            <td className="px-3 py-2 text-right text-[#18C29C]">{sc.recall.toFixed(3)}</td>
            <td className="px-3 py-2 text-right font-bold text-[#DCEAF2]">{sc.f1.toFixed(3)}</td>
            <td className="px-3 py-2 text-right text-[#8194A5]">{sc.latency_ms.toFixed(1)}</td>
          </tr>)}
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

      <section aria-label="Benchmark Summary KPIs">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <MetricTile
            label="Clean Calm-Water FPR"
            value={`${(benchmark.clean_water_false_positive_rate * 100).toFixed(2)}%`}
            sublabel="Seeded synthetic calm-water baseline"
            tone={benchmark.clean_water_false_positive_rate <= 0.15 ? 'emerald' : 'crimson'}
          />
          <MetricTile
            label="Total Samples Evaluated"
            value={benchmark.total_samples}
            sublabel="Across clean + attack runs"
          />
          <MetricTile
            label="Attack Vectors Covered"
            value={benchmark.deterministic_guarantees.length + benchmark.statistical_detection.length}
            sublabel={`seed=${benchmark.seed}`}
            tone="sky"
          />
        </div>
      </section>

      <div className="grid gap-6 xl:grid-cols-2">
        <section className="ws-panel ws-corner-ticks space-y-3 rounded-lg p-4">
          <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">Deterministic Guarantees (By Construction)</h2>
          <p className="text-xs text-[#8194A5]">Deterministic (by construction): detection rate of 1.000 is expected for these cryptographic and identity integrity checks.</p>
          {renderSuite(benchmark.deterministic_guarantees, 'Deterministic guarantees (by construction)')}
        </section>
        <section className="ws-panel ws-corner-ticks space-y-3 rounded-lg p-4">
          <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">Statistical Detection (Synthetic Baseline — Curves &amp; CIs Pending Phase 5)</h2>
          {renderSuite(benchmark.statistical_detection, 'Statistical detection synthetic baseline')}
          <p className="text-xs text-[#8194A5]">Single-seed synthetic baseline checks; Phase 5 multi-seed curves, AUROC, and bootstrap 95% CIs are pending.</p>
        </section>
      </div>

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
