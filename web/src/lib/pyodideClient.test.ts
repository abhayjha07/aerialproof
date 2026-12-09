import { afterEach, describe, expect, it, vi } from 'vitest';
import { PyodideClient, type PyodideProgress } from './pyodideClient';

class FakeWorker extends EventTarget {
  terminated = false;
  calls: Array<{ id: number; operation: string }> = [];

  postMessage(message: { id: number; operation: string }) {
    this.calls.push(message);
  }

  terminate() {
    this.terminated = true;
  }

  send(index: number, payload: Record<string, unknown>) {
    this.dispatchEvent(new MessageEvent('message', { data: { id: this.calls[index]!.id, ...payload } }));
  }

  succeed(index: number) {
    this.send(index, { type: 'result', result: { ok: true } });
  }
}

const digest = 'a'.repeat(64);
const createClient = (workers: FakeWorker[], timeoutMs?: number) => {
  const factory = vi.fn(() => workers.shift() as unknown as Worker);
  return { factory, client: new PyodideClient(factory, timeoutMs) };
};

afterEach(() => vi.useRealTimers());

describe('lazy Pyodide worker client', () => {
  it('creates the worker on demand, reports progress, and reuses the ready worker', async () => {
    const worker = new FakeWorker();
    const { client, factory } = createClient([worker]);
    expect(factory).not.toHaveBeenCalled();

    const events: PyodideProgress[] = [];
    const first = client.runImageForensics(new ArrayBuffer(4), digest, event => events.push(event));
    worker.send(0, { type: 'progress', stage: 'loading_runtime', percent: 5, message: 'runtime' });
    worker.succeed(0);
    await expect(first).resolves.toEqual({ ok: true });
    expect(events.map(event => event.stage)).toEqual(['loading_runtime']);
    expect(client.isReady).toBe(true);

    const second = client.inspectOnnxModel(new ArrayBuffer(4), digest);
    worker.succeed(1);
    await expect(second).resolves.toEqual({ ok: true });
    expect(factory).toHaveBeenCalledTimes(1);
    client.dispose();
    expect(worker.terminated).toBe(true);
  });

  it('discards a failed initialization and succeeds on explicit retry', async () => {
    const broken = new FakeWorker();
    const ready = new FakeWorker();
    const { client, factory } = createClient([broken, ready]);
    const fileBytes = new ArrayBuffer(4);
    const first = client.runImageForensics(fileBytes, digest);
    const failed = expect(first).rejects.toThrow('CDN unavailable');
    broken.send(0, { type: 'error', error: 'CDN unavailable' });
    await failed;
    expect(broken.terminated).toBe(true);
    expect(client.isReady).toBe(false);

    const retry = client.runImageForensics(fileBytes.slice(0), digest);
    // A late event from the old worker must not affect the replacement.
    broken.dispatchEvent(new ErrorEvent('error', { message: 'late crash' }));
    ready.succeed(0);
    await expect(retry).resolves.toEqual({ ok: true });
    expect(factory).toHaveBeenCalledTimes(2);
    expect(client.isReady).toBe(true);
    client.dispose();
  });

  it('terminates a crashed worker and settles every pending request', async () => {
    const crashed = new FakeWorker();
    const ready = new FakeWorker();
    const { client } = createClient([crashed, ready]);
    const image = client.runImageForensics(new ArrayBuffer(4), digest);
    const model = client.inspectOnnxModel(new ArrayBuffer(4), digest);
    const failures = Promise.all([
      expect(image).rejects.toThrow('worker crashed'),
      expect(model).rejects.toThrow('worker crashed'),
    ]);
    crashed.dispatchEvent(new ErrorEvent('error', { message: 'worker crashed' }));
    await failures;
    expect(crashed.terminated).toBe(true);

    const replacement = client.inspectOnnxModel(new ArrayBuffer(4), digest);
    ready.succeed(0);
    await expect(replacement).resolves.toEqual({ ok: true });
    client.dispose();
  });

  it('times out stalled work and clears every pending timer before retry', async () => {
    vi.useFakeTimers();
    const stalled = new FakeWorker();
    const ready = new FakeWorker();
    const { client } = createClient([stalled, ready], 50);
    const first = client.runImageForensics(new ArrayBuffer(4), digest);
    const second = client.inspectOnnxModel(new ArrayBuffer(4), digest);
    const failures = Promise.all([
      expect(first).rejects.toThrow('timed out'),
      expect(second).rejects.toThrow('timed out'),
    ]);
    await vi.advanceTimersByTimeAsync(50);
    await failures;
    expect(stalled.terminated).toBe(true);
    expect(client.isReady).toBe(false);
    expect(vi.getTimerCount()).toBe(0);

    const retry = client.runImageForensics(new ArrayBuffer(4), digest);
    ready.succeed(0);
    await expect(retry).resolves.toEqual({ ok: true });
    expect(vi.getTimerCount()).toBe(0);
    client.dispose();
  });

  it('terminates in-flight work on abort and suppresses progress from the old worker', async () => {
    vi.useFakeTimers();
    const worker = new FakeWorker();
    const { client } = createClient([worker]);
    const controller = new AbortController();
    const progress = vi.fn();
    const work = client.runImageForensics(new ArrayBuffer(4), digest, progress, controller.signal);
    const cancelled = expect(work).rejects.toMatchObject({ name: 'AbortError' });
    controller.abort();
    worker.send(0, { type: 'progress', stage: 'ready', percent: 100, message: 'obsolete' });
    await cancelled;
    expect(worker.terminated).toBe(true);
    expect(progress).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});
