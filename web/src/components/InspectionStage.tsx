import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
  type CSSProperties,
} from 'react';
import { BoxSelect, Maximize, Minus, Plus, Scan, Grid2X2, Search } from 'lucide-react';
import './inspection.css';

type Point = { x: number; y: number };
type View = Point & { zoom: number };
const home = { x: 0, y: 0, zoom: 1 };
const transforms = [
  '',
  '',
  'scaleX(-1)',
  'rotate(180deg)',
  'scaleY(-1)',
  'rotate(90deg) scaleY(-1)',
  'rotate(90deg)',
  'rotate(90deg) scaleX(-1)',
  'rotate(-90deg)',
];
const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);
export function zoomAt(view: View, point: Point, zoom: number) {
  const ratio = zoom / view.zoom;
  return { zoom, x: point.x + (view.x - point.x) * ratio, y: point.y + (view.y - point.y) * ratio };
}
export function InspectionStage({
  original,
  overlay,
  label,
  name,
  split,
  side,
  opacity,
  onSplit,
  orientation,
  children,
  preview,
}: {
  original: string;
  overlay?: string;
  label: string;
  name: string;
  split?: number;
  side: boolean;
  opacity: number;
  onSplit: (pct: number) => void;
  orientation: number;
  children: ReactNode;
  preview: boolean;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const source = useRef<HTMLImageElement>(null);
  const pointers = useRef(new Map<number, Point>());
  const dividing = useRef(false);
  const [size, setSize] = useState({ w: 1, h: 1 });
  const [pixels, setPixels] = useState({ w: 1, h: 1 });
  const [view, setView] = useState(home);
  const [selecting, setSelecting] = useState(false);
  const [region, setRegion] = useState<{ start: Point; end: Point } | null>(null);
  const [grid, setGrid] = useState(false);
  const [lens, setLens] = useState(false);
  const [readout, setReadout] = useState('');
  const [error, setError] = useState('');
  const probe = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const target = stage.current!;
    const resize = () => {
      setSize({ w: target.clientWidth || 1, h: target.clientHeight || 1 });
      setView(home);
      setReadout('');
    };
    resize();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(resize);
    observer.observe(target);
    return () => observer.disconnect();
  }, [side]);
  const pane = size.w / (side ? 2 : 1);
  const rotated = orientation >= 5 && orientation <= 8;
  const width = rotated ? pixels.h : pixels.w,
    height = rotated ? pixels.w : pixels.h;
  const fit = Math.min(pane / width, size.h / height);
  const scale = view.zoom * fit;
  const bounded = (v: View) => {
    const limit = (n: number, max: number) => Math.sign(n) * Math.min(Math.abs(n), Math.max(0, max));
    return {
      ...v,
      x: limit(v.x, (width * fit * v.zoom - pane) / 2),
      y: limit(v.y, (height * fit * v.zoom - size.h) / 2),
    };
  };
  function zoom(factor: number, at: Point = home) {
    setReadout('');
    setView((v) =>
      bounded(
        zoomAt(v, at, Math.max(Math.min(1, 1 / fit), Math.min(Math.max(32, 32 / fit), v.zoom * factor))),
      ),
    );
  }
  const originX = pane / 2 + view.x - (width * scale) / 2,
    originY = size.h / 2 + view.y - (height * scale) / 2;
  const pixel = (p: Point) => ({
    x: Math.max(0, Math.min(width, Math.round((p.x - originX) / scale))),
    y: Math.max(0, Math.min(height, Math.round((p.y - originY) / scale))),
  });
  const box = region && {
    x: Math.min(region.start.x, region.end.x),
    y: Math.min(region.start.y, region.end.y),
    w: Math.abs(region.start.x - region.end.x),
    h: Math.abs(region.start.y - region.end.y),
  };
  const local = (p: Point) => ({ x: p.x - (side && p.x >= pane ? pane : 0) - pane / 2, y: p.y - size.h / 2 });
  useEffect(() => {
    const target = stage.current!;
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && document.activeElement !== target && !document.fullscreenElement) return;
      e.preventDefault();
      const r = target.getBoundingClientRect();
      zoom(Math.exp(-Math.sign(e.deltaY) * 0.16), local({ x: e.clientX - r.left, y: e.clientY - r.top }));
    };
    target.addEventListener('wheel', wheel, { passive: false });
    return () => target.removeEventListener('wheel', wheel);
  });
  function position(e: PointerEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function divide(e: PointerEvent<HTMLDivElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    if (r.width) onSplit(Math.max(0, Math.min(100, (100 * (e.clientX - r.left)) / r.width)));
  }
  function sample(p: Point) {
    const center = local(p);
    const x = Math.floor((center.x - view.x) / scale + width / 2),
      y = Math.floor((center.y - view.y) / scale + height / 2);
    const canvas = probe.current!,
      img = source.current;
    if (!img?.naturalWidth || x < 0 || y < 0 || x >= width || y >= height) {
      setReadout('');
      return;
    }
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) return;
    const u = [x, x, width - 1 - x, width - 1 - x, x, y, y, height - 1 - y, height - 1 - y][orientation] ?? x;
    const v = [y, y, y, height - 1 - y, height - 1 - y, x, width - 1 - x, width - 1 - x, x][orientation] ?? y;
    ctx.imageSmoothingEnabled = false;
    ctx.clearRect(0, 0, 99, 99);
    ctx.save();
    ctx.translate(49.5, 49.5);
    if (rotated) ctx.rotate(orientation === 8 ? -Math.PI / 2 : Math.PI / 2);
    if (orientation === 3) ctx.rotate(Math.PI);
    if (orientation === 2 || orientation === 7) ctx.scale(-1, 1);
    if (orientation === 4 || orientation === 5) ctx.scale(1, -1);
    ctx.drawImage(img, u - 5, v - 5, 11, 11, -49.5, -49.5, 99, 99);
    ctx.restore();
    const rgb = ctx.getImageData(49, 49, 1, 1).data;
    setReadout(`X ${x}  Y ${y}  ·  RGB ${rgb[0]} ${rgb[1]} ${rgb[2]}  ·  α ${rgb[3]}`);
  }
  function move(e: PointerEvent<HTMLDivElement>) {
    const p = position(e),
      points = pointers.current,
      prev = points.get(e.pointerId);
    if (!prev) {
      if (e.pointerType !== 'touch') sample(p);
      return;
    }
    points.set(e.pointerId, p);
    const other = Array.from(points.values()).find((q) => q !== p);
    if (selecting && !side && points.size === 1) {
      setRegion((r) => r && { ...r, end: pixel(p) });
      return;
    }
    if (other) {
      dividing.current = false;
      zoom(
        Math.max(1, distance(p, other)) / Math.max(1, distance(prev, other)),
        local({ x: (p.x + other.x) / 2, y: (p.y + other.y) / 2 }),
      );
    } else if (dividing.current) divide(e);
    else {
      setReadout('');
      setView((v) => bounded({ ...v, x: v.x + p.x - prev.x, y: v.y + p.y - prev.y }));
    }
  }
  function end(e: PointerEvent<HTMLDivElement>) {
    pointers.current.delete(e.pointerId);
    dividing.current = false;
  }
  const imageStyle: CSSProperties = {
    width: pixels.w * scale,
    height: pixels.h * scale,
    left: pane / 2 + view.x,
    top: size.h / 2 + view.y,
    transform: 'translate(-50%,-50%) ' + (transforms[orientation] || ''),
    imageRendering: scale >= 4 ? 'pixelated' : 'auto',
  };
  const overlayImage = overlay && (
    <img
      alt={label + ' for ' + name}
      src={overlay}
      style={imageStyle}
      onError={() => setError('Overlay could not be decoded.')}
    />
  );
  return (
    <>
      <div className="tools" role="group" aria-label="Image navigation">
        <button aria-label="Zoom out" onClick={() => zoom(0.8)}>
          <Minus />
        </button>
        <span title="Display scale">{Math.round(scale * 100)}%</span>
        <button aria-label="Zoom in" onClick={() => zoom(1.25)}>
          <Plus />
        </button>
        <button
          title="Reset view (0)"
          onClick={() => {
            setView(home);
            setReadout('');
          }}
        >
          <Scan />
          Fit
        </button>
        <button
          title="One display pixel per CSS pixel"
          onClick={() => {
            setView({ ...home, zoom: 1 / fit });
            setReadout('');
          }}
        >
          1:1
        </button>
        <button
          aria-label="Measure region"
          title="Drag to measure a region. Toggle off to clear."
          disabled={side}
          aria-pressed={selecting && !side}
          onClick={() => {
            setSelecting(!selecting);
            setRegion(null);
          }}
        >
          <BoxSelect />
        </button>
        <button
          aria-label="Pixel grid"
          title="Pixel grid at 800% or more"
          aria-pressed={grid}
          onClick={() => setGrid(!grid)}
        >
          <Grid2X2 />
        </button>
        <button
          aria-label="Source lens"
          title="11 × 11 source pixels"
          aria-pressed={lens}
          onClick={() => setLens(!lens)}
        >
          <Search />
        </button>
        {document.fullscreenEnabled && (
          <button
            aria-label="Toggle fullscreen"
            onClick={async () => {
              try {
                if (document.fullscreenElement) await document.exitFullscreen();
                else await stage.current?.closest('section')?.requestFullscreen();
              } catch {
                setError('Fullscreen unavailable in this browser.');
              }
            }}
          >
            <Maximize />
          </button>
        )}
      </div>
      <div
        ref={stage}
        data-testid="split-curtain-stage"
        tabIndex={0}
        aria-label="Image inspection. Click to enable wheel zoom. Use plus, minus, arrows or zero to reset."
        className="scope"
        style={{ cursor: selecting && !side ? 'crosshair' : undefined }}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return;
          const direction: Record<string, Point> = {
            ArrowLeft: { x: 40, y: 0 },
            ArrowRight: { x: -40, y: 0 },
            ArrowUp: { x: 0, y: 40 },
            ArrowDown: { x: 0, y: -40 },
          };
          const d = direction[e.key];
          if (d) setView((v) => bounded({ ...v, x: v.x + d.x, y: v.y + d.y }));
          else if (e.key === '0') setView(home);
          else if (['+', '=', '-'].includes(e.key)) zoom(e.key === '-' ? 0.8 : 1.25);
          else return;
          e.preventDefault();
          setReadout('');
        }}
        onDoubleClick={() => {
          setView((v) => (v.zoom === 1 ? { ...home, zoom: 2 } : home));
          setReadout('');
        }}
        onPointerDown={(e) => {
          const p = position(e);
          if ((e.target as Element).closest('[role=slider]') === null)
            e.currentTarget.focus({ preventScroll: true });
          e.currentTarget.setPointerCapture?.(e.pointerId);
          pointers.current.set(e.pointerId, p);
          if (selecting && !side && pointers.current.size === 1) {
            setRegion({ start: pixel(p), end: pixel(p) });
            return;
          }
          dividing.current =
            split !== undefined &&
            pointers.current.size === 1 &&
            (view.zoom <= 1 || Math.abs(p.x - (size.w * split) / 100) < 24);
          if (dividing.current) divide(e);
          sample(p);
        }}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
        onLostPointerCapture={end}
        onPointerLeave={() => setReadout('')}
      >
        <div className="pane" style={{ width: side ? '50%' : '100%' }}>
          <img
            ref={source}
            alt={'Original view of ' + name}
            style={imageStyle}
            src={original}
            onLoad={(e) => setPixels({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
            onError={() => setError('Source could not be decoded.')}
          />
          {overlay && !side && (
            <div
              data-testid="forensic-overlay"
              className="pane"
              style={
                split !== undefined ? { clipPath: `inset(0 0 0 ${split}%)` } : { opacity: opacity / 100 }
              }
            >
              {overlayImage}
            </div>
          )}
          {side && <b>Source</b>}
        </div>
        {side && (
          <div
            className="pane"
            data-testid="side-by-side-viewer"
            style={{ left: '50%', borderLeft: '1px solid #fff5' }}
          >
            {overlayImage}
            <b>{label}</b>
          </div>
        )}
        {grid && scale >= 8 && !side && (
          <div
            className="pixel-grid"
            style={{
              width: width * scale,
              height: height * scale,
              left: pane / 2 + view.x - (width * scale) / 2,
              top: size.h / 2 + view.y - (height * scale) / 2,
              backgroundSize: scale + 'px ' + scale + 'px',
            }}
          />
        )}
        {box && !side && (
          <div
            className="region-box"
            style={{
              left: originX + box.x * scale,
              top: originY + box.y * scale,
              width: box.w * scale,
              height: box.h * scale,
            }}
          >
            <b>
              {box.w} × {box.h} px
            </b>
          </div>
        )}
        {children}
        <canvas width="99" height="99" ref={probe} hidden={!lens || !readout} />
      </div>
      <div className="readout">
        {preview ? 'Preview' : 'Source'} · {width} × {height} ·{' '}
        {readout || 'Click, then scroll to zoom · Drag to pan'}
        {grid && (scale < 8 || side) && ' · Grid needs 800% in single view'}
      </div>
      {selecting && !side && (
        <p className="readout">
          {box
            ? `Region · X ${box.x} Y ${box.y} · ${box.w} × ${box.h} px · Full-image metrics unchanged`
            : 'Drag on the image to measure a rectangle.'}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
    </>
  );
}
