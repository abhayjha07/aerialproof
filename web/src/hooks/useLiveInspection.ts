import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { blake3 } from 'hash-wasm';
import { inspectImageInBrowser, type LiveImageInspectionResult } from '../lib/browserForensics';
import {
  verifyBundleViaApi,
  verifyUploadedBundle,
  type BundleUploadVerificationResult,
} from '../lib/bundleUpload';
import type { WorkbenchMode } from '../lib/dataClient';
import { inspectOnnxModel, type OnnxBrowserInspection } from '../lib/onnxBrowser';
import { getPyodideClient, type PyodideProgress } from '../lib/pyodideClient';

export type UploadIntent = 'image' | 'bundle';
export type EngineChoice = 'browser' | 'python';
export type PyodideRetry = 'image' | 'model';

export interface DeepIdentity {
  file_sha256: string;
  file_blake3: string;
  graph_ast_digest: string;
  weights_merkle_or_digest: string;
  op_histogram: Record<string, number>;
  inputs: Array<{ name: string; elem_type: number; shape: Array<number | string> }>;
  outputs: Array<{ name: string; elem_type: number; shape: Array<number | string> }>;
}

interface InspectionRequest {
  signal: AbortSignal;
  commit: (update: () => void) => void;
}

export interface UseLiveInspectionOptions {
  mode: WorkbenchMode;
  apiBaseUrl: string | null;
  intent?: UploadIntent;
}

const DEFAULT_REMOTE_URL = import.meta.env.VITE_REMOTE_API_URL as string | undefined;
const WASM_PROGRESS: PyodideProgress = { stage: 'loading_runtime', percent: 0, message: '' };

async function postFileToApi(
  base: string,
  endpoint: string,
  file: File,
  signal: AbortSignal,
): Promise<Record<string, unknown>> {
  const form = new FormData();
  form.append('file', file);
  const response = await fetch(`${base}${endpoint}`, { method: 'POST', body: form, signal });
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!response.ok) {
    const detailObj = body as { detail?: { reason?: string } | string } | null;
    const reason =
      typeof detailObj?.detail === 'string'
        ? detailObj.detail
        : detailObj?.detail?.reason;
    throw new Error(reason ?? `Upload failed (${response.status}).`);
  }
  if (body === null || typeof body !== 'object' || Array.isArray(body)) {
    throw new Error('The engine returned an unreadable response.');
  }
  return body as Record<string, unknown>;
}

async function readPyodideInput(file: File, signal: AbortSignal) {
  const bytes = await file.arrayBuffer();
  signal.throwIfAborted();
  const digest = await blake3(new Uint8Array(bytes));
  signal.throwIfAborted();
  return { bytes, digest };
}

/**
 * Single owner of uploaded file selection, request identity, cancellation,
 * cleanup, inspection dispatch, and Pyodide retry state for LiveInspectTab.
 */
