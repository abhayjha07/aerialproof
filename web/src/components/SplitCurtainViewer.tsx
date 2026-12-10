import { useId, useRef, useState } from 'react';
import { imageDataUri } from '../lib/imageDataUri';
import type { SampleDetailResponse } from '../types/aerialproof';
import type { LiveImageInspectionResult } from '../lib/browserForensics';

type ViewMode = 'split' | 'side-by-side' | 'blend';
type ImageLayer = 'original' | 'ela' | 'srm';

const LAYERS = [
  { id: 'original', label: 'Original' },
  { id: 'ela', label: 'Error level (ELA)' },
  { id: 'srm', label: 'Noise residual (SRM)' },
] as const;

const COMPARISONS = [
  { id: 'split', label: 'Split' },
  { id: 'side-by-side', label: 'Side by side' },
  { id: 'blend', label: 'Blend' },
] as const;

const modeButton = 'min-h-10 rounded-md px-2.5 text-sm font-medium transition-colors aria-pressed:bg-[#13C8E8]/12 aria-pressed:text-[#83E8F8] hover:bg-white/5 disabled:opacity-50';
const sampleModeButton = 'rounded-md px-2 text-xs font-medium transition-colors aria-pressed:bg-[#13C8E8]/12 aria-pressed:text-[#83E8F8] hover:bg-white/5 disabled:opacity-50 min-h-9 sm:text-sm';

type ViewerProps = (
  | { sample: SampleDetailResponse; liveImage?: never }
  | { liveImage: LiveImageInspectionResult; sample?: never }
) & { initialSplitPct?: number };

const clamp = (value: number) => Math.max(0, Math.min(100, value));

