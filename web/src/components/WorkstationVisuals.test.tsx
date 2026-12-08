import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { imageDataUri } from '../lib/imageDataUri';
import type { StaticDemoSnapshot } from '../types/aerialproof';
import { EvidenceFilmstrip } from './EvidenceFilmstrip';
import { SplitCurtainViewer } from './SplitCurtainViewer';
import { TacticalFlightMap, haversineMeters } from './TacticalFlightMap';
import { ForensicsInspectorTab } from './tabs/ForensicsInspectorTab';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEMO_SNAPSHOT_PATH = path.resolve(__dirname, '../../public/demo/demo_snapshot.json');

function loadSnapshot(): StaticDemoSnapshot {
  return JSON.parse(readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8')) as StaticDemoSnapshot;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('imageDataUri format auto-detection', () => {
  it('routes JPEG (/9j/) and PNG (iVBORw) payloads to proper data URIs', () => {
    expect(imageDataUri('/9j/4AAQSkZJRg==')).toBe('data:image/jpeg;base64,/9j/4AAQSkZJRg==');
    expect(imageDataUri('iVBORw0KGgo=')).toBe('data:image/png;base64,iVBORw0KGgo=');
  });
});

describe('EvidenceFilmstrip (Tab 1 Aerial Gallery)', () => {
  it('renders real curated UAV thumbnails, filters ALL/FLAGGED/VERIFIED counts accurately, and jumps on click', () => {
    const snap = loadSnapshot();
    const samples = snap.mission_detail.samples_overview;
    const onInspect = vi.fn();

    render(
      <EvidenceFilmstrip
        samples={samples}
        samplesById={snap.samples}
        onInspectSample={onInspect}
      />,
    );

    const grid = screen.getByTestId('evidence-filmstrip-grid');
    expect(grid.querySelectorAll('button').length).toBe(samples.length);

    // Every rendered real photo thumbnail uses JPEG or PNG data URI
    const imgs = grid.querySelectorAll('img');
    expect(imgs.length).toBe(samples.length);
    for (const img of Array.from(imgs)) {
      const src = img.getAttribute('src') ?? '';
      expect(src.startsWith('data:image/jpeg;base64,') || src.startsWith('data:image/png;base64,')).toBe(true);
    }

    const verifiedCount = samples.filter((s) => s.decision === 'VERIFIED_FOR_REVIEW').length;
    const flaggedCount = samples.length - verifiedCount;
    expect(verifiedCount).toBeGreaterThan(0);
    expect(flaggedCount).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole('button', { name: `FLAGGED (${flaggedCount})` }));
    expect(screen.getByTestId('evidence-filmstrip-grid').querySelectorAll('button').length).toBe(
      flaggedCount,
    );

    fireEvent.click(screen.getByRole('button', { name: `VERIFIED (${verifiedCount})` }));
    expect(screen.getByTestId('evidence-filmstrip-grid').querySelectorAll('button').length).toBe(
      verifiedCount,
    );

    fireEvent.click(screen.getByRole('button', { name: `ALL (${samples.length})` }));
    fireEvent.click(screen.getByTestId('filmstrip-card-smp-000'));
    expect(onInspect).toHaveBeenCalledWith('smp-000');
  });
});

describe('TacticalFlightMap (Tab 1 Flight-Path & Spoof Vector Plot)', () => {
  it('computes real Haversine distance, plots UAV tracks + spoof jump callout, and selects waypoints', () => {
    const dist = haversineMeters(34.05, -117.25, 34.185, -117.25);
    expect(dist).toBeGreaterThan(14900);
    expect(dist).toBeLessThan(15100);

    const snap = loadSnapshot();
    const onInspect = vi.fn();

    render(
      <TacticalFlightMap
        samples={snap.mission_detail.samples_overview}
        samplesById={snap.samples}
        onInspectSample={onInspect}
      />,
    );

    const svg = screen.getByTestId('tactical-flight-map-svg');
    expect(svg.textContent).toContain('SPOOF JUMP');
    expect(svg.textContent).toContain('scale');

    fireEvent.click(screen.getByRole('button', { name: 'Basin Zoom' }));
    expect(screen.getByRole('button', { name: 'Basin Zoom' }).getAttribute('aria-pressed')).toBe('true');

    fireEvent.click(
      screen.getByRole('button', { name: /Inspect waypoint smp-spoof-00/i }),
    );
    expect(onInspect).toHaveBeenCalledWith('smp-spoof-00');
  });
});

