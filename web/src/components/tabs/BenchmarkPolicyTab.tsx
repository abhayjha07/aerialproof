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

  return (
    <div className="space-y-6">
      {/* Synthetic Harness Disclosure + Summary KPIs */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sky-500/30 bg-sky-500/5 px-4 py-3 text-xs text-slate-200">
        <div className="flex items-start gap-2.5">
          <Info className="mt-0.5 h-4 w-4 flex-none text-sky-400" />
          <p>
            <strong>Adversarial Benchmark Scope:</strong> All precision, recall, F1, false-positive
            rate, and latency metrics below are measured on AerialProof&apos;s deterministic{' '}
            <code className="font-mono-tech text-sky-300">seed={benchmark.seed}</code> synthetic
            FloodNet-style UAV evaluation harness — not external operational combat imagery.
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
              ? 'Execute fresh 8-attack benchmark on live Python engine'
              : 'Live benchmark re-execution requires a connected FastAPI backend'
          }
          className={`inline-flex h-8 flex-none items-center gap-1.5 rounded border px-3 font-mono-tech text-xs font-medium ${
            mode === 'LIVE ENGINE'
              ? 'border-sky-500/50 bg-sky-500/15 text-sky-200 hover:bg-sky-500/25'
              : 'cursor-not-allowed border-slate-800 bg-[#0B0F17] text-slate-500'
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
            label="Overall Attack Detection Rate"
            value={`${(benchmark.overall_detection_rate * 100).toFixed(1)}%`}
            tone={benchmark.overall_detection_rate >= 0.9 ? 'emerald' : 'amber'}
          />
          <MetricTile
            label="Clean Calm-Water FPR"
            value={`${(benchmark.clean_water_false_positive_rate * 100).toFixed(2)}%`}
            sublabel="Must stay <= 15% on clean Water"
            tone={benchmark.clean_water_false_positive_rate <= 0.15 ? 'emerald' : 'crimson'}
          />
          <MetricTile
            label="Total Samples Evaluated"
            value={benchmark.total_samples}
            sublabel="Across clean + 8 attack runs"
          />
          <MetricTile
            label="Attack Vectors Covered"
            value={benchmark.scenarios.length}
            sublabel={`seed=${benchmark.seed}`}
            tone="sky"
          />
        </div>
      </section>

      {/* 8-Attack Detection Matrix */}
      <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
        <h2 className="mb-3 text-sm font-semibold text-slate-100">
          8-Vector Adversarial Detection Matrix
        </h2>
        <div
          tabIndex={0}
          role="region"
          aria-labelledby="benchmark-table-caption"
          className="overflow-x-auto rounded-lg border border-slate-800"
        >
          <table className="min-w-[920px] w-full border-collapse text-left font-mono-tech text-xs">
            <caption id="benchmark-table-caption" className="visually-hidden">
              Precision, recall, F1 score, and latency for each of the 8 attack vectors
            </caption>
            <thead className="bg-[#161F2E] text-[10px] uppercase tracking-wider text-slate-300">
              <tr>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5">Attack Vector</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5">Target Layer</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">Injected</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">TP</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">FP</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">FN</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">Precision</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">Recall</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">F1</th>
                <th scope="col" className="border-b border-slate-800 px-3 py-2.5 text-right">Latency (ms)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 bg-[#0B0F17]">
              {benchmark.scenarios.map((sc) => (
                <tr key={sc.attack_name} className="hover:bg-[#161F2E]/60">
                  <th scope="row" className="px-3 py-2 font-semibold text-sky-300">
                    {sc.attack_name}
                  </th>
                  <td className="px-3 py-2 text-slate-300">{sc.target_layer}</td>
                  <td className="px-3 py-2 text-right text-slate-200">{sc.injected_count}</td>
                  <td className="px-3 py-2 text-right text-emerald-300">{sc.true_positives}</td>
                  <td className="px-3 py-2 text-right text-slate-300">{sc.false_positives}</td>
                  <td className="px-3 py-2 text-right text-slate-300">{sc.false_negatives}</td>
                  <td className="px-3 py-2 text-right text-slate-100">{sc.precision.toFixed(3)}</td>
                  <td className="px-3 py-2 text-right text-slate-100">{sc.recall.toFixed(3)}</td>
                  <td
                    className={`px-3 py-2 text-right font-bold ${
                      sc.f1 >= 0.9 ? 'text-emerald-300' : 'text-amber-300'
                    }`}
                  >
                    {sc.f1.toFixed(3)}
                  </td>
                  <td className="px-3 py-2 text-right text-slate-300">
                    {sc.latency_ms.toFixed(1)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Stage Latencies + Active Policy-as-Code */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-6">
          <h2 className="mb-2 flex items-center gap-1.5 text-sm font-semibold text-slate-100">
            <Timer className="h-4 w-4 text-sky-400" />
            6-Stage Pipeline Latency Percentiles (ms)
          </h2>
          <div className="h-72 w-full rounded-lg border border-slate-800 bg-[#0B0F17] p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={stageChartData} margin={{ top: 10, right: 16, bottom: 32, left: 4 }}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis
                  dataKey="stage"
                  stroke="#94a3b8"
                  tick={{ fill: '#94a3b8', fontSize: 10 }}
                  angle={-15}
                  textAnchor="end"
                  height={52}
                />
                <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0B0F17',
                    borderColor: '#334155',
                    fontSize: '11px',
                    fontFamily: 'monospace',
                  }}
                />
                <Legend wrapperStyle={{ fontSize: '11px' }} />
                <Bar dataKey="p50_ms" name="p50 (ms)" fill="#38bdf8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="p95_ms" name="p95 (ms)" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-6">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              <FileCode2 className="h-4 w-4 text-emerald-400" />
              Active Policy-as-Code ({policy.policy_name} v{policy.policy_version})
            </h2>
            <TruncatedHash value={policyDigest} chars={12} label="policy_digest" />
          </div>

          <div className="space-y-3 font-mono-tech text-xs">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="rounded-lg border border-slate-800 bg-[#0B0F17] p-2.5">
                <div className="mb-1.5 text-[10px] font-semibold uppercase text-red-300">
                  Hard Fail Gates ({policy.hard_gates.length})
                </div>
                <ul className="space-y-0.5 text-[11px] text-slate-300">
                  {policy.hard_gates.map((g) => (
                    <li key={g}>• {g}</li>
                  ))}
                </ul>
              </div>
              <div className="rounded-lg border border-slate-800 bg-[#0B0F17] p-2.5">
                <div className="mb-1.5 text-[10px] font-semibold uppercase text-amber-300">
                  Manual Review Gates ({policy.review_gates.length})
                </div>
                <ul className="space-y-0.5 text-[11px] text-slate-300">
                  {policy.review_gates.map((g) => (
                    <li key={g}>• {g}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="max-h-44 overflow-auto rounded-lg border border-slate-800 bg-[#0B0F17] p-2.5">
              <div className="mb-1 text-[10px] uppercase text-slate-400">Canonical Thresholds</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[11px]">
                {Object.entries(policy.thresholds).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-2 border-b border-slate-800/50 py-0.5">
                    <span className="truncate text-slate-400">{k}</span>
                    <span className="text-sky-300">{String(v)}</span>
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
