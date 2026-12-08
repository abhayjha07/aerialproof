import { AlertTriangle, Compass, Eye, FileImage, Fingerprint, Layers } from 'lucide-react';
import { useMemo, useState } from 'react';
import type {
  MissionSampleOverview,
  SampleDetailResponse,
} from '../../types/aerialproof';
import {
  AXIS_LABELS,
  AXIS_ORDER,
  AxisStatusBadge,
  DecisionBadge,
} from '../StatusBadges';

export function ForensicsInspectorTab({
  samplesOverview,
  samplesById,
  selectedSampleId,
  onSelectSample,
}: {
  samplesOverview: MissionSampleOverview[];
  samplesById: Record<string, SampleDetailResponse>;
  selectedSampleId: string;
  onSelectSample: (sampleId: string) => void;
}) {
  const [viewMode, setViewMode] = useState<'side-by-side' | 'overlay'>('overlay');
  const [overlayKind, setOverlayKind] = useState<'ela' | 'srm'>('ela');
  const [blendPct, setBlendPct] = useState<number>(60);

  // Surface flagged / attacked samples first for rapid forensic triage
  const orderedSamples = useMemo(() => {
    const rankWeight = (d: string) =>
      d === 'INSUFFICIENT_EVIDENCE' ? 0 : d === 'MANUAL_REVIEW_REQUIRED' ? 1 : 2;
    return [...samplesOverview].sort((a, b) => {
      const diff = rankWeight(a.decision) - rankWeight(b.decision);
      return diff !== 0 ? diff : a.sample_id.localeCompare(b.sample_id);
    });
  }, [samplesOverview]);

  const activeSample =
    samplesById[selectedSampleId] ??
    (orderedSamples[0] ? samplesById[orderedSamples[0].sample_id] : undefined);

  if (!activeSample) {
    return (
      <div className="rounded-xl border border-slate-800 bg-[#111827] p-6 text-sm text-slate-300">
        No sample data loaded for inspection.
      </div>
    );
  }

  const overlaySrc =
    overlayKind === 'ela'
      ? `data:image/png;base64,${activeSample.visuals.ela_b64}`
      : `data:image/png;base64,${activeSample.visuals.srm_b64}`;
  const rgbSrc = `data:image/png;base64,${activeSample.visuals.rgb_b64}`;
  const overlayLabel = overlayKind === 'ela' ? 'ELA Error-Level Heatmap' : 'SRM High-Pass Noise Residual';
  const f = activeSample.forensics;

  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
      {/* Sample Picker Sidebar */}
      <aside
        aria-label="Sample Picker"
        className="rounded-xl border border-slate-800/90 bg-[#111827] p-3 lg:col-span-3"
      >
        <div className="mb-2 flex items-center justify-between px-1">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Samples ({orderedSamples.length})
          </h2>
          <span className="font-mono-tech text-[11px] text-slate-400">Flagged first</span>
        </div>
        <div className="max-h-[760px] space-y-1.5 overflow-y-auto pr-1">
          {orderedSamples.map((s) => {
            const active = s.sample_id === activeSample.sample_id;
            const dotClass =
              s.decision === 'INSUFFICIENT_EVIDENCE'
                ? 'bg-red-400'
                : s.decision === 'MANUAL_REVIEW_REQUIRED'
                  ? 'bg-amber-400'
                  : 'bg-emerald-400';

            return (
              <button
                key={s.sample_id}
                type="button"
                onClick={() => onSelectSample(s.sample_id)}
                className={`flex w-full items-center gap-2.5 rounded-lg border p-2 text-left transition-colors ${
                  active
                    ? 'border-sky-500/60 bg-sky-500/10'
                    : 'border-slate-800/80 bg-[#0B0F17] hover:border-slate-700'
                }`}
              >
                <img
                  src={`data:image/png;base64,${s.thumbnail_rgb_b64}`}
                  alt={`Thumbnail for ${s.sample_id}`}
                  className="h-10 w-10 flex-none rounded border border-slate-800 object-cover"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="truncate font-mono-tech text-xs font-semibold text-slate-100">
                      {s.sample_id}
                    </span>
                    <span className={`h-2 w-2 flex-none rounded-full ${dotClass}`} aria-hidden="true" />
                  </div>
                  <div className="mt-0.5 flex items-center justify-between gap-1 font-mono-tech text-[10px] text-slate-400">
                    <span className="truncate">{s.contributor_id}</span>
                    {s.attack_tag ? (
                      <span className="rounded bg-red-500/15 px-1 text-red-300">{s.attack_tag}</span>
                    ) : (
                      <span>{s.predicted_label}</span>
                    )}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </aside>

      {/* Main Inspector Column */}
      <div className="space-y-5 lg:col-span-9">
        {/* Top Sample Header + Visual Canvas */}
        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="font-mono-tech text-base font-semibold text-slate-100">
                  {activeSample.sample_id}
                </h2>
                <DecisionBadge decision={activeSample.confidence_map.decision} />
                {activeSample.attack_tag ? (
                  <span className="rounded border border-red-500/40 bg-red-500/10 px-2 py-0.5 font-mono-tech text-[11px] text-red-300">
                    Injected Vector: {activeSample.attack_tag}
                  </span>
                ) : null}
              </div>
              <p className="mt-1 font-mono-tech text-xs text-slate-400">
                Contributor: <span className="text-slate-200">{activeSample.contributor_id}</span> ·
                UAV: <span className="text-slate-200">{activeSample.uav_id}</span> · Label:{' '}
                <span className="text-slate-200">{activeSample.label ?? 'N/A'}</span> · Predicted:{' '}
                <span className="text-sky-300">{activeSample.predicted_label}</span>
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-lg border border-slate-800 bg-[#0B0F17] p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode('overlay')}
                  aria-pressed={viewMode === 'overlay'}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ${
                    viewMode === 'overlay'
                      ? 'bg-sky-500/20 text-sky-200'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Layers className="h-3.5 w-3.5" /> Interactive Overlay
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode('side-by-side')}
                  aria-pressed={viewMode === 'side-by-side'}
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium ${
                    viewMode === 'side-by-side'
                      ? 'bg-sky-500/20 text-sky-200'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Eye className="h-3.5 w-3.5" /> Side-by-Side
                </button>
              </div>

              <div className="inline-flex rounded-lg border border-slate-800 bg-[#0B0F17] p-0.5">
                <button
                  type="button"
                  onClick={() => setOverlayKind('ela')}
                  aria-pressed={overlayKind === 'ela'}
                  className={`rounded-md px-2.5 py-1 font-mono-tech text-xs ${
                    overlayKind === 'ela'
                      ? 'bg-amber-500/20 text-amber-200'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  ELA Heatmap
                </button>
                <button
                  type="button"
                  onClick={() => setOverlayKind('srm')}
                  aria-pressed={overlayKind === 'srm'}
                  className={`rounded-md px-2.5 py-1 font-mono-tech text-xs ${
                    overlayKind === 'srm'
                      ? 'bg-sky-500/20 text-sky-200'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  SRM Residual
                </button>
              </div>
            </div>
          </div>

          {/* Canvas Viewer */}
          <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-12">
            <div className="xl:col-span-7">
              {viewMode === 'overlay' ? (
                <div className="space-y-3">
                  <div className="relative aspect-square max-h-[420px] w-full overflow-hidden rounded-lg border border-slate-800 bg-[#0B0F17]">
                    <img
                      src={rgbSrc}
                      alt={`RGB source imagery for ${activeSample.sample_id}`}
                      className="h-full w-full object-contain"
                    />
                    <img
                      src={overlaySrc}
                      alt={`${overlayLabel} overlay for ${activeSample.sample_id}`}
                      style={{ opacity: blendPct / 100 }}
                      className="pointer-events-none absolute inset-0 h-full w-full object-contain mix-blend-screen"
                    />
                    <div className="absolute bottom-2 left-2 rounded border border-slate-700/80 bg-[#0B0F17]/90 px-2 py-1 font-mono-tech text-[11px] text-slate-200">
                      RGB + {overlayKind.toUpperCase()} ({blendPct}% opacity)
                    </div>
                  </div>
                  <div className="flex items-center gap-3 rounded-lg border border-slate-800 bg-[#0B0F17] px-3 py-2">
                    <label
                      htmlFor="forensic-blend-slider"
                      className="whitespace-nowrap font-mono-tech text-xs text-slate-300"
                    >
                      {overlayKind.toUpperCase()} Opacity:
                    </label>
                    <input
                      id="forensic-blend-slider"
                      type="range"
                      min={0}
                      max={100}
                      step={1}
                      value={blendPct}
                      aria-valuetext={`${blendPct} percent`}
                      onChange={(e) => setBlendPct(Number(e.target.value))}
                      style={{ ['--control-value' as string]: blendPct }}
                      className="forensic-slider"
                    />
                    <span className="w-10 text-right font-mono-tech text-xs text-sky-300">
                      {blendPct}%
                    </span>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <figure className="rounded-lg border border-slate-800 bg-[#0B0F17] p-2">
                    <img
                      src={rgbSrc}
                      alt={`RGB source for ${activeSample.sample_id}`}
                      className="aspect-square w-full rounded object-contain"
                    />
                    <figcaption className="mt-1.5 text-center font-mono-tech text-[11px] text-slate-300">
                      Original UAV Frame (RGB)
                    </figcaption>
                  </figure>
                  <figure className="rounded-lg border border-slate-800 bg-[#0B0F17] p-2">
                    <img
                      src={overlaySrc}
                      alt={`${overlayLabel} for ${activeSample.sample_id}`}
                      className="aspect-square w-full rounded object-contain"
                    />
                    <figcaption className="mt-1.5 text-center font-mono-tech text-[11px] text-sky-300">
                      {overlayLabel}
                    </figcaption>
                  </figure>
                </div>
              )}
            </div>

            {/* 5-Axis Evidence Confidence Map Card for selected sample */}
            <div className="flex flex-col justify-between rounded-lg border border-slate-800 bg-[#0B0F17] p-3.5 xl:col-span-5">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Sample 5-Axis Evidence Confidence Map
                </h3>
                <div className="mt-3 space-y-2.5">
                  {AXIS_ORDER.map((ax) => {
                    const assessment = activeSample.confidence_map.axes[ax];
                    if (!assessment) {
                      return null;
                    }
                    return (
                      <div
                        key={ax}
                        className="rounded border border-slate-800/90 bg-[#111827] p-2.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium text-slate-200">
                            {AXIS_LABELS[ax].label}
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="font-mono-tech text-xs text-slate-300">
                              {(assessment.score * 100).toFixed(0)}%
                            </span>
                            <AxisStatusBadge status={assessment.status} />
                          </div>
                        </div>
                        {assessment.triggered_gates.length > 0 ? (
                          <div className="mt-1.5 flex flex-wrap gap-1">
                            {assessment.triggered_gates.map((g) => (
                              <span
                                key={g}
                                className="rounded bg-slate-800 px-1.5 py-0.5 font-mono-tech text-[10px] text-amber-200"
                              >
                                {g}
                              </span>
                            ))}
                          </div>
                        ) : null}
                        {assessment.reasons.length > 0 ? (
                          <ul className="mt-1.5 space-y-0.5 text-[11px] text-slate-400">
                            {assessment.reasons.map((r, i) => (
                              <li key={i} className="font-mono-tech leading-snug">
                                {r}
                              </li>
                            ))}
                          </ul>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>

              {f.flags.length > 0 ? (
                <div className="mt-3 rounded border border-red-500/30 bg-red-500/5 p-2.5">
                  <div className="flex items-center gap-1.5 font-mono-tech text-[11px] font-semibold text-red-300">
                    <AlertTriangle className="h-3.5 w-3.5" /> Forensic Flags ({f.flags.length})
                  </div>
                  <ul className="mt-1 space-y-1 text-[11px] text-slate-300">
                    {f.flags.map((fl, i) => (
                      <li key={i} className="font-mono-tech">
                        [{fl.severity}] {fl.code}: {fl.message}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </div>
        </section>

        {/* Detailed Signal Telemetry Panels */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* 1. Container & JPEG Integrity */}
          <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-200">
              <FileImage className="h-3.5 w-3.5 text-sky-400" /> Container &amp; JPEG Integrity
            </h3>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 font-mono-tech text-xs">
              <dt className="text-slate-400">Format / Decode</dt>
              <dd className="text-slate-100">
                {f.container.format_detected ?? 'UNKNOWN'} ({f.container.decode_ok ? 'OK' : 'ERR'})
              </dd>
              <dt className="text-slate-400">Dimensions</dt>
              <dd className="text-slate-100">
                {f.container.width}×{f.container.height}×{f.container.channels} ({f.container.byte_size} B)
              </dd>
              <dt className="text-slate-400">JPEG EOI Offset</dt>
              <dd className="text-slate-100">{f.container.eoi_offset ?? '—'}</dd>
              <dt className="text-slate-400">Trailing Bytes After EOI</dt>
              <dd
                className={
                  f.container.trailing_bytes_count > 0 ? 'font-bold text-red-300' : 'text-emerald-300'
                }
              >
                {f.container.trailing_bytes_count} B
              </dd>
              <dt className="text-slate-400">DQT Tables / Anomaly</dt>
              <dd className={f.container.dqt_anomaly ? 'text-amber-300' : 'text-slate-200'}>
                {f.container.dqt_tables.length} tables (Q≈
                {f.container.dqt_tables[0]?.estimated_quality.toFixed(0) ?? '—'}) ·{' '}
                {f.container.dqt_anomaly ? 'ANOMALY' : 'NORMAL'}
              </dd>
              <dt className="text-slate-400">Truncated / Meta Mismatch</dt>
              <dd className="text-slate-200">
                {String(f.container.truncated)} / {String(f.container.metadata_dimension_mismatch)}
              </dd>
            </dl>
          </section>

          {/* 2. Spatial Tampering (ELA + SRM) */}
          <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-200">
              <Layers className="h-3.5 w-3.5 text-amber-400" /> Spatial Tampering (ELA + SRM)
            </h3>
            {f.spatial_tampering ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 font-mono-tech text-xs">
                <dt className="text-slate-400">ELA Block Max / Median</dt>
                <dd
                  className={
                    f.spatial_tampering.ela.ela_block_max_to_median_ratio >= 4
                      ? 'font-bold text-amber-300'
                      : 'text-slate-100'
                  }
                >
                  {f.spatial_tampering.ela.ela_block_max_to_median_ratio.toFixed(3)}×
                </dd>
                <dt className="text-slate-400">ELA Mean / Max Error</dt>
                <dd className="text-slate-100">
                  {f.spatial_tampering.ela.mean_error.toFixed(4)} /{' '}
                  {f.spatial_tampering.ela.max_error.toFixed(4)} (Q{f.spatial_tampering.ela.quality})
                </dd>
                <dt className="text-slate-400">SRM Noise Inconsistency</dt>
                <dd
                  className={
                    f.spatial_tampering.srm.noise_inconsistency_ratio >= 6
                      ? 'font-bold text-amber-300'
                      : 'text-slate-100'
                  }
                >
                  {f.spatial_tampering.srm.noise_inconsistency_ratio.toFixed(3)}×
                </dd>
                <dt className="text-slate-400">SRM Excess Kurtosis</dt>
                <dd className="text-slate-100">
                  {f.spatial_tampering.srm.residual_excess_kurtosis.toFixed(3)}
                </dd>
                <dt className="text-slate-400">Spatial Anomaly Score</dt>
                <dd className="text-sky-300">
                  {f.spatial_tampering.anomaly_score.toFixed(4)}
                </dd>
              </dl>
            ) : (
              <p className="text-xs text-slate-500">Spatial analysis unavailable.</p>
            )}
          </section>

          {/* 3. UAV-Aware Patch Quality & Exposure */}
          <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-200">
              <FileImage className="h-3.5 w-3.5 text-emerald-400" /> UAV Patch Quality &amp; Exposure
            </h3>
            {f.patch_quality ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 font-mono-tech text-xs">
                <dt className="text-slate-400">Laplacian Var (p90 / Mean)</dt>
                <dd className="text-slate-100">
                  {f.patch_quality.p90_laplacian_var.toFixed(1)} /{' '}
                  {f.patch_quality.mean_laplacian_var.toFixed(1)}
                </dd>
                <dt className="text-slate-400">FFT High-Freq Ratio (p90)</dt>
                <dd className="text-slate-100">
                  {f.patch_quality.p90_fft_high_freq_ratio.toFixed(4)}
                </dd>
                <dt className="text-slate-400">Tenengrad Energy (p90)</dt>
                <dd className="text-slate-100">
                  {f.patch_quality.p90_tenengrad_energy.toFixed(1)}
                </dd>
                <dt className="text-slate-400">Shadow / Highlight Clip</dt>
                <dd className="text-slate-100">
                  {(f.patch_quality.shadow_clip_fraction * 100).toFixed(2)}% /{' '}
                  {(f.patch_quality.highlight_clip_fraction * 100).toFixed(2)}%
                </dd>
                <dt className="text-slate-400">Luminance Entropy</dt>
                <dd className="text-slate-100">
                  {f.patch_quality.luminance_entropy_bits.toFixed(3)} bits
                </dd>
              </dl>
            ) : (
              <p className="text-xs text-slate-500">Patch quality unavailable.</p>
            )}
          </section>

          {/* 4. Perceptual Hashes & BK-Tree Near-Duplicates */}
          <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-200">
              <Fingerprint className="h-3.5 w-3.5 text-sky-400" /> Perceptual Hash &amp; BK-Tree Matches
            </h3>
            {f.perceptual_hashes ? (
              <div className="space-y-2 font-mono-tech text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <div className="text-[11px] text-slate-400">64-bit pHash</div>
                    <div className="text-sky-300">{f.perceptual_hashes.phash_hex}</div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-400">64-bit dHash</div>
                    <div className="text-slate-200">{f.perceptual_hashes.dhash_hex}</div>
                  </div>
                </div>
                {f.perceptual_hashes.near_duplicates.length > 0 ? (
                  <div className="mt-2 rounded border border-amber-500/30 bg-amber-500/5 p-2">
                    <div className="text-[11px] font-semibold text-amber-300">
                      BK-Tree Near-Duplicate Hits ({f.perceptual_hashes.near_duplicates.length})
                    </div>
                    <ul className="mt-1 space-y-0.5 text-[11px] text-slate-300">
                      {f.perceptual_hashes.near_duplicates.map((m, idx) => (
                        <li key={idx}>
                          • {m.item_id} ({m.hash_type} Hamming dist = {m.distance})
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : (
                  <div className="text-[11px] text-emerald-300">No near-duplicate flood hits.</div>
                )}
              </div>
            ) : (
              <p className="text-xs text-slate-500">Perceptual hash data unavailable.</p>
            )}
          </section>
        </div>

        {/* 5. UAV Kinematics & Telemetry Transitions */}
        <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-200">
              <Compass className="h-3.5 w-3.5 text-sky-400" /> UAV Sensor Telemetry &amp; Trajectory Kinematics
            </h3>
            {f.kinematics ? (
              <span
                className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-medium ${
                  f.kinematics.valid
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : 'border-red-500/40 bg-red-500/10 text-red-300'
                }`}
              >
                {f.kinematics.valid ? 'KINEMATICS PLAUSIBLE' : 'KINEMATIC VIOLATION'}
              </span>
            ) : null}
          </div>

          <div className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800 bg-[#0B0F17] p-3 font-mono-tech text-xs sm:grid-cols-4 lg:grid-cols-6">
            <div>
              <div className="text-[10px] text-slate-400">Coordinates</div>
              <div className="text-slate-100">
                {activeSample.telemetry.lat.toFixed(4)}, {activeSample.telemetry.lon.toFixed(4)}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-400">Altitude / Speed Max</div>
              <div className="text-slate-100">
                {activeSample.telemetry.alt_m.toFixed(1)}m ·{' '}
                {f.kinematics?.max_observed_horiz_speed_mps.toFixed(1) ?? '0.0'} m/s
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-400">Gimbal P / Y / R</div>
              <div className="text-slate-100">
                {activeSample.telemetry.gimbal_pitch_deg}° / {activeSample.telemetry.gimbal_yaw_deg}° /{' '}
                {activeSample.telemetry.gimbal_roll_deg}°
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-400">Exposure</div>
              <div className="text-slate-100">
                ISO {activeSample.telemetry.iso} · {activeSample.telemetry.shutter_s}s
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-400">Max Jump Distance</div>
              <div
                className={
                  (f.kinematics?.max_observed_jump_meters ?? 0) >= 2500
                    ? 'font-bold text-red-300'
                    : 'text-slate-100'
                }
              >
                {f.kinematics?.max_observed_jump_meters.toFixed(1) ?? '0.0'} m
              </div>
            </div>
            <div>
              <div className="text-[10px] text-slate-400">Timestamp UTC</div>
              <div className="truncate text-slate-200" title={activeSample.telemetry.timestamp_utc}>
                {activeSample.telemetry.timestamp_utc}
              </div>
            </div>
          </div>

          {f.kinematics && f.kinematics.transitions.length > 0 ? (
            <div className="mt-3 overflow-x-auto rounded-lg border border-slate-800">
              <table className="w-full border-collapse text-left font-mono-tech text-xs">
                <caption className="visually-hidden">UAV frame-to-frame kinematic transitions</caption>
                <thead className="bg-[#161F2E] text-[10px] uppercase text-slate-300">
                  <tr>
                    <th scope="col" className="border-b border-slate-800 px-3 py-2">Transition</th>
                    <th scope="col" className="border-b border-slate-800 px-3 py-2">dt (s)</th>
                    <th scope="col" className="border-b border-slate-800 px-3 py-2">Dist (m)</th>
                    <th scope="col" className="border-b border-slate-800 px-3 py-2">Horiz Speed</th>
                    <th scope="col" className="border-b border-slate-800 px-3 py-2">Violations</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 bg-[#0B0F17]">
                  {f.kinematics.transitions.map((tr, i) => (
                    <tr key={i} className={tr.plausible ? '' : 'bg-red-500/5'}>
                      <td className="px-3 py-1.5 text-slate-200">
                        {tr.from_frame_id} → {tr.to_frame_id}
                      </td>
                      <td className={`px-3 py-1.5 ${tr.dt_seconds <= 0 ? 'text-red-300' : 'text-slate-300'}`}>
                        {tr.dt_seconds.toFixed(2)}
                      </td>
                      <td className="px-3 py-1.5 text-slate-300">{tr.distance_meters.toFixed(1)}</td>
                      <td className="px-3 py-1.5 text-slate-300">
                        {tr.horiz_speed_mps !== null ? `${tr.horiz_speed_mps.toFixed(2)} m/s` : '—'}
                      </td>
                      <td className="px-3 py-1.5 text-red-300">
                        {tr.violation_reasons.length > 0 ? tr.violation_reasons.join('; ') : 'None'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}
