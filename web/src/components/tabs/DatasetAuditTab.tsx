import { Activity, AlertTriangle, ArrowRight } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import type { DatasetAuditReport, SampleOODScore } from '../../types/aerialproof';
import { MetricTile } from '../StatusBadges';

function OodTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: SampleOODScore }>;
}) {
  const item = payload?.[0]?.payload;
  if (!active || !item) {
    return null;
  }
  return (
    <div className="rounded-md border border-[rgba(19,200,232,0.28)] bg-[#05090E] p-2.5 font-mono-tech text-xs shadow-lg">
      <div className="font-semibold text-[#13C8E8]">{item.sample_id}</div>
      <div className="text-[#8194A5]">Contributor: {item.contributor_id}</div>
      <div className="text-[#8194A5]">Nearest class: {item.nearest_class ?? '—'}</div>
      <div className="mt-1 text-[#DCEAF2]">D_M (Mahalanobis): {item.mahalanobis_distance.toFixed(3)}</div>
      <div className="text-[#DCEAF2]">k-NN Cosine Dist: {item.knn_cosine_distance.toFixed(4)}</div>
      <div className={item.is_ood ? 'font-semibold text-[#E35D5B]' : 'text-[#18C29C]'}>
        Combined OOD: {item.combined_ood_score.toFixed(3)} ({item.is_ood ? 'OOD FLAGGED' : 'IN-DIST'})
      </div>
    </div>
  );
}

