import { Lens } from './Lens';
import { ArrowDown, ArrowRight, Cpu, FileSearch, GitBranch, LockKeyhole, ShieldCheck } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import type { WorkbenchTabId } from './WorkbenchHeader';
import type { UploadIntent } from './tabs/LiveInspectTab';
import './HeroLanding.css';

const previewPath = './images/landing/';
const stages = ['Inspect', 'Trace', 'Verify'] as const;

const records = [
  { type: 'Signed source receipt', detail: 'flood_03_nc_397.jpg' },
  { type: 'Signed preprocessing record', detail: 'smp-005 · ONNX input binding' },
  { type: 'Signed final report', detail: 'rep-msn-gw7j7drm' },
];

const gallery = [
  {
    image: 'city',
    label: 'City skyline',
    credit: 'Lucas Franco · CC0',
    source: 'Drone_skyscrapers_(Unsplash).jpg',
  },
  {
    image: 'flood',
    label: 'North Carolina flooding',
    credit: 'Dave Saville · Public domain',
    source: 'FEMA_-_397_-_Photograph_by_Dave_Saville_taken_on_09-19-1999_in_North_Carolina.jpg',
  },
  {
    image: 'coast',
    label: 'Palm Coast waves',
    credit: 'Lance Asper · CC0',
    source: 'Ocean_waves_drone_view_of_Palm_Coast_beach.jpg',
  },
];

function PreviewComparison() {
  const [split, setSplit] = useState(52);
  return (
    <figure className="landing-preview landing-compare">
      <div className="landing-compare-stage">
        <img
          src={previewPath + 'preview-rgb.webp'}
          alt="Sample aerial JPEG before applying the ELA overlay"
          width={640}
          height={480}
          loading="lazy"
        />
        <img
          src={previewPath + 'preview-ela.webp'}
          alt=""
          width={640}
          height={480}
          loading="lazy"
          style={{ clipPath: `inset(0 0 0 ${split}%)` }}
        />
        <span className="landing-compare-divider" style={{ left: `${split}%` }} aria-hidden="true" />
        {split >= 25 && <span className="landing-compare-label">Original</span>}
        {split <= 75 && <span className="landing-compare-label landing-compare-label-ela">ELA</span>}
      </div>
      <label className="landing-range">
        <span>Original / ELA comparison</span>
        <input
          type="range"
          min={0}
          max={100}
          value={split}
          aria-valuetext={`${split}% original, ${100 - split}% ELA`}
          onChange={(event) => setSplit(event.currentTarget.valueAsNumber)}
        />
      </label>
      <figcaption>
        Sample smp-005 · deliberately spliced test frame · <a href="#sample-image-credits">Image credits</a>
      </figcaption>
    </figure>
  );
}

function WorkflowScene({
  step,
  heading,
  children,
  visual,
}: {
  step: (typeof stages)[number];
  heading: string;
  children: ReactNode;
  visual: ReactNode;
}) {
  const id = step.toLowerCase();
  return (
    <section className={`landing-scene landing-scene-${id}`} id={id} aria-labelledby={`${id}-title`}>
      <div className="landing-scene-card">
        <div className="landing-scene-copy">
          <p className="landing-step">{step}</p>
          <h2 id={`${id}-title`} className="font-display">
            {heading}
          </h2>
          {children}
        </div>
        {visual}
      </div>
    </section>
  );
}

