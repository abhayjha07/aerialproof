import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { imageDataUri } from '../lib/imageDataUri';
import type { StaticDemoSnapshot } from '../types/aerialproof';
import { EvidenceFilmstrip } from './EvidenceFilmstrip';
import { SplitCurtainViewer } from './SplitCurtainViewer';
import { TacticalFlightMap, haversineMeters } from './TacticalFlightMap';
import { ForensicsInspectorTab } from './tabs/ForensicsInspectorTab';
import { MissionTriageTab } from './tabs/MissionTriageTab';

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
    const flaggedByEla = samples.find(sample => snap.samples[sample.sample_id]?.forensics.flags.some(
      flag => flag.code === 'ELA_SPLICE_ANOMALY',
    ))!;
    expect(screen.getByRole('button', { name: new RegExp(`Inspect ${flaggedByEla.sample_id} .*ELA REVIEW`) })).toBeTruthy();
    expect(screen.queryByText('SPLICE ELA')).toBeNull();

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

describe('Sample image inspection', () => {
  it.each([
    { name: 'batch only', id: 'smp-000', batch: true, ela: false, integrity: false, unknown: false },
    { name: 'image only', id: 'smp-005', batch: false, ela: true, integrity: false, unknown: false },
    { name: 'batch and image', id: 'smp-005', batch: true, ela: true, integrity: false, unknown: false },
    { name: 'batch and integrity failure', id: 'smp-002', batch: true, ela: false, integrity: true, unknown: false },
    { name: 'ambiguous legacy review', id: 'smp-005', batch: false, ela: true, integrity: false, unknown: true },
  ])('attributes $name in the findings summary', ({ id, batch, ela, integrity, unknown }) => {
    const snapshot = loadSnapshot();
    const map = snapshot.samples[id]!.confidence_map;
    if (batch) map.review_triggers.push('RG_DATASET_SHIFT');
    if (batch && !integrity) map.decision = 'MANUAL_REVIEW_REQUIRED';
    if (unknown) map.review_triggers = [];

    render(<ForensicsInspectorTab
      samplesOverview={snapshot.mission_detail.samples_overview}
      samplesById={snapshot.samples}
      selectedSampleId={id}
      onSelectSample={vi.fn()}
    />);

    const findings = within(screen.getByRole('complementary', { name: 'Image findings' }));
    expect(Boolean(findings.queryByText(/^Batch review: the mission batch triggered/))).toBe(batch);
    expect(Boolean(findings.queryByText(/^ELA found uneven/))).toBe(ela);
    expect(Boolean(findings.queryByText('Insufficient evidence'))).toBe(integrity);
    expect(Boolean(findings.queryByText('Review reason unknown in this report.'))).toBe(unknown);
    if (integrity) expect(findings.getByText(/extra data after the JPEG ends/)).toBeTruthy();
  });

  it('summarizes the shared rule once in triage and retains the image-specific reason', () => {
    const snapshot = loadSnapshot();
    const mission = snapshot.mission_detail;
    for (const id of ['smp-000', 'smp-005']) {
      const map = mission.policy_report.sample_maps.find(item => item.sample_id === id)!;
      const row = mission.policy_report.triage_queue.find(item => item.sample_id === id)!;
      map.decision = row.decision = 'MANUAL_REVIEW_REQUIRED';
      map.review_triggers.push('RG_DATASET_SHIFT');
      if (id === 'smp-000') row.explanations = [];
      row.explanations.push('Batch distribution shift detected: MMD2=0.0226 (p=1.0000), max_PSI=0.275');
    }
    render(<MissionTriageTab mission={mission} onInspectSample={vi.fn()} />);
    expect(screen.getAllByRole('heading', { name: 'Batch dataset shift' })).toHaveLength(1);
    expect(screen.getByText(new RegExp(`dataset shift rule for 2 of ${mission.policy_report.total_samples} frames`))).toBeTruthy();
    expect(screen.queryByText(/Batch distribution shift detected:/)).toBeNull();
    const batchRow = within(screen.getByRole('rowheader', { name: 'smp-000' }).closest('tr')!);
    const spliceRow = within(screen.getByRole('rowheader', { name: 'smp-005 splice' }).closest('tr')!);
    expect(batchRow.getByText('Batch review')).toBeTruthy();
    expect(spliceRow.getByText(/ELA block max\/median/)).toBeTruthy();
    expect(spliceRow.getByText(/Shared batch rule/)).toBeTruthy();
  });

  it('displays the derived frame digest when an original is present in the lineage', () => {
    const snapshot = loadSnapshot();
    const sample = snapshot.samples['smp-008']!;
    const frame = sample.lineage_nodes.find(node => node.payload.artifact_id === sample.sample_id)!;
    const source = sample.lineage_nodes.find(node => node.node_hash === frame.parent_hashes[0])!;
    const frameDigest = (frame.payload.digest as { sha256: string }).sha256;
    const sourceDigest = (source.payload.digest as { sha256: string }).sha256;
    expect(frameDigest).not.toBe(sourceDigest);

    render(<ForensicsInspectorTab
      samplesOverview={snapshot.mission_detail.samples_overview}
      samplesById={snapshot.samples}
      selectedSampleId={sample.sample_id}
      onSelectSample={vi.fn()}
    />);
    expect(screen.getByText(frameDigest)).toBeTruthy();
    expect(screen.queryByText(sourceDigest)).toBeNull();
  });

  it('identifies the sample and preserves keyboard comparison across the image layers', () => {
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

    expect(screen.getByRole('button', { name: 'Original', pressed: true })).toBeTruthy();
    expect(screen.queryByRole('slider')).toBeNull();
    expect(screen.getByRole('button', { name: spliceSample.sample_id, pressed: true })).toBeTruthy();
    expect(screen.getByText(/Ordinary re-encoding can trigger this warning/)).toBeTruthy();
    expect(screen.getByText('C2PA · No credential found')).toBeTruthy();
    const split = screen.getByRole<HTMLButtonElement>('button', { name: 'Split' });
    expect(split.disabled).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Error level (ELA)' }));
    expect(split.disabled).toBe(false);
    expect(split.getAttribute('aria-pressed')).toBe('true');
    const slider = screen.getByTestId('split-curtain-handle');
    expect(slider.getAttribute('aria-valuenow')).toBe('50');

    const overlay = screen.getByTestId('forensic-overlay');
    expect(overlay.style.clipPath).toBe('inset(0 0 0 50%)');

    // Keyboard wipe movements
    fireEvent.keyDown(slider, { key: 'ArrowRight' });
    expect(slider.getAttribute('aria-valuenow')).toBe('52');
    fireEvent.keyDown(slider, { key: 'ArrowRight', shiftKey: true });
    expect(slider.getAttribute('aria-valuenow')).toBe('62');
    fireEvent.keyDown(slider, { key: 'Home' });
    expect(slider.getAttribute('aria-valuenow')).toBe('0');
    fireEvent.keyDown(slider, { key: 'End' });
    expect(slider.getAttribute('aria-valuenow')).toBe('100');

    fireEvent.click(screen.getByRole('button', { name: 'Noise residual (SRM)' }));
    expect(screen.getByRole('slider', { name: 'Comparison split' }).getAttribute('aria-valuenow')).toBe('100');
    expect(within(screen.getByTestId('forensic-overlay')).getByRole('img').getAttribute('alt')).toContain('Noise residual (SRM)');

    const telemetry = screen.getByRole('button', { name: 'Simulated telemetry overlay' });
    fireEvent.click(telemetry);
    expect(screen.getByText(new RegExp(`Simulated telemetry · ${spliceSample.uav_id}`))).toBeTruthy();
    fireEvent.click(telemetry);
    expect(screen.queryByText(new RegExp(`Simulated telemetry · ${spliceSample.uav_id}`))).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Side by side' }));
    expect(screen.getByTestId('side-by-side-viewer')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Blend' }));
    expect(screen.getByRole('slider', { name: 'Overlay opacity' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Split' }));
    expect(screen.getByTestId('split-curtain-handle')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Original' }));
    expect(screen.queryByTestId('forensic-overlay')).toBeNull();
  });

  it('shows credential failures distinctly and disables overlays without spatial results', () => {
    const snapshot = loadSnapshot();
    const sample = snapshot.samples['smp-000']!;
    const unavailable = {
      ...sample,
      forensics: {
        ...sample.forensics,
        spatial_tampering: null,
        c2pa: { status: 'invalid' as const, detail: 'C2PA reader reported invalid manifest' },
      },
    };
    render(<ForensicsInspectorTab
      samplesOverview={snapshot.mission_detail.samples_overview}
      samplesById={{ ...snapshot.samples, [sample.sample_id]: unavailable }}
      selectedSampleId={sample.sample_id}
      onSelectSample={vi.fn()}
    />);
    expect(screen.getByText('C2PA · Credential check failed')).toBeTruthy();
    expect(screen.queryByText('C2PA · No credential found')).toBeNull();
    expect(screen.getByRole('button', { name: 'Error level (ELA)' }).hasAttribute('disabled')).toBe(true);
    expect(screen.getByRole('button', { name: 'Noise residual (SRM)' }).hasAttribute('disabled')).toBe(true);
  });

  it('allows direct pointer dragging inside stage bounds cleanly', () => {
    const snap = loadSnapshot();
    const first = Object.values(snap.samples)[0]!;
    render(<SplitCurtainViewer sample={first} initialSplitPct={30} />);
    fireEvent.click(screen.getByRole('button', { name: 'Error level (ELA)' }));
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
