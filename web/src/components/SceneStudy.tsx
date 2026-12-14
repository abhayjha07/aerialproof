import flood from '../../../docs/evaluation/scene-study/floodnet-challenge.scores.json';
import naip from '../../../docs/evaluation/scene-study/naip-ap19.scores.json';
import timing from '../../../docs/evaluation/scene-study/floodnet-challenge.timing.json';

const percent = (value: number | null) => value === null ? '—' : (100 * value).toFixed(1) + '%';

export function SceneStudy({ digest }: { digest: string }) {
  if (digest !== flood.sha256 || digest !== naip.sha256) return null;
  const { scores, classes } = flood;
  return (
    <details className="mt-3 border-t border-white/15 pt-3 text-sm">
      <summary className="cursor-pointer font-semibold">Experimental scene classifier · Unsuitable for decisions</summary>
      <div className="mt-3 space-y-3">
        <p>Historical classifier · V1. Independent validation is insufficient. Scores do not estimate correctness. Four-class ONNX · {digest.slice(0, 12)} · 64 × 64 RGB · 12 fixed filters and a fitted linear head.
          Mission inference runs in Python. Static mode shows recorded outputs.
          Uploaded photos receive separate image diagnostics.</p>
        <p>14 December 2026 · FloodNet Challenge diagnostic v1 · {scores.correct}/{scores.n} correct
          ({percent(scores.accuracy)}) across {flood.parent_bootstrap.groups} photos from one event.
          NAIP v1 · {naip.scores.correct}/{naip.scores.n} on selected scenes.
          These cohorts differ in scale and sampling.</p>
        <div className="overflow-x-auto">
          <table className="w-full text-left tabular-nums">
            <caption className="text-left">FloodNet · Rows show source labels. Count columns show predicted classes.</caption>
            <thead><tr>{['Source', 'Building', 'Grass', 'Road', 'Water', 'Recall', 'F1'].map(name =>
              <th key={name} scope="col" className="p-2">{name}</th>)}</tr></thead>
            <tbody>{scores.confusion.map((row, i) => <tr key={classes[i]} className="border-t border-white/10">
              <th className="whitespace-nowrap p-2" scope="row">{classes[i]}</th>
              {row.map((value,j) => <td className={i===j?'bg-white/10 p-2 font-bold':'p-2'} key={j}>{value}</td>)}
              <td className="p-2">{percent(scores.per_class[i]!.recall)}</td>
              <td className="p-2">{scores.per_class[i]!.f1.toFixed(2)}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <p>The largest logit selects the class. Mean top softmax was {percent(scores.mean_confidence)}.
          Expected calibration error was {scores.ece.toFixed(2)} across ten bins.
          Scores are uncalibrated and cannot establish authenticity or flooding.</p>
        <p>Recorded single-thread CPU benchmark · {timing.warm.median_ms.toFixed(3)} ms median per warmed inference
          over {timing.warm.runs} runs, excluding image preparation. Device performance varies.</p>
      </div>
    </details>
  );
}
