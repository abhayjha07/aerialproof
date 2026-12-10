import { useEffect, useRef, useState } from 'react';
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
import type {
  AggregatedScenarioResult,
  BenchmarkReport,
  EvaluationProtocolReport,
  PolicyConfig,
  ScenarioDenominators,
  UncertaintyEstimate,
} from '../../types/aerialproof';
import { MetricTile, TruncatedHash } from '../StatusBadges';

function isValidEvaluationReport(value: unknown): value is EvaluationProtocolReport {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const r = value as Partial<EvaluationProtocolReport>;
  return (
    r.protocol_version === 'ap19.v1' &&
    Array.isArray(r.seeds) &&
    Boolean(r.population) &&
    Boolean(r.held_out_summary) &&
    Array.isArray(r.statistical_detection) &&
    Array.isArray(r.deterministic_checks) &&
    Array.isArray(r.per_seed)
  );
}

function UnavailableBadge({ title }: { title?: string | null }) {
  return (
    <span
      title={title ?? undefined}
      className="inline-block rounded border border-[#E6A74B]/40 bg-[#E6A74B]/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold uppercase tracking-wide text-[#E6A74B]"
    >
      Unavailable
    </span>
  );
}

function formatRateCell(value: number | null | undefined, denominator?: number | null) {
  if (value === null || value === undefined) {
    return <UnavailableBadge title={denominator === 0 ? 'Denominator is zero (0/0)' : undefined} />;
  }
  const formatted = value.toFixed(3);
  return denominator !== null && denominator !== undefined ? `${formatted} (n=${denominator})` : formatted;
}

function formatDenominatorsCell(denoms: ScenarioDenominators | null | undefined): string {
  if (!denoms || denoms.positive_denominator === null || denoms.negative_denominator === null) {
    return '—';
  }
  return `${denoms.positive_denominator} pos / ${denoms.negative_denominator} neg`;
}

