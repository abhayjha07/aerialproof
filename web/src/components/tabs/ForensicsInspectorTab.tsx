import { ArrowLeft, Compass, FileImage, Fingerprint, Layers } from 'lucide-react';
import { useEffect, useMemo, useRef } from 'react';
import { imageDataUri } from '../../lib/imageDataUri';
import {
  BATCH_REVIEW_REASON, DATASET_SHIFT_GATE, isBatchShiftExplanation, reviewAttribution, UNKNOWN_REVIEW_REASON,
} from '../../lib/reviewAttribution';
import type { AuditDecision, MissionSampleOverview, SampleDetailResponse } from '../../types/aerialproof';
import { ImageFindings, reviewFlags, srmAdvisories } from '../ImageFindings';
import { SplitCurtainViewer } from '../SplitCurtainViewer';
import { AXIS_LABELS, AXIS_ORDER } from '../StatusBadges';

const decisionLabels: Record<AuditDecision, string> = {
  VERIFIED_FOR_REVIEW: 'Verified for review',
  MANUAL_REVIEW_REQUIRED: 'Manual review required',
  INSUFFICIENT_EVIDENCE: 'Insufficient evidence',
};

const decisionOrder: Record<AuditDecision, number> = {
  INSUFFICIENT_EVIDENCE: 0,
  MANUAL_REVIEW_REQUIRED: 1,
  VERIFIED_FOR_REVIEW: 2,
};

