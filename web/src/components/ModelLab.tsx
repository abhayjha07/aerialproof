import { useState, useRef, useEffect } from 'react';
import { lazy, Suspense } from 'react';
import lab from '../data/lab.json';
import registry from '../data/registry.json';
import { classes } from '../lib/localScene';
import './lab.css';
const pct = (x: number | null) => (x == null ? '—' : (x * 100).toFixed(1) + '%');
type Stats = {
  n: number;
  accuracy: number;
  balanced_accuracy: number;
  macro_f1: number;
  weighted_f1: number;
  ece: number;
  confusion: number[][];
  per_class: { support: number; precision: number | null; recall: number | null }[];
  bins: { confidence: number | null; accuracy: number | null }[];
  thresholds: { coverage: number; accuracy: number | null; threshold: number }[];
};
const Chart = lazy(() => import('./LabPlot'));
function Plot(props: React.ComponentProps<typeof Chart>) {
  return (
    <Suspense fallback={<div style={{ height: 315 }}>Loading plots…</div>}>
      <Chart {...props} />
    </Suspense>
  );
}
export default function ModelLab({ close }: { close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  const [place, focus] = useState('');
  const [idx, choose] = useState(0),
    [version, select] = useState('V3'),
    [norm, toggle] = useState(false),
    [cell, point] = useState<number>(),
    [raw, scale] = useState(false),
    [run, setRun] = useState(3);
  const cohort = lab.cohorts[idx]!,
    models: Record<string, { scaled: Stats; raw: Stats } | undefined> = cohort.models,
    s = models[version]![raw ? 'raw' : 'scaled'],
    trial = lab.runs[run]!;
  const matrix = s.confusion.flat(),
    worst = matrix.map((v, i) => (i % 5 ? v : -1)),
    active = cell ?? worst.indexOf(Math.max(...worst)),
    row = Math.floor(active / 4),
    col = active % 4;
  const meta = version === 'V3' ? registry.v3 : version === 'V2' ? registry.v2 : null;
  return (
    <dialog ref={ref} className="lab" aria-label="Model Lab" onCancel={close}>
      <header>
        <strong>
          <span>◈　AerialProof　 /　 </span>Model Lab
        </strong>
        <button onClick={() => ref.current?.requestFullscreen?.().catch(() => {})}>Fullscreen</button>
        <button onClick={close}>Close ×</button>
      </header>
      <main>
        <small>01　 /　 GEOGRAPHIC TRANSFER</small>
        <h1>
          Where does it <em>work?</em>
        </h1>
        <p>Follow a model across surveys. Compare versions only within the same cohort.</p>
        <div className="regions">
          {lab.cohorts.map((c, i) => (
            <button
              key={c.name}
              aria-pressed={i === idx}
              onClick={() => {
                choose(i);
                focus('');
                select(c.models.V3 ? 'V3' : 'V2');
                point(undefined);
                scale(false);
              }}
            >
              <small>
                0{i + 1}　 /　 {i === 3 ? 'ARCHIVE' : i ? 'IN' : 'NL'}
              </small>
              <b>{c.name}</b>
              {c.groups} {c.groups === 1 ? 'group' : 'groups'} · {Object.values(c.models)[0]!.scaled.n}{' '}
              patches
            </button>
          ))}
        </div>
        <div className="switches">
          {Object.entries(models).map(([name, v]) => (
            <button
              key={name}
              aria-pressed={name === version}
              onClick={() => {
                select(name);
                point(undefined);
                scale(false);
              }}
            >
              {name}　{pct(v!.scaled.accuracy)}
            </button>
          ))}
          <span>{cohort.source}</span>
        </div>
        <div key={idx + version} className="labgrid">
          <section>
            <small>{version}　 /　 TOP-1 ACCURACY</small>
            <div className="big">{pct(s.accuracy)}</div>
            <p>
              {idx === 2
                ? 'One Bhopal survey. No grass reference labels. Macro averages cover three classes only.'
                : idx === 1
                  ? 'Selected visual labels across seven groups. No national estimate.'
                  : idx === 3
                    ? 'Historical → V2 on identical retired targets.'
                    : 'V2 → V3 on the same held-out Dutch towns.'}
            </p>
            <div className="stats">
              {Object.entries({
                Balanced: pct(s.balanced_accuracy),
                'Macro F1': s.macro_f1.toFixed(3),
                'Weighted F1': s.weighted_f1.toFixed(3),
                ECE: s.ece.toFixed(3),
              }).map(([k, v]) => (
                <span key={k}>
                  {k}
                  <b>{v}</b>
                </span>
              ))}
            </div>
            <p>
              {meta
                ? 'MobileNetV3-Small · ' +
                  (meta.bytes / 1e6).toFixed(2) +
                  ' MB · ' +
                  meta.ms.toFixed(2) +
                  ' ms'
                : 'Fixed filters + linear · 2,464 bytes · historical'}{' '}
              {meta && 'warm CPU median'}
            </p>
            <table>
              <thead>
                <tr>
                  <th>Class</th>
                  <th>Support</th>
                  <th>Precision</th>
                  <th>Recall</th>
                </tr>
              </thead>
              <tbody>
                {s.per_class.map((p, i) => (
                  <tr key={i}>
                    <td>{classes[i]}</td>
                    <td>{p.support}</td>
                    <td>{p.support ? pct(p.precision) : '—'}</td>
                    <td>{pct(p.recall)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section>
            <div className="switches">
              <h2>Confusion matrix</h2>
              <button onClick={() => toggle(!norm)}>{norm ? 'Show counts' : 'Row %'}</button>
            </div>
            <small>REFERENCE ↓　 /　 PREDICTION →</small>
            <div className="matrix">
              <i />
              {classes.map((c) => (
                <span key={c}>{c}</span>
              ))}
              {classes.map((c, i) => (
                <div style={{ display: 'contents' }} key={c}>
                  <span>{c}</span>
                  {s.confusion[i]!.map((n, j) => {
                    const total = s.per_class[i]!.support,
                      f = n / (total || 1),
                      id = i * 4 + j;
                    return (
                      <button
                        key={id}
                        aria-label={
                          classes[i] +
                          ' predicted as ' +
                          classes[j] +
                          (total ? ', ' + n + ' of ' + total + ', ' + pct(f) : ', no reference samples')
                        }
                        aria-pressed={active === id}
                        onMouseEnter={() => point(id)}
                        onFocus={() => point(id)}
                        onClick={() => point(id)}
                        title={n + ' / ' + total}
                        style={{
                          background:
                            i === j
                              ? 'rgba(44,171,135,' + (0.1 + f * 0.58) + ')'
                              : 'rgba(244,134,80,' + (0.04 + f * 0.6) + ')',
                        }}
                      >
                        {total ? (norm ? pct(f) : n) : '—'}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
            <p className="note">
              {classes[row]} → {classes[col]}　{matrix[active]} of {s.per_class[row]!.support} ·{' '}
              {row === col ? 'correct' : !s.per_class[row]!.support ? 'unobserved' : 'misclassified'}
            </p>
          </section>
        </div>
        {idx === 1 && (
          <section className="siteChart">
            <h2>Across seven geographic groups</h2>
            <p>
              Choose a group to inspect its class mix. Small samples and different surfaces limit comparisons.
            </p>
            {Object.entries(lab.sites).map(([name, r]) => (
              <button
                aria-pressed={place === name}
                key={name}
                onClick={() => focus(name)}
                onFocus={() => focus(name)}
              >
                <span>{name}</span>
                <i>
                  <b style={{ width: pct(r.accuracy) }} />
                </i>
                {r.correct}/{r.n}
              </button>
            ))}
            <p>
              {place &&
                Object.entries(lab.sites)
                  .find(([key]) => key === place)?.[1]
                  .support.map((n, i) => classes[i] + ' ' + n)
                  .join(' · ')}
            </p>
          </section>
        )}
        <details open>
          <summary>Failure analysis　 /　 {cohort.name}</summary>
          <p>
            {idx === 2
              ? 'Ripples and low texture coincided with water called grass. Road polygons also include ambiguous courtyards.'
              : idx === 1
                ? 'Turbid water sometimes resembled roads. Dark turf sometimes registered as water. Grass references were concentrated on sports grounds.'
                : 'Surface colour, tree cover and imperfect map boundaries complicate roof and carriageway labels.'}{' '}
            {idx === 1 || idx === 2
              ? 'JPEG Q60 changed ' +
                lab.jpeg[idx - 1]!.flips +
                ' calls. This sensitivity cannot establish tampering.'
              : ''}
          </p>
        </details>
        <hr />
        <small>02　 /　 SCORE RELIABILITY</small>
        <h2>How often is a high score right?</h2>
        {meta && (
          <button onClick={() => scale(!raw)}>
            {raw ? 'Raw · apply Dutch calibration' : 'Calibrated · show raw'}
          </button>
        )}
        <div className="labgrid">
          <section>
            <h3>Observed accuracy by mean score</h3>
            <Plot
              x="score"
              rows={s.bins
                .filter((b) => b.confidence != null)
                .map((b) => ({ score: b.confidence, observed: b.accuracy, ideal: b.confidence }))}
              lines={['observed', 'ideal']}
            />
          </section>
          <section>
            <h3>Coverage and accepted accuracy by cutoff</h3>
            <Plot x="threshold" rows={s.thresholds} lines={['coverage', 'accuracy']} />
          </section>
        </div>
        <p>
          Calibration compares a score with the fraction correct at that score. Raising the cutoff withholds
          more calls. Dutch temperature scaling can still leave confident errors on new geography. Historical
          scores are uncalibrated.
        </p>
        <hr />
        <small>03　 /　 TRAINING RECORD</small>
        <h2>More context, same target.</h2>
        <div className="switches">
          {lab.runs.map((r, i) => (
            <button key={r.id} aria-pressed={i === run} onClick={() => setRun(i)}>
              {r.id} · {['Expanded', 'Unweighted', 'EfficientNet', '16 m context'][i]}　
              {r.epochs[r.best - 1]!.f1.toFixed(3)}
            </button>
          ))}
        </div>
        <Plot
          key={run}
          rows={trial.epochs}
          x="epoch"
          lines={['train', 'validation', 'f1']}
          mark={trial.best}
        />
        <p>
          Epoch → training and validation log loss, validation macro F1. Dashed line marks checkpoint{' '}
          {trial.best}. D gave the strongest validation macro F1 while keeping the central 8 m label and
          expanding the view to 16 m.
        </p>
        <details>
          <summary>Methodology and sources</summary>Ten equal score bins for ECE. Macro averages weight
          supported classes equally. The Dutch archive uses different locations from the new comparison.
          Geographic, sensor and sampling effects overlap.{' '}
          <a href="https://github.com/abhayjha07/aerialproof/tree/feature/aerialproof-product-overhaul/docs/evaluation">
            Evaluation records ↗
          </a>
        </details>
        <a
          download="aerialproof-lab.json"
          href={'data:application/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(lab))}
        >
          ↓ Download evaluation JSON
        </a>
      </main>
    </dialog>
  );
}
