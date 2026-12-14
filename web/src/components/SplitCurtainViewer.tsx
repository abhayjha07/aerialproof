import { useId, useState } from 'react';
import { InspectionStage } from './InspectionStage';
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

const modeButton =
  'min-h-10 rounded-md px-2.5 text-sm font-medium transition-colors aria-pressed:bg-[#13C8E8]/12 aria-pressed:text-[#83E8F8] hover:bg-white/5 disabled:opacity-50';
const sampleModeButton =
  'rounded-md px-2 text-xs font-medium transition-colors aria-pressed:bg-[#13C8E8]/12 aria-pressed:text-[#83E8F8] hover:bg-white/5 disabled:opacity-50 min-h-9 sm:text-sm';

type ViewerProps = (
  | { sample: SampleDetailResponse; liveImage?: never }
  | { liveImage: LiveImageInspectionResult; sample?: never }
) & { initialSplitPct?: number; sourceUrl?: string };

const clamp = (value: number) => Math.max(0, Math.min(100, value));

export function SplitCurtainViewer({ sample, liveImage, sourceUrl, initialSplitPct = 50 }: ViewerProps) {
  const [layer, setLayer] = useState<ImageLayer>('original');
  const [comparison, setComparison] = useState<ViewMode>('split');
  const [split, setSplit] = useState(clamp(initialSplitPct));
  const [opacity, setOpacity] = useState(62);
  const [showTelemetry, setShowTelemetry] = useState(false);
  const controlId = useId();

  const name = sample?.sample_id ?? liveImage?.filename;
  const report = sample?.forensics ?? liveImage?.forensics;
  const hasSpatialData = !report || Boolean(report.spatial_tampering);
  const sources = sample
    ? {
        original: imageDataUri(sample.visuals.rgb_b64),
        ela: imageDataUri(sample.visuals.ela_b64),
        srm: imageDataUri(sample.visuals.srm_b64),
      }
    : {
        original: sourceUrl || liveImage.rgb_data_url,
        ela: liveImage.ela_data_url,
        srm: liveImage.srm_data_url,
      };
  const available = (id: ImageLayer) => id === 'original' || (hasSpatialData && Boolean(sources[id]));
  const activeLayer = available(layer) ? layer : 'original';
  const label =
    activeLayer === 'srm' && liveImage?.engine_source === 'browser_local'
      ? 'Gradient residual'
      : LAYERS.find(({ id }) => id === activeLayer)!.label;
  const comparing = activeLayer !== 'original';
  const layout = comparison;
  const splitView = comparing && layout === 'split';
  const sideBySide = comparing && layout === 'side-by-side';
  const blend = comparing && layout === 'blend';
  const roundedSplit = Math.round(split);
  const splitText = `${roundedSplit}% original, ${100 - roundedSplit}% ${label}`;
  const native = liveImage?.engine_source === 'browser_local';
  const wasm = liveImage?.engine_source === 'browser_pyodide_worker';
  const orientation = native ? 1 : Number(liveImage?.exif?.Orientation) || 1;
  const residual = activeLayer === 'srm';
  const legend = residual
    ? wasm
      ? '#0000ff,#80ff80,#ffff00'
      : '#30123b,#0091ff,#32dcbe,#ffdc32,#b40426'
    : wasm
      ? 'black,white'
      : '#000004,#570f6d,#bc3754,#f98e08,#fcffa4';
  const explanation = residual
    ? native
      ? 'Horizontal and vertical second differences in brightness. This browser approximation does not use the SRM kernel.'
      : wasm
        ? 'Magnitude of combined SRM and derivative filters at preview scale.'
        : 'High-pass noise residual. Compact reports smooth local variation and clip extremes.'
    : 'Mean RGB change after JPEG recompression at quality 90. Compact Python maps smooth and clip extremes.';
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
    <div
      role="group"
      aria-label="Image layer"
      className={`flex flex-wrap items-center gap-1 ${sample ? '' : 'border-b border-white/10 pb-2'}`}
    >
      {LAYERS.map(({ id, label: text }) => (
        <button
          key={id}
          type="button"
          className={sample ? sampleModeButton : modeButton}
          aria-label={native && id === 'srm' ? 'Gradient residual' : text}
          aria-pressed={activeLayer === id}
          disabled={!available(id)}
          onClick={() => setLayer(id)}
        >
          {native && id === 'srm' ? (
            'Gradient residual'
          ) : sample && id !== 'original' ? (
            <>
              <span className="sm:hidden">{id.toUpperCase()}</span>
              <span className="hidden sm:inline">{text}</span>
            </>
          ) : (
            text
          )}
        </button>
      ))}
    </div>
  );

  return (
    <section aria-label="Image viewer" className="viewer min-w-0 space-y-3">
      {
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b border-white/10 pb-2">
          {layerControls}
          <div className="flex flex-wrap items-center gap-1">
            <div role="group" aria-label="Comparison layout" className="flex flex-wrap items-center gap-1">
              {COMPARISONS.map(({ id, label: text }) => (
                <button
                  key={id}
                  type="button"
                  className={sampleModeButton}
                  disabled={!comparing}
                  aria-pressed={comparing && layout === id}
                  onClick={() => setComparison(id)}
                >
                  {text}
                </button>
              ))}
            </div>
            {sample && (
              <button
                type="button"
                className={sampleModeButton}
                aria-label="Simulated telemetry overlay"
                aria-pressed={showTelemetry}
                onClick={() => setShowTelemetry((value) => !value)}
              >
                <span className="sm:hidden">Telemetry</span>
                <span className="hidden sm:inline">Simulated telemetry overlay</span>
              </button>
            )}
          </div>
        </div>
      }
      <InspectionStage
        original={sources.original}
        overlay={comparing ? sources[activeLayer] : undefined}
        name={name ?? 'image'}
        label={label}
        side={sideBySide}
        opacity={opacity}
        split={splitView ? split : undefined}
        onSplit={setSplit}
        orientation={orientation}
        preview={!sourceUrl}
      >
        {splitView && (
          <>
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 w-px bg-[#13C8E8]"
              style={{ left: `${split}%` }}
            />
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
        {sample && showTelemetry && (
          <p className="pointer-events-none absolute inset-x-2 top-2 w-fit max-w-[calc(100%-1rem)] rounded bg-[#05090E]/90 px-2 py-1 text-xs text-[#DCEAF2]">
            Simulated telemetry · {sample.uav_id} · {sample.telemetry.lat.toFixed(4)},{' '}
            {sample.telemetry.lon.toFixed(4)} · {sample.telemetry.alt_m.toFixed(1)} m
          </p>
        )}
      </InspectionStage>
      {comparing && (
        <div className="method-note">
          <span>
            Low <i style={{ background: 'linear-gradient(90deg,' + legend + ')' }} /> High
          </span>
          <a href={sources[activeLayer]} download={name + '-' + activeLayer + '.png'}>
            Save map
          </a>
          <p>{explanation} Relative scale per image. Texture and encoding can cause strong responses.</p>
        </div>
      )}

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
          <p className="text-xs text-[#A9B8C5]">
            {splitText}. Drag the divider or use the arrow keys on the comparison control.
          </p>
        )}
      </div>
    </section>
  );
}
