export type PyodideStage = 'loading_runtime' | 'loading_packages' | 'installing_engine' | 'running_analysis' | 'ready' | 'error';
export interface PyodideProgress {
  stage: PyodideStage;
  percent: number;
  message: string;
}

type PyodideOperation = 'run_image_forensics' | 'inspect_onnx_model';
type WorkerMessage =
  | ({ id: number; type: 'progress' } & PyodideProgress)
  | { id: number; type: 'result'; result: unknown }
  | { id: number; type: 'error'; error: string };

interface Pending {
  resolve: (value: unknown) => void;
  reject: (error: Error) => void;
  onProgress?: (event: PyodideProgress) => void;
  cleanup: () => void;
}

export class PyodideClient {
  private worker: Worker | null = null;
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private cached = false;

  constructor(
    private readonly factory: () => Worker = () => new Worker(
      new URL('../workers/pyodideWorker.ts', import.meta.url), { type: 'module' },
    ),
    private readonly timeoutMs = 180_000,
  ) {}

  get isReady() { return this.cached; }

  runImageForensics(bytes: ArrayBuffer, blake3: string, onProgress?: Pending['onProgress'], signal?: AbortSignal) {
    return this.request('run_image_forensics', bytes, blake3, onProgress, signal);
  }

  inspectOnnxModel(bytes: ArrayBuffer, blake3: string, onProgress?: Pending['onProgress'], signal?: AbortSignal) {
    return this.request('inspect_onnx_model', bytes, blake3, onProgress, signal);
  }

  private async request(
    operation: PyodideOperation, bytes: ArrayBuffer, blake3: string,
    onProgress?: Pending['onProgress'], signal?: AbortSignal,
  ): Promise<unknown> {
    signal?.throwIfAborted();
    const worker = this.ensureWorker();
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      // Termination also stops WASM and runtime downloads that cannot handle
      // an abort message while the worker is occupied.
      const abort = () => this.reset(new DOMException('Pyodide inspection cancelled.', 'AbortError'));
      const timeout = setTimeout(() => {
        this.reset(new Error('Pyodide inspection timed out. Retry or use browser inspection.'));
      }, this.timeoutMs);
      signal?.addEventListener('abort', abort, { once: true });
      this.pending.set(id, {
        resolve, reject, onProgress,
        cleanup: () => {
          clearTimeout(timeout);
          signal?.removeEventListener('abort', abort);
        },
      });
      try {
        worker.postMessage({
          id, operation, bytes, blake3, assetBaseUrl: new URL('./', document.baseURI).toString(),
        }, [bytes]);
      } catch (error) {
        this.reset(error instanceof Error ? error : new Error('Could not start Pyodide inspection.'));
      }
    });
  }

  private ensureWorker(): Worker {
    if (this.worker) return this.worker;
    const worker = this.factory();
    worker.addEventListener('message', event => {
      if (this.worker === worker) this.handle(event.data as WorkerMessage);
    });
    worker.addEventListener('error', event => {
      if (this.worker === worker) {
        this.reset(new Error(event.message || 'Pyodide worker failed.'));
      }
    });
    worker.addEventListener('messageerror', () => {
      if (this.worker === worker) this.reset(new Error('Pyodide worker returned an unreadable message.'));
    });
    this.worker = worker;
    return worker;
  }

  private handle(message: WorkerMessage) {
    const pending = this.pending.get(message.id);
    if (!pending) return;
    if (message.type === 'progress') {
      pending.onProgress?.({ stage: message.stage, percent: message.percent, message: message.message });
    } else if (message.type === 'error') {
      this.reset(new Error(message.error));
    } else {
      this.pending.delete(message.id);
      pending.cleanup();
      this.cached = true;
      pending.resolve(message.result);
    }
  }

  private reset(error: Error) {
    const worker = this.worker;
    this.worker = null;
    this.cached = false;
    worker?.terminate();
    for (const pending of this.pending.values()) {
      pending.cleanup();
      pending.reject(error);
    }
    this.pending.clear();
  }

  dispose() {
    this.reset(new Error('Pyodide worker disposed.'));
  }
}

let sharedClient: PyodideClient | undefined;
export function getPyodideClient() {
  sharedClient ??= new PyodideClient();
  return sharedClient;
}
export function resetPyodideClientForTests() {
  sharedClient?.dispose();
  sharedClient = undefined;
}