export function ForensicsInspectorTab({
  samplesOverview,
  samplesById,
  selectedSampleId,
  onSelectSample,
  onBackToTriage,
}: {
  samplesOverview: MissionSampleOverview[];
  samplesById: Record<string, SampleDetailResponse>;
  selectedSampleId: string;
  onSelectSample: (sampleId: string) => void;
  onBackToTriage?: () => void;
}) {
  const filmstripRef = useRef<HTMLDivElement>(null);
  const selectedRef = useRef<HTMLButtonElement>(null);
  const orderedSamples = useMemo(() => [...samplesOverview].sort((a, b) =>
    decisionOrder[a.decision] - decisionOrder[b.decision] || a.sample_id.localeCompare(b.sample_id),
  ), [samplesOverview]);
  const activeSample = samplesById[selectedSampleId] ?? samplesById[orderedSamples[0]?.sample_id ?? ''];

  useEffect(() => {
    const strip = filmstripRef.current;
    const selected = selectedRef.current;
    if (!strip || !selected) return;
    const stripBounds = strip.getBoundingClientRect();
    const selectedBounds = selected.getBoundingClientRect();
    if (selectedBounds.left < stripBounds.left) {
      strip.scrollLeft += selectedBounds.left - stripBounds.left - 4;
    } else if (selectedBounds.right > stripBounds.right) {
      strip.scrollLeft += selectedBounds.right - stripBounds.right + 4;
    }
  }, [activeSample?.sample_id]);

  if (!activeSample) return <p className="text-sm text-[#A9B8C5]">No sample images available.</p>;

  const f = activeSample.forensics;
  const decision = activeSample.confidence_map.decision;
  const attribution = reviewAttribution(decision, activeSample.confidence_map);
  const flags = reviewFlags(f, ({ code }) => code === 'JPEG_TRAILING_BYTES'
    ? 'The file contains extra data after the JPEG ends. Check the original file to see whether the extra data was expected.'
    : undefined);
  const scenario = activeSample.attack_tag === 'trailing_bytes'
    ? 'Extra data after JPEG ending'
    : activeSample.attack_tag?.replaceAll('_', ' ');
  const review = [
    ...(decision === 'INSUFFICIENT_EVIDENCE' ? [decisionLabels[decision]] : []),
    ...(attribution.batchShift ? [BATCH_REVIEW_REASON] : []),
    ...(attribution.unknown ? [UNKNOWN_REVIEW_REASON] : []),
    ...flags,
    ...(decision === 'MANUAL_REVIEW_REQUIRED' && !attribution.batchOnly ? [decisionLabels[decision]] : []),
  ];
  const checked = [
    'Image container',
    ...(f.spatial_tampering ? ['ELA and SRM review aids'] : []),
    ...(f.patch_quality ? ['Patch quality and exposure'] : []),
    ...(f.perceptual_hashes ? ['Perceptual hashes and near-duplicates'] : []),
    ...(f.kinematics ? ['Flight checks on simulated telemetry'] : []),
  ];
  const credential = f.container.is_jpeg ? f.c2pa : null;
  const unavailable = [
    ...(!f.spatial_tampering ? ['ELA and SRM overlays'] : []),
    ...(!f.patch_quality ? ['Patch quality and exposure'] : []),
    ...(!f.perceptual_hashes ? ['Perceptual hashes'] : []),
    ...(!f.kinematics ? ['Flight checks'] : []),
  ];
  const rawDigest = activeSample.lineage_nodes.find(({ node_type, payload }) =>
    node_type === 'RawArtifact' && payload.artifact_id === activeSample.sample_id
  )?.payload.digest as { sha256?: string; blake3?: string } | undefined;

  return (
    <div className="min-w-0 space-y-6">
      {onBackToTriage && (
        <button type="button" onClick={onBackToTriage}
          className="inline-flex min-h-11 items-center gap-2 rounded-md border border-[#9CC8F1]/35 px-3 text-sm font-semibold text-[#9CC8F1] hover:bg-[#9CC8F1]/10"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to mission triage
        </button>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(16rem,1fr)]">
        <section aria-label="Selected frame" className="min-w-0 space-y-3 rounded-lg border border-white/10 bg-[#0B1016] p-3 sm:p-4">
          <div key={activeSample.sample_id} className="frame-selection flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded">
            <h2 className="font-display text-lg font-semibold [overflow-wrap:anywhere]">{activeSample.sample_id}</h2>
            <p className="text-sm text-[#A9B8C5]">
              {f.container.format_detected ?? 'Image'} · {f.container.width ?? '—'} × {f.container.height ?? '—'}
              {' · '}{activeSample.label ?? activeSample.predicted_label}
            </p>
          </div>
          {scenario && <p className="text-xs text-[#A9B8C5]">Injected scenario · {scenario}</p>}
          <SplitCurtainViewer key={activeSample.sample_id} sample={activeSample} />
          <section aria-label="Sample mission filmstrip" className="min-w-0 border-t border-white/10 pt-2">
            <h3 className="font-display text-sm font-semibold">Mission images</h3>
            <div ref={filmstripRef} className="flex gap-2 overflow-x-auto px-1 py-1.5">
              {orderedSamples.map((sample) => {
                const selected = sample.sample_id === activeSample.sample_id;
                return (
                  <button
                    key={sample.sample_id}
                    ref={selected ? selectedRef : undefined}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => onSelectSample(sample.sample_id)}
                    className="w-24 shrink-0 overflow-hidden rounded-md border border-white/15 bg-[#080D14] text-left hover:border-[#13C8E8]/50 aria-pressed:border-[#13C8E8] aria-pressed:bg-[#13C8E8]/12 aria-pressed:text-[#83E8F8]"
                  >
                    <img src={imageDataUri(sample.thumbnail_rgb_b64)} alt="" className="h-11 w-full object-cover" loading="lazy" />
                    <span className="block truncate px-1.5 py-1 font-mono-tech text-[11px] font-medium">
                      {sample.sample_id}{selected && <span aria-hidden="true" className="ml-1 text-[#13C8E8]">✓</span>}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>
        </section>
        <ImageFindings key={activeSample.sample_id} review={review} advisories={srmAdvisories(f)} checked={checked} unavailable={unavailable} credential={credential} reviewFirst />
      </div>

      <details className="space-y-4 border-b border-white/10 pb-4">
        <summary className="w-fit cursor-pointer font-display text-base font-semibold">Metadata and check details</summary>
        <div className="space-y-2 text-sm text-[#A9B8C5] [overflow-wrap:anywhere]">
          <p>Contributor {activeSample.contributor_id} · Source label {activeSample.label ?? 'Unavailable'} · Predicted class {activeSample.predicted_label}</p>
          {rawDigest?.sha256 && <p>SHA-256 <code className="font-mono-tech text-xs">{rawDigest.sha256}</code></p>}
          {rawDigest?.blake3 && <p>BLAKE3 <code className="font-mono-tech text-xs">{rawDigest.blake3}</code></p>}
          {credential && <p>C2PA check · {credential.detail}</p>}
          {f.flags.length > 0 && (
            <ul aria-label="All forensic flags" className="list-disc space-y-1 pl-4">
              {f.flags.map((flag, index) => <li key={index}>{flag.severity} · {flag.code} · {flag.message}</li>)}
            </ul>
          )}
        </div>
        <section aria-label="Evidence policy assessments" className="divide-y divide-white/10 rounded-lg border border-white/10">
          {AXIS_ORDER.map((axis) => {
            const assessment = activeSample.confidence_map.axes[axis];
            if (!assessment) return null;
            const gates = assessment.triggered_gates.filter(gate => !attribution.batchShift || gate !== DATASET_SHIFT_GATE);
            const reasons = assessment.reasons.filter(reason => !attribution.batchShift || !isBatchShiftExplanation(reason));
            return (
              <div className="p-3 text-sm [overflow-wrap:anywhere]" key={axis}>
                <h3 className="font-semibold">{AXIS_LABELS[axis].label} · {assessment.status} · {(assessment.score * 100).toFixed(0)}%</h3>
                {gates.length > 0 && <p className="mt-1 text-[#A9B8C5]">{gates.join(', ')}</p>}
                {reasons.map((reason, index) => <p key={index} className="mt-1 text-[#A9B8C5]">{reason}</p>)}
              </div>
            );
          })}
        </section>
        <div className="grid gap-4 md:grid-cols-2">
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
              <dd className="break-words text-[#DCEAF2]">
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

          {/* 2. ELA and SRM measurements */}
          <section className="ws-panel rounded-lg p-4">
            <h3 className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <Layers className="h-3.5 w-3.5 text-[#E6A74B]" /> ELA and SRM measurements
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
                <dd className="text-[#DCEAF2]">
                  {f.spatial_tampering.srm.noise_inconsistency_ratio.toFixed(3)}×
                </dd>
                <dt className="text-[#8194A5]">SRM Excess Kurtosis</dt>
                <dd className="text-[#DCEAF2]">
                  {f.spatial_tampering.srm.residual_excess_kurtosis.toFixed(3)}
                </dd>
                <dt className="text-[#8194A5]">Combined spatial diagnostic score</dt>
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
                  <div className="text-[11px] text-[#18C29C]">No near-duplicate matches.</div>
                )}
              </div>
            ) : (
              <p className="text-xs text-[#8194A5]">Perceptual hash data unavailable.</p>
            )}
          </section>
        </div>


        <section className="ws-panel rounded-lg p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#DCEAF2]">
              <Compass className="h-3.5 w-3.5 text-[#13C8E8]" /> Simulated telemetry and flight checks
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
                {f.kinematics?.max_observed_horiz_speed_mps.toFixed(1) ?? '—'} m/s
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
                {f.kinematics?.max_observed_jump_meters.toFixed(1) ?? '—'} m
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
      </details>
    </div>
  );
}
