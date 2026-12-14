import { useEffect, useState, useRef } from 'react';
import registry from '../data/registry.json';
import { classify, eligible, verifyGraph, displayScore, type Scene, type Version } from '../lib/localScene';
export default function LocalScene({
  s,
  set,
  w,
  h,
  url,
}: {
  s: Scene;
  set: (x: Scene) => void;
  w: number;
  h: number;
  url?: string;
}) {
  const graph = useRef<ArrayBuffer | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      graph.current = null;
    };
  }, []);
  const [pending, busy] = useState(false);
  const v = s.version,
    n = v === 'v3' ? 128 : 64,
    ok = eligible(v, w, h, s.aerial, s.scale) && !!url;
  async function run(file?: File) {
    busy(true);
    set({ ...s, result: undefined, status: 'Loading' });
    try {
      if (file) {
        graph.current = null;
        const verified = await verifyGraph(file, v);
        if (!mounted.current) return;
        graph.current = verified;
        set({ ...s, status: 'Ready', result: undefined });
      } else if (ok && graph.current && url) {
        const result = await classify(graph.current, v, url);
        if (mounted.current) set({ ...s, result, status: 'Ready' });
      }
    } catch (e) {
      if (!mounted.current) return;
      set({
        ...s,
        result: undefined,
        status:
          e instanceof Error && /^(Integrity|Incompatible|Inconclusive)/.test(e.message)
            ? e.message
            : 'Model unavailable · retry locally',
      });
    } finally {
      if (mounted.current) busy(false);
    }
  }
  const change = (p: Partial<Scene>) =>
    set({ ...s, ...p, result: undefined, status: graph.current ? 'Ready' : 'Model unavailable' });
  return (
    <details className="local-scene">
      <summary>
        Experimental scene analysis · {v.toUpperCase()} / {s.status}
      </summary>
      <div className="scene-grid">
        <div className="scene-spec">
          <strong>MobileNetV3-Small · Browser only</strong>
          <p>
            Independent of authenticity and credentials. Water detection is unreliable outside Dutch surveys.
            Scores cannot establish flooding.
          </p>
          {url && w === n && h === n && (
            <figure>
              <div>
                <img src={url} alt="Input context" />
                <span style={{ inset: v === 'v3' ? '25%' : '0' }} />
              </div>
              <figcaption>{n / 8} m view at required scale · outlined 8 m target</figcaption>
            </figure>
          )}
          <small>
            Dutch calibration · T {registry[v].temperature.toFixed(3)} · cutoff {registry[v].threshold}. Scale
            is self-reported. Browser decoding may differ from Python.
          </small>
          <button onClick={() => window.dispatchEvent(new Event('open-lab'))}>Model Lab ↗</button>
        </div>
        <fieldset disabled={pending}>
          <select
            name="scene-version"
            aria-label="Local model"
            value={v}
            onChange={(e) => {
              graph.current = null;
              change({ version: e.target.value as Version });
            }}
          >
            <option value="v3">V3 · Wider context</option>
            <option value="v2">V2 · Center only</option>
          </select>
          <p>
            {n} × {n} RGB · {n / 8} m view · central 8 m target · Building, Grass, Road, Water
          </p>
          <label>
            {graph.current
              ? 'SHA-256 verified · ' + registry[v].sha256.slice(0, 16) + '… · Replace graph'
              : 'Choose a registered local ONNX file'}
            <input
              aria-label="Local ONNX"
              name="local-graph"
              type="file"
              accept=".onnx"
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = '';
                if (f) void run(f);
              }}
            />
          </label>
          <label>
            <input
              name="scene-aerial"
              type="checkbox"
              checked={s.aerial}
              onChange={(e) => change({ aerial: e.target.checked })}
            />{' '}
            I confirm a north-up RGB aerial orthophoto
          </label>
          <label>
            Ground sampling distance (m/px)
            <input
              name="scene-scale"
              type="number"
              step="any"
              value={s.scale}
              onChange={(e) => change({ scale: e.target.value })}
            />
          </label>
          <p>
            {ok
              ? 'Declared scale compatible'
              : `Incompatible input · ${w} × ${h}. Requires original browser input and confirmed 0.125 m/px. Never guess missing scale.`}
          </p>
          <button disabled={!ok || !graph.current || pending} onClick={() => void run()}>
            Run {v.toUpperCase()} locally
          </button>
          <div aria-live="polite">
            {s.result &&
              `${v.toUpperCase()} · ${s.result.decision} / top score ${displayScore(s.result.score)} / ${s.result.ms.toFixed(1)} ms`}
          </div>
        </fieldset>
      </div>
    </details>
  );
}