export function SplitCurtainViewer({ sample, liveImage, initialSplitPct = 50 }: ViewerProps) {
  const [layer, setLayer] = useState<ImageLayer>('original');
  const [comparison, setComparison] = useState<ViewMode>('split');
  const [split, setSplit] = useState(clamp(initialSplitPct));
  const [opacity, setOpacity] = useState(62);
  const [showTelemetry, setShowTelemetry] = useState(false);
  const controlId = useId();
  const dragging = useRef(false);
  const name = sample?.sample_id ?? liveImage?.filename;
  const report = sample?.forensics ?? liveImage?.forensics;
  const hasSpatialData = !report || Boolean(report.spatial_tampering);
  const sources = sample
    ? {
        original: imageDataUri(sample.visuals.rgb_b64),
        ela: imageDataUri(sample.visuals.ela_b64),
        srm: imageDataUri(sample.visuals.srm_b64),
      }
    : { original: liveImage.rgb_data_url, ela: liveImage.ela_data_url, srm: liveImage.srm_data_url };
  const available = (id: ImageLayer) => id === 'original' || (hasSpatialData && Boolean(sources[id]));
  const activeLayer = available(layer) ? layer : 'original';
  const label = LAYERS.find(({ id }) => id === activeLayer)!.label;
  const comparing = activeLayer !== 'original';
  const layout = sample ? comparison : 'split';
  const splitView = comparing && layout === 'split';
  const sideBySide = comparing && layout === 'side-by-side';
  const blend = comparing && layout === 'blend';
  const roundedSplit = Math.round(split);
  const splitText = `${roundedSplit}% original, ${100 - roundedSplit}% ${label}`;
  const sampleWidth = sample?.forensics.container.width;
  const sampleHeight = sample?.forensics.container.height;
  const sampleRatio = sampleWidth && sampleHeight ? sampleWidth / sampleHeight : 16 / 10;
  const sampleFit = sample ? {
    aspectRatio: String(sampleRatio),
    width: `min(100%, ${sampleWidth ? sampleWidth * 2 : 640}px, calc(min(40svh, 360px) * ${sampleRatio}))`,
  } : undefined;

  const moveDivider = (event: React.PointerEvent<HTMLDivElement>) => {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    if (width) setSplit(clamp((event.clientX - left) / width * 100));
  };

  const moveDividerByKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 10 : 2;
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowDown':
        setSplit((value) => clamp(value - step));
        break;
      case 'ArrowRight':
      case 'ArrowUp':
        setSplit((value) => clamp(value + step));
        break;
      case 'Home':
        setSplit(0);
        break;
      case 'End':
        setSplit(100);
        break;
      default:
        return;
    }
    event.preventDefault();
  };

  const layerControls = (
    <div role="group" aria-label="Image layer" className={`flex flex-wrap items-center gap-1 ${sample ? '' : 'border-b border-white/10 pb-2'}`}>
      {LAYERS.map(({ id, label: text }) => (
        <button key={id} type="button" className={sample ? sampleModeButton : modeButton} aria-label={sample ? text : undefined} aria-pressed={activeLayer === id} disabled={!available(id)} onClick={() => setLayer(id)}>
          {sample && id !== 'original' ? <><span className="sm:hidden">{id.toUpperCase()}</span><span className="hidden sm:inline">{text}</span></> : text}
        </button>
      ))}
    </div>
  );

  return (
    <section aria-label="Image viewer" className="min-w-0 space-y-3">
      {sample && (
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-white/10 pb-2">
          {layerControls}
          <div className="flex flex-wrap items-center gap-1">
            <div role="group" aria-label="Comparison layout" className="flex flex-wrap items-center gap-1">
              {COMPARISONS.map(({ id, label: text }) => (
                <button key={id} type="button" className={sampleModeButton} disabled={!comparing} aria-pressed={comparing && layout === id} onClick={() => setComparison(id)}>{text}</button>
              ))}
            </div>
            <button type="button" className={sampleModeButton} aria-label="Simulated telemetry overlay" aria-pressed={showTelemetry} onClick={() => setShowTelemetry((value) => !value)}>
              <span className="sm:hidden">Telemetry</span><span className="hidden sm:inline">Simulated telemetry overlay</span>
            </button>
          </div>
        </div>
      )}
      <div
        data-testid="split-curtain-stage"
        style={sampleFit}
        className={`relative isolate overflow-hidden rounded-lg bg-[#05090E] ring-1 ring-white/10 ${
          sample ? 'mx-auto' : 'aspect-[16/10] w-full lg:max-h-[min(62vh,720px)]'
        } ${
          splitView ? 'cursor-ew-resize select-none touch-pan-y' : ''
        }`}
        onPointerDown={(event) => {
          if (!splitView) return;
          event.currentTarget.setPointerCapture?.(event.pointerId);
          dragging.current = true;
          moveDivider(event);
        }}
        onPointerMove={(event) => {
          if (splitView && dragging.current) moveDivider(event);
        }}
        onPointerUp={(event) => {
          if (splitView && dragging.current) moveDivider(event);
          dragging.current = false;
        }}
        onLostPointerCapture={() => { dragging.current = false; }}
        onPointerCancel={() => { dragging.current = false; }}
      >
        {sideBySide ? (
          <div className="grid h-full grid-cols-2 divide-x divide-white/15" data-testid="side-by-side-viewer">
            {[{ src: sources.original, label: 'Original' }, { src: sources[activeLayer], label }].map((panel) => (
              <figure key={panel.label} className="relative min-w-0">
                <img src={panel.src} alt={panel.label} className="absolute inset-0 h-full w-full object-contain" />
                <figcaption className="absolute inset-x-0 bottom-0 bg-[#05090E]/85 px-2 py-1 text-center text-xs">
                  {panel.label}
                </figcaption>
              </figure>
            ))}
          </div>
        ) : (
          <>
            <img
              src={sources.original}
              alt={`Original view of ${name}`}
              draggable={false}
              className="pointer-events-none absolute inset-0 h-full w-full object-contain"
            />
            {comparing && (
              <img
                src={sources[activeLayer]}
                alt={`${label} for ${name}`}
                draggable={false}
                data-testid="forensic-overlay"
                className={`pointer-events-none absolute inset-0 h-full w-full object-contain ${blend ? 'mix-blend-screen' : ''}`}
                style={blend ? { opacity: opacity / 100 } : { clipPath: `inset(0 0 0 ${split}%)` }}
              />
            )}
            {splitView && (
              <>
                <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 w-px bg-[#13C8E8]" style={{ left: `${split}%` }} />
                <div
                  role={sample ? 'slider' : undefined}
                  tabIndex={sample ? 0 : undefined}
                  aria-hidden={sample ? undefined : true}
                  aria-label={sample ? 'Comparison split' : undefined}
                  aria-valuemin={sample ? 0 : undefined}
                  aria-valuemax={sample ? 100 : undefined}
                  aria-valuenow={sample ? roundedSplit : undefined}
                  aria-valuetext={sample ? splitText : undefined}
                  onKeyDown={sample ? moveDividerByKey : undefined}
                  style={{ left: `clamp(12px, ${split}%, calc(100% - 12px))` }}
                  data-testid="split-curtain-handle"
                  className="absolute top-1/2 z-10 grid h-9 w-6 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full border border-[#13C8E8] bg-[#0B1016] focus-visible:ring-2 focus-visible:ring-white"
                >
                  <span className="h-3 w-px bg-[#13C8E8]" />
                </div>
              </>
            )}
          </>
        )}
        {sample && showTelemetry && (
          <p className="pointer-events-none absolute inset-x-2 top-2 w-fit max-w-[calc(100%-1rem)] rounded bg-[#05090E]/90 px-2 py-1 text-xs text-[#DCEAF2]">
            Simulated telemetry · {sample.uav_id} · {sample.telemetry.lat.toFixed(4)}, {sample.telemetry.lon.toFixed(4)} · {sample.telemetry.alt_m.toFixed(1)} m
          </p>
        )}
      </div>

      {!sample && layerControls}

      <div className="space-y-2">
        {(blend || (splitView && !sample)) && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-[#A9B8C5]">
            <label htmlFor={controlId}>{blend ? 'Overlay opacity' : 'Comparison split'}</label>
            <input
              id={controlId}
              type="range"
              min={0}
              max={100}
              value={blend ? opacity : roundedSplit}
              aria-valuetext={blend ? `${opacity}% opacity` : splitText}
              onChange={(event) => (blend ? setOpacity : setSplit)(event.currentTarget.valueAsNumber)}
              className="min-w-24 flex-1 accent-[#13C8E8]"
            />
          </div>
        )}
        {splitView && (
          <p className="text-xs text-[#A9B8C5]">{splitText}. Drag the divider or use the arrow keys on the comparison control.</p>
        )}
      </div>
    </section>
  );
}
