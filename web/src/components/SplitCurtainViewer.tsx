import { ShieldAlert, ShieldCheck } from 'lucide-react';
import { useCallback, useMemo, useRef, useState } from 'react';
import { imageDataUri } from '../lib/imageDataUri';
import type { SampleDetailResponse } from '../types/aerialproof';
import type { LiveImageInspectionResult } from '../lib/browserForensics';

export type ForensicViewMode = 'split' | 'side-by-side' | 'blend';
export type ForensicOverlayKind = 'ela' | 'srm';

export interface SplitCurtainViewerProps {
  sample?: SampleDetailResponse;
  liveImage?: Pick<LiveImageInspectionResult, 'filename'|'width'|'height'|'rgb_data_url'|'ela_data_url'|'srm_data_url'|'ela_label'>;
  viewMode?: ForensicViewMode;
  overlayKind?: ForensicOverlayKind;
  hudEnabled?: boolean;
  initialSplitPct?: number;
}

function extractRawSha256(sample: SampleDetailResponse): string | null {
  for (const node of sample.lineage_nodes) {
    if (node.node_type === 'RawArtifact') {
      const digest = node.payload?.digest as { sha256?: unknown } | undefined;
      if (digest && typeof digest.sha256 === 'string') {
        return digest.sha256;
      }
    }
  }
  return null;
}

function clampPct(val: number): number {
  if (!Number.isFinite(val)) return 50;
  return Math.max(0, Math.min(100, val));
}

function LiveImageSplitCurtainViewer({liveImage, overlayKind='ela', hudEnabled=true, initialSplitPct=50}:{liveImage:NonNullable<SplitCurtainViewerProps['liveImage']>;overlayKind?:ForensicOverlayKind;hudEnabled?:boolean;initialSplitPct?:number}) {
  const [split,setSplit]=useState(initialSplitPct);const overlay=overlayKind==='ela'?liveImage.ela_data_url:liveImage.srm_data_url;
  return <section aria-label="Live image split forensic viewer" className="ws-panel rounded-lg p-3">
    <div className="relative aspect-video overflow-hidden rounded-md border border-[rgba(19,200,232,0.24)] bg-[#05090E]">
      <img src={liveImage.rgb_data_url} alt={`${liveImage.filename} original`} className="absolute inset-0 h-full w-full object-contain" />
      <img src={overlay} alt={overlayKind==='ela'?liveImage.ela_label:'Approximate browser SRM high-pass residual'} className="absolute inset-0 h-full w-full object-contain" style={{clipPath:`inset(0 0 0 ${split}%)`}} />
      {hudEnabled?<div className="pointer-events-none absolute inset-0 flex flex-col justify-between p-2 font-mono-tech text-[10px]"><div className="flex justify-between"><span className="rounded bg-[#05090E]/85 px-2 py-1 text-[#13C8E8]">{liveImage.filename} · {liveImage.width}×{liveImage.height}</span><span className="rounded bg-[#05090E]/85 px-2 py-1 text-[#DCEAF2]">{overlayKind==='ela'?'APPROX ELA':'SRM RESIDUAL'}</span></div><div className="flex justify-between"><span className="rounded bg-[#05090E]/85 px-2 py-1 text-[#18C29C]">LOCAL IMAGE</span><span className="rounded bg-[#05090E]/85 px-2 py-1 text-[#E6A74B]">DIAGNOSTIC VIEW</span></div></div>:null}
      <div className="absolute inset-y-0 w-px bg-[#13C8E8] shadow-[0_0_12px_#13C8E8]" style={{left:`${split}%`}} />
    </div>
    <div className="mt-2 flex items-center gap-3 text-xs text-[#8194A5]"><span>RGB</span><input aria-label="Live image split" type="range" min={0} max={100} value={split} onChange={e=>setSplit(Number(e.target.value))} className="w-full accent-[#13C8E8]" /><span>{overlayKind==='ela'?'Approximate ELA':'SRM Residual'}</span></div>
  </section>;
}

