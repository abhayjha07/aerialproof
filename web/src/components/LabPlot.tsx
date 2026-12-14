import { useState } from 'react';
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
} from 'recharts';
const colors = ['#78f2cd', '#fab781', '#96bafa'];
export default function Plot({
  rows,
  x,
  lines,
  mark,
}: {
  rows: Record<string, number | null>[];
  x: string;
  lines: string[];
  mark?: number;
}) {
  const [off, set] = useState<string[]>([]);
  return (
    <>
      <div className="switches">
        {lines.map((l, i) => (
          <button
            key={l}
            style={{ color: colors[i], textDecoration: off.includes(l) ? 'line-through' : 'none' }}
            aria-pressed={!off.includes(l)}
            onClick={() => set(off.includes(l) ? off.filter((v) => v !== l) : off.concat(l))}
          >
            ● {l}
          </button>
        ))}
      </div>
      <div style={{ height: 255 }}>
        <ResponsiveContainer>
          <LineChart data={rows} margin={{ right: 20, top: 15 }}>
            <CartesianGrid stroke="#253530" vertical={false} />
            <XAxis dataKey={x} type="number" domain={mark ? [1, 'dataMax'] : [0, 1]} stroke="#98aba7" />
            <YAxis domain={[0, 1]} stroke="#98aba7" width={40} />
            <Tooltip
              contentStyle={{ background: '#142422', border: '1px solid #48675e' }}
              formatter={(v) => Number(v).toFixed(4)}
            />
            {mark && <ReferenceLine x={mark} stroke="#fff" strokeDasharray="3 5" />}
            {lines.map((l, i) => (
              <Line
                key={l}
                dataKey={l}
                hide={off.includes(l)}
                stroke={colors[i]}
                strokeWidth={2}
                dot={{ r: 3 }}
                isAnimationActive={!window.matchMedia('(prefers-reduced-motion: reduce)').matches}
                animationDuration={450}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <details className="plot-data">
        <summary>View data by {x}</summary>
        <table>
          <thead>
            <tr>
              {[x, ...lines].map((key) => (
                <th scope="col" key={key}>
                  {key}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {[x, ...lines].map((key) => (
                  <td key={key}>
                    {r[key]?.toLocaleString(undefined, { maximumFractionDigits: 5 }) ?? 'Unavailable'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </>
  );
}