export function useLiveInspection({ mode, apiBaseUrl, intent }: UseLiveInspectionOptions) {
  const [engine, setEngine] = useState<EngineChoice>('browser');
  const [remoteActive, setRemoteActive] = useState(false);
  const [remoteUrl, setRemoteUrl] = useState(DEFAULT_REMOTE_URL ?? '');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [image, setImage] = useState<LiveImageInspectionResult | null>(null);
  const [bundle, setBundle] = useState<BundleUploadVerificationResult | null>(null);
  const [onnx, setOnnx] = useState<OnnxBrowserInspection | null>(null);
  const [deepIdentity, setDeepIdentity] = useState<DeepIdentity | null>(null);
  const [baselineFile, setBaselineFile] = useState<File | null>(null);
  const [baselineIdentity, setBaselineIdentity] = useState<DeepIdentity | null>(null);
  const [trustedPemFile, setTrustedPemFile] = useState<File | null>(null);
  const [trustedPemText, setTrustedPemText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<PyodideProgress | null>(null);
  const [pyodideReady, setPyodideReady] = useState(false);
  const [retryPyodide, setRetryPyodide] = useState<PyodideRetry | null>(null);

  const currentRequest = useRef<AbortController | null>(null);
  const localPythonAvailable = mode === 'LIVE ENGINE' && Boolean(apiBaseUrl);

  const targetApiUrl = remoteActive
    ? remoteUrl.trim().replace(/\/+$/, '')
    : engine === 'python' && localPythonAvailable
      ? apiBaseUrl
      : null;

  const cancelRequest = useCallback(() => {
    const previous = currentRequest.current;
    currentRequest.current = null;
    previous?.abort();
  }, []);

  const clearSelection = useCallback(() => {
    setSelectedFile(null);
    setImage(null);
    setBundle(null);
    setOnnx(null);
    setDeepIdentity(null);
    setBaselineFile(null);
    setBaselineIdentity(null);
    setError(null);
    setProgress(null);
    setRetryPyodide(null);
    setPyodideReady(false);
    setBusy(false);
  }, []);

  useLayoutEffect(() => {
    // An engine, endpoint, or intent change requires an explicit new file selection.
    // In particular, enabling Remote Engine never submits the previous file, and
    // switching from an image to a bundle clears image-only controls.
    clearSelection();
    return cancelRequest;
  }, [cancelRequest, clearSelection, engine, remoteActive, targetApiUrl, intent]);

  const runRequest = useCallback(
    async (
      work: (request: InspectionRequest) => Promise<void>,
      pyodideOperation?: PyodideRetry,
    ) => {
      cancelRequest();
      // Each controller is a unique request token. Inputs are captured by work,
      // which can only publish state through this token.
      const controller = new AbortController();
      currentRequest.current = controller;
      const commit = (update: () => void) => {
        if (currentRequest.current === controller) update();
      };
      setError(null);
      setRetryPyodide(null);
      setProgress(pyodideOperation ? WASM_PROGRESS : null);
      setBusy(true);
      try {
        await work({ signal: controller.signal, commit });
      } catch (err) {
        commit(() => {
          setError(err instanceof Error ? err.message : 'Inspection failed.');
          if (pyodideOperation) {
            setPyodideReady(false);
            setRetryPyodide(pyodideOperation);
          }
        });
      } finally {
        commit(() => {
          currentRequest.current = null;
          setProgress(null);
          setBusy(false);
        });
      }
    },
    [cancelRequest],
  );

  const resetFeedback = useCallback(() => {
    cancelRequest();
    setBusy(false);
    setProgress(null);
    setError(null);
    setRetryPyodide(null);
    setPyodideReady(false);
  }, [cancelRequest]);

  const inspectSelected = async (file: File, { signal, commit }: InspectionRequest) => {
    signal.throwIfAborted();
    if (remoteActive && !targetApiUrl) {
      throw new Error('Enter a remote engine URL before enabling Remote Engine.');
    }
    const name = file.name.toLowerCase();
    if (name.endsWith('.onnx')) {
      if (targetApiUrl) {
        const body = await postFileToApi(targetApiUrl, '/api/model-audit/upload', file, signal);
        commit(() => setDeepIdentity(body.identity as DeepIdentity));
      } else {
        const result = await inspectOnnxModel(file);
        if (!result.ok) throw new Error(`${result.code}: ${result.reason}`);
        commit(() => setOnnx(result.result));
      }
    } else if (name.endsWith('.aproof')) {
      const result = targetApiUrl
        ? await verifyBundleViaApi(targetApiUrl, file, fetch, signal)
        : await verifyUploadedBundle(
            file,
            trustedPemText !== null ? { trustedPublicKeyPem: trustedPemText } : undefined,
          );
      commit(() => setBundle(result));
    } else {
      const result = targetApiUrl
        ? ((await postFileToApi(
            targetApiUrl,
            '/api/forensics/upload',
            file,
            signal,
          )) as unknown as LiveImageInspectionResult)
        : await inspectImageInBrowser(file);
      commit(() => setImage({ ...result, filename: file.name }));
    }
  };

  const inspectFile = (file?: File) => {
    if (!file) return;
    clearSelection();
    setSelectedFile(file);
    void runRequest((request) => inspectSelected(file, request));
  };

  const loadSampleBundle = () => {
    clearSelection();
    return runRequest(async (request) => {
      const response = await fetch('./demo/demo_mission.aproof', { signal: request.signal });
      if (!response.ok) throw new Error(`Could not load sample bundle (${response.status}).`);
      const file = new File([await response.blob()], 'demo_mission.aproof', {
        type: 'application/zip',
      });
      request.commit(() => setSelectedFile(file));
      await inspectSelected(file, request);
    });
  };

  const runFullPython = () => {
    const file = selectedFile;
    if (!file || !image) return;
    return runRequest(async ({ signal, commit }) => {
      const { bytes, digest } = await readPyodideInput(file, signal);
      const result = (await getPyodideClient().runImageForensics(
        bytes,
        digest,
        (event) => commit(() => setProgress(event)),
        signal,
      )) as LiveImageInspectionResult;
      commit(() => {
        setImage({ ...result, filename: file.name });
        setPyodideReady(true);
      });
    }, 'image');
  };

  const runDeepModel = () => {
    const file = selectedFile;
    if (!file || !onnx) return;
    const baseline = baselineFile;
    return runRequest(async ({ signal, commit }) => {
      const inspect = async (input: File) => {
        const { bytes, digest } = await readPyodideInput(input, signal);
        return (await getPyodideClient().inspectOnnxModel(
          bytes,
          digest,
          (event) => commit(() => setProgress(event)),
          signal,
        )) as DeepIdentity;
      };
      const main = await inspect(file);
      signal.throwIfAborted();
      const compared = baseline ? await inspect(baseline) : null;
      commit(() => {
        setDeepIdentity(main);
        setBaselineIdentity(compared);
        setPyodideReady(true);
      });
    }, 'model');
  };

  const selectEngine = (next: EngineChoice) => {
    setRemoteActive(false);
    setEngine(next);
  };

  const toggleRemote = () => {
    setRemoteActive((v) => !v);
  };

  const selectBaseline = (file?: File) => {
    if (!file?.name.toLowerCase().endsWith('.onnx')) return;
    resetFeedback();
    setBaselineFile(file);
    setBaselineIdentity(null);
  };

  const selectTrustedPem = (file?: File) => {
    if (!file) return;
    setBundle(null);
    void runRequest(async ({ commit }) => {
      let text: string;
      try {
        text = await file.text();
      } catch {
        throw new Error('Could not read the selected PEM file.');
      }
      commit(() => {
        setTrustedPemFile(file);
        setTrustedPemText(text);
      });
    });
  };

  const clearTrustedPem = () => {
    resetFeedback();
    setTrustedPemFile(null);
    setTrustedPemText(null);
    setBundle(null);
  };

  return {
    engine,
    remoteActive,
    remoteUrl,
    localPythonAvailable,
    targetApiUrl,
    selectedFile,
    image,
    bundle,
    onnx,
    deepIdentity,
    baselineFile,
    baselineIdentity,
    trustedPemFile,
    busy,
    error,
    progress,
    pyodideReady,
    retryPyodide,
    selectEngine,
    toggleRemote,
    setRemoteUrl,
    inspectFile,
    loadSampleBundle,
    runFullPython,
    runDeepModel,
    selectBaseline,
    selectTrustedPem,
    clearTrustedPem,
  };
}