describe('SplitCurtainViewer & ForensicsInspectorTab (Tab 2 CSI Lab)', () => {
  it('defaults to Split Wipe mode at 50%, supports keyboard curtain movement, modes, and HUD toggle', () => {
    const snap = loadSnapshot();
    const spliceOverview = snap.mission_detail.samples_overview.find((s) => s.attack_tag === 'splice');
    expect(spliceOverview).toBeTruthy();
    const spliceSample = snap.samples[spliceOverview!.sample_id]!;

    render(
      <ForensicsInspectorTab
        samplesOverview={snap.mission_detail.samples_overview}
        samplesById={snap.samples}
        selectedSampleId={spliceSample.sample_id}
        onSelectSample={vi.fn()}
      />,
    );

    // Default mode is interactive Split Wipe at 50%
    expect(screen.getByTestId('split-curtain-viewer')).toBeTruthy();
    const slider = screen.getByTestId('split-curtain-handle');
    expect(slider.getAttribute('aria-valuenow')).toBe('50');

    const rgbLayer = screen.getByTestId('split-curtain-rgb-layer');
    expect(rgbLayer.style.clipPath).toBe('inset(0 50% 0 0)');

    // Keyboard wipe movements
    fireEvent.keyDown(slider, { key: 'ArrowRight' });
    expect(slider.getAttribute('aria-valuenow')).toBe('52');
    fireEvent.keyDown(slider, { key: 'ArrowRight', shiftKey: true });
    expect(slider.getAttribute('aria-valuenow')).toBe('62');
    fireEvent.keyDown(slider, { key: 'Home' });
    expect(slider.getAttribute('aria-valuenow')).toBe('0');
    fireEvent.keyDown(slider, { key: 'End' });
    expect(slider.getAttribute('aria-valuenow')).toBe('100');

    // HUD visible by default with real telemetry & digest, toggles OFF cleanly
    const hud = screen.getByTestId('csi-hud-overlay');
    expect(hud.textContent).toContain('SHA256');
    expect(hud.textContent).toContain('pHash');
    expect(hud.textContent).toContain(spliceSample.uav_id);

    fireEvent.click(screen.getByRole('button', { name: /HUD: ON/i }));
    expect(screen.queryByTestId('csi-hud-overlay')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /HUD: OFF/i }));
    expect(screen.getByTestId('csi-hud-overlay')).toBeTruthy();

    // Switch between Split Wipe, Side-by-Side, and Opacity Blend
    fireEvent.click(screen.getByRole('button', { name: 'Side-by-Side' }));
    expect(screen.getByTestId('side-by-side-viewer')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Opacity Blend' }));
    expect(screen.getByTestId('opacity-blend-viewer')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Split Wipe' }));
    expect(screen.getByTestId('split-curtain-viewer')).toBeTruthy();
  });

  it('allows direct pointer dragging inside stage bounds cleanly', () => {
    const snap = loadSnapshot();
    const first = Object.values(snap.samples)[0]!;
    render(<SplitCurtainViewer sample={first} initialSplitPct={30} />);
    const stage = screen.getByTestId('split-curtain-stage');
    vi.spyOn(stage, 'getBoundingClientRect').mockReturnValue({
      x: 0,
      y: 0,
      left: 0,
      top: 0,
      right: 400,
      bottom: 300,
      width: 400,
      height: 300,
      toJSON: () => ({}),
    });

    fireEvent(
      stage,
      Object.assign(new MouseEvent('pointerdown', { bubbles: true, clientX: 300 }), { pointerId: 1 }),
    );
    expect(screen.getByTestId('split-curtain-handle').getAttribute('aria-valuenow')).toBe('75');
    fireEvent(
      stage,
      Object.assign(new MouseEvent('pointermove', { bubbles: true, clientX: 100 }), { pointerId: 1 }),
    );
    expect(screen.getByTestId('split-curtain-handle').getAttribute('aria-valuenow')).toBe('25');
    fireEvent(
      stage,
      Object.assign(new MouseEvent('pointerup', { bubbles: true, clientX: 100 }), { pointerId: 1 }),
    );
  });
});
