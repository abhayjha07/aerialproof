import { useRef, useState } from 'react';
import { outline, residual } from '../lib/lensLayers';
const photo = './images/ontario-interchange.jpg';
const layers = ['Edges', 'Residual', 'Error level', 'Source'];
export function Lens() {
  const root = useRef<HTMLDivElement>(null),
    edge = useRef<HTMLCanvasElement>(null),
    res = useRef<HTMLCanvasElement>(null);
  const [active, set] = useState(0);
  function draw(img: HTMLImageElement) {
    const g = edge.current?.getContext('2d'),
      h = res.current?.getContext('2d');
    if (!g || !h) return;
    g.drawImage(img, 0, 0);
    const frame = g.getImageData(0, 0, 640, 480),
      d = frame.data,
      copy = d.slice();
    outline(d, 640, 480);
    g.putImageData(frame, 0, 0);
    residual(d, copy, frame.width);
    h.putImageData(frame, 0, 0);
  }
  function move(x: number, y: number) {
    const el = root.current!,
      rect = el.getBoundingClientRect();
    el.style.setProperty('--x', Math.max(0, Math.min(rect.width, x - rect.left)) + 'px');
    el.style.setProperty('--y', Math.max(0, Math.min(rect.height, y - rect.top)) + 'px');
  }
  return (
    <div className="lensFrame" ref={root}>
      <div
        className="lensSurface"
        tabIndex={0}
        aria-label="Explore aerial layers with arrow keys or drag"
        onKeyDown={(e) => {
          if (!e.key.startsWith('Arrow')) return;
          e.preventDefault();
          const b = root.current!.querySelector('i')!.getBoundingClientRect();
          move(
            b.x + b.width / 2 + (e.key === 'ArrowRight' ? 20 : e.key === 'ArrowLeft' ? -20 : 0),
            b.y + b.height / 2 + (e.key === 'ArrowDown' ? 20 : e.key === 'ArrowUp' ? -20 : 0),
          );
        }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          move(e.clientX, e.clientY);
        }}
        onPointerMove={(e) => move(e.clientX, e.clientY)}
      >
        <img
          src={photo}
          alt="Aerial view of a highway interchange in Ontario"
          onLoad={(e) => draw(e.currentTarget)}
          fetchPriority="high"
        />
        <div className="lensCut">
          <canvas hidden={active !== 0} width="640" height="480" ref={edge} />
          <canvas hidden={active !== 1} width="640" height="480" ref={res} />
          {active >= 2 && <img alt="" src={active === 2 ? './images/landing/preview-ela.webp' : photo} />}
        </div>
        <i>
          <span>＋</span>
          <b>{layers[active]}　/　640 × 480</b>
        </i>
      </div>
      <div className="layerDock">
        {layers.map((l, i) => (
          <button key={l} aria-pressed={active === i} onClick={() => set(i)}>
            {l}
          </button>
        ))}
      </div>
    </div>
  );
}