function formatUncertaintyCell(u: UncertaintyEstimate) {
  if (u.available && u.lower !== null && u.upper !== null) {
    return (
      <span>
        [{u.lower.toFixed(3)}, {u.upper.toFixed(3)}]
        <span className="block text-[10px] text-[#8194A5]">
          {u.method ?? 'wilson_95'} · {u.independent_units} orig
        </span>
      </span>
    );
  }
  return (
    <span title={u.unavailable_reason ?? undefined}>
      <UnavailableBadge title={u.unavailable_reason} />
      <span className="mt-0.5 block text-[10px] text-[#8194A5]">
        {u.independent_units} eligible orig / {u.total_observations} obs
      </span>
    </span>
  );
}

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
  const [multiSeedReport, setMultiSeedReport] = useState<EvaluationProtocolReport | null>(null);
  const [multiSeedStatus, setMultiSeedStatus] = useState<'loading' | 'loaded' | 'unavailable'>('loading');
  const [viewSelection, setViewSelection] = useState<'auto' | 'multi' | 'single'>('auto');
  const initialBenchmarkRef = useRef<BenchmarkReport>(benchmark);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    fetch('./demo/evaluation_report.json', { signal: controller.signal })
      .then(async (resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const parsed: unknown = await resp.json();
        if (!isValidEvaluationReport(parsed)) {
          throw new Error('Invalid evaluation report schema');
        }
        if (active) {
          setMultiSeedReport(parsed);
          setMultiSeedStatus('loaded');
        }
      })
      .catch(() => {
        if (active && !controller.signal.aborted) {
          setMultiSeedReport(null);
          setMultiSeedStatus('unavailable');
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, []);

  useEffect(() => {
    if (benchmark !== initialBenchmarkRef.current) {
      initialBenchmarkRef.current = benchmark;
      setViewSelection('single');
    }
  }, [benchmark]);

  const showMultiSeed = multiSeedReport !== null && viewSelection !== 'single';
  const displayedLatencies =
    showMultiSeed && multiSeedReport.per_seed[0]?.stage_latencies.length
      ? multiSeedReport.per_seed[0].stage_latencies
      : benchmark.stage_latencies;

  const stageChartData = displayedLatencies.map((s) => ({
    stage: s.stage_name.replace(/^stage\d+_/, '').replace(/_/g, ' '),
    p50_ms: Number(s.p50_ms.toFixed(2)),
    p95_ms: Number(s.p95_ms.toFixed(2)),
    mean_ms: Number(s.mean_ms.toFixed(2)),
  }));

  const renderSingleSeedScores = (
    scenarios: BenchmarkReport['scenarios'],
    field: 'detector' | 'policy_escalation',
    caption: string,
  ) => (
    <div className="overflow-x-auto rounded-md border border-white/10">
      <table className="w-full min-w-[630px] border-collapse text-left font-mono-tech text-xs">
        <caption className="visually-hidden">{caption}</caption>
        <thead className="bg-[#0E1722] text-[#A9B8C5]">
          <tr>
            {['Scenario', 'TP', 'FP', 'FN', 'TN', 'Precision', 'Recall', 'F1'].map((label) => (
              <th key={label} scope="col" className="px-3 py-2">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-white/10">
          {scenarios.map((scenario) => {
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
                    {[score.true_positives, score.false_positives, score.false_negatives, score.true_negatives].map(
                      (n, i) => (
                        <td key={i} className="px-3 py-2">
                          {n}
                        </td>
                      ),
                    )}
                    {[score.precision, score.recall, score.f1].map((value, i) => (
                      <td key={i} className="px-3 py-2">
                        {value !== null && value !== undefined ? value.toFixed(3) : <UnavailableBadge />}
                      </td>
                    ))}
                  </>
                ) : (
                  <td colSpan={7} className="px-3 py-2">
                    <UnavailableBadge />
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  const renderMultiSeedScores = (
    scenarios: AggregatedScenarioResult[],
    field: 'detector' | 'policy_escalation',
    caption: string,
  ) => {
    const showCi = field === 'detector';
    const headers = [
      'Scenario',
      'TP',
      'FP',
      'FN',
      'TN',
      'Pos / Neg Denom',
      'Precision',
      'Recall',
      'F1',
      ...(showCi ? ['95% CI (Eligible Originals)'] : []),
    ];
    return (
      <div className="overflow-x-auto rounded-md border border-white/10">
        <table className="w-full min-w-[780px] border-collapse text-left font-mono-tech text-xs">
          <caption className="visually-hidden">{caption}</caption>
          <thead className="bg-[#0E1722] text-[#A9B8C5]">
            <tr>
              {headers.map((label) => (
                <th key={label} scope="col" className="px-3 py-2">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-white/10">
            {scenarios.map((scenario) => {
              const score = scenario[field];
              const denoms = field === 'detector' ? scenario.detector_denominators : scenario.policy_denominators;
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
                      {[
                        score.true_positives,
                        score.false_positives,
                        score.false_negatives,
                        score.true_negatives,
                      ].map((n, i) => (
                        <td key={i} className="px-3 py-2">
                          {n}
                        </td>
                      ))}
                      <td className="px-3 py-2 text-[#A9B8C5]">{formatDenominatorsCell(denoms)}</td>
                      <td className="px-3 py-2">
                        {formatRateCell(score.precision, denoms?.precision_denominator)}
                      </td>
                      <td className="px-3 py-2">
                        {formatRateCell(score.recall, denoms?.recall_denominator)}
                      </td>
                      <td className="px-3 py-2">{formatRateCell(score.f1)}</td>
                    </>
                  ) : (
                    <td colSpan={8} className="px-3 py-2">
                      <UnavailableBadge />
                    </td>
                  )}
                  {showCi ? <td className="px-3 py-2">{formatUncertaintyCell(scenario.uncertainty)}</td> : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Scope Banner, Report Source Switcher & Live Re-run Button */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[rgba(19,200,232,0.28)] bg-[#0A1119] px-4 py-3 text-xs text-[#DCEAF2]">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Info className="h-4 w-4 flex-none text-[#13C8E8]" />
            <span className="rounded border border-[#13C8E8]/40 bg-[#13C8E8]/10 px-2 py-0.5 font-mono-tech text-[10px] font-semibold uppercase tracking-wide text-[#13C8E8]">
              Local fixture benchmark
            </span>
            <span className="font-mono-tech text-[11px] text-[#A9B8C5]" data-testid="benchmark-report-label">
              {showMultiSeed
                ? `Displayed: Precomputed multi-seed evaluation (${multiSeedReport.protocol_version} · seeds ${multiSeedReport.seeds.join(', ')})`
                : `Displayed: Single-seed synthetic benchmark (seed=${benchmark.seed})${
                    multiSeedStatus === 'unavailable' ? ' · Multi-seed report unavailable' : ''
                  }`}
            </span>
          </div>
          <p className="text-[#A9B8C5]">
            {showMultiSeed
              ? `Multi-seed counts pool outcomes across repeated seeds (${multiSeedReport.seeds.join(', ')}) as descriptive counts only; repeated seeds and derived burst/crop frames do not add independent original images.`
              : `Single-seed evaluation on AerialProof's seeded (seed=${benchmark.seed}) local fixture harness. Not operational field accuracy.`}
          </p>
        </div>

        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {multiSeedReport !== null ? (
            <button
              type="button"
              onClick={() => setViewSelection(showMultiSeed ? 'single' : 'multi')}
              className="inline-flex min-h-8 max-w-full flex-none items-center rounded border border-white/15 bg-[#05090E] px-3 py-1 text-left font-mono-tech text-xs text-[#DCEAF2] hover:border-[#13C8E8]/50"
            >
              {showMultiSeed
                ? `Show single-seed (seed=${benchmark.seed})`
                : `Show multi-seed (${multiSeedReport.protocol_version})`}
            </button>
          ) : null}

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
                ? 'Execute fresh single-seed benchmark on live Python engine'
                : 'Live benchmark re-execution requires a connected FastAPI backend'
            }
            className={`inline-flex min-h-8 max-w-full flex-none items-center gap-1.5 rounded border px-3 py-1 text-left font-mono-tech text-xs font-medium ${
              mode === 'LIVE ENGINE'
                ? 'border-[#13C8E8]/55 bg-[#13C8E8]/15 text-[#DCEAF2] hover:bg-[#13C8E8]/25'
                : 'cursor-not-allowed border-[rgba(220,234,242,0.08)] bg-[#05090E] text-[#8194A5]'
            }`}
          >
            <Play className="h-3.5 w-3.5 shrink-0" />
            {busyAction === 'run-benchmark'
              ? 'Benchmarking…'
              : mode === 'LIVE ENGINE'
                ? 'Run Live Benchmark'
                : 'Run Benchmark (Live Mode Only)'}
          </button>
        </div>
      </div>

      {showMultiSeed ? (
        <>
          {/* Multi-Seed AP-19 Summary KPIs */}
          <section aria-label="Multi-seed evaluation summary" className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <MetricTile
              label="Protocol version"
              value={multiSeedReport.protocol_version}
              sublabel={`Seeds: ${multiSeedReport.seeds.join(', ')}`}
            />
            <MetricTile
              label="Original images (independent)"
              value={multiSeedReport.population.independent_source_count}
              sublabel={`${multiSeedReport.population.independent_aerial_source_count} aerial + ${multiSeedReport.population.independent_ood_source_count} OOD · ${multiSeedReport.population.fixture_mode}`}
            />
            <MetricTile
              label="Derived samples across seeds"
              value={multiSeedReport.population.total_derived_samples_across_seeds}
              sublabel={`${multiSeedReport.population.derived_model_train_views_per_seed} train views + ${multiSeedReport.population.derived_mission_candidates_per_seed} cands / seed`}
            />
            <MetricTile
              label="Clean calm-water escalations"
              value={
                multiSeedReport.clean_water_total
                  ? `${multiSeedReport.clean_water_escalations_total}/${multiSeedReport.clean_water_total}`
                  : 'Unavailable'
              }
              sublabel={`Descriptive rate: ${
                multiSeedReport.clean_water_escalation_rate !== null
                  ? multiSeedReport.clean_water_escalation_rate.toFixed(3)
                  : 'Unavailable'
              } · CI ${
                multiSeedReport.clean_water_uncertainty.available
                  ? `[${multiSeedReport.clean_water_uncertainty.lower?.toFixed(3)}, ${multiSeedReport.clean_water_uncertainty.upper?.toFixed(3)}]`
                  : `Unavailable (${multiSeedReport.clean_water_uncertainty.independent_units} orig)`
              }`}
            />
          </section>

          {/* Held-Out Model Predictive Metrics & Source Splits */}
          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
                Held-out model predictive metrics ({multiSeedReport.held_out_summary.stress_population})
              </h2>
              {multiSeedReport.held_out_summary.available && multiSeedReport.held_out_summary.metrics ? (
                <span className="rounded border border-[#18C29C]/40 bg-[#18C29C]/10 px-2 py-0.5 font-mono-tech text-[10px] font-semibold text-[#18C29C]">
                  HELD-OUT AVAILABLE ({multiSeedReport.held_out_summary.metrics.source_count} ORIG)
                </span>
              ) : (
                <UnavailableBadge title={multiSeedReport.held_out_summary.unavailable_reason} />
              )}
            </div>
            <div className="flex flex-wrap gap-2 font-mono-tech text-xs text-[#A9B8C5]">
              {Object.entries(multiSeedReport.held_out_summary.splits).map(([split, counts]) => (
                <span key={split} className="rounded border border-white/10 bg-[#05090E] px-2.5 py-1">
                  {split}: {counts.source_count} orig · {counts.sample_count} samples
                </span>
              ))}
            </div>
            {multiSeedReport.held_out_summary.available && multiSeedReport.held_out_summary.metrics ? (
              <div className="grid grid-cols-2 gap-3 font-mono-tech text-xs sm:grid-cols-5">
                <div>
                  <span className="text-[#8194A5]">Accuracy</span>
                  <div className="text-[#DCEAF2]">
                    {formatRateCell(
                      multiSeedReport.held_out_summary.metrics.accuracy,
                      multiSeedReport.held_out_summary.metrics.source_count,
                    )}
                  </div>
                </div>
                <div>
                  <span className="text-[#8194A5]">ECE</span>
                  <div className="text-[#DCEAF2]">
                    {formatRateCell(multiSeedReport.held_out_summary.metrics.ece)}
                  </div>
                </div>
                <div>
                  <span className="text-[#8194A5]">Brier score</span>
                  <div className="text-[#DCEAF2]">
                    {formatRateCell(multiSeedReport.held_out_summary.metrics.brier_score)}
                  </div>
                </div>
                <div>
                  <span className="text-[#8194A5]">Optimal T</span>
                  <div className="text-[#DCEAF2]">
                    {formatRateCell(multiSeedReport.held_out_summary.metrics.optimal_temperature)}
                  </div>
                </div>
                <div>
                  <span className="text-[#8194A5]">95% CI</span>
                  <div className="text-[#DCEAF2]">
                    {formatUncertaintyCell(multiSeedReport.held_out_summary.metrics.accuracy_uncertainty)}
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs text-[#E6A74B]">
                Held-out predictive metrics unavailable:{' '}
                {multiSeedReport.held_out_summary.unavailable_reason ?? 'Insufficient independent held-out originals.'}
              </p>
            )}
          </section>

          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">
              Per-image detector performance (descriptive pooled counts)
            </h2>
            <p className="text-xs text-[#A9B8C5]">
              Only the listed attributable signals count. Denominators show positive and negative image counts across seeds{' '}
              {multiSeedReport.seeds.join(', ')}. Confidence intervals use only eligible distinct originals for that metric and stay{' '}
              <strong>Unavailable</strong> whenever fewer than 10 independent originals contribute.
            </p>
            {renderMultiSeedScores(
              multiSeedReport.statistical_detection,
              'detector',
              'Multi-seed per-image detector performance',
            )}
          </section>

          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">
              Per-image policy escalation (descriptive pooled counts)
            </h2>
            <p className="text-xs text-[#A9B8C5]">
              Any decision other than Verified for Review counts on either class, including decisions affected by batch-wide shift flags.
              These counts describe review workload across repeated seeds.
            </p>
            {renderMultiSeedScores(
              multiSeedReport.statistical_detection,
              'policy_escalation',
              'Multi-seed per-image policy escalation',
            )}
          </section>

          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">
              Deterministic integrity checks (pooled across seeds)
            </h2>
            <p className="text-xs text-[#A9B8C5]">
              Deterministic byte, ONNX weight, and cryptographic checks repeated across seeds. Binomial CIs are unavailable for deterministic assertions.
            </p>
            <ul className="space-y-2 font-mono-tech text-xs">
              {multiSeedReport.deterministic_checks.map(
                ({ attack_name, integrity_check: check, integrity_denominators: denoms, uncertainty }) =>
                  check && (
                    <li key={attack_name} className="flex flex-wrap items-center gap-2">
                      <strong className="text-[#DCEAF2]">{attack_name}</strong>
                      <span className="text-[#A9B8C5]">({check.signal})</span>
                      <span>
                        · Injected {check.injected_rejections}/{denoms?.positive_denominator ?? check.injected_total} rejected
                      </span>
                      <span>
                        · Clean {check.clean_rejections}/{denoms?.negative_denominator ?? check.clean_total} rejected
                      </span>
                      <span>· CI {formatUncertaintyCell(uncertainty)}</span>
                    </li>
                  ),
              )}
            </ul>
          </section>

          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">
              Batch shift (one result per seed run)
            </h2>
            <p className="text-xs text-[#A9B8C5]">
              Batch-level distribution shift counts per seed; never credited as per-image detector performance.
            </p>
            <ul className="space-y-1 font-mono-tech text-xs">
              <li>
                Clean baseline · {multiSeedReport.clean_batch_shift_triggered_seeds}/
                {multiSeedReport.seeds.length} seeds flagged
              </li>
              {multiSeedReport.statistical_detection.map((s) => (
                <li key={s.attack_name}>
                  {s.attack_name} · {s.batch_shift_triggered_seeds ?? 0}/{s.batch_shift_total_seeds ?? multiSeedReport.seeds.length}{' '}
                  seeds flagged
                </li>
              ))}
            </ul>
          </section>

          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">Per-seed breakdown &amp; aggregation rules</h2>
            <div className="overflow-x-auto rounded-md border border-white/10">
              <table className="w-full min-w-[540px] border-collapse text-left font-mono-tech text-xs">
                <caption className="visually-hidden">Per-seed evaluation runs</caption>
                <thead className="bg-[#0E1722] text-[#A9B8C5]">
                  <tr>
                    {['Seed', 'Mission samples', 'Clean water escalations', 'Clean batch shift', 'Held-out metrics'].map(
                      (col) => (
                        <th key={col} scope="col" className="px-3 py-2">
                          {col}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/10">
                  {multiSeedReport.per_seed.map((seedRow) => (
                    <tr key={seedRow.seed}>
                      <th scope="row" className="px-3 py-2 text-[#DCEAF2]">
                        {seedRow.seed}
                      </th>
                      <td className="px-3 py-2">{seedRow.total_samples}</td>
                      <td className="px-3 py-2">
                        {seedRow.clean_water_escalations}/{seedRow.clean_water_total}
                      </td>
                      <td className="px-3 py-2">{seedRow.clean_batch_shift_detected ? 'Shift flagged' : 'No shift'}</td>
                      <td className="px-3 py-2">
                        {seedRow.evaluation_population.available && seedRow.evaluation_population.metrics
                          ? formatRateCell(
                              seedRow.evaluation_population.metrics.accuracy,
                              seedRow.evaluation_population.metrics.source_count,
                            )
                          : <UnavailableBadge title={seedRow.evaluation_population.unavailable_reason} />}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-[#A9B8C5]">
              <strong>Aggregation:</strong> {multiSeedReport.aggregation_note}
            </p>
            <ul className="list-disc space-y-1 pl-4 text-xs text-[#8194A5] [overflow-wrap:anywhere]">
              {multiSeedReport.limitations.map((lim, i) => (
                <li key={i}>{lim}</li>
              ))}
            </ul>
          </section>
        </>
      ) : benchmark.scoring_version !== 2 ? (
        <p role="status">This benchmark uses legacy scoring. Run a fresh benchmark with the updated engine.</p>
      ) : (
        <>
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
            {renderSingleSeedScores(benchmark.statistical_detection, 'detector', 'Synthetic per-image detector performance')}
          </section>
          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">Per-image policy escalation</h2>
            <p className="text-xs text-[#A9B8C5]">
              Any decision other than Verified for Review counts on either class, including decisions affected by batch-wide flags.
              These counts describe review workload.
            </p>
            {renderSingleSeedScores(
              benchmark.scenarios.filter((s) => s.batch_shift_detected !== null),
              'policy_escalation',
              'Synthetic per-image policy escalation',
            )}
          </section>
          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">Deterministic integrity checks</h2>
            <p className="text-xs text-[#A9B8C5]">How often each named check flagged the injected and clean cases in this run.</p>
            <ul className="space-y-2 text-xs">
              {benchmark.deterministic_checks.map(
                ({ attack_name, integrity_check: check }) =>
                  check && (
                    <li key={attack_name}>
                      <strong>{attack_name}</strong> ({check.signal}) · Injected {check.injected_rejections}/
                      {check.injected_total} flagged · Clean {check.clean_rejections}/{check.clean_total} flagged
                    </li>
                  ),
              )}
            </ul>
          </section>
          <section className="ws-panel min-w-0 space-y-3 rounded-lg p-4">
            <h2 className="font-display text-sm font-semibold">Batch shift</h2>
            <p className="text-xs text-[#A9B8C5]">One shift outcome per synthetic run.</p>
            <ul className="space-y-1 text-xs">
              <li>Clean baseline · {benchmark.clean_batch_shift_detected ? 'Shift flagged' : 'No shift flagged'}</li>
              {benchmark.scenarios
                .filter((s) => s.batch_shift_detected !== null)
                .map((s) => (
                  <li key={s.attack_name}>
                    {s.attack_name} · {s.batch_shift_detected ? 'Shift flagged' : 'No shift flagged'}
                  </li>
                ))}
            </ul>
          </section>
        </>
      )}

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
