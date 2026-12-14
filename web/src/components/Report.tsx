import { createPortal } from 'react-dom';
import { useRef, useState } from 'react';
import type { LiveImageInspectionResult } from '../lib/browserForensics';
import { Download, FileText, Printer } from 'lucide-react';
export type Completion = { utc: string; elapsedMs: number };

export function Histogram({ bins }: { bins: number[] }) {
  const [log, setLog] = useState(false);
  const heights = log ? bins.map(Math.log1p) : bins;
  const max = Math.max(...heights, 1);
  return (
    <figure className="histogram">
      <figcaption>
        Brightness distribution{' '}
        <button aria-pressed={log} onClick={() => setLog(!log)}>
          Log scale
        </button>
      </figcaption>
      <svg viewBox="0 0 256 68" role="img" aria-label="Luminance histogram, dark to bright">
        {heights.map((n, i) => (
          <rect key={i} x={i} width="1" height={(66 * n) / max} y={67 - (66 * n) / max} fill="#73e9bf">
            <title>
              {i} · {bins[i]} pixels
            </title>
          </rect>
        ))}
      </svg>
      <p>
        0 · Black <span>255 · White</span>
      </p>
      <small>
        Height shows pixel count per luma value at diagnostic resolution. Peaks can reflect the scene or
        exposure.
      </small>
    </figure>
  );
}

export function Report({
  image,
  bytes,
  completion,
  review,
  checked,
  unavailable,
  busy,
}: {
  image: LiveImageInspectionResult;
  bytes: number;
  completion: Completion;
  review: string[];
  checked: string[];
  unavailable: string[];
  busy: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const credential = image.format === 'JPEG' ? image.forensics?.c2pa : null;
  const credentialText =
    credential?.detail ?? (image.format === 'JPEG' ? 'Unavailable in this engine' : 'JPEG-only check');
  const turns =
    image.engine_source !== 'browser_local' && [5, 6, 7, 8].includes(Number(image.exif?.Orientation));
  const guidance =
    'Origin remains undetermined. Compare with an independently obtained original and verify the source. This diagnostic record is not certified evidence.';
  const residual = image.engine_source === 'browser_local' ? 'Gradient residual' : 'SRM residual';
  function download() {
    const report = {
      schema: 'aerialproof.inspection.v1',
      completion,
      bytes,
      checked,
      review,
      unavailable,
      credentialText,
      guidance,
      residual,
      image,
    };
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }),
    );
    const link = document.createElement('a');
    link.download = image.filename + '.inspection.json';
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <div className="report-actions">
      <button disabled={busy} onClick={() => dialog.current?.showModal()}>
        <FileText size={16} />
        Report preview
      </button>
      {createPortal(
        <dialog className="report" ref={dialog} aria-label="Inspection report">
          <div className="report-actions">
            <button onClick={() => dialog.current?.close()}>Close</button>
            <button disabled={busy} onClick={download}>
              <Download size={15} />
              Save JSON
            </button>
            <button disabled={busy} onClick={() => window.print()}>
              <Printer size={15} />
              Print / PDF
            </button>
          </div>
          <h2>AerialProof · Image inspection</h2>
          <b>{image.filename}</b> · {bytes.toLocaleString()} bytes · {image.format} ·{' '}
          {turns ? image.height : image.width} × {turns ? image.width : image.height}
          <p>
            {completion.utc} · {completion.elapsedMs} ms · {image.engine_source}
          </p>
          <p>SHA-256 · {image.sha256}</p>
          <h3>{review.length || credential?.status === 'invalid' ? 'Review required' : 'Inconclusive'}</h3>
          {review.map((item, i) => (
            <p key={i}>{item}</p>
          ))}
          <p>{guidance}</p>
          <p>C2PA · {credentialText}</p>
          <h3>Methods</h3>
          <p>{checked.join(' · ')}</p>
          <p>Unavailable · {unavailable.join(' · ') || 'None reported'}</p>
          <div className="report-maps">
            {[
              ['Preview', image.rgb_data_url],
              ['ELA', image.ela_data_url],
              [residual, image.srm_data_url],
            ]
              .slice(0, image.forensics && !image.forensics.spatial_tampering ? 1 : 3)
              .map(
                ([label, url]) =>
                  url && (
                    <figure key={label}>
                      <img src={url} alt={label} />
                      <figcaption>{label}</figcaption>
                    </figure>
                  ),
              )}
          </div>
          {turns && (
            <p>Dimensions follow EXIF display orientation. Embedded previews use stored orientation.</p>
          )}
          <p>
            EXIF · {image.exif_status} {image.exif && JSON.stringify(image.exif)}
          </p>
          {(!image.forensics || image.forensics.spatial_tampering) && (
            <p>
              ELA block ratio · {image.ela_block_max_to_median_ratio} / {residual} ratio ·{' '}
              {image.srm_noise_inconsistency_ratio}
            </p>
          )}
          <h3>Limits and privacy</h3>
          {image.limitations.map((item, i) => (
            <p key={i}>{item}</p>
          ))}
          <p>
            JSON includes all returned fields, embedded image previews, maps, hashes and available metadata.
            Both formats may expose location information.
          </p>
        </dialog>,
        document.body,
      )}
    </div>
  );
}