export function SplitCurtainViewer(props: SplitCurtainViewerProps) {
  if (!props.sample && props.liveImage) return <LiveImageSplitCurtainViewer liveImage={props.liveImage} overlayKind={props.overlayKind} hudEnabled={props.hudEnabled} initialSplitPct={props.initialSplitPct} />;
  if (!props.sample) return null;
  const { sample, viewMode='split', overlayKind='ela', hudEnabled=true, initialSplitPct=50 }=props;
  const [splitPct, setSplitPct] = useState<number>(clampPct(initialSplitPct));
  const [blendPct, setBlendPct] = useState<number>(62);
  const [dragging, setDragging] = useState<boolean>(false);
  const stageRef = useRef<HTMLDivElement | null>(null);

  const rgbSrc = imageDataUri(sample.visuals.rgb_b64);
  const overlaySrc = imageDataUri(
    overlayKind === 'ela' ? sample.visuals.ela_b64 : sample.visuals.srm_b64,
  );
  const overlayLabel =
    overlayKind === 'ela' ? 'ELA Error-Level Heatmap' : 'SRM High-Pass Noise Residual';

  const rawSha = useMemo(() => extractRawSha256(sample), [sample]);
  const phashHex = sample.forensics.perceptual_hashes?.phash_hex ?? 'N/A';
  const tel = sample.telemetry;
  const spatial = sample.forensics.spatial_tampering;
  const shutterDenom = Math.max(1, Math.round(1 / Math.max(tel.shutter_s, 1e-6)));
  const flagCount = sample.forensics.flags.length;

  const updateFromClientX = useCallback((clientX: number) => {
    if (!Number.isFinite(clientX)) return;
    const el = stageRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return;
    const pct = ((clientX - rect.left) / rect.width) * 100;
    setSplitPct(clampPct(pct));
  }, []);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (viewMode !== 'split') return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setDragging(true);
    updateFromClientX(e.clientX);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragging || viewMode !== 'split') return;
    updateFromClientX(e.clientX);
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (dragging) {
      e.currentTarget.releasePointerCapture?.(e.pointerId);
      setDragging(false);
    }
  };

  const handleSliderKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 10 : 2;
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      setSplitPct((v) => clampPct(v - step));
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      setSplitPct((v) => clampPct(v + step));
    } else if (e.key === 'Home') {
      e.preventDefault();
      setSplitPct(0);
    } else if (e.key === 'End') {
      e.preventDefault();
      setSplitPct(100);
    }
  };

  const renderHudCorners = () => {
    if (!hudEnabled) return null;
    return (
      <div
        className="pointer-events-none absolute inset-0 z-20 flex flex-col justify-between p-2.5"
        data-testid="csi-hud-overlay"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="rounded border border-[rgba(19,200,232,0.28)] bg-[#05090E]/82 px-2 py-1 font-mono-tech text-[10px] text-[#DCEAF2] backdrop-blur-[2px]">
            <span className="font-semibold text-[#13C8E8]">{tel.uav_id}</span>
            {' · '}
            {tel.lat.toFixed(4)}°N, {tel.lon.toFixed(4)}°W
            {' · '}
            ALT {tel.alt_m.toFixed(1)}m
          </div>

          <div className="rounded border border-[rgba(19,200,232,0.28)] bg-[#05090E]/82 px-2 py-1 font-mono-tech text-[10px] text-[#DCEAF2] backdrop-blur-[2px]">
            ISO {tel.iso} · 1/{shutterDenom}s · GIMBAL {tel.gimbal_pitch_deg.toFixed(0)}°
          </div>
        </div>

        <div className="flex flex-wrap items-end justify-between gap-2">
          <div className="rounded border border-[rgba(220,234,242,0.16)] bg-[#05090E]/84 px-2 py-1 font-mono-tech text-[10px] text-[#8194A5] backdrop-blur-[2px]">
            <span className="text-[#DCEAF2]">SHA256</span>{' '}
            {rawSha
              ? `${rawSha.slice(0, 12)}…`
              : `${(sample.lineage_nodes[0]?.node_hash ?? 'N/A').slice(0, 12)}…`}
            {' · '}
            <span className="text-[#DCEAF2]">pHash</span> {phashHex}
          </div>

          <div className="flex items-center gap-1.5 rounded border border-[rgba(19,200,232,0.28)] bg-[#05090E]/84 px-2 py-1 font-mono-tech text-[10px] backdrop-blur-[2px]">
            {flagCount > 0 ? (
              <ShieldAlert className="h-3 w-3 text-[#E35D5B]" aria-hidden="true" />
            ) : (
              <ShieldCheck className="h-3 w-3 text-[#18C29C]" aria-hidden="true" />
            )}
            {spatial ? (
              <span className="text-[#DCEAF2]">
                ELA {spatial.ela.ela_block_max_to_median_ratio.toFixed(2)}x · SRM{' '}
                {spatial.srm.noise_inconsistency_ratio.toFixed(2)}x
              </span>
            ) : (
              <span className="text-[#E35D5B]">CONTAINER INVALID</span>
            )}
          </div>
        </div>
      </div>
    );
  };

  if (viewMode === 'side-by-side') {
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2" data-testid="side-by-side-viewer">
        <figure className="ws-inset overflow-hidden rounded-md p-2">
          <div className="relative aspect-[4/3] w-full overflow-hidden rounded bg-[#05090E]">
            <img
              src={rgbSrc}
              alt={`RGB source for ${sample.sample_id}`}
              className="h-full w-full object-cover"
            />
            {hudEnabled ? (
              <div className="pointer-events-none absolute left-2 top-2 rounded border border-[rgba(19,200,232,0.28)] bg-[#05090E]/82 px-2 py-0.5 font-mono-tech text-[10px] text-[#DCEAF2]">
                {tel.uav_id} · {tel.lat.toFixed(4)}°N, {tel.lon.toFixed(4)}°W
              </div>
            ) : null}
          </div>
          <figcaption className="mt-1.5 text-center font-mono-tech text-[11px] text-[#DCEAF2]">
            Original UAV Frame (RGB)
          </figcaption>
        </figure>

        <figure className="ws-inset overflow-hidden rounded-md p-2">
          <div className="relative aspect-[4/3] w-full overflow-hidden rounded bg-[#05090E]">
            <img
              src={overlaySrc}
              alt={`${overlayLabel} for ${sample.sample_id}`}
              className="h-full w-full object-cover"
            />
            {hudEnabled && spatial ? (
              <div className="pointer-events-none absolute right-2 top-2 rounded border border-[rgba(19,200,232,0.28)] bg-[#05090E]/82 px-2 py-0.5 font-mono-tech text-[10px] text-[#13C8E8]">
                ELA {spatial.ela.ela_block_max_to_median_ratio.toFixed(2)}x · SRM{' '}
                {spatial.srm.noise_inconsistency_ratio.toFixed(2)}x
              </div>
            ) : null}
          </div>
          <figcaption className="mt-1.5 text-center font-mono-tech text-[11px] text-[#13C8E8]">
            {overlayLabel}
          </figcaption>
        </figure>
      </div>
    );
  }

  if (viewMode === 'blend') {
    return (
      <div className="space-y-3" data-testid="opacity-blend-viewer">
        <div className="ws-inset relative aspect-[4/3] w-full overflow-hidden rounded-md bg-[#05090E]">
          <img
            src={rgbSrc}
            alt={`RGB source imagery for ${sample.sample_id}`}
            className="h-full w-full object-cover"
          />
          <img
            src={overlaySrc}
            alt={`${overlayLabel} overlay for ${sample.sample_id}`}
            style={{ opacity: blendPct / 100 }}
            className="pointer-events-none absolute inset-0 h-full w-full object-cover mix-blend-screen"
          />
          {renderHudCorners()}
        </div>
        <div className="ws-inset flex items-center gap-3 rounded-md px-3 py-2">
          <label
            htmlFor="forensic-blend-slider"
            className="whitespace-nowrap font-mono-tech text-xs text-[#DCEAF2]"
          >
            {overlayKind.toUpperCase()} Opacity:
          </label>
          <input
            id="forensic-blend-slider"
            type="range"
            min={0}
            max={100}
            step={1}
            value={blendPct}
            aria-valuetext={`${blendPct} percent`}
            onChange={(e) => setBlendPct(Number(e.target.value))}
            style={{ ['--control-value' as string]: blendPct }}
            className="forensic-slider"
          />
          <span className="w-10 text-right font-mono-tech text-xs text-[#13C8E8]">{blendPct}%</span>
        </div>
      </div>
    );
  }

  // Default Mode: Interactive Split Curtain Wipe Lab
  return (
    <div className="space-y-2.5" data-testid="split-curtain-viewer">
      <div
        ref={stageRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        data-testid="split-curtain-stage"
        className={`ws-inset relative aspect-[4/3] w-full select-none overflow-hidden rounded-md bg-[#05090E] touch-none ${
          dragging ? 'cursor-grabbing' : 'cursor-ew-resize'
        }`}
      >
        {/* Base Layer (Right side uncovered): Forensic ELA / SRM Heatmap */}
        <img
          src={overlaySrc}
          alt={`${overlayLabel} forensic layer for ${sample.sample_id}`}
          draggable={false}
          className="pointer-events-none absolute inset-0 h-full w-full object-cover"
        />

        {/* Top Clipped Layer (Left 0..splitPct%): Original RGB Photograph */}
        <img
          src={rgbSrc}
          alt={`Original RGB source imagery for ${sample.sample_id}`}
          draggable={false}
          data-testid="split-curtain-rgb-layer"
          style={{ clipPath: `inset(0 ${100 - splitPct}% 0 0)` }}
          className="pointer-events-none absolute inset-0 h-full w-full object-cover"
        />

        {/* Crisp 1px Cyan Vertical Scanline Curtain Divider */}
        <div
          style={{ left: `${splitPct}%` }}
          className="pointer-events-none absolute inset-y-0 z-10 w-px -translate-x-1/2 bg-[#13C8E8] shadow-[0_0_12px_rgba(19,200,232,0.75)]"
        />

        {/* Tactile Accessible Drag Handle */}
        <div
          role="slider"
          tabIndex={0}
          aria-label="Forensic curtain wipe position"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(splitPct)}
          aria-valuetext={`${Math.round(splitPct)} percent RGB, ${100 - Math.round(splitPct)} percent ${overlayKind.toUpperCase()}`}
          onKeyDown={handleSliderKeyDown}
          onClick={(e) => e.stopPropagation()}
          style={{ left: `${splitPct}%` }}
          data-testid="split-curtain-handle"
          className="absolute top-1/2 z-30 flex h-9 w-5 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize items-center justify-center rounded-full border border-[#13C8E8] bg-[#05090E]/92 shadow-[0_0_14px_rgba(19,200,232,0.45)] focus:outline-none"
        >
          <span className="h-4 w-0.5 rounded-full bg-[#13C8E8]" aria-hidden="true" />
        </div>

        {renderHudCorners()}
      </div>

      {/* Wipe Telemetry Bar + Accessible Range Slider Sync */}
      <div className="ws-inset flex flex-wrap items-center justify-between gap-3 rounded-md px-3 py-1.5">
        <span className="font-mono-tech text-[11px] text-[#DCEAF2]">
          <span className="text-[#13C8E8]">◀ RGB</span> {Math.round(splitPct)}%
          <span className="mx-1.5 text-[#8194A5]">|</span>
          {100 - Math.round(splitPct)}% <span className="text-[#E6A74B]">{overlayKind.toUpperCase()} ▶</span>
        </span>
        <span className="font-mono-tech text-[10px] text-[#8194A5]">
          Drag scanline or use ← / → arrow keys to wipe across splice &amp; compression seams
        </span>
      </div>
    </div>
  );
}
