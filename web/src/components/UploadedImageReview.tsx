import FeatureBoundary from './FeatureBoundary';
import { lazy, Suspense, useState } from 'react';
import { initialScene, describe } from '../lib/localScene';
import type { ReactNode } from 'react';
import { Info, Limitations } from './InspectionFields';
import { Report, Histogram, type Completion } from './Report';
import { SplitCurtainViewer } from './SplitCurtainViewer';
import { ImageFindings, reviewFlags, srmAdvisories } from './ImageFindings';
import { type LiveImageInspectionResult } from '../lib/browserForensics';
const LocalScene = lazy(() => import('./LocalScene'));
const LIMITS = [
  'Browser image inspection is an empirical diagnostic and does not establish capture authenticity.',
  'No hardware root-of-trust or camera attestation is checked.',
  'Patch-sensitivity or spectral checks do not prove a model benign or backdoor-free.',
];

const ENGINE_LABELS: Record<LiveImageInspectionResult['engine_source'], string> = {
  browser_local: 'Browser (native)',
  local_python_fastapi: 'Python server',
  browser_pyodide_worker: 'Python in browser (Pyodide)',
};

export function UploadedImageReview({
  sourceUrl,
  bytes,
  completion,
  image,
  busy,
  onRunPython,
  runPythonLabel,
  feedback,
}: {
  sourceUrl?: string;
  bytes: number;
  completion: Completion | null;
  image: LiveImageInspectionResult;
  busy: boolean;
  onRunPython: () => void;
  runPythonLabel: string;
  feedback: ReactNode;
}) {
  const identity = image.sha256 + image.engine_source;
  const [entry, update] = useState({ identity, scene: initialScene });
  const scene = entry.identity === identity ? entry.scene : initialScene;
  const setScene = (next: typeof initialScene) => update({ identity, scene: next });
  const { container, forensics } = image;
  const browserContainer = 'segments' in container ? container : null;
  const pythonContainer = 'jpeg_markers_found' in container ? container : null;
  const jpeg = image.format === 'JPEG';
  const overlaysAvailable = Boolean(
    image.ela_data_url && image.srm_data_url && (!forensics || forensics.spatial_tampering),
  );
  const review = forensics
    ? reviewFlags(forensics)
    : [
        ...(jpeg && container.eoi_offset === null ? ['JPEG end-of-image marker was not found.'] : []),
        ...(browserContainer?.unaccounted_trailing_ranges.map(({ reason }) => reason) ?? []),
      ];
  if (image.exif_status === 'unreadable') review.push('EXIF metadata could not be read.');
  const credential = jpeg ? forensics?.c2pa : null;
  const turns =
    image.engine_source !== 'browser_local' && [5, 6, 7, 8].includes(Number(image.exif?.Orientation));
  const engineLabel = ENGINE_LABELS[image.engine_source] ?? image.engine_source;
  const checked = [
    jpeg ? 'Image decoding and JPEG structure' : 'Image decoding and file format',
    image.blake3 ? 'SHA-256 and BLAKE3 file digests' : 'SHA-256 file digest',
    ...(image.exif_status === 'unreadable'
      ? []
      : [image.exif_status === 'absent' ? 'EXIF metadata · none detected' : 'EXIF metadata']),
    ...(overlaysAvailable
      ? [forensics ? 'Full Python ELA and SRM overlays' : 'Approximate ELA and gradient overlays']
      : []),
    ...(forensics
      ? [
          ...(forensics.patch_quality ? ['Patch sharpness and exposure quality'] : []),
          ...(forensics.perceptual_hashes ? ['Perceptual hashes (dHash / pHash)'] : []),
          ...(forensics.kinematics ? ['Telemetry kinematics'] : []),
        ]
      : ['Approximate Laplacian patch sharpness']),
  ];
  const unavailable = [
    ...(!jpeg ? ['JPEG marker and quantization checks for this format'] : []),
    ...(!image.blake3 ? ['BLAKE3 digest'] : []),
    ...(image.exif_status === 'unreadable' ? ['EXIF metadata'] : []),
    ...(!overlaysAvailable ? ['ELA or SRM overlays'] : []),
    ...(forensics
      ? [
          ...(!forensics.patch_quality ? ['Patch sharpness and exposure quality'] : []),
          ...(!forensics.perceptual_hashes ? ['Perceptual hashes (dHash / pHash)'] : []),
          ...(!forensics.kinematics ? ['Flight telemetry kinematics'] : []),
        ]
      : [
          'Thresholded spatial tampering and blur flags',
          'Exposure clipping, entropy, Tenengrad, and FFT sharpness',
          'Perceptual hashes (dHash / pHash)',
          'Flight telemetry kinematics',
        ]),
  ];

  return (
    <section aria-label="Uploaded image inspection" className="min-w-0 space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div className="min-w-0">
          <h2 className="font-display [overflow-wrap:anywhere] text-xl font-semibold">{image.filename}</h2>
          <p className="mt-1 text-sm text-[#A9B8C5]">
            {image.format} · {turns ? image.height : image.width} × {turns ? image.width : image.height} ·
            Engine: {engineLabel}
          </p>
        </div>
        {completion && (
          <Report
            key={identity}
            scene={describe(scene, image.width, image.height, !!sourceUrl)}
            image={image}
            bytes={bytes}
            completion={completion}
            review={review}
            checked={checked}
            unavailable={unavailable}
            busy={busy}
          />
        )}
      </div>
      <FeatureBoundary feature="Local scene controls">
        <Suspense fallback={<div style={{ height: 52 }}>Loading scene controls…</div>}>
          <LocalScene
            key={identity}
            s={scene}
            set={setScene}
            w={image.width}
            h={image.height}
            url={sourceUrl}
          />
        </Suspense>
      </FeatureBoundary>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,2.5fr)_minmax(16rem,1fr)]">
        <div className="min-w-0">
          <SplitCurtainViewer
            key={image.sha256 + image.engine_source}
            liveImage={image}
            sourceUrl={sourceUrl}
          />
          {image.diagnostic_size && (
            <p className="mt-2 text-xs text-[#abc0b8]">
              Diagnostic maps · {image.diagnostic_size.join(' × ')} px · First frame · Transparency flattened
              on black
            </p>
          )}
        </div>
        <ImageFindings
          review={review}
          advisories={forensics ? srmAdvisories(forensics) : []}
          checked={checked}
          unavailable={unavailable}
          credential={credential}
        />
      </div>
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <button
            type="button"
            aria-disabled={busy}
            onClick={() => {
              if (!busy) onRunPython();
            }}
            className="min-h-10 rounded-md border border-[#13C8E8]/45 px-3 text-sm text-[#DCEAF2] hover:bg-[#13C8E8]/10 aria-disabled:opacity-50"
          >
            {runPythonLabel}
          </button>
          <p className="text-xs text-[#A9B8C5]">
            Downloads Python packages from jsDelivr on first use. The image stays in this browser.
          </p>
        </div>
        {feedback}
      </div>
      <details className="space-y-4 border-y border-white/10 py-3">
        <summary className="w-fit cursor-pointer font-display text-base font-semibold">
          Metadata and check details
        </summary>
        <div className="grid gap-3 sm:grid-cols-2">
          {image.luminance_histogram && <Histogram bins={image.luminance_histogram} />}
          <Info label="SHA-256" value={image.sha256} mono />
          <Info label="BLAKE3" value={image.blake3 ?? 'Unavailable from this engine'} mono />
          <Info label="Engine" value={engineLabel} />
          <Info
            label="EXIF / GPS"
            value={
              image.exif_status === 'present'
                ? image.exif && Object.keys(image.exif).length
                  ? JSON.stringify(image.exif)
                  : 'Detected · no display fields'
                : image.exif_status === 'unreadable'
                  ? 'Unreadable'
                  : 'None detected'
            }
          />
          {overlaysAvailable && (
            <>
              <Info
                label="Error level (ELA)"
                value={`${image.ela_label} · Max / median block error ${image.ela_block_max_to_median_ratio}`}
              />
              <Info
                label={forensics ? 'Noise residual (SRM)' : 'Gradient residual'}
                value={`Inconsistency ratio ${image.srm_noise_inconsistency_ratio}`}
              />
            </>
          )}
          {(!forensics || forensics.patch_quality) && (
            <Info
              label="Patch sharpness"
              value={`p90 ${image.patch_sharpness.p90} · p50 ${image.patch_sharpness.p50} · sharp fraction ${(image.patch_sharpness.sharp_fraction * 100).toFixed(1)}%`}
            />
          )}
          {credential && <Info label="C2PA check" value={credential.detail} />}
        </div>
        {jpeg && (
          <div className="grid gap-4 md:grid-cols-2">
            <section className="min-w-0 rounded-lg border border-white/10 p-4">
              <h3 className="mb-2 text-sm font-semibold">JPEG structure</h3>
              <ul className="max-h-52 space-y-1 overflow-auto break-words font-mono-tech text-xs text-[#A9B8C5]">
                {browserContainer?.segments.map((segment, index) => (
                  <li key={index}>
                    {segment.marker} {segment.name} · offset {segment.offset} · {segment.length} bytes
                  </li>
                ))}
                {pythonContainer?.jpeg_markers_found.map((marker, index) => (
                  <li key={index}>{marker}</li>
                ))}
              </ul>
              {browserContainer?.accounted_trailing_ranges.map(({ start, end, reason }, index) => (
                <p key={index} className="mt-2 text-xs text-[#A9B8C5]">
                  {reason} ({start}–{end})
                </p>
              ))}
              {browserContainer?.unaccounted_trailing_ranges.map(({ start, end, reason }, index) => (
                <p key={index} className="mt-2 text-xs text-[#E6A74B]">
                  {reason} ({start}–{end})
                </p>
              ))}
            </section>
            <section className="min-w-0 rounded-lg border border-white/10 p-4">
              <h3 className="mb-2 text-sm font-semibold">JPEG quantization tables</h3>
              {container.dqt_tables.length === 0 && (
                <p className="text-xs text-[#A9B8C5]">No tables available.</p>
              )}
              <ul className="space-y-1 break-words text-xs text-[#A9B8C5]">
                {browserContainer?.dqt_tables.map(({ table_id, nearest_match }, index) => (
                  <li key={index}>
                    Table {table_id}
                    {nearest_match
                      ? ` · ${nearest_match.nearest_table} · distance ${nearest_match.distance} · estimated Q${nearest_match.estimated_quality} · ${nearest_match.exact_match ? 'exact reference match' : 'nearest reference only'}`
                      : ' · no reference comparison'}
                  </li>
                ))}
                {pythonContainer?.dqt_tables.map((table, index) => (
                  <li key={index}>
                    Table {table.table_id} · estimated Q{table.estimated_quality} · max distance{' '}
                    {table.max_abs_diff_from_standard}
                  </li>
                ))}
              </ul>
            </section>
          </div>
        )}
        {forensics && forensics.flags.length > 0 && (
          <ul
            aria-label="All forensic flags"
            className="list-disc space-y-1 pl-4 text-sm text-[#A9B8C5] [overflow-wrap:anywhere]"
          >
            {forensics.flags.map((flag, index) => (
              <li key={index}>
                {flag.severity} · {flag.code} · {flag.message}
              </li>
            ))}
          </ul>
        )}
        <Limitations items={image.limitations.length ? image.limitations : LIMITS} />
      </details>
    </section>
  );
}
