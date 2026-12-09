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
  it('opens Live Inspect from the hero and explains local file handling', async () => {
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
    fireEvent.click(await screen.findByRole('button', { name: /Inspect Your File/i }));

    expect(await screen.findByText(/Local-Only Browser Analysis/i)).toBeTruthy();
    expect(screen.getByText(/Your files never leave this device/)).toBeTruthy();
    expect(screen.getByText('Drop an image, `.aproof` bundle, or `.onnx` model')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Choose File' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Load Sample .aproof' })).toBeTruthy();
    const invalidFile = new File(['not an image'], 'invalid.jpg', { type: 'image/jpeg' });
    Object.defineProperty(invalidFile, 'arrayBuffer', { value: async () => new TextEncoder().encode('not an image').buffer });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), { target: { files: [invalidFile] } });
    expect((await screen.findByRole('alert')).textContent).toContain('Select a JPEG, PNG, or WebP image.');
  });

  it('boots into Hero with real telemetry and Lightfall fallback, unmounts Lightfall in Workspace, verifies crypto, simulates tampering, and renders benchmark table', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    const parsedSnapshot = JSON.parse(snapshotText) as {
      mission_detail: { mission_id: string; policy_report: { total_samples: number } };
    };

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

    // 1. Verify Hero view boots with real snapshot metrics & Lightfall container
    await waitFor(() => {
      expect(screen.getByText('STATIC DEMO')).toBeTruthy();
    });
    expect(screen.getByText(parsedSnapshot.mission_detail.mission_id)).toBeTruthy();
    expect(screen.getByTestId('lightfall-fallback')).toBeTruthy();

    // 2. Enter Analysis Workspace -> Hero & Lightfall MUST unmount completely
    fireEvent.click(screen.getByRole('button', { name: /Enter Analysis Workspace/i }));
    await waitFor(() => {
      expect(screen.getByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    });
    expect(screen.queryByTestId('lightfall-fallback')).toBeNull();
    expect(document.querySelector('.lightfall-container')).toBeNull();
    expect(screen.getByText('Contributor Beta-Binomial Trust Matrix')).toBeTruthy();

    // 3. Switch to Tab 3: Provenance DAG & Tamper Lab and verify intact -> tampered
    fireEvent.click(screen.getByRole('tab', { name: /Provenance DAG & Tamper Lab/i }));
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
