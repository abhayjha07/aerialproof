import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import Lightfall from './components/backgrounds/Lightfall';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEMO_SNAPSHOT_PATH = path.resolve(__dirname, '../public/demo/demo_snapshot.json');

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class ResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    };
  }
});

beforeEach(() => {
  const measure = Element.prototype.getBoundingClientRect;
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    return this.classList.contains('recharts-responsive-container')
      ? new DOMRect(0, 0, 640, 320)
      : measure.call(this);
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('Lightfall WebGL 2 Resilience & Static Fallback', () => {
  it('renders intentional static LightfallFallback cleanly when WebGL 2 context is unavailable', async () => {
    render(
      <Lightfall
        colors={['#13C8E8', '#087F9B', '#DCEAF2', '#E6A74B']}
        backgroundColor="#05090E"
        opacity={0.45}
      />,
    );
    await waitFor(() => {
      expect(screen.getByTestId('lightfall-fallback')).toBeTruthy();
    });
    expect(document.querySelector('.lightfall-canvas')).toBeNull();
  });
});

describe('AerialProof Forensic Workstation UI (Hero -> Workspace)', () => {
  it('opens image inspection and retains the existing upload validation', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) return Promise.reject(new Error('Simulated offline backend'));
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(new Response(snapshotText, { status: 200, headers: { 'Content-Type': 'application/json' } }));
      }
      return Promise.reject(new Error(`Unexpected fetch URL in test: ${url}`));
    });

    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Inspect image' }));

    expect(await screen.findByRole('heading', { name: 'Inspect image' })).toBeTruthy();
    expect(screen.getByText(/Browser analysis keeps files on this device/)).toBeTruthy();
    expect(screen.getByText('Drop an image here')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Choose image' })).toBeTruthy();
    const invalidFile = new File(['not an image'], 'invalid.jpg', { type: 'image/jpeg' });
    Object.defineProperty(invalidFile, 'arrayBuffer', { value: async () => new TextEncoder().encode('not an image').buffer });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), { target: { files: [invalidFile] } });
    expect((await screen.findByRole('alert')).textContent).toContain('Select a JPEG, PNG, or WebP image.');
  });

  it('opens bundle verification even when mission data is unavailable', () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('Offline'));
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Verify evidence bundle' }));

    expect(screen.getByRole('heading', { name: 'Verify evidence bundle' })).toBe(document.activeElement);
    expect(screen.getByRole('tab', { name: 'File inspection', selected: true })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Choose bundle' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Load sample bundle' })).toBeTruthy();
    expect(screen.getByLabelText('Choose image, aproof bundle, or ONNX model')).toBeTruthy();
  });

  it('opens the labeled sample mission, verifies crypto, simulates tampering, and renders benchmarks', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) {
        return Promise.reject(new Error('Simulated offline backend'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(
          new Response(snapshotText, {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch URL in test: ${url}`));
    });

    render(<App />);

    expect(screen.getByRole('heading', { name: 'Inspect and verify aerial imagery' })).toBeTruthy();
    expect(screen.getByRole('img', { name: /interchange in Ontario/ })).toBeTruthy();
    expect(screen.queryByTestId('lightfall-fallback')).toBeNull();

    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    expect(await screen.findByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    expect(screen.getByText(/^Sample mission/)).toBeTruthy();
    expect(screen.getByText(/Simulated telemetry · select a waypoint/)).toBeTruthy();
    expect(screen.getByRole('tab', { name: 'Mission triage', selected: true })).toBeTruthy();
    expect(screen.getByText('Contributor Beta-Binomial Trust Matrix')).toBeTruthy();

    // 3. Switch to Tab 3: Provenance DAG & Tamper Lab and verify intact -> tampered
    const activeTab = screen.getByRole('tab', { name: 'Mission triage', selected: true });
    fireEvent.keyDown(activeTab, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Image forensics', selected: true })).toBe(document.activeElement);
    fireEvent.click(screen.getByRole('tab', { name: 'Provenance' }));
    await waitFor(() => {
      expect(screen.getByText(/VERIFIED \(/)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Mutate Confidence/i }));
    await waitFor(() => {
      expect(screen.getByText(/CRYPTOGRAPHIC INTEGRITY BREACH DETECTED/i)).toBeTruthy();
    });

    // 4. Switch to Tab 6: Benchmark & Policy
    fireEvent.click(screen.getByRole('tab', { name: /Benchmark & Policy/i }));
    await waitFor(() => {
      expect(screen.getByText('Deterministic Guarantees (By Construction)')).toBeTruthy();
      expect(screen.getByText('Statistical Detection (Synthetic Baseline — Curves & CIs Pending Phase 5)')).toBeTruthy();
    });
    expect(screen.getByText('silent_model_swap')).toBeTruthy();
    expect(screen.getByText('post_hoc_report_tamper')).toBeTruthy();
  });
});