export function HeroLanding({
  onOpenUpload,
  onExploreMission,
}: {
  onOpenUpload: (intent: UploadIntent) => void;
  onExploreMission: (tab?: WorkbenchTabId) => void;
}) {
  return (
    <div className="landing-page">
      <header className="landing-header">
        <div className="landing-shell">
          <span className="landing-brand font-display">
            <img src="./mark.svg" width="30" height="30" alt="" /> AerialProof
          </span>
          <button className="labLink" onClick={() => window.dispatchEvent(new Event('open-lab'))}>
            Model Lab ↗
          </button>
          <button className="goNow" onClick={() => onOpenUpload('image')}>
            Analyze Media
          </button>
          <a href="#workflow">
            How it works <ArrowDown size={14} aria-hidden="true" />
          </a>
        </div>
      </header>
      <main>
        <section className="landing-opening" aria-labelledby="landing-title">
          <Lens />
          <div className="landing-shell landing-hero">
            <div className="landing-hero-copy">
              <div className="field-category">Aerial image forensics</div>
              <h1 id="landing-title" aria-label="Inspect and verify aerial imagery" tabIndex={-1}>
                Look beyond
                <br />
                the <em>pixels.</em>
              </h1>
              <p>
                Inspect compression patterns, read camera metadata and trace signed records for aerial images.
              </p>
              <div className="landing-actions">
                <button
                  type="button"
                  className="landing-button landing-primary"
                  onClick={() => onOpenUpload('image')}
                >
                  <FileSearch size={18} aria-hidden="true" /> Inspect image
                </button>
                <a
                  className="landing-button landing-secondary"
                  href="#sample-mission"
                  onClick={(event) => {
                    event.preventDefault();
                    onExploreMission();
                  }}
                >
                  Explore a sample mission <ArrowRight size={16} aria-hidden="true" />
                </a>
              </div>
              <small>
                <LockKeyhole size={14} /> Browser by default · JPEG, PNG, WebP · 50 MiB
              </small>
              <button type="button" className="landing-text-link" onClick={() => onOpenUpload('bundle')}>
                <ShieldCheck size={17} aria-hidden="true" /> Verify evidence bundle
              </button>
            </div>
          </div>
        </section>

        <div className="lensCredit">
          Ontario ·{' '}
          <a href="https://commons.wikimedia.org/wiki/File:Aerial_View_of_Interchange_Between_Ontario_Highways_401,_403,_and_410.jpg">
            Coolcaesar
          </a>{' '}
          · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · crop, contrast edges,
          horizontal green-channel differences and ELA. Patterns alone cannot prove editing.
        </div>
        <section className="landing-shell landing-story" id="workflow" aria-labelledby="workflow-title">
          <div className="landing-story-heading">
            <h2 id="workflow-title" className="font-display">
              From image to evidence
            </h2>
            <nav aria-label="Evidence workflow">
              {stages.map((stage) => (
                <a key={stage} href={`#${stage.toLowerCase()}`}>
                  {stage}
                </a>
              ))}
            </nav>
          </div>
          <WorkflowScene step="Inspect" heading="Look closer at the image" visual={<PreviewComparison />}>
            <p>
              Slide between the original and its error level analysis overlay. ELA highlights differences in
              recompression and can guide a manual review.
            </p>
            <button type="button" className="landing-text-link" onClick={() => onExploreMission('forensics')}>
              Open sample imagery <ArrowRight size={16} aria-hidden="true" />
            </button>
          </WorkflowScene>
          <WorkflowScene
            step="Trace"
            heading="Follow the signed records"
            visual={
              <div className="landing-preview landing-trace">
                <p className="landing-preview-label">Sample mission lineage · excerpt</p>
                <ol>
                  {records.map((record) => (
                    <li key={record.type}>
                      <strong>{record.type}</strong>
                      <code>{record.detail}</code>
                    </li>
                  ))}
                </ol>
              </div>
            }
          >
            <p>
              The mission signs the received JPEG before processing. Records link its source, the
              preprocessing used for inference, and the final report.
            </p>
            <button
              type="button"
              className="landing-text-link"
              onClick={() => onExploreMission('provenance')}
            >
              Explore the provenance graph <ArrowRight size={16} aria-hidden="true" />
            </button>
          </WorkflowScene>
          <WorkflowScene
            step="Verify"
            heading="Check integrity and signer trust"
            visual={
              <div className="landing-preview landing-verification">
                <p className="landing-preview-label">Recorded sample preview</p>
                <p className="landing-verification-title">
                  <ShieldCheck size={21} aria-hidden="true" /> Bundle integrity verified
                </p>
                <dl>
                  <div>
                    <dt>Signed nodes</dt>
                    <dd>114</dd>
                  </div>
                  <div>
                    <dt>Timestamp anchor</dt>
                    <dd>Absent</dd>
                  </div>
                  <div>
                    <dt>Separate sample PEM</dt>
                    <dd>Matched in recorded check</dd>
                  </div>
                </dl>
                <p>Run verification to check a bundle in this session.</p>
              </div>
            }
          >
            <p>
              The bundled key can confirm internal integrity. Supply a separately trusted key to confirm that
              the bundle matches the signer you expect.
            </p>
            <button type="button" className="landing-text-link" onClick={() => onOpenUpload('bundle')}>
              Open bundle verification <ArrowRight size={16} aria-hidden="true" />
            </button>
          </WorkflowScene>
        </section>

        <section className="labIntro landing-shell">
          <div>
            <div className="field-category">Model Lab　 /　 Field studies</div>
            <h2>
              Same model.
              <br />
              <em>Different ground.</em>
            </h2>
            <p>
              Follow one classifier from Dutch towns to Indian waterways. Find the mistakes that survive a
              high score.
            </p>
            <button className="goNow" onClick={() => window.dispatchEvent(new Event('open-lab'))}>
              Explore the results ↗
            </button>
          </div>
          <div
            className="stack"
            onPointerMove={(e) =>
              e.currentTarget.style.setProperty(
                '--tilt',
                ((e.clientX - e.currentTarget.getBoundingClientRect().left) / e.currentTarget.offsetWidth -
                  0.5) *
                  24 +
                  'deg',
              )
            }
          >
            {['preview-ela.webp', 'preview-rgb.webp'].map((src, i) => (
              <img
                key={src}
                loading="lazy"
                src={previewPath + src}
                alt={i ? 'Sample RGB' : 'Error level layer'}
              />
            ))}
          </div>
        </section>
        <section className="landing-shell landing-showcase" aria-labelledby="showcase-title">
          <h2 className="font-display" id="showcase-title">
            Inside the workspace
          </h2>
          <div className="landing-bento">
            <button
              type="button"
              className="landing-tile landing-tile-photo"
              onClick={() => onExploreMission('forensics')}
            >
              <img src={previewPath + 'preview-rgb.webp'} alt="" loading="lazy" width={640} height={480} />
              <span>
                <FileSearch size={20} aria-hidden="true" />
                <strong>Image forensics</strong>
                <ArrowRight size={18} aria-hidden="true" />
              </span>
              <small>Inspect metadata, comparison overlays, and review findings.</small>
            </button>
            <button
              type="button"
              className="landing-tile landing-tile-trace"
              onClick={() => onExploreMission('provenance')}
            >
              <span>
                <GitBranch size={20} aria-hidden="true" />
                <strong>Provenance</strong>
                <ArrowRight size={18} aria-hidden="true" />
              </span>
              <small>Source receipt → processing → signed report</small>
            </button>
            <button
              type="button"
              className="landing-tile landing-tile-model"
              onClick={() => onExploreMission('model')}
            >
              <span>
                <Cpu size={20} aria-hidden="true" />
                <strong>ONNX model audit</strong>
                <ArrowRight size={18} aria-hidden="true" />
              </span>
              <small>Graph, weight identity, and canary checks</small>
              <code>aerialproof-floodnet-cnn</code>
            </button>
          </div>
          <div className="landing-gallery" id="sample-image-credits" aria-label="Attributed sample imagery">
            {gallery.map(({ image, label, credit, source }) => (
              <a key={image} href={`https://commons.wikimedia.org/wiki/File:${source}`}>
                <figure>
                  <img src={`${previewPath}${image}.webp`} alt="" width={320} height={144} loading="lazy" />
                  <figcaption>
                    <strong>{label}</strong>
                    <small>{credit} · Cropped</small>
                  </figcaption>
                </figure>
              </a>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
