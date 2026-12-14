import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import Lightfall from './components/backgrounds/Lightfall';
import * as browserForensics from './lib/browserForensics';
import { parseEd25519SpkiPem } from './lib/cryptoVerify';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEMO_SNAPSHOT_PATH = path.resolve(__dirname, '../public/demo/demo_snapshot.json');
const DEMO_BUNDLE_PATH = path.resolve(__dirname, '../public/demo/demo_mission.aproof');
const DEMO_PUBKEY_PATH = path.resolve(__dirname, '../public/demo/public_key.pem');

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
  window.sessionStorage.clear();
  vi.unstubAllEnvs();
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
  it('starts static discovery without a mission request and inspects a local file independently', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('Simulated offline backend'));
    render(<App />);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['http://127.0.0.1:8000/api/health']);

    fireEvent.click(screen.getByRole('button', { name: 'Inspect image' }));
    expect(screen.getByRole('heading', { name: 'Inspect image' })).toBeTruthy();
    expect(screen.getByText(/Browser analysis keeps files on this device/)).toBeTruthy();
    expect(screen.getByText('Drop an image here')).toBeTruthy();

    const invalidFile = new File(['not an image'], 'invalid.jpg', { type: 'image/jpeg' });
    Object.defineProperty(invalidFile, 'arrayBuffer', { value: async () => new TextEncoder().encode('not an image').buffer });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), { target: { files: [invalidFile] } });
    expect((await screen.findByRole('alert')).textContent).toContain('Select a JPEG, PNG, or WebP image.');
    // JSDOM has no native image decoder or canvas. Mock the browser engine's output.
    const sample = JSON.parse(readFileSync(DEMO_SNAPSHOT_PATH, 'utf8')).samples['smp-000'];
    const inspect = vi.spyOn(browserForensics, 'inspectImageInBrowser').mockResolvedValueOnce({
      engine_source: 'browser_local',
      filename: 'local.jpg',
      format: 'JPEG',
      sha256: 'a'.repeat(64),
      blake3: 'b'.repeat(64),
      width: 640,
      height: 480,
      rgb_data_url: 'data:image/jpeg;base64,AA==',
      ela_data_url: 'data:image/png;base64,AA==',
      srm_data_url: 'data:image/png;base64,AA==',
      ela_label: 'Approximate browser ELA',
      ela_block_max_to_median_ratio: 1,
      srm_noise_inconsistency_ratio: 1,
      patch_sharpness: { p90: 0, p50: 0, sharp_fraction: 0 },
      exif: null,
      exif_status: 'absent',
      container: sample.forensics.container,
      limitations: [],
    });
    const localFile = new File(['fixture'], 'local.jpg', { type: 'image/jpeg' });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), { target: { files: [localFile] } });
    expect(await screen.findByRole('heading', { name: 'local.jpg' })).toBeTruthy();
    expect(inspect).toHaveBeenCalledWith(localFile, expect.any(AbortSignal), expect.any(Function));
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['http://127.0.0.1:8000/api/health']);
  });

  it('retries the snapshot after a failed load', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new Error('Simulated offline backend'))
      .mockResolvedValueOnce(new Response('Temporary failure', { status: 503 }))
      .mockResolvedValueOnce(new Response(readFileSync(DEMO_SNAPSHOT_PATH, 'utf8')));
    render(<App />);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    expect((await screen.findByRole('alert')).textContent).toContain('HTTP 503');
    fireEvent.click(screen.getByRole('button', { name: 'Retry loading sample mission' }));

    expect(await screen.findByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      'http://127.0.0.1:8000/api/health', './demo/demo_snapshot.json', './demo/demo_snapshot.json',
    ]);
  });

  it('shares one in-flight sample load and keeps a late response out of file inspection', async () => {
    let finishSnapshot!: (response: Response) => void;
    const pendingSnapshot = new Promise<Response>(resolve => { finishSnapshot = resolve; });
    const fetchMock = vi.spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new Error('Simulated offline backend'))
      .mockReturnValueOnce(pendingSnapshot);
    render(<App />);
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(screen.getByText('Loading sample mission…')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Image forensics' }));
    fireEvent.click(screen.getByRole('button', { name: 'AerialProof home' }));
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    fireEvent.click(screen.getByRole('button', { name: 'AerialProof home' }));
    fireEvent.click(screen.getByRole('button', { name: 'Verify evidence bundle' }));
    await act(async () => finishSnapshot(new Response(readFileSync(DEMO_SNAPSHOT_PATH, 'utf8'))));
    expect(screen.getByRole('heading', { name: 'Verify evidence bundle' })).toBe(document.activeElement);
    expect(screen.getByRole('tab', { name: 'File inspection', selected: true })).toBeTruthy();
    expect(screen.queryByText('Risk-Prioritized Human Triage Queue')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: 'Mission triage' }));
    expect(await screen.findByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(2);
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
    expect(screen.getByTestId('workspace-status').textContent).toBe('Static mode');
    expect(screen.getByText(/^Sample mission/)).toBeTruthy();
    expect(screen.getByText(/Simulated telemetry · select a waypoint/)).toBeTruthy();
    expect(screen.getByRole('tab', { name: 'Mission triage', selected: true })).toBeTruthy();
    expect(screen.getByText('Contributor Beta-Binomial Trust Matrix')).toBeTruthy();

    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Mission triage', level: 1 }));
    fireEvent.click(screen.getByRole('button', { name: /Inspect smp-spoof-00 in CSI Lab/ }));
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Image forensics', level: 1 }));
    const findings = within(screen.getByRole('complementary', { name: 'Image findings' }));
    const showMore = findings.getByRole('button', { name: 'Show 2 more findings', expanded: false });
    showMore.focus();
    const extra = document.getElementById(showMore.getAttribute('aria-controls')!)!;
    expect(extra.hidden).toBe(true);
    fireEvent.click(showMore);
    expect(extra.hidden).toBe(false);
    expect(document.activeElement).toBe(showMore);
    expect(findings.getByRole('button', { name: 'Show fewer findings', expanded: true })).toBe(showMore);
    fireEvent.click(screen.getByRole('tab', { name: 'Mission triage' }));

    // 3. Switch to Tab 3: Provenance DAG & Tamper Lab and verify intact -> tampered
    const activeTab = screen.getByRole('tab', { name: 'Mission triage', selected: true });
    fireEvent.keyDown(activeTab, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Image forensics', selected: true })).toBe(document.activeElement);
    fireEvent.click(screen.getByRole('tab', { name: 'Provenance' }));
    const verificationWait = { timeout: 5_000 };
    expect(await screen.findByText(/VERIFIED \(/, {}, verificationWait)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Mutate Confidence/i }));
    expect(await screen.findByText(/CRYPTOGRAPHIC INTEGRITY BREACH DETECTED/i, {}, verificationWait)).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: 'Model audit' }));
    expect(await screen.findByRole('heading', { name: 'Held-out calibration metrics' })).toBeTruthy();
    expect(screen.getByText(/train · 11 original images · 120 samples/i)).toBeTruthy();
    expect(screen.getByText(/In-sample stress diagnostics on training views/)).toBeTruthy();
    expect(screen.getByText(/Unavailable.*At least 5 distinct originals per class/)).toBeTruthy();

    // 4. Switch to Tab 6: Benchmark & Policy
    fireEvent.click(screen.getByRole('tab', { name: /Benchmark & Policy/i }));
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Deterministic integrity checks' })).toBeTruthy();
      expect(screen.getByRole('heading', { name: 'Batch shift' })).toBeTruthy();
      const detector = screen.getByRole('table', { name: 'Synthetic per-image detector performance' });
      const escalation = screen.getByRole('table', { name: 'Synthetic per-image policy escalation' });
      expect(within(detector).getByText('label_flip')).toBeTruthy();
      expect(within(detector).getByText('RG_LABEL_FLIP_SUSPECTED')).toBeTruthy();
      expect(within(escalation).getByText('label_flip')).toBeTruthy();
      expect(within(detector).queryByText('trailing_bytes')).toBeNull();
      expect(within(escalation).getByText('trailing_bytes')).toBeTruthy();
    });
    expect(screen.getByText('silent_model_swap')).toBeTruthy();
    expect(screen.getByText('post_hoc_report_tamper')).toBeTruthy();
  }, 15_000);

  it('distinguishes API connected from unreachable configured API fallback in header status', async () => {
    const snapText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    const snap = JSON.parse(snapText);

    // 1. Configured API unreachable -> Static mode + clear fallback notice, sample opens cleanly
    vi.stubEnv('VITE_API_URL', 'http://127.0.0.1:8999');
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) {
        return Promise.reject(new TypeError('Failed to fetch'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(
          new Response(snapText, { status: 200, headers: { 'Content-Type': 'application/json' } }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch URL: ${url}`));
    });

    const view = render(<App />);
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    expect(await screen.findByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    const fallbackStatus = screen.getByTestId('workspace-status').textContent ?? '';
    expect(fallbackStatus).toContain('Static mode');
    expect(fallbackStatus).toContain('http://127.0.0.1:8999');
    expect(fallbackStatus).toContain('showing the sample');

    // 2. Live API reachable -> API connected status indicator
    view.unmount();
    cleanup();
    window.sessionStorage.clear();
    vi.stubEnv('VITE_API_URL', 'http://127.0.0.1:8000');
    const liveFetch = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url === 'http://127.0.0.1:8000/api/health') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'ok',
              engine_pure_python: true,
              policy_version: snap.policy.policy_version,
              policy_digest: snap.policy_digest,
              mission_count: 0,
            }),
            { status: 200 },
          ),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/policy') {
        return Promise.resolve(
          new Response(JSON.stringify({ policy: snap.policy, policy_digest: snap.policy_digest }), { status: 200 }),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/missions') {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url === 'http://127.0.0.1:8000/api/missions/run-demo') {
        return Promise.resolve(new Response(JSON.stringify(snap.mission_summary), { status: 200 }));
      }
      const mId = snap.mission_summary.mission_id;
      if (url === `http://127.0.0.1:8000/api/missions/${mId}`) {
        return Promise.resolve(new Response(JSON.stringify(snap.mission_detail), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${mId}/dag`) {
        return Promise.resolve(new Response(JSON.stringify(snap.dag), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${mId}/model-audit`) {
        return Promise.resolve(new Response(JSON.stringify(snap.model_audit), { status: 200 }));
      }
      if (url === 'http://127.0.0.1:8000/api/benchmark/latest') {
        return Promise.resolve(new Response(JSON.stringify({ report: snap.benchmark }), { status: 200 }));
      }
      const prefix = `http://127.0.0.1:8000/api/missions/${mId}/samples/`;
      if (url.startsWith(prefix)) {
        const sid = url.slice(prefix.length);
        return Promise.resolve(new Response(JSON.stringify(snap.samples[sid]), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected live fetch URL: ${url}`));
    });

    liveFetch.mockClear();
    render(<App />);
    expect(liveFetch.mock.calls.map(([url]) => url)).toEqual(['http://127.0.0.1:8000/api/health']);
    fireEvent.click(screen.getByRole('button', { name: 'Inspect image' }));
    await waitFor(() => expect(screen.getByTestId('workspace-status').textContent).toContain('API connected'));
    expect(liveFetch).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByText('Analysis engine'));
    expect(screen.getByRole('button', { name: 'Local Python' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Use Remote Engine', pressed: false })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'AerialProof home' }));
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    expect(await screen.findByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    const created = liveFetch.mock.calls.filter(([url]) => String(url).endsWith('/api/missions/run-demo'));
    expect(created).toHaveLength(1);
    expect(created[0]?.[1]?.method).toBe('POST');
    expect(liveFetch.mock.calls.some(([url]) => String(url).endsWith('/demo_snapshot.json'))).toBe(false);
  });
});

describe('AP-02 and AP-03 mission verdict provenance and session bundle checks', () => {
  it('distinguishes recorded export verdict and on-load DAG check before running Verify sample bundle', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    const nodeCount = JSON.parse(snapshotText).dag.nodes.length;
    const bundleBytes = readFileSync(DEMO_BUNDLE_PATH);
    const demoPem = readFileSync(DEMO_PUBKEY_PATH, 'utf-8');
    const expectedDemoFp = (await parseEd25519SpkiPem(demoPem)).fingerprint;
    vi.stubEnv('VITE_API_URL', '');

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) {
        return Promise.reject(new TypeError('Failed to fetch'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(new Response(snapshotText, { status: 200 }));
      }
      if (url.endsWith('.aproof')) {
        return Promise.resolve(new Response(bundleBytes, { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected fetch URL: ${url}`));
    });

    render(<App />);
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));

    const provSection = await screen.findByRole('region', {
      name: 'Evidence Provenance and Session Verification',
    });
    expect(screen.getByText('Recorded bundle verdict')).toBeTruthy();
    expect(screen.getByText('VERIFIED (recorded)')).toBeTruthy();
    expect(screen.queryByText('Verified this session')).toBeNull();
    expect(screen.queryByText('Bundle integrity verified')).toBeNull();
    expect(within(provSection).getByText('NOT RUN THIS SESSION')).toBeTruthy();
    expect(within(provSection).getByText('PASSED ON LOAD')).toBeTruthy();
    expect(within(provSection).getByText(new RegExp(`Checked ${nodeCount} loaded nodes`))).toBeTruthy();

    const featured = screen.getByRole('region', { name: 'Extra data after the JPEG ends' });
    expect(within(featured).getByText(/40 extra bytes follow its JPEG end marker/)).toBeTruthy();
    fireEvent.click(within(featured).getByRole('button', { name: 'Inspect frame smp-002' }));
    expect(screen.getByRole('heading', { name: 'smp-002' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'smp-002', pressed: true })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back to mission triage' }));
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Mission triage', level: 1 }));

    const returnedSection = screen.getByRole('region', { name: 'Evidence Provenance and Session Verification' });
    expect(within(returnedSection).getByText('NOT RUN THIS SESSION')).toBeTruthy();
    fireEvent.click(within(returnedSection).getByRole('button', { name: 'Verify sample bundle' }));

    expect(await within(returnedSection).findByText('VERIFIED THIS SESSION · MATCHED', {}, { timeout: 5_000 })).toBeTruthy();
    expect(screen.getByText('Verified this session')).toBeTruthy();
    expect(within(returnedSection).getByText(/Embedded in bundle/)).toBeTruthy();
    expect(within(returnedSection).getByText('Signer identity unconfirmed')).toBeTruthy();
    expect(
      within(returnedSection).getAllByText(new RegExp(expectedDemoFp)).length,
    ).toBeGreaterThanOrEqual(1);
  });

  it('keeps the loaded snapshot usable if the sample bundle is missing (404)', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    vi.stubEnv('VITE_API_URL', '');

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) {
        return Promise.reject(new TypeError('Failed to fetch'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(new Response(snapshotText, { status: 200 }));
      }
      if (url.endsWith('.aproof')) {
        return Promise.resolve(new Response('Missing archive', { status: 404 }));
      }
      return Promise.reject(new Error(`Unexpected fetch URL: ${url}`));
    });

    render(<App />);
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));

    const provSection = await screen.findByRole('region', {
      name: 'Evidence Provenance and Session Verification',
    });
    const verify = within(provSection).getByRole('button', { name: 'Verify sample bundle' });
    verify.focus();
    fireEvent.click(verify);

    expect(await within(provSection).findByText('UNAVAILABLE')).toBeTruthy();
    expect(within(provSection).getByText(/^Sample bundle could not be loaded.*remains usable/i)).toBeTruthy();
    expect(within(provSection).getByRole('status').textContent).toContain('Try Verify sample bundle again.');
    expect(document.activeElement).toBe(verify);
    // Sample triage and tab navigation remain usable.
    expect(screen.getByRole('heading', { name: /Risk-Prioritized Human Triage Queue/i })).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: /Image Forensics/i }));
    expect(await screen.findByRole('heading', { name: 'Mission images' })).toBeTruthy();
    const missionActions = screen.getByText('Mission actions').closest('details')!;
    expect(missionActions.open).toBe(false);
    fireEvent.click(screen.getByText('Mission actions'));
    expect(missionActions.open).toBe(true);
    expect(within(missionActions).getByRole('link', { name: 'Download bundle' })).toBeTruthy();
  });

  it('clears session bundle verification on mission switch and ignores late responses from the previous mission', async () => {
    const snap = JSON.parse(readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8'));
    const bundleBytes = readFileSync(DEMO_BUNDLE_PATH);
    const m1 = snap.mission_summary.mission_id as string;
    const m2 = 'msn-second-mission';

    const m2Summary = { ...snap.mission_summary, mission_id: m2, mission_name: 'second-mission' };
    const m2Detail = {
      ...snap.mission_detail,
      mission_id: m2,
      mission_name: 'second-mission',
      bundle_verification: { ...snap.mission_detail.bundle_verification, bundle_id: 'bundle-m2' },
    };
    const m2Dag = { ...snap.dag, mission_id: m2 };

    let resolveLateM1Bundle!: (resp: Response) => void;
    const m1BundleDeferred = new Promise<Response>((resolve) => {
      resolveLateM1Bundle = resolve;
    });

    vi.stubEnv('VITE_API_URL', 'http://127.0.0.1:8000');
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url === 'http://127.0.0.1:8000/api/health') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'ok',
              engine_pure_python: true,
              policy_version: snap.policy.policy_version,
              policy_digest: snap.policy_digest,
              mission_count: 2,
            }),
            { status: 200 },
          ),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/policy') {
        return Promise.resolve(
          new Response(JSON.stringify({ policy: snap.policy, policy_digest: snap.policy_digest }), { status: 200 }),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/missions') {
        return Promise.resolve(
          new Response(JSON.stringify([snap.mission_summary, m2Summary]), { status: 200 }),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/benchmark/latest') {
        return Promise.resolve(new Response(JSON.stringify({ report: snap.benchmark }), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${m1}`) {
        return Promise.resolve(new Response(JSON.stringify(snap.mission_detail), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${m2}`) {
        return Promise.resolve(new Response(JSON.stringify(m2Detail), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${m1}/dag`) {
        return Promise.resolve(new Response(JSON.stringify(snap.dag), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${m2}/dag`) {
        return Promise.resolve(new Response(JSON.stringify(m2Dag), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${m1}/model-audit` || url === `http://127.0.0.1:8000/api/missions/${m2}/model-audit`) {
        return Promise.resolve(new Response(JSON.stringify(snap.model_audit), { status: 200 }));
      }
      if (url.includes(`/api/missions/${m1}/samples/`) || url.includes(`/api/missions/${m2}/samples/`)) {
        const sid = url.split('/samples/')[1]!;
        return Promise.resolve(new Response(JSON.stringify(snap.samples[sid]), { status: 200 }));
      }
      if (url === `http://127.0.0.1:8000/api/missions/${m1}/bundle`) {
        return m1BundleDeferred;
      }
      if (url === 'http://127.0.0.1:8000/api/bundles/verify-upload') {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              report: {
                ...snap.mission_detail.bundle_verification,
                signer_key_source: 'embedded',
                signer_trust_status: 'signer_identity_unconfirmed',
                signer_trust_label: 'Signer identity unconfirmed',
              },
              nodes: snap.dag.nodes,
            }),
            { status: 200 },
          ),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch URL: ${url}`));
    });

    render(<App />);
    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    const provSection = await screen.findByRole('region', {
      name: 'Evidence Provenance and Session Verification',
    });

    fireEvent.click(within(provSection).getByRole('button', { name: 'Verify sample bundle' }));
    expect(within(provSection).getByText('VERIFYING')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Sample mission'), { target: { value: m2 } });
    await waitFor(() => {
      expect((screen.getByLabelText('Sample mission') as HTMLSelectElement).value).toBe(m2);
    });
    expect(within(provSection).getByText('NOT RUN THIS SESSION')).toBeTruthy();

    // Now settle the late response from m1; m2 must still remain NOT RUN THIS SESSION.
    resolveLateM1Bundle(new Response(bundleBytes, { status: 200 }));
    await new Promise((r) => setTimeout(r, 40));
    expect(within(provSection).getByText('NOT RUN THIS SESSION')).toBeTruthy();
    expect(screen.queryByText('VERIFIED THIS SESSION · MATCHED')).toBeNull();
  });

  it('keeps multi-seed evaluation out of startup and loads evaluation_report.json only when Benchmark & Policy opens', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf8');
    const evalText = readFileSync(path.resolve(__dirname, '../public/demo/evaluation_report.json'), 'utf8');
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) {
        return Promise.reject(new Error('Simulated offline backend'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(new Response(snapshotText, { status: 200 }));
      }
      if (url.endsWith('evaluation_report.json')) {
        return Promise.resolve(new Response(evalText, { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });

    render(<App />);
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('evaluation_report.json'))).toBe(false);

    fireEvent.click(screen.getByRole('link', { name: 'Explore a sample mission' }));
    expect(await screen.findByText('Risk-Prioritized Human Triage Queue')).toBeTruthy();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('evaluation_report.json'))).toBe(false);

    fireEvent.click(screen.getByRole('tab', { name: /Benchmark & Policy/i }));
    expect(await screen.findByText(/Precomputed multi-seed evaluation \(ap19\.v1/)).toBeTruthy();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('evaluation_report.json'))).toBe(true);
    expect(screen.getByText('Local fixture benchmark')).toBeTruthy();
  });
});
