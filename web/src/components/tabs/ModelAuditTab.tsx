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
  const { identity, diff_vs_baseline: diff, canary, calibration, perturbation, sensitivity } =
    modelAudit;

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
      {/* Top KPI Strip */}
      <section aria-label="ONNX Model Reliability Summary">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <MetricTile
            label="Model Reliability Score"
            value={`${(modelAudit.model_reliability_score * 100).toFixed(1)}%`}
            tone={modelAudit.model_reliability_score >= 0.8 ? 'emerald' : 'crimson'}
          />
          <MetricTile
            label="Baseline Identity Diff"
            value={diff ? (diff.identical ? 'MATCHED' : 'MUTATED') : 'N/A'}
            sublabel={
              diff && !diff.identical
                ? `${diff.changed_initializers.length} changed tensor(s)`
                : 'Weights & AST intact'
            }
            tone={diff?.identical === false ? 'crimson' : 'emerald'}
          />
          <MetricTile
            label="Canary Lockfile"
            value={canary ? (canary.passed ? 'PASS' : 'DRIFT') : 'N/A'}
            sublabel={
              canary
                ? `max Δ=${canary.max_abs_logit_diff.toExponential(2)} (tol ${canary.tolerance.toExponential(0)})`
                : undefined
            }
            tone={canary?.passed === false ? 'crimson' : 'emerald'}
          />
          <MetricTile
            label="Calibration ECE / T*"
            value={calibration ? calibration.ece.toFixed(4) : '—'}
            sublabel={
              calibration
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
            label="Trojan / Spectral Probe"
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
          className="rounded-xl border border-red-500/50 bg-red-500/10 p-4 font-mono-tech text-xs text-red-100"
        >
          <div className="flex items-center gap-2 font-semibold text-red-300">
            <ShieldAlert className="h-4 w-4" />
            SILENT MODEL SWAP DETECTED AGAINST BASELINE IDENTITY
          </div>
          <p className="mt-1 text-red-200">{diff.summary}</p>
          {diff.changed_initializers.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1.5">
              <span className="text-slate-300">Changed initializers:</span>
              {diff.changed_initializers.map((name) => (
                <span
                  key={name}
                  className="rounded border border-red-400/50 bg-[#0B0F17] px-2 py-0.5 text-red-300"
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
        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-7">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              <Cpu className="h-4 w-4 text-sky-400" />
              ONNX Graph AST, Weights &amp; Preprocess Fingerprint
            </h2>
            <span className="font-mono-tech text-xs text-slate-400">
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
                className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-[#0B0F17] px-3 py-2"
              >
                <span className="font-mono-tech text-[11px] text-slate-400">{row.label}</span>
                <TruncatedHash value={row.val} chars={10} label={row.label} />
              </div>
            ))}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="font-mono-tech text-[11px] uppercase text-slate-400">Ops Histogram:</span>
            {Object.entries(identity.op_histogram).map(([op, count]) => (
              <span
                key={op}
                className="rounded border border-slate-700 bg-[#0B0F17] px-2 py-0.5 font-mono-tech text-[11px] text-sky-200"
              >
                {op}: {count}
              </span>
            ))}
          </div>
        </section>

        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              {canary?.passed ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              ) : (
                <AlertTriangle className="h-4 w-4 text-red-400" />
              )}
              Deterministic Canary Lockfile Check
            </h2>
            {canary ? (
              <span
                className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-semibold ${
                  canary.passed
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : 'border-red-500/40 bg-red-500/10 text-red-300'
                }`}
              >
                {canary.passed ? 'LOCKED & MATCHED' : 'CANARY DIVERGENCE'}
              </span>
            ) : null}
          </div>

          {canary ? (
            <div className="space-y-3">
              <dl className="grid grid-cols-2 gap-2 rounded-lg border border-slate-800 bg-[#0B0F17] p-3 font-mono-tech text-xs">
                <dt className="text-slate-400">Max Abs Logit Diff</dt>
                <dd className={canary.passed ? 'text-emerald-300' : 'font-bold text-red-300'}>
                  {canary.max_abs_logit_diff.toExponential(3)}
                </dd>
                <dt className="text-slate-400">Cosine Similarity Min</dt>
                <dd className="text-slate-100">{canary.cosine_similarity_min.toFixed(6)}</dd>
                <dt className="text-slate-400">Top-1 Agreement</dt>
                <dd className="text-slate-100">{(canary.top1_agreement_rate * 100).toFixed(1)}%</dd>
                <dt className="text-slate-400">Canary Set Digest</dt>
                <dd className="truncate text-sky-300">{canary.canary_set_digest.slice(0, 16)}…</dd>
              </dl>

              <div className="h-32 w-full rounded-lg border border-slate-800 bg-[#0B0F17] p-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={canaryBars}>
                    <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                    <XAxis dataKey="canary" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                    <YAxis stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0B0F17',
                        borderColor: '#334155',
                        fontSize: '11px',
                        fontFamily: 'monospace',
                      }}
                    />
                    <Bar dataKey="diff" fill={canary.passed ? '#10b981' : '#ef4444'} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : null}
        </section>
      </div>

      {/* Calibration Reliability Diagram + Perturbation Stress Chart */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-5">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              <Thermometer className="h-4 w-4 text-sky-400" />
              Calibration &amp; Temperature Scaling
            </h2>
          </div>

          {calibration ? (
            <div className="space-y-3">
              <div className="grid grid-cols-3 gap-2 rounded-lg border border-slate-800 bg-[#0B0F17] p-2.5 font-mono-tech text-xs">
                <div>
                  <div className="text-[10px] text-slate-400">ECE / ACE</div>
                  <div className="text-slate-100">
                    {calibration.ece.toFixed(4)} / {calibration.ace.toFixed(4)}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-400">Brier Score</div>
                  <div className="text-slate-100">{calibration.brier_score.toFixed(4)}</div>
                </div>
                <div>
                  <div className="text-[10px] text-slate-400">NLL → Scaled (T*)</div>
                  <div className="text-emerald-300">
                    {calibration.nll_before.toFixed(3)} → {calibration.nll_after.toFixed(3)} (T*=
                    {calibration.optimal_temperature.toFixed(2)})
                  </div>
                </div>
              </div>

              <div className="h-64 w-full rounded-lg border border-slate-800 bg-[#0B0F17] p-2">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={reliabilityData}>
                    <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                    <XAxis dataKey="bin" stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                    <YAxis domain={[0, 1]} stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0B0F17',
                        borderColor: '#334155',
                        fontSize: '11px',
                        fontFamily: 'monospace',
                      }}
                    />
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Bar dataKey="accuracy" name="Observed Accuracy" fill="#38bdf8" />
                    <Line
                      type="monotone"
                      dataKey="confidence"
                      name="Mean Confidence"
                      stroke="#f59e0b"
                      strokeWidth={2}
                      dot={{ r: 3 }}
                    />
                    <Line
                      type="monotone"
                      dataKey="ideal"
                      name="Ideal y = x"
                      stroke="#10b981"
                      strokeDasharray="4 4"
                      dot={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>
          ) : null}
        </section>

        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-7">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                Multi-Severity UAV Perturbation Stress Matrix
              </h2>
              <p className="text-xs text-slate-400">
                Prediction stability and flip rate across motion blur, JPEG compression, gamma shift,
                and sensor noise + rotation.
              </p>
            </div>
            {perturbation ? (
              <span className="font-mono-tech text-xs text-sky-300">
                Overall Stability: {(perturbation.overall_stability_score * 100).toFixed(1)}% · Max
                JSD: {perturbation.max_jsd.toFixed(4)}
              </span>
            ) : null}
          </div>

          <div className="h-72 w-full rounded-lg border border-slate-800 bg-[#0B0F17] p-2">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={perturbationData} margin={{ top: 10, right: 16, bottom: 32, left: 4 }}>
                <CartesianGrid stroke="#1e293b" strokeDasharray="3 3" />
                <XAxis
                  dataKey="name"
                  stroke="#94a3b8"
                  tick={{ fill: '#94a3b8', fontSize: 10 }}
                  angle={-18}
                  textAnchor="end"
                  height={56}
                />
                <YAxis domain={[0, 1]} stroke="#94a3b8" tick={{ fill: '#94a3b8', fontSize: 10 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0B0F17',
                    borderColor: '#334155',
                    fontSize: '11px',
                    fontFamily: 'monospace',
                  }}
                />
                <Legend wrapperStyle={{ fontSize: '11px' }} />
                <Bar dataKey="stability" name="Stability Score" fill="#10b981" radius={[4, 4, 0, 0]} />
                <Bar dataKey="flip_rate" name="Flip Rate" fill="#ef4444" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      {/* Trojan Patch-Hijack & Spectral SVD Probe */}
      {sensitivity ? (
        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-100">
              Trojan Patch-Hijack &amp; Spectral SVD Sensitivity Probe
            </h2>
            <span
              className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-semibold ${
                sensitivity.flagged_suspicious
                  ? 'border-red-500/40 bg-red-500/10 text-red-300'
                  : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
              }`}
            >
              {sensitivity.flagged_suspicious ? 'SUSPICIOUS BEHAVIOR' : 'NO TROJAN SIGNAL'}
            </span>
          </div>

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

          <div className="mt-3 rounded-lg border border-amber-500/35 bg-amber-500/5 p-3 text-xs text-amber-100">
            <strong className="font-mono-tech uppercase text-amber-300">Heuristic Caveat: </strong>
            {sensitivity.caveat}
          </div>
        </section>
      ) : null}
    </div>
  );
}
