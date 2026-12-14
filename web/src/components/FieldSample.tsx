import { useRef, useState } from 'react';
import { ChevronsLeftRight, ScanLine } from 'lucide-react';

// Central differences, measured in 8-bit display luma per pixel.
export function outline(data: Uint8ClampedArray, w: number, h: number) {
  const luma = new Float32Array(w * h);
  for (let i = 0; i < luma.length; i++)
    luma[i] = 0.299 * data[4 * i]! + 0.587 * data[4 * i + 1]! + 0.114 * data[4 * i + 2]!;
  for (let i = 0; i < luma.length; i++) {
    const boundary = i < w || i >= w * (h - 1) || i % w === 0 || i % w === w - 1;
    const gradient = boundary ? 0 : Math.hypot(luma[i + 1]! - luma[i - 1]!, luma[i + w]! - luma[i - w]!) / 2;
    const t = Math.min(gradient / 55, 1);
    data.set([6 + t * 102, 22 + t * 222, 23 + t * 182, 255], 4 * i);
  }
}
export function FieldSample() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [split, setSplit] = useState(56);
  const [ready, setReady] = useState(false);
  function draw(photo: HTMLImageElement) {
    const ctx = canvas.current?.getContext('2d');
    if (!ctx) return;
    ctx.drawImage(photo, 0, 0, 640, 480);
    const frame = ctx.getImageData(0, 0, 640, 480);
    outline(frame.data, 640, 480);
    ctx.putImageData(frame, 0, 0);
    setReady(true);
  }
  return (
    <figure className="field">
      <div className="field-head">
        <ScanLine size={16} /> Sample inspection <span>JPEG &nbsp; / &nbsp; 640 × 480</span>
      </div>
      <div className="field-image">
        <img
          src="./images/ontario-interchange.jpg"
          alt="Aerial view of the Highway 401, 403 and 410 interchange in Ontario"
          width="640"
          height="480"
          onLoad={(e) => draw(e.currentTarget)}
          fetchPriority="high"
        />
        <canvas ref={canvas} width="640" height="480" style={{ clipPath: `inset(0 0 0 ${split}%)` }} />
        {ready && (
          <>
            {split > 23 && <b>Source</b>}
            {split < 72 && <b className="edge">Edges</b>}
            <i style={{ left: split + '%' }}>
              <ChevronsLeftRight />
            </i>
            <input
              type="range"
              aria-label="Source and edge comparison"
              value={split}
              onChange={(e) => setSplit(e.currentTarget.valueAsNumber)}
            />
          </>
        )}
      </div>
      <figcaption>
        {ready && (
          <p>
            <span className="edge-key" /> Brighter lines show stronger local contrast. Edges alone cannot
            establish editing.
          </p>
        )}
        Ontario, Canada ·{' '}
        <a href="https://commons.wikimedia.org/wiki/File:Aerial_View_of_Interchange_Between_Ontario_Highways_401,_403,_and_410.jpg">
          Coolcaesar
        </a>{' '}
        · <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> · Crop and edge filter
      </figcaption>
    </figure>
  );
}
