import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  initializeWorkspace,
  resolveApiBaseUrl,
  resolveConfiguredApiBaseUrl,
} from './dataClient';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEMO_SNAPSHOT_PATH = path.resolve(__dirname, '../../public/demo/demo_snapshot.json');

function loadSnapshotJson() {
  return JSON.parse(readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8'));
}

afterEach(() => {
  window.sessionStorage.clear();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe('workspace API discovery and status fallback', () => {
  it('stays in quiet static mode when no API URL is configured and localhost:8000 is down', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    vi.stubEnv('VITE_API_URL', '');
    expect(resolveConfiguredApiBaseUrl()).toBeNull();
    expect(resolveApiBaseUrl()).toBe('http://127.0.0.1:8000');

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/health')) {
        return Promise.reject(new TypeError('Failed to fetch'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(
          new Response(snapshotText, { status: 200, headers: { 'Content-Type': 'application/json' } }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch URL: ${url}`));
    });

    const workspace = await initializeWorkspace();
    expect(workspace.mode).toBe('STATIC DEMO');
    expect(workspace.apiStatus).toBe('static');
    expect(workspace.apiFallbackReason).toBeNull();
    expect(workspace.apiFallbackNotice).toBeNull();
  });

  it('reports fallback status with the sample loaded when a configured API is unreachable', async () => {
    const snapshotText = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
    vi.stubEnv('VITE_API_URL', 'http://127.0.0.1:8999/');
    expect(resolveConfiguredApiBaseUrl()).toBe('http://127.0.0.1:8999');

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url === 'http://127.0.0.1:8999/api/health') {
        return Promise.reject(new TypeError('Failed to fetch'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(
          new Response(snapshotText, { status: 200, headers: { 'Content-Type': 'application/json' } }),
        );
      }
      return Promise.reject(new Error(`Unexpected fetch URL: ${url}`));
    });

    const workspace = await initializeWorkspace();
    expect(workspace.mode).toBe('STATIC DEMO');
    expect(workspace.apiStatus).toBe('fallback');
    expect(workspace.apiFallbackReason).toBe('configured_unreachable');
    expect(workspace.attemptedApiUrl).toBe('http://127.0.0.1:8999');
    expect(workspace.apiFallbackNotice).toContain('http://127.0.0.1:8999');
    expect(workspace.apiFallbackNotice).toContain('showing the sample');
  });

  it('transitions from live API connected to session_lost fallback when reloaded with API stopped', async () => {
    const snap = loadSnapshotJson();
    const snapshotText = JSON.stringify(snap);
    vi.stubEnv('VITE_API_URL', '');

    // First load: local API responds cleanly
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
              mission_count: 1,
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          ),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/policy') {
        return Promise.resolve(
          new Response(JSON.stringify({ policy: snap.policy, policy_digest: snap.policy_digest }), {
            status: 200,
          }),
        );
      }
      if (url === 'http://127.0.0.1:8000/api/missions') {
        return Promise.resolve(new Response(JSON.stringify([snap.mission_summary]), { status: 200 }));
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

    const liveWorkspace = await initializeWorkspace();
    expect(liveWorkspace.mode).toBe('LIVE ENGINE');
    expect(liveWorkspace.apiStatus).toBe('connected');
    expect(liveWorkspace.apiBaseUrl).toBe('http://127.0.0.1:8000');

    // Second load ("reload with API off"): health probe fails -> session_lost fallback notice
    vi.restoreAllMocks();
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url === 'http://127.0.0.1:8000/api/health') {
        return Promise.reject(new TypeError('Failed to fetch'));
      }
      if (url.endsWith('demo_snapshot.json')) {
        return Promise.resolve(
          new Response(snapshotText, { status: 200, headers: { 'Content-Type': 'application/json' } }),
        );
      }
      return Promise.reject(new Error(`Unexpected reload fetch URL: ${url}`));
    });

    const reloadWorkspace = await initializeWorkspace();
    expect(reloadWorkspace.mode).toBe('STATIC DEMO');
    expect(reloadWorkspace.apiStatus).toBe('fallback');
    expect(reloadWorkspace.apiFallbackReason).toBe('session_lost');
    expect(reloadWorkspace.apiFallbackNotice).toContain('showing the sample');
  });
});