export function DatasetAuditTab({
  datasetAudit,
  onInspectSample,
}: {
  datasetAudit: DatasetAuditReport;
  onInspectSample: (sampleId: string) => void;
}) {
  const inDistPoints = datasetAudit.ood_scores.filter((s) => !s.is_ood);
  const oodPoints = datasetAudit.ood_scores.filter((s) => s.is_ood);

  const psiData = Object.entries(datasetAudit.shift_report.psi_scores).map(([name, val]) => ({
    feature: name.replace(/^radiometric_/, '').replace(/_/g, ' '),
    psi: Number(val.toFixed(4)),
    breach: val >= 0.25,
  }));

  const labelAudit = datasetAudit.label_audit;
  const suspectedFlips = labelAudit?.items.filter((it) => it.suspected_flip) ?? [];

  const maxJointCount = labelAudit
    ? Math.max(1, ...labelAudit.confident_joint_counts.flat())
    : 1;

  return (
    <div className="space-y-6">
      {/* KPI Strip */}
      <section aria-label="Dataset Audit Summary">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <MetricTile
            label="Ref / Candidate N"
            value={`${datasetAudit.total_reference_samples} / ${datasetAudit.total_candidate_samples}`}
            sublabel="Training vs incoming batch"
          />
          <MetricTile
            label="OOD Flagged Samples"
            value={`${datasetAudit.ood_count} (${(datasetAudit.ood_rate * 100).toFixed(1)}%)`}
            tone={datasetAudit.ood_count > 0 ? 'amber' : 'emerald'}
          />
          <MetricTile
            label="RBF MMD² (Shift)"
            value={datasetAudit.shift_report.mmd_squared.toFixed(4)}
            sublabel={`p = ${datasetAudit.shift_report.permutation_p_value.toFixed(4)}`}
            tone={datasetAudit.shift_report.shift_detected ? 'amber' : 'emerald'}
          />
          <MetricTile
            label="Max Feature PSI"
            value={datasetAudit.shift_report.max_psi.toFixed(3)}
            sublabel={datasetAudit.shift_report.shift_detected ? 'SHIFT DETECTED' : 'Within baseline'}
            tone={datasetAudit.shift_report.max_psi >= 0.25 ? 'amber' : 'emerald'}
          />
          <MetricTile
            label="Suspected Label Flips"
            value={labelAudit?.suspected_flip_count ?? 0}
            sublabel={
              labelAudit
                ? `Est. noise ${(labelAudit.estimated_label_noise_rate * 100).toFixed(1)}%`
                : 'No label audit'
            }
            tone={(labelAudit?.suspected_flip_count ?? 0) > 0 ? 'amber' : 'emerald'}
          />
          <MetricTile
            label="Dataset Audit Verdict"
            value={datasetAudit.overall_verdict}
            sublabel={`${datasetAudit.quarantined_contributors.length} quarantined`}
            tone={
              datasetAudit.overall_verdict === 'PASS'
                ? 'emerald'
                : datasetAudit.overall_verdict === 'WARN'
                  ? 'amber'
                  : 'crimson'
            }
          />
        </div>
      </section>

      {/* OOD Scatter Plot + PSI Bar Chart */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="ws-panel ws-corner-ticks rounded-lg p-4 lg:col-span-7">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
                <Activity className="h-4 w-4 text-[#13C8E8]" />
                Ledoit-Wolf Mahalanobis vs. k-NN Cosine OOD Map
              </h2>
              <p className="text-xs text-[#8194A5]">
                Each point plots class-conditional Mahalanobis distance (D_M) against 5-NN cosine
                distance in spectral/ONNX embedding space.
              </p>
            </div>
            <div className="flex items-center gap-3 font-mono-tech text-[11px]">
              <span className="flex items-center gap-1 text-[#18C29C]">
                <span className="h-2.5 w-2.5 rounded-full bg-[#18C29C]" /> In-Dist ({inDistPoints.length})
              </span>
              <span className="flex items-center gap-1 text-[#E35D5B]">
                <span className="h-2.5 w-2.5 rounded-full bg-[#E35D5B]" /> OOD ({oodPoints.length})
              </span>
            </div>
          </div>

          <div className="ws-inset h-80 w-full rounded-md p-2">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 16, right: 20, bottom: 20, left: 10 }}>
                <CartesianGrid stroke="#0E1722" strokeDasharray="3 3" />
                <XAxis
                  type="number"
                  dataKey="mahalanobis_distance"
                  name="Mahalanobis D_M"
                  stroke="#8194A5"
                  tick={{ fill: '#8194A5', fontSize: 11 }}
                  label={{
                    value: 'Mahalanobis Distance (D_M)',
                    position: 'insideBottom',
                    offset: -12,
                    fill: '#8194A5',
                    fontSize: 11,
                  }}
                />
                <YAxis
                  type="number"
                  dataKey="knn_cosine_distance"
                  name="k-NN Cosine"
                  stroke="#8194A5"
                  tick={{ fill: '#8194A5', fontSize: 11 }}
                  label={{
                    value: 'k-NN Cosine Dist',
                    angle: -90,
                    position: 'insideLeft',
                    fill: '#8194A5',
                    fontSize: 11,
                  }}
                />
                <ZAxis range={[64, 64]} />
                <Tooltip content={<OodTooltip />} cursor={{ strokeDasharray: '3 3', stroke: '#13C8E8' }} />
                <Scatter
                  name="In-Distribution"
                  data={inDistPoints}
                  fill="#18C29C"
                  onClick={(node) => {
                    const id = (node as unknown as SampleOODScore)?.sample_id;
                    if (id) onInspectSample(id);
                  }}
                />
                <Scatter
                  name="OOD Flagged"
                  data={oodPoints}
                  fill="#E35D5B"
                  onClick={(node) => {
                    const id = (node as unknown as SampleOODScore)?.sample_id;
                    if (id) onInspectSample(id);
                  }}
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </section>

        {/* Radiometric PSI & MMD Shift */}
        <section className="ws-panel rounded-lg p-4 lg:col-span-5">
          <div className="mb-2 flex items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
                Covariate &amp; Radiometric Shift (MMD² &amp; PSI)
              </h2>
              <p className="text-xs text-[#8194A5]">
                Population Stability Index across radiometric summary axes (PSI ≥ 0.25 indicates shift).
              </p>
            </div>
            <span
              className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-semibold ${
                datasetAudit.shift_report.shift_detected
                  ? 'border-[#E6A74B]/45 bg-[#E6A74B]/10 text-[#E6A74B]'
                  : 'border-[#18C29C]/45 bg-[#18C29C]/10 text-[#18C29C]'
              }`}
            >
              {datasetAudit.shift_report.shift_detected ? 'SHIFT DETECTED' : 'STABLE'}
            </span>
          </div>

          <div className="ws-inset mb-3 grid grid-cols-3 gap-2 rounded-md p-2.5 font-mono-tech text-xs">
            <div>
              <div className="text-[10px] text-[#8194A5]">Unbiased MMD²</div>
              <div className="text-[#DCEAF2]">{datasetAudit.shift_report.mmd_squared.toFixed(5)}</div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">Perm p-value</div>
              <div className="text-[#13C8E8]">{datasetAudit.shift_report.permutation_p_value.toFixed(4)}</div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">RBF γ Bandwidth</div>
              <div className="text-[#DCEAF2]">{datasetAudit.shift_report.bandwidth_gamma.toFixed(5)}</div>
            </div>
          </div>

          <div className="ws-inset h-60 w-full rounded-md p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={psiData}
                layout="vertical"
                margin={{ top: 10, right: 24, bottom: 10, left: 24 }}
              >
                <CartesianGrid stroke="#0E1722" strokeDasharray="3 3" />
                <XAxis type="number" stroke="#8194A5" tick={{ fill: '#8194A5', fontSize: 11 }} />
                <YAxis
                  type="category"
                  dataKey="feature"
                  width={120}
                  stroke="#8194A5"
                  tick={{ fill: '#DCEAF2', fontSize: 11 }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#05090E',
                    borderColor: 'rgba(19, 200, 232, 0.25)',
                    color: '#DCEAF2',
                    fontSize: '12px',
                    fontFamily: 'monospace',
                  }}
                />
                <ReferenceLine
                  x={0.25}
                  stroke="#E6A74B"
                  strokeDasharray="4 4"
                  label={{ value: '0.25 Alert', fill: '#E6A74B', fontSize: 10, position: 'top' }}
                />
                <Bar dataKey="psi" radius={[0, 4, 4, 0]}>
                  {psiData.map((entry, idx) => (
                    <Cell key={idx} fill={entry.breach ? '#E35D5B' : '#13C8E8'} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      {/* Confident Learning Heatmap + Suspected Flip Table */}
      {labelAudit ? (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <section className="ws-panel rounded-lg p-4 lg:col-span-5">
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              Confident Joint Matrix C(ỹ, y*)
            </h2>
            <p className="mb-3 text-xs text-[#8194A5]">
              Rows = observed label ỹ; columns = model confident class y*. Diagonal entries agree;
              off-diagonal counts reveal label flips.
            </p>
            <div className="ws-inset overflow-x-auto rounded-md p-2">
              <table className="w-full border-collapse text-center font-mono-tech text-[11px]">
                <caption className="visually-hidden">Confident joint counts matrix</caption>
                <thead>
                  <tr>
                    <th scope="col" className="p-2 text-left text-[#8194A5]">
                      Given \ Pred
                    </th>
                    {labelAudit.class_names.map((cls) => (
                      <th key={cls} scope="col" className="p-2 text-[#DCEAF2]">
                        {cls.split('-')[0]}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {labelAudit.class_names.map((rowCls, rIdx) => (
                    <tr key={rowCls} className="border-t border-[rgba(220,234,242,0.08)]">
                      <th scope="row" className="p-2 text-left text-[#DCEAF2]">
                        <div>{rowCls.split('-')[0]}</div>
                        <div className="text-[10px] text-[#8194A5]">
                          t={labelAudit.class_thresholds[rowCls]?.toFixed(2) ?? '—'}
                        </div>
                      </th>
                      {labelAudit.class_names.map((_, cIdx) => {
                        const count = labelAudit.confident_joint_counts[rIdx]?.[cIdx] ?? 0;
                        const diag = rIdx === cIdx;
                        const alpha = count === 0 ? 0.04 : 0.16 + 0.52 * (count / maxJointCount);
                        const bg =
                          count === 0
                            ? 'rgba(10, 17, 25, 0.5)'
                            : diag
                              ? `rgba(24, 194, 156, ${alpha.toFixed(2)})`
                              : `rgba(227, 93, 91, ${alpha.toFixed(2)})`;
                        return (
                          <td
                            key={cIdx}
                            style={{ backgroundColor: bg }}
                            className="border border-[rgba(220,234,242,0.08)] p-2 font-semibold text-[#DCEAF2]"
                          >
                            {count}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="ws-panel rounded-lg p-4 lg:col-span-7">
            <div className="mb-3 flex items-center justify-between">
              <div>
                <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
                  <AlertTriangle className="h-4 w-4 text-[#E6A74B]" />
                  Suspected Label Flips ({suspectedFlips.length})
                </h2>
                <p className="text-xs text-[#8194A5]">
                  Items exceeding Confident Learning off-diagonal self-confidence criteria.
                </p>
              </div>
              <span className="font-mono-tech text-xs text-[#8194A5]">
                Label Entropy: {labelAudit.class_imbalance_entropy_bits.toFixed(2)} bits
              </span>
            </div>

            <div className="max-h-72 overflow-auto rounded-md border border-[rgba(220,234,242,0.08)]">
              <table className="w-full border-collapse text-left font-mono-tech text-xs">
                <caption className="visually-hidden">Suspected label flips identified by Confident Learning</caption>
                <thead className="sticky top-0 bg-[#0E1722] text-[10px] uppercase text-[#8194A5]">
                  <tr>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Sample</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Contributor</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Given → Suggested</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Label Quality</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[rgba(220,234,242,0.06)] bg-[#05090E]">
                  {suspectedFlips.map((item) => (
                    <tr key={item.sample_id} className="hover:bg-[#0E1722]">
                      <th scope="row" className="px-3 py-2 font-normal">
                        <button
                          type="button"
                          onClick={() => onInspectSample(item.sample_id)}
                          className="font-semibold text-[#13C8E8] hover:underline"
                        >
                          {item.sample_id}
                        </button>
                      </th>
                      <td className="px-3 py-2 text-[#8194A5]">{item.contributor_id}</td>
                      <td className="px-3 py-2">
                        <span className="text-[#E35D5B]">{item.given_label}</span>{' '}
                        <ArrowRight className="inline h-3 w-3 text-[#8194A5]" aria-hidden="true" />{' '}
                        <span className="text-[#18C29C]">{item.suggested_label}</span>
                      </td>
                      <td className="px-3 py-2 text-[#E6A74B]">
                        {item.label_quality_score.toFixed(4)}
                      </td>
                    </tr>
                  ))}
                  {suspectedFlips.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-3 py-4 text-center text-[#8194A5]">
                        No label flips flagged in this batch.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : null}
    </div>
  );
}
