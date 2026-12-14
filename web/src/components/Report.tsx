import { displayScore } from '../lib/localScene';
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
  scene,
  image,
  bytes,
  completion,
  review,
  checked,
  unavailable,
  busy,
}: {
  scene?: ReturnType<typeof import('../lib/localScene').describe>;
  image: LiveImageInspectionResult;
  bytes: number;
  completion: Completion;
  review: string[];
  checked: string[];
  unavailable: string[];
  busy: boolean;
}) {
  const [include, setInclude] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const credential = image.format === 'JPEG' ? image.forensics?.c2pa : null;
  const credentialText =
    credential?.detail ?? (image.format === 'JPEG' ? 'Unavailable in this engine' : 'JPEG-only check');
  const turns =
    image.engine_source !== 'browser_local' && [5, 6, 7, 8].includes(Number(image.exif?.Orientation));
  const guidance =
    'Origin remains undetermined. Compare with an independently obtained original and verify the source. This diagnostic record is not certified evidence.';
  const residual = image.engine_source === 'browser_local' ? 'Gradient residual' : 'SRM residual';
  const [error, setError] = useState('');
  function download() {
    setError('');
    try {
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
        scene,
        image: include ? image : { ...image, exif: null },
      };
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }),
      );
      try {
        const link = document.createElement('a');
        link.download = image.filename + '.inspection.json';
        link.href = url;
        link.click();
      } finally {
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch {
      setError('Could not start the download. Check browser settings or use Print / PDF.');
    }
  }
  return (
    <div className="report-actions">
      <button disabled={busy} onClick={() => dialog.current?.showModal()}>
        <FileText size={16} />
        Report preview
      </button>
      {createPortal(
        <dialog
          className="report"
          ref={dialog}
          onClose={() => {
            setInclude(false);
            setError('');
          }}
          aria-label="Inspection report"
        >
          {error && <p role="alert">{error}</p>}
          <div className="report-actions">
            <button onClick={() => dialog.current?.close()}>Close</button>
            <button disabled={busy} onClick={download}>
              <Download size={15} />
              Save JSON
            </button>
            <button
              disabled={busy}
              onClick={() => {
                setError('');
                try {
                  window.print();
                } catch {
                  setError('Print unavailable. Try Save JSON.');
                }
              }}
            >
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
          <label className="privacy">
            <input type="checkbox" checked={include} onChange={(e) => setInclude(e.target.checked)} /> Include
            EXIF (may contain GPS)
          </label>
          {scene && (
            <>
              <h3>Experimental scene analysis · {scene.model}</h3>
              <p>
                {scene.processing} · {scene.status} ·{' '}
                {scene.eligible ? 'Declared scale compatible' : 'Eligibility unconfirmed or incompatible'} ·{' '}
                {scene.result
                  ? scene.result.decision +
                    ' / score ' +
                    displayScore(scene.result.score) +
                    ' / ' +
                    scene.result.ms.toFixed(1) +
                    ' ms'
                  : 'No prediction'}
              </p>
              <p>{scene.limitations}</p>
              <p>
                Declared aerial · {scene.aerial ? 'Yes' : 'Unconfirmed'} · GSD {scene.scale || 'unknown'} m/px
                · registered SHA-256 {scene.sha256.slice(0, 16)}…
              </p>
            </>
          )}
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
            EXIF · {image.exif_status === 'absent' ? 'none detected' : image.exif_status}{' '}
            {!include
              ? 'Details withheld'
              : image.exif && Object.keys(image.exif).length
                ? JSON.stringify(image.exif)
                : 'No display fields'}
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
            JSON includes embedded previews, maps and hashes. EXIF details are shared only when enabled. Both
            formats may expose location information.
          </p>
        </dialog>,
        document.body,
      )}
    </div>
  );
}
