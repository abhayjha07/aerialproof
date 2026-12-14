import { AlertTriangle, CheckCircle2, Cpu, ShieldAlert, Thermometer } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { ModelAuditReport } from '../../types/aerialproof';
import { MetricTile, TruncatedHash } from '../StatusBadges';

export function ModelAuditTab({ modelAudit }: { modelAudit: ModelAuditReport }) {
  const { identity, diff_vs_baseline: diff, canary, perturbation, sensitivity, evaluation_population: population } =
    modelAudit;

  const calibration = population?.stress_population === 'held_out' ? modelAudit.calibration : null;
  const stressLabel = population?.stress_population === 'held_out'
    ? 'Held-out stress diagnostics'
    : population?.stress_population === 'in_sample'
      ? 'In-sample stress diagnostics on training views'
      : population?.stress_population === 'synthetic'
        ? 'Synthetic stress diagnostics'
        : 'Stress diagnostic population unrecorded';

  const measured = [diff,canary,modelAudit.calibration,perturbation,sensitivity].filter(Boolean).length;
  const pinned = identity.file_sha256 === 'f2d04d6f2a6a1fc626a128325c90badd5b9538c2cbcec2d9c0f05536b5af4f69';
  const reliabilityData = calibration
    ? calibration.bin_confidences.map((conf, idx) => {
        const midpoint = Number(((idx + 0.5) / calibration.bin_confidences.length).toFixed(2));
        return {
          bin: `${Math.round((idx / calibration.bin_confidences.length) * 100)}–${Math.round(((idx + 1) / calibration.bin_confidences.length) * 100)}%`,
          confidence: Number(conf.toFixed(4)),
          accuracy: Number((calibration.bin_accuracies[idx] ?? 0).toFixed(4)),
          ideal: midpoint,
          count: calibration.bin_counts[idx] ?? 0,
        };
      })
    : [];

  const perturbationData = perturbation
    ? perturbation.conditions.map((c) => ({
        name: `${c.condition_name.replace(/_/g, ' ')} S${c.severity_level}`,
        stability: Number(c.stability_score.toFixed(3)),
        flip_rate: Number(c.flip_rate.toFixed(3)),
        mean_jsd: Number(c.mean_jsd.toFixed(4)),
      }))
    : [];

  const canaryBars = canary
    ? canary.per_canary_max_diff.map((d, i) => ({
        canary: `C${i + 1}`,
        diff: Number(d.toExponential(3)),
      }))
    : [];

  return (
    <div className="space-y-6">
      <section className="assessment">
        <strong>Model integrity and behavior</strong>
        <p>{stressLabel}. The audit index averages available checks for identity, canaries, calibration, perturbation and sensitivity. Its value depends on which checks ran. It cannot estimate accuracy or certify safety.</p>
        {pinned && <p className="mt-2">This registered model classifies building, grass, road and water scenes using 64 × 64 RGB inputs. Its highest logit selects the class. On 11 manually selected NAIP crops it classified 6 correctly. This small holdout cannot establish general performance. No synthetic-image detector ran.</p>}
      </section>
      <section aria-label="ONNX model audit summary">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <MetricTile
            label="Audit index"
            value={measured ? modelAudit.model_reliability_score.toFixed(3) : 'Unavailable'}
            sublabel={`${measured} of 5 components`}
            tone={measured ? 'sky' : 'amber'}
          />
          <MetricTile
            label="Baseline Identity Diff"
            value={diff ? (diff.identical ? 'MATCHED' : 'MUTATED') : 'N/A'}
            sublabel={
              diff && !diff.identical
                ? `${diff.changed_initializers.length} changed tensor(s)`
                : diff ? 'Weights & AST intact' : 'No baseline comparison'
            }
            tone={!diff?'amber':diff.identical?'emerald':'crimson'}
          />
          <MetricTile
            label="Canary Lockfile"
            value={canary ? (canary.passed ? 'PASS' : 'DRIFT') : 'N/A'}
            sublabel={
              canary
                ? `max Δ=${canary.max_abs_logit_diff.toExponential(2)} (tol ${canary.tolerance.toExponential(0)})`
                : undefined
            }
            tone={!canary?'amber':canary.passed?'emerald':'crimson'}
          />
          <MetricTile
            label="Held-out ECE"
            value={calibration ? calibration.ece.toFixed(4) : 'Unavailable'}
            sublabel={
              calibration?.ece_after_scaling != null && calibration.optimal_temperature != null
                ? `After scaling: ${calibration.ece_after_scaling.toFixed(4)} (T*=${calibration.optimal_temperature.toFixed(2)})`
                : undefined
            }
            tone={calibration && calibration.ece <= 0.1 ? 'emerald' : 'amber'}
          />
          <MetricTile
            label="Perturbation AUC Stability"
            value={perturbation ? perturbation.auc_stability.toFixed(3) : '—'}
            sublabel={perturbation ? `Worst: ${perturbation.worst_condition}` : undefined}
            tone={perturbation && perturbation.overall_stability_score >= 0.7 ? 'sky' : 'amber'}
          />
          <MetricTile
            label="Patch-sensitivity / Spectral Probe"
            value={sensitivity ? (sensitivity.flagged_suspicious ? 'FLAGGED' : 'CLEAR') : '—'}
            sublabel={
              sensitivity
                ? `Hijack=${(sensitivity.target_hijack_concentration * 100).toFixed(0)}%, Spectral=${sensitivity.spectral_signature_max_score.toFixed(2)}`
                : undefined
            }
            tone={sensitivity?.flagged_suspicious ? 'crimson' : 'emerald'}
          />
        </div>
      </section>

      {/* Baseline Diff Banner */}
      {diff && !diff.identical ? (
        <div
          role="alert"
          className="rounded-lg border border-[#E35D5B]/55 bg-[#E35D5B]/10 p-4 font-mono-tech text-xs text-[#DCEAF2]"
        >
          <div className="flex items-center gap-2 font-semibold text-[#E35D5B]">
            <ShieldAlert className="h-4 w-4" />
            SILENT MODEL SWAP DETECTED AGAINST BASELINE IDENTITY
          </div>
          <p className="mt-1 text-[#DCEAF2]/90">{diff.summary}</p>
          {diff.changed_initializers.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1.5">
              <span className="text-[#8194A5]">Changed initializers:</span>
              {diff.changed_initializers.map((name) => (
                <span
                  key={name}
                  className="rounded border border-[#E35D5B]/50 bg-[#05090E] px-2 py-0.5 text-[#E35D5B]"
                >
                  {name}
                </span>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Identity + Canary */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="ws-panel ws-corner-ticks rounded-lg p-4 lg:col-span-7">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
              <Cpu className="h-4 w-4 text-[#13C8E8]" />
              ONNX Graph AST, Weights &amp; Preprocess Fingerprint
            </h2>
            <span className="font-mono-tech text-xs text-[#8194A5]">
              IR v{identity.ir_version} · {identity.node_count} ops ·{' '}
              {identity.parameter_count.toLocaleString()} params
            </span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {[
              { label: 'composite_model_id', val: identity.composite_model_id },
              { label: 'graph_ast_digest', val: identity.graph_ast_digest },
              { label: 'weights_merkle_or_digest', val: identity.weights_merkle_or_digest },
              { label: 'preprocess_digest', val: identity.preprocess_digest },
              { label: 'file_sha256', val: identity.file_sha256 },
              { label: 'file_blake3', val: identity.file_blake3 },
            ].map((row) => (
              <div
                key={row.label}
                className="ws-inset flex flex-wrap items-center justify-between gap-x-2 gap-y-1 rounded-md px-3 py-2"
              >
                <span className="font-mono-tech text-[11px] text-[#8194A5]">{row.label}</span>
                <TruncatedHash value={row.val} chars={10} label={row.label} />
              </div>
            ))}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="font-mono-tech text-[11px] uppercase text-[#8194A5]">Ops Histogram:</span>
            {Object.entries(identity.op_histogram).map(([op, count]) => (
              <span
                key={op}
                className="rounded border border-[rgba(19,200,232,0.18)] bg-[#05090E] px-2 py-0.5 font-mono-tech text-[11px] text-[#DCEAF2]"
              >
                {op}: {count}
              </span>
            ))}
          </div>
        </section>

        <section className="ws-panel rounded-lg p-4 lg:col-span-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
              {canary?.passed ? (
                <CheckCircle2 className="h-4 w-4 text-[#18C29C]" />
              ) : (
                <AlertTriangle className="h-4 w-4 text-[#E35D5B]" />
              )}
              Deterministic Canary Lockfile Check
            </h2>
            {canary ? (
              <span
                className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-semibold ${
                  canary.passed
                    ? 'border-[#18C29C]/45 bg-[#18C29C]/10 text-[#18C29C]'
                    : 'border-[#E35D5B]/45 bg-[#E35D5B]/10 text-[#E35D5B]'
                }`}
              >
                {canary.passed ? 'LOCKED & MATCHED' : 'CANARY DIVERGENCE'}
              </span>
            ) : null}
          </div>

          {canary ? (
            <div className="space-y-3">
              <dl className="ws-inset grid grid-cols-2 gap-2 rounded-md p-3 font-mono-tech text-xs">
                <dt className="text-[#8194A5]">Max Abs Logit Diff</dt>
                <dd className={canary.passed ? 'text-[#18C29C]' : 'font-bold text-[#E35D5B]'}>
                  {canary.max_abs_logit_diff.toExponential(3)}
                </dd>
                <dt className="text-[#8194A5]">Cosine Similarity Min</dt>
                <dd className="text-[#DCEAF2]">{canary.cosine_similarity_min.toFixed(6)}</dd>
                <dt className="text-[#8194A5]">Top-1 Agreement</dt>
                <dd className="text-[#DCEAF2]">{(canary.top1_agreement_rate * 100).toFixed(1)}%</dd>
                <dt className="text-[#8194A5]">Canary Set Digest</dt>
                <dd className="truncate text-[#13C8E8]">{canary.canary_set_digest.slice(0, 16)}…</dd>
              </dl>

              <div className="ws-inset h-32 w-full rounded-md p-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={canaryBars}>
                    <CartesianGrid stroke="#0E1722" strokeDasharray="3 3" />
                    <XAxis dataKey="canary" stroke="#8194A5" tick={{ fill: '#8194A5', fontSize: 10 }} />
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
                    <Bar dataKey="diff" fill={canary.passed ? '#18C29C' : '#E35D5B'} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : null}
        </section>
      </div>

      {/* Calibration Reliability Diagram + Perturbation Stress Chart */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="ws-panel rounded-lg p-4 lg:col-span-5">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
              <Thermometer className="h-4 w-4 text-[#13C8E8]" />
              Held-out calibration metrics
            </h2>
          </div>

          <p className="mb-2 text-xs text-[#A9B8C5]">Calibration requires held-out labels independent of fitting.</p>
          {population && (
            <ul aria-label="Model data splits" className="mb-3 space-y-1 text-xs">
              {Object.entries(population.splits).map(([split, counts]) => (
                <li key={split} className="capitalize">
                  {split} · {counts.source_count} original images · {counts.sample_count} samples
                </li>
              ))}
            </ul>
          )}
          {calibration ? (
            <div className="space-y-3">
              <div className="ws-inset grid grid-cols-3 gap-2 rounded-md p-2.5 font-mono-tech text-xs">
                <div>
                  <div className="text-[10px] text-[#8194A5]">ECE / ACE</div>
                  <div className="text-[#DCEAF2]">
                    {calibration.ece.toFixed(4)} / {calibration.ace.toFixed(4)}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-[#8194A5]">Brier Score</div>
                  <div className="text-[#DCEAF2]">{calibration.brier_score.toFixed(4)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-[#8194A5]">NLL → Scaled (T*)</div>
                  <div className="text-[#18C29C]">
                    {calibration.nll_before.toFixed(3)} → {calibration.nll_after?.toFixed(3) ?? 'Unavailable'}
                    {calibration.optimal_temperature != null && ` (T*=${calibration.optimal_temperature.toFixed(2)})`}
                  </div>
                </div>
              </div>

              <div className="ws-inset h-64 w-full rounded-md p-2">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={reliabilityData}>
                    <CartesianGrid stroke="#0E1722" strokeDasharray="3 3" />
                    <XAxis dataKey="bin" stroke="#8194A5" tick={{ fill: '#8194A5', fontSize: 10 }} />
                    <YAxis domain={[0, 1]} stroke="#8194A5" tick={{ fill: '#8194A5', fontSize: 10 }} />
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
                    <Bar dataKey="accuracy" name="Observed Accuracy" fill="#13C8E8" />
                    <Line
                      type="monotone"
                      dataKey="confidence"
                      name="Mean Confidence"
                      stroke="#E6A74B"
                      strokeWidth={2}
                      dot={{ r: 3 }}
                    />
                    <Line
                      type="monotone"
                      dataKey="ideal"
                      name="Ideal y = x"
                      stroke="#18C29C"
                      strokeDasharray="4 4"
                      dot={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : (
            <p role="status" className="text-xs text-[#A9B8C5]">
              Unavailable. {population?.unavailable_reason ?? 'This report has no documented held-out evaluation.'}
            </p>
          )}
        </section>

        <section className="ws-panel rounded-lg p-4 lg:col-span-7">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
                Multi-Severity UAV Perturbation Stress Matrix
              </h2>
              <p className="text-xs text-[#8194A5]">
                Prediction stability and flip rate across motion blur, JPEG compression, gamma shift,
                and sensor noise + rotation.
              </p>
            </div>
            {perturbation ? (
              <span className="font-mono-tech text-xs text-[#13C8E8]">
                Overall Stability: {(perturbation.overall_stability_score * 100).toFixed(1)}% · Max
                JSD: {perturbation.max_jsd.toFixed(4)}
              </span>
            ) : null}
          </div>

          <div className="ws-inset h-72 w-full rounded-md p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={perturbationData} margin={{ top: 10, right: 16, bottom: 32, left: 4 }}>
                <CartesianGrid stroke="#0E1722" strokeDasharray="3 3" />
                <XAxis
                  dataKey="name"
                  stroke="#8194A5"
                  tick={{ fill: '#8194A5', fontSize: 10 }}
                  angle={-18}
                  textAnchor="end"
                  height={56}
                />
                <YAxis domain={[0, 1]} stroke="#8194A5" tick={{ fill: '#8194A5', fontSize: 10 }} />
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
                <Bar dataKey="stability" name="Stability Score" fill="#18C29C" radius={[4, 4, 0, 0]} />
                <Bar dataKey="flip_rate" name="Flip Rate" fill="#E35D5B" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      {/* Patch-sensitivity & Spectral SVD Probe */}
      {sensitivity ? (
        <section className="ws-panel rounded-lg p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              Patch-Sensitivity Probe &amp; Spectral SVD Diagnostics
            </h2>
            <span
              className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-semibold ${
                sensitivity.flagged_suspicious
                  ? 'border-[#E35D5B]/45 bg-[#E35D5B]/10 text-[#E35D5B]'
                  : 'border-[#18C29C]/45 bg-[#18C29C]/10 text-[#18C29C]'
              }`}
            >
              {sensitivity.flagged_suspicious ? 'SUSPICIOUS BEHAVIOR' : 'NO PATCH-SENSITIVITY SIGNAL'}
            </span>
          </div>

          <p className="mb-3 text-xs text-[#8194A5]">Empirical diagnostic only. Localized patch probing and SVD representation outlier checks do not prove the absence of backdoors or stealthy triggers.</p>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <MetricTile label="Patches Tested" value={sensitivity.patch_positions_tested} />
            <MetricTile
              label="Max Patch Flip Rate"
              value={`${(sensitivity.patch_max_flip_rate * 100).toFixed(1)}%`}
            />
            <MetricTile
              label="Max Logit Shift"
              value={sensitivity.patch_max_logit_shift.toFixed(3)}
            />
            <MetricTile
              label="Hijack Concentration"
              value={`${(sensitivity.target_hijack_concentration * 100).toFixed(1)}%`}
            />
            <MetricTile
              label="SVD Spectral Max"
              value={sensitivity.spectral_signature_max_score.toFixed(3)}
            />
            <MetricTile
              label="Bimodality Score"
              value={sensitivity.activation_bimodality_score.toFixed(3)}
            />
          </div>

          <div className="mt-3 rounded-md border border-[#E6A74B]/35 bg-[#E6A74B]/5 p-3 text-xs text-[#DCEAF2]">
            <strong className="font-mono-tech uppercase text-[#E6A74B]">Heuristic Caveat: </strong>
            {sensitivity.caveat}
          </div>
        </section>
      ) : null}
    </div>
  );
}
