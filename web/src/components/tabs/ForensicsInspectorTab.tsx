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
      <div className="ws-panel rounded-lg p-6 text-sm text-[#DCEAF2]">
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
        className="ws-panel rounded-lg p-3 lg:col-span-3"
      >
        <div className="mb-2 flex items-center justify-between px-1">
          <h2 className="font-display text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
            Samples ({orderedSamples.length})
          </h2>
          <span className="font-mono-tech text-[11px] text-[#8194A5]">Flagged first</span>
        </div>
        <div className="max-h-[760px] space-y-1.5 overflow-y-auto pr-1">
          {orderedSamples.map((s) => {
            const active = s.sample_id === activeSample.sample_id;
            const dotClass =
              s.decision === 'INSUFFICIENT_EVIDENCE'
                ? 'bg-[#E35D5B]'
                : s.decision === 'MANUAL_REVIEW_REQUIRED'
                  ? 'bg-[#E6A74B]'
                  : 'bg-[#18C29C]';

            return (
              <button
                key={s.sample_id}
                type="button"
                onClick={() => onSelectSample(s.sample_id)}
                className={`flex w-full items-center gap-2.5 rounded-md border p-2 text-left transition-colors ${
                  active
                    ? 'border-[#13C8E8]/60 bg-[#0E1722]'
                    : 'border-[rgba(220,234,242,0.08)] bg-[#05090E] hover:border-[rgba(19,200,232,0.28)]'
                }`}
              >
                <img
                  src={`data:image/png;base64,${s.thumbnail_rgb_b64}`}
                  alt={`Thumbnail for ${s.sample_id}`}
                  className="h-10 w-10 flex-none rounded border border-[rgba(220,234,242,0.08)] object-cover"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="truncate font-mono-tech text-xs font-semibold text-[#DCEAF2]">
                      {s.sample_id}
                    </span>
                    <span className={`h-2 w-2 flex-none rounded-full ${dotClass}`} aria-hidden="true" />
                  </div>
                  <div className="mt-0.5 flex items-center justify-between gap-1 font-mono-tech text-[10px] text-[#8194A5]">
                    <span className="truncate">{s.contributor_id}</span>
                    {s.attack_tag ? (
                      <span className="rounded bg-[#E35D5B]/15 px-1 text-[#E35D5B]">{s.attack_tag}</span>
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
        <section className="ws-panel ws-corner-ticks rounded-lg p-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[rgba(220,234,242,0.08)] pb-3">
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="font-mono-tech text-base font-semibold text-[#DCEAF2]">
                  {activeSample.sample_id}
                </h2>
                <DecisionBadge decision={activeSample.confidence_map.decision} />
                {activeSample.attack_tag ? (
                  <span className="rounded border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-2 py-0.5 font-mono-tech text-[11px] text-[#E35D5B]">
                    Injected Vector: {activeSample.attack_tag}
                  </span>
                ) : null}
              </div>
              <p className="mt-1 font-mono-tech text-xs text-[#8194A5]">
                Contributor: <span className="text-[#DCEAF2]">{activeSample.contributor_id}</span> ·
                UAV: <span className="text-[#DCEAF2]">{activeSample.uav_id}</span> · Label:{' '}
                <span className="text-[#DCEAF2]">{activeSample.label ?? 'N/A'}</span> · Predicted:{' '}
                <span className="text-[#13C8E8]">{activeSample.predicted_label}</span>
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-md border border-[rgba(220,234,242,0.08)] bg-[#05090E] p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode('overlay')}
                  aria-pressed={viewMode === 'overlay'}
                  className={`inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium ${
                    viewMode === 'overlay'
                      ? 'bg-[#13C8E8]/20 text-[#DCEAF2]'
                      : 'text-[#8194A5] hover:text-[#DCEAF2]'
                  }`}
                >
                  <Layers className="h-3.5 w-3.5 text-[#13C8E8]" /> Interactive Overlay
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode('side-by-side')}
                  aria-pressed={viewMode === 'side-by-side'}
                  className={`inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium ${
                    viewMode === 'side-by-side'
                      ? 'bg-[#13C8E8]/20 text-[#DCEAF2]'
                      : 'text-[#8194A5] hover:text-[#DCEAF2]'
                  }`}
                >
                  <Eye className="h-3.5 w-3.5 text-[#13C8E8]" /> Side-by-Side
                </button>
              </div>

              <div className="inline-flex rounded-md border border-[rgba(220,234,242,0.08)] bg-[#05090E] p-0.5">
                <button
                  type="button"
                  onClick={() => setOverlayKind('ela')}
                  aria-pressed={overlayKind === 'ela'}
                  className={`rounded px-2.5 py-1 font-mono-tech text-xs ${
                    overlayKind === 'ela'
                      ? 'bg-[#E6A74B]/20 text-[#E6A74B]'
                      : 'text-[#8194A5] hover:text-[#DCEAF2]'
                  }`}
                >
                  ELA Heatmap
                </button>
                <button
                  type="button"
                  onClick={() => setOverlayKind('srm')}
                  aria-pressed={overlayKind === 'srm'}
                  className={`rounded px-2.5 py-1 font-mono-tech text-xs ${
                    overlayKind === 'srm'
                      ? 'bg-[#13C8E8]/20 text-[#13C8E8]'
                      : 'text-[#8194A5] hover:text-[#DCEAF2]'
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
                  <div className="ws-inset relative aspect-square max-h-[420px] w-full overflow-hidden rounded-md">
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
                    <div className="absolute bottom-2 left-2 rounded border border-[rgba(19,200,232,0.25)] bg-[#05090E]/92 px-2 py-1 font-mono-tech text-[11px] text-[#DCEAF2]">
                      RGB + {overlayKind.toUpperCase()} ({blendPct}% opacity)
                    </div>
                  </div>
                  <div className="ws-inset flex items-center gap-3 rounded-md px-3 py-2">
                    <label
                      htmlFor="forensic-blend-slider"
                      className="whitespace-nowrap font-mono-tech text-xs text-[#DCEAF2]"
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
                    <span className="w-10 text-right font-mono-tech text-xs text-[#13C8E8]">
                      {blendPct}%
                    </span>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <figure className="ws-inset rounded-md p-2">
                    <img
                      src={rgbSrc}
                      alt={`RGB source for ${activeSample.sample_id}`}
                      className="aspect-square w-full rounded object-contain"
                    />
                    <figcaption className="mt-1.5 text-center font-mono-tech text-[11px] text-[#DCEAF2]">
                      Original UAV Frame (RGB)
                    </figcaption>
                  </figure>
                  <figure className="ws-inset rounded-md p-2">
                    <img
                      src={overlaySrc}
                      alt={`${overlayLabel} for ${activeSample.sample_id}`}
                      className="aspect-square w-full rounded object-contain"
                    />
                    <figcaption className="mt-1.5 text-center font-mono-tech text-[11px] text-[#13C8E8]">
                      {overlayLabel}
                    </figcaption>
                  </figure>
                </div>
              )}
            </div>

            {/* 5-Axis Evidence Confidence Map Card */}
            <div className="ws-inset flex flex-col justify-between rounded-md p-3.5 xl:col-span-5">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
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
                        className="ws-panel rounded p-2.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium text-[#DCEAF2]">
                            {AXIS_LABELS[ax].label}
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="font-mono-tech text-xs text-[#8194A5]">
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
                                className="rounded border border-[#E6A74B]/30 bg-[#0E1722] px-1.5 py-0.5 font-mono-tech text-[10px] text-[#E6A74B]"
                              >
                                {g}
                              </span>
                            ))}
                          </div>
                        ) : null}
                        {assessment.reasons.length > 0 ? (
                          <ul className="mt-1.5 space-y-0.5 text-[11px] text-[#8194A5]">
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
                <div className="mt-3 rounded border border-[#E35D5B]/35 bg-[#E35D5B]/5 p-2.5">
                  <div className="flex items-center gap-1.5 font-mono-tech text-[11px] font-semibold text-[#E35D5B]">
                    <AlertTriangle className="h-3.5 w-3.5" /> Forensic Flags ({f.flags.length})
                  </div>
                  <ul className="mt-1 space-y-1 text-[11px] text-[#DCEAF2]">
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
          <section className="ws-panel rounded-lg p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <FileImage className="h-3.5 w-3.5 text-[#13C8E8]" /> Container &amp; JPEG Integrity
            </h3>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 font-mono-tech text-xs">
              <dt className="text-[#8194A5]">Format / Decode</dt>
              <dd className="text-[#DCEAF2]">
                {f.container.format_detected ?? 'UNKNOWN'} ({f.container.decode_ok ? 'OK' : 'ERR'})
              </dd>
              <dt className="text-[#8194A5]">Dimensions</dt>
              <dd className="text-[#DCEAF2]">
                {f.container.width}×{f.container.height}×{f.container.channels} ({f.container.byte_size} B)
              </dd>
              <dt className="text-[#8194A5]">JPEG EOI Offset</dt>
              <dd className="text-[#DCEAF2]">{f.container.eoi_offset ?? '—'}</dd>
              <dt className="text-[#8194A5]">Trailing Bytes After EOI</dt>
              <dd
                className={
                  f.container.trailing_bytes_count > 0 ? 'font-bold text-[#E35D5B]' : 'text-[#18C29C]'
                }
              >
                {f.container.trailing_bytes_count} B
              </dd>
              <dt className="text-[#8194A5]">DQT Tables / Anomaly</dt>
              <dd className={f.container.dqt_anomaly ? 'text-[#E6A74B]' : 'text-[#DCEAF2]'}>
                {f.container.dqt_tables.length} tables (Q≈
                {f.container.dqt_tables[0]?.estimated_quality.toFixed(0) ?? '—'}) ·{' '}
                {f.container.dqt_anomaly ? 'ANOMALY' : 'NORMAL'}
              </dd>
              <dt className="text-[#8194A5]">Truncated / Meta Mismatch</dt>
              <dd className="text-[#DCEAF2]">
                {String(f.container.truncated)} / {String(f.container.metadata_dimension_mismatch)}
              </dd>
            </dl>
          </section>

          {/* 2. Spatial Tampering (ELA + SRM) */}
          <section className="ws-panel rounded-lg p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <Layers className="h-3.5 w-3.5 text-[#E6A74B]" /> Spatial Tampering (ELA + SRM)
            </h3>
            {f.spatial_tampering ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 font-mono-tech text-xs">
                <dt className="text-[#8194A5]">ELA Block Max / Median</dt>
                <dd
                  className={
                    f.spatial_tampering.ela.ela_block_max_to_median_ratio >= 4
                      ? 'font-bold text-[#E6A74B]'
                      : 'text-[#DCEAF2]'
                  }
                >
                  {f.spatial_tampering.ela.ela_block_max_to_median_ratio.toFixed(3)}×
                </dd>
                <dt className="text-[#8194A5]">ELA Mean / Max Error</dt>
                <dd className="text-[#DCEAF2]">
                  {f.spatial_tampering.ela.mean_error.toFixed(4)} /{' '}
                  {f.spatial_tampering.ela.max_error.toFixed(4)} (Q{f.spatial_tampering.ela.quality})
                </dd>
                <dt className="text-[#8194A5]">SRM Noise Inconsistency</dt>
                <dd
                  className={
                    f.spatial_tampering.srm.noise_inconsistency_ratio >= 6
                      ? 'font-bold text-[#E6A74B]'
                      : 'text-[#DCEAF2]'
                  }
                >
                  {f.spatial_tampering.srm.noise_inconsistency_ratio.toFixed(3)}×
                </dd>
                <dt className="text-[#8194A5]">SRM Excess Kurtosis</dt>
                <dd className="text-[#DCEAF2]">
                  {f.spatial_tampering.srm.residual_excess_kurtosis.toFixed(3)}
                </dd>
                <dt className="text-[#8194A5]">Spatial Anomaly Score</dt>
                <dd className="text-[#13C8E8]">
                  {f.spatial_tampering.anomaly_score.toFixed(4)}
                </dd>
              </dl>
            ) : (
              <p className="text-xs text-[#8194A5]">Spatial analysis unavailable.</p>
            )}
          </section>

          {/* 3. UAV-Aware Patch Quality & Exposure */}
          <section className="ws-panel rounded-lg p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <FileImage className="h-3.5 w-3.5 text-[#18C29C]" /> UAV Patch Quality &amp; Exposure
            </h3>
            {f.patch_quality ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 font-mono-tech text-xs">
                <dt className="text-[#8194A5]">Laplacian Var (p90 / Mean)</dt>
                <dd className="text-[#DCEAF2]">
                  {f.patch_quality.p90_laplacian_var.toFixed(1)} /{' '}
                  {f.patch_quality.mean_laplacian_var.toFixed(1)}
                </dd>
                <dt className="text-[#8194A5]">FFT High-Freq Ratio (p90)</dt>
                <dd className="text-[#DCEAF2]">
                  {f.patch_quality.p90_fft_high_freq_ratio.toFixed(4)}
                </dd>
                <dt className="text-[#8194A5]">Tenengrad Energy (p90)</dt>
                <dd className="text-[#DCEAF2]">
                  {f.patch_quality.p90_tenengrad_energy.toFixed(1)}
                </dd>
                <dt className="text-[#8194A5]">Shadow / Highlight Clip</dt>
                <dd className="text-[#DCEAF2]">
                  {(f.patch_quality.shadow_clip_fraction * 100).toFixed(2)}% /{' '}
                  {(f.patch_quality.highlight_clip_fraction * 100).toFixed(2)}%
                </dd>
                <dt className="text-[#8194A5]">Luminance Entropy</dt>
                <dd className="text-[#DCEAF2]">
                  {f.patch_quality.luminance_entropy_bits.toFixed(3)} bits
                </dd>
              </dl>
            ) : (
              <p className="text-xs text-[#8194A5]">Patch quality unavailable.</p>
            )}
          </section>

          {/* 4. Perceptual Hashes & BK-Tree Near-Duplicates */}
          <section className="ws-panel rounded-lg p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <Fingerprint className="h-3.5 w-3.5 text-[#13C8E8]" /> Perceptual Hash &amp; BK-Tree Matches
            </h3>
            {f.perceptual_hashes ? (
              <div className="space-y-2 font-mono-tech text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <div className="text-[11px] text-[#8194A5]">64-bit pHash</div>
                    <div className="text-[#13C8E8]">{f.perceptual_hashes.phash_hex}</div>
                  </div>
                  <div>
                    <div className="text-[11px] text-[#8194A5]">64-bit dHash</div>
                    <div className="text-[#DCEAF2]">{f.perceptual_hashes.dhash_hex}</div>
                  </div>
                </div>
                {f.perceptual_hashes.near_duplicates.length > 0 ? (
                  <div className="mt-2 rounded border border-[#E6A74B]/35 bg-[#E6A74B]/5 p-2">
                    <div className="text-[11px] font-semibold text-[#E6A74B]">
                      BK-Tree Near-Duplicate Hits ({f.perceptual_hashes.near_duplicates.length})
                    </div>
                    <ul className="mt-1 space-y-0.5 text-[11px] text-[#DCEAF2]">
                      {f.perceptual_hashes.near_duplicates.map((m, idx) => (
                        <li key={idx}>
                          • {m.item_id} ({m.hash_type} Hamming dist = {m.distance})
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : (
                  <div className="text-[11px] text-[#18C29C]">No near-duplicate flood hits.</div>
                )}
              </div>
            ) : (
              <p className="text-xs text-[#8194A5]">Perceptual hash data unavailable.</p>
            )}
          </section>
        </div>

        {/* 5. UAV Kinematics & Telemetry Transitions */}
        <section className="ws-panel rounded-lg p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <Compass className="h-3.5 w-3.5 text-[#13C8E8]" /> UAV Sensor Telemetry &amp; Trajectory Kinematics
            </h3>
            {f.kinematics ? (
              <span
                className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] font-medium ${
                  f.kinematics.valid
                    ? 'border-[#18C29C]/45 bg-[#18C29C]/10 text-[#18C29C]'
                    : 'border-[#E35D5B]/45 bg-[#E35D5B]/10 text-[#E35D5B]'
                }`}
              >
                {f.kinematics.valid ? 'KINEMATICS PLAUSIBLE' : 'KINEMATIC VIOLATION'}
              </span>
            ) : null}
          </div>

          <div className="ws-inset grid grid-cols-2 gap-3 rounded-md p-3 font-mono-tech text-xs sm:grid-cols-4 lg:grid-cols-6">
            <div>
              <div className="text-[10px] text-[#8194A5]">Coordinates</div>
              <div className="text-[#DCEAF2]">
                {activeSample.telemetry.lat.toFixed(4)}, {activeSample.telemetry.lon.toFixed(4)}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">Altitude / Speed Max</div>
              <div className="text-[#DCEAF2]">
                {activeSample.telemetry.alt_m.toFixed(1)}m ·{' '}
                {f.kinematics?.max_observed_horiz_speed_mps.toFixed(1) ?? '0.0'} m/s
              </div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">Gimbal P / Y / R</div>
              <div className="text-[#DCEAF2]">
                {activeSample.telemetry.gimbal_pitch_deg}° / {activeSample.telemetry.gimbal_yaw_deg}° /{' '}
                {activeSample.telemetry.gimbal_roll_deg}°
              </div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">Exposure</div>
              <div className="text-[#DCEAF2]">
                ISO {activeSample.telemetry.iso} · {activeSample.telemetry.shutter_s}s
              </div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">Max Jump Distance</div>
              <div
                className={
                  (f.kinematics?.max_observed_jump_meters ?? 0) >= 2500
                    ? 'font-bold text-[#E35D5B]'
                    : 'text-[#DCEAF2]'
                }
              >
                {f.kinematics?.max_observed_jump_meters.toFixed(1) ?? '0.0'} m
              </div>
            </div>
            <div>
              <div className="text-[10px] text-[#8194A5]">Timestamp UTC</div>
              <div className="truncate text-[#DCEAF2]" title={activeSample.telemetry.timestamp_utc}>
                {activeSample.telemetry.timestamp_utc}
              </div>
            </div>
          </div>

          {f.kinematics && f.kinematics.transitions.length > 0 ? (
            <div className="mt-3 overflow-x-auto rounded-md border border-[rgba(220,234,242,0.08)]">
              <table className="w-full border-collapse text-left font-mono-tech text-xs">
                <caption className="visually-hidden">UAV frame-to-frame kinematic transitions</caption>
                <thead className="bg-[#0E1722] text-[10px] uppercase text-[#8194A5]">
                  <tr>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Transition</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">dt (s)</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Dist (m)</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Horiz Speed</th>
                    <th scope="col" className="border-b border-[rgba(220,234,242,0.08)] px-3 py-2">Violations</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[rgba(220,234,242,0.06)] bg-[#05090E]">
                  {f.kinematics.transitions.map((tr, i) => (
                    <tr key={i} className={tr.plausible ? '' : 'bg-[#E35D5B]/5'}>
                      <td className="px-3 py-1.5 text-[#DCEAF2]">
                        {tr.from_frame_id} → {tr.to_frame_id}
                      </td>
                      <td className={`px-3 py-1.5 ${tr.dt_seconds <= 0 ? 'text-[#E35D5B]' : 'text-[#8194A5]'}`}>
                        {tr.dt_seconds.toFixed(2)}
                      </td>
                      <td className="px-3 py-1.5 text-[#8194A5]">{tr.distance_meters.toFixed(1)}</td>
                      <td className="px-3 py-1.5 text-[#8194A5]">
                        {tr.horiz_speed_mps !== null ? `${tr.horiz_speed_mps.toFixed(2)} m/s` : '—'}
                      </td>
                      <td className="px-3 py-1.5 text-[#E35D5B]">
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
