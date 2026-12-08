import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import App from './App';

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

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('AerialProof Forensic Workbench UI (Static Demo Mode)', () => {
  it('boots cleanly into STATIC DEMO mode, verifies cryptography, simulates tampering, and renders benchmark table', async () => {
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

    // Wait for STATIC DEMO workspace initialization on Tab 1
    await waitFor(() => {
      expect(screen.getByText('STATIC DEMO')).toBeTruthy();
    });
    expect(screen.getByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    expect(screen.getByText('Contributor Beta-Binomial Trust Matrix')).toBeTruthy();

    // Jump to Tab 3: Provenance DAG & Tamper Lab and verify intact -> tampered
    fireEvent.click(screen.getByRole('tab', { name: /Provenance DAG & Tamper Lab/i }));
    await waitFor(() => {
      expect(screen.getByText(/VERIFIED \(/)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Mutate Confidence/i }));
    await waitFor(() => {
      expect(screen.getByText(/CRYPTOGRAPHIC INTEGRITY BREACH DETECTED/i)).toBeTruthy();
    });

    // Jump to Tab 6: 8-Attack Benchmark & Policy
    fireEvent.click(screen.getByRole('tab', { name: /8-Attack Benchmark & Policy/i }));
    await waitFor(() => {
      expect(screen.getByText('8-Vector Adversarial Detection Matrix')).toBeTruthy();
    });
    expect(screen.getByText('silent_model_swap')).toBeTruthy();
    expect(screen.getByText('post_hoc_report_tamper')).toBeTruthy();
  });
});
