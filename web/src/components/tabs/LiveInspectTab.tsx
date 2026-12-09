import { useCallback, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ShieldCheck, UploadCloud } from 'lucide-react';
import { blake3 } from 'hash-wasm';
import { SplitCurtainViewer } from '../SplitCurtainViewer';
import { ImageFindings, reviewFlags } from '../ImageFindings';
import { inspectImageInBrowser, type LiveImageInspectionResult } from '../../lib/browserForensics';
import {
  formatKeyIdFingerprint,
} from '../../lib/cryptoVerify';
import {
  verifyBundleViaApi,
  verifyUploadedBundle,
  type BundleUploadVerificationResult,
} from '../../lib/bundleUpload';
import {
  formatCheckStatus,
  formatSignerFingerprintDisplay,
  formatSignerKeySource,
  formatVerifiedCountRow,
  formatZipSafetyBadge,
} from '../../lib/verificationDisplay';
import { inspectOnnxModel, type OnnxBrowserInspection } from '../../lib/onnxBrowser';
import { getPyodideClient, type PyodideProgress } from '../../lib/pyodideClient';
import type { WorkbenchMode } from '../../lib/dataClient';
import type { SignerTrustStatus } from '../../types/aerialproof';

export type UploadIntent = 'image' | 'bundle';

type EngineChoice = 'browser' | 'python';
interface DeepIdentity { file_sha256:string; file_blake3:string; graph_ast_digest:string; weights_merkle_or_digest:string; op_histogram:Record<string,number>; inputs:Array<{name:string;elem_type:number;shape:Array<number|string>}>; outputs:Array<{name:string;elem_type:number;shape:Array<number|string>}> }
const LIMITS = ['Browser image inspection is an empirical diagnostic and does not establish capture authenticity.','No hardware root-of-trust or camera attestation is checked.','Patch-sensitivity or spectral checks do not prove a model benign or backdoor-free.'];
const DEFAULT_REMOTE_URL = import.meta.env.VITE_REMOTE_API_URL as string | undefined;
const WASM_PROGRESS:PyodideProgress={stage:'loading_runtime',percent:0,message:''};

interface InspectionRequest {
  signal: AbortSignal;
  commit: (update: () => void) => void;
}

type PyodideRetry = 'image' | 'model';

export function LiveInspectTab({ mode, apiBaseUrl, intent }: { mode: WorkbenchMode; apiBaseUrl: string | null; intent?: UploadIntent }) {
  const [engine,setEngine]=useState<EngineChoice>('browser');
  const [remoteActive,setRemoteActive]=useState(false);
  const [remoteUrl,setRemoteUrl]=useState(DEFAULT_REMOTE_URL??'');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [image,setImage]=useState<LiveImageInspectionResult|null>(null);
  const [bundle,setBundle]=useState<BundleUploadVerificationResult|null>(null);
  const [onnx,setOnnx]=useState<OnnxBrowserInspection|null>(null);
  const [deepIdentity,setDeepIdentity]=useState<DeepIdentity|null>(null);
  const [baselineFile,setBaselineFile]=useState<File|null>(null);
  const [baselineIdentity,setBaselineIdentity]=useState<DeepIdentity|null>(null);
  const [trustedPemFile, setTrustedPemFile] = useState<File | null>(null);
  const [trustedPemText, setTrustedPemText] = useState<string | null>(null);
  const [busy,setBusy]=useState(false);const [error,setError]=useState<string|null>(null);
  const [progress,setProgress]=useState<PyodideProgress|null>(null);const [pyodideReady,setPyodideReady]=useState(false);
  const [retryPyodide, setRetryPyodide] = useState<PyodideRetry | null>(null);
  const currentRequest = useRef<AbortController | null>(null);
  const inputRef=useRef<HTMLInputElement|null>(null);const baselineRef=useRef<HTMLInputElement|null>(null);const trustedPemRef=useRef<HTMLInputElement|null>(null);
  const localPythonAvailable=mode==='LIVE ENGINE'&&Boolean(apiBaseUrl);

  const targetApiUrl = remoteActive
    ? remoteUrl.trim().replace(/\/+$/, '')
    : engine === 'python' && localPythonAvailable
      ? apiBaseUrl
      : null;

  const postFileToApi = async (base: string, endpoint: string, file: File, signal: AbortSignal) => {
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
  };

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
    // An engine or endpoint change requires an explicit new file selection.
    // In particular, enabling Remote Engine never submits the previous file.
    clearSelection();
    return cancelRequest;
  }, [cancelRequest, clearSelection, engine, remoteActive, targetApiUrl, intent]);

  async function runRequest(
    work: (request: InspectionRequest) => Promise<void>,
    pyodideOperation?: PyodideRetry,
  ) {
    cancelRequest();
    // Each controller is a unique request token. File and engine inputs are
    // captured by work, which can only publish through this token.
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
  }

  async function inspectSelected(file: File, { signal, commit }: InspectionRequest) {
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
          file, trustedPemText !== null ? { trustedPublicKeyPem: trustedPemText } : undefined,
        );
      commit(() => setBundle(result));
    } else {
      const result = targetApiUrl
        ? await postFileToApi(targetApiUrl, '/api/forensics/upload', file, signal) as unknown as LiveImageInspectionResult
        : await inspectImageInBrowser(file);
      commit(() => setImage({ ...result, filename: file.name }));
    }
  }

  const onFile = (file?: File) => {
    if (!file) return;
    clearSelection();
    setSelectedFile(file);
    void runRequest(request => inspectSelected(file, request));
  };

  const loadSampleBundle = () => {
    clearSelection();
    return runRequest(async request => {
      const response = await fetch('./demo/demo_mission.aproof', { signal: request.signal });
      if (!response.ok) throw new Error(`Could not load sample bundle (${response.status}).`);
      const file = new File([await response.blob()], 'demo_mission.aproof', { type: 'application/zip' });
      request.commit(() => setSelectedFile(file));
      await inspectSelected(file, request);
    });
  };

  async function pyodideInput(file: File, signal: AbortSignal) {
    const bytes = await file.arrayBuffer();
    signal.throwIfAborted();
    const digest = await blake3(new Uint8Array(bytes));
    signal.throwIfAborted();
    return { bytes, digest };
  }

  const runFullPython = () => {
    const file = selectedFile;
    if (!file || !image) return;
    return runRequest(async ({ signal, commit }) => {
      const { bytes, digest } = await pyodideInput(file, signal);
      const result = await getPyodideClient().runImageForensics(
        bytes, digest, event => commit(() => setProgress(event)), signal,
      ) as LiveImageInspectionResult;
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
        const { bytes, digest } = await pyodideInput(input, signal);
        return await getPyodideClient().inspectOnnxModel(
          bytes, digest, event => commit(() => setProgress(event)), signal,
        ) as DeepIdentity;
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

  const onDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    onFile(event.dataTransfer.files[0]);
  };

  function resetFeedback() {
    cancelRequest();
    setBusy(false);
    setProgress(null);
    setError(null);
    setRetryPyodide(null);
    setPyodideReady(false);
  }

  const setBaseline = (file?: File) => {
    if (!file?.name.toLowerCase().endsWith('.onnx')) return;
    resetFeedback();
    setBaselineFile(file);
    setBaselineIdentity(null);
  };

  const onTrustedPem = (file?: File) => {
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
  const diff=deepIdentity&&baselineIdentity?{ast:deepIdentity.graph_ast_digest===baselineIdentity.graph_ast_digest,weights:deepIdentity.weights_merkle_or_digest===baselineIdentity.weights_merkle_or_digest}:null;

  const inspectionFeedback = (
    <>
      {busy && <p className="mt-2 text-xs text-[#13C8E8]">{progress?.message || 'Inspecting file…'}</p>}
      {busy && progress && (
        <progress aria-label="Analysis progress" value={progress.percent} max={100} className="mt-1 h-2 w-full max-w-sm accent-[#13C8E8]" />
      )}
      {pyodideReady && <p className="mt-2 text-xs text-[#A9B8C5]">Pyodide runtime cached for this tab.</p>}
      {error && <p role="alert" className="mt-2 text-xs text-[#E35D5B] [overflow-wrap:anywhere]">{error}</p>}
    </>
  );

  return <div className="min-w-0 space-y-5 [overflow-wrap:anywhere]">
    <p className="sr-only" role="status" aria-atomic="true">
      {busy ? 'Inspecting file…' : error ? '' : image ? `Inspection complete for ${image.filename}.`
        : bundle ? `Bundle check complete. ${bundle.verified ? 'Bundle integrity verified.' : bundle.status}`
        : onnx || deepIdentity ? `Model inspection complete for ${selectedFile?.name}.` : ''}
    </p>
    {remoteActive ? (
      <section role="alert" className="rounded-md border border-[#E6A74B]/50 bg-[#E6A74B]/10 px-4 py-3 text-sm text-[#E6A74B]">
        Remote engine active. Your file will be uploaded to <span className="break-all">{remoteUrl.trim() || 'the configured remote URL'}</span> for analysis. Switch to Browser to keep files on this device.
      </section>
    ) : !image && (
      <p className="flex items-center gap-2 text-sm text-[#A9B8C5]">
        <ShieldCheck className="h-4 w-4 shrink-0 text-[#13C8E8]" aria-hidden="true" />
        {engine === 'python' ? 'Files are processed by the local Python engine.' : 'Browser analysis keeps files on this device.'}
      </p>
    )}
    {image && (
      <UploadedImageReview key={selectedFile?.name} image={image} busy={busy} onRunPython={() => void runFullPython()}
        runPythonLabel={retryPyodide === 'image' && selectedFile ? `Retry Pyodide for ${selectedFile.name}` : 'Run Full Engine (Pyodide)'}
        feedback={inspectionFeedback} />
    )}
    <section onDragOver={e=>e.preventDefault()} onDrop={onDrop} className={image
      ? 'flex flex-wrap items-center gap-3 rounded-lg border border-white/10 px-4 py-3'
      : 'ws-panel rounded-lg border border-dashed border-[rgba(19,200,232,0.42)] bg-[#0A1119] p-6 text-center'}>
      {!image && (
        <>
          <UploadCloud className="mx-auto h-7 w-7 text-[#13C8E8]" aria-hidden="true" />
          <h2 className="mt-2 font-display text-lg font-semibold text-[#DCEAF2]">
            {intent === 'image' ? 'Drop an image here' : intent === 'bundle' ? 'Drop an .aproof bundle here' : 'Drop a file here'}
          </h2>
          <p className="mt-1 text-xs text-[#A9B8C5]">
            {intent === 'image' ? 'JPEG, PNG or WebP · up to 50 MB'
              : intent === 'bundle' ? 'AerialProof bundle (.aproof) · up to 50 MB'
              : 'JPEG, PNG, WebP or .aproof · up to 50 MB. ONNX · up to 100 MB.'}
          </p>
        </>
      )}
      <div className={`flex flex-wrap gap-2 ${image ? '' : 'mt-4 justify-center'}`}>
        <button type="button" onClick={() => inputRef.current?.click()} className="min-h-10 rounded-md bg-[#13C8E8] px-4 text-sm font-semibold text-[#07151A] hover:bg-[#70E1F3]">
          {image ? 'Choose another file' : intent === 'image' ? 'Choose image' : intent === 'bundle' ? 'Choose bundle' : 'Choose file'}
        </button>
        {intent !== 'image' && (
          <button type="button" aria-disabled={busy} onClick={() => { if (!busy) void loadSampleBundle(); }} className="min-h-10 rounded-md px-3 text-sm text-[#A9B8C5] underline underline-offset-4 hover:text-[#13C8E8] aria-disabled:opacity-50">
            Load sample bundle
          </button>
        )}
      </div>
      {intent !== 'image' && (
        <div className="mt-3 flex flex-wrap items-center justify-center gap-2 text-xs text-[#8194A5]">
          {!targetApiUrl ? (
            <>
              <button
                type="button"
                onClick={() => trustedPemRef.current?.click()}
                className="rounded border border-white/15 bg-[#05090E]/80 px-2.5 py-1 text-xs text-[#DCEAF2] hover:border-[#13C8E8]/50"
              >
                {trustedPemFile ? `Trusted key: ${trustedPemFile.name}` : 'Supply trusted public key (.pem)'}
              </button>
              {trustedPemFile ? (
                <button
                  type="button"
                  onClick={clearTrustedPem}
                  className="rounded border border-white/10 px-2 py-1 text-xs text-[#A9B8C5] hover:text-[#E35D5B]"
                >
                  Clear key
                </button>
              ) : null}
              <input
                ref={trustedPemRef}
                type="file"
                accept=".pem,application/x-pem-file,text/plain"
                className="visually-hidden" tabIndex={-1}
                aria-label="Choose trusted public key PEM"
                onChange={(e) => {
                  onTrustedPem(e.currentTarget.files?.[0]);
                  e.currentTarget.value = '';
                }}
              />
              <span>
                {trustedPemFile
                  ? 'Browser verification will match the signer against this key.'
                  : 'Optional: without a supplied key, the embedded key only confirms internal consistency.'}
              </span>
            </>
          ) : (
            <span>
              Upload verification sends only the bundle archive and checks the embedded key unless the endpoint reports a separate trust source.
            </span>
          )}
        </div>
      )}
      <input ref={inputRef} type="file" accept=".jpg,.jpeg,.png,.webp,.aproof,.onnx,image/jpeg,image/png,image/webp,application/zip,application/octet-stream" className="visually-hidden" tabIndex={-1} aria-label="Choose image, aproof bundle, or ONNX model" onChange={e=>{onFile(e.currentTarget.files?.[0]);e.currentTarget.value='';}}/>
      {!image && inspectionFeedback}
    </section>
    <details className="space-y-3 border-b border-white/10 pb-4">
      <summary className="w-fit cursor-pointer text-sm font-semibold text-[#DCEAF2]">Analysis engine</summary>
      <div className="flex flex-wrap gap-2">
        <button type="button" aria-pressed={!remoteActive&&engine==='browser'} onClick={()=>{setRemoteActive(false);setEngine('browser');}} className="rounded border border-[#13C8E8]/45 px-3 py-2 text-xs text-[#DCEAF2]">Browser</button>
        {localPythonAvailable?<button type="button" aria-pressed={!remoteActive&&engine==='python'} onClick={()=>{setRemoteActive(false);setEngine('python');}} className="rounded border border-white/15 px-3 py-2 text-xs text-[#DCEAF2]">Local Python</button>:null}
        <button type="button" aria-pressed={remoteActive} onClick={()=>setRemoteActive(v=>!v)} className="rounded border border-[#E6A74B]/45 px-3 py-2 text-xs text-[#DCEAF2]">{remoteActive?'Disable Remote Engine':'Use Remote Engine'}</button>
      </div>
      {localPythonAvailable&&engine==='python'&&!remoteActive?<p className="text-xs text-[#8194A5]">Selected files are sent only to the local FastAPI server. Uploads are processed in memory or a temporary directory and are not stored as mission records.</p>:null}
      {remoteActive?<label className="block text-xs text-[#E6A74B]">Remote FastAPI / Hugging Face Space URL<input aria-label="Remote engine URL" type="url" value={remoteUrl} onChange={e=>setRemoteUrl(e.target.value)} placeholder="https://your-space.hf.space" className="mt-1 w-full rounded border border-[#E6A74B]/40 bg-[#0A1119] px-3 py-2 text-sm text-[#DCEAF2]"/></label>:null}
    </details>
    {onnx?<section className="ws-panel space-y-4 rounded-lg p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-display text-sm font-semibold text-[#DCEAF2]">ONNX Structural Audit</h2><span className="rounded border border-[#18C29C]/40 bg-[#18C29C]/10 px-2 py-1 text-xs text-[#18C29C]">EXTERNAL DATA {onnx.external_data_status}</span></div><div className="grid gap-3 md:grid-cols-2"><Info label="File" value={selectedFile?.name ?? 'Unavailable'}/><Info label="SHA-256" value={onnx.sha256} mono/><Info label="BLAKE3" value={onnx.blake3} mono/><Info label="IR Version" value={String(onnx.ir_version??'unknown')}/><Info label="Opset Imports" value={JSON.stringify(onnx.opset_imports)}/></div><div><h3 className="mb-2 text-xs font-semibold text-[#8194A5]">Operator Histogram</h3><div className="flex flex-wrap gap-2">{Object.entries(onnx.op_histogram).map(([op,n])=><span key={op} className="rounded border border-[#13C8E8]/25 bg-[#13C8E8]/5 px-2 py-1 font-mono-tech text-xs text-[#DCEAF2]">{op} × {n}</span>)}</div></div><div className="grid gap-3 md:grid-cols-2"><TensorList title="Inputs" values={onnx.inputs}/><TensorList title="Outputs" values={onnx.outputs}/><TensorList title="Initializers" values={onnx.initializers}/></div><p className="text-xs text-[#8194A5]">WASM canary: {onnx.inference.status==='RAN'?`ran in ${onnx.inference.latency_ms} ms; repeat max Δ ${onnx.inference.self_consistency_max_abs_diff}; ${onnx.inference.perturbations.map(p=>`${p.name} Δ ${p.max_abs_diff}`).join(' · ')}`:onnx.inference.reason}</p><div className="flex flex-wrap items-center gap-2"><button type="button" aria-disabled={busy} onClick={() => { if (!busy) void runDeepModel(); }} className="rounded border border-[#18C29C]/50 bg-[#18C29C]/10 px-3 py-2 text-xs font-semibold text-[#18C29C] aria-disabled:opacity-50">{retryPyodide === 'model' && selectedFile ? `Retry Pyodide for ${selectedFile.name}` : 'Deep AST + Weight Merkle (Pyodide)'}</button><button type="button" onClick={()=>baselineRef.current?.click()} className="rounded border border-white/10 px-3 py-2 text-xs text-[#DCEAF2]">{baselineFile?`Baseline: ${baselineFile.name}`:'Choose Baseline .onnx'}</button><input ref={baselineRef} type="file" accept=".onnx,application/octet-stream" className="visually-hidden" tabIndex={-1} aria-label="Choose baseline ONNX model" onChange={e=>setBaseline(e.currentTarget.files?.[0])}/></div>{deepIdentity?<div className="space-y-2 rounded border border-[#13C8E8]/20 bg-[#0A1119] p-3"><p className="text-xs font-semibold text-[#13C8E8]">Deep Pyodide identity</p><Info label="Graph AST digest" value={deepIdentity.graph_ast_digest} mono/><Info label="Weight Merkle root" value={deepIdentity.weights_merkle_or_digest} mono/>{diff?<p className="text-xs text-[#DCEAF2]">Baseline diff · graph {diff.ast?'MATCH':'CHANGED'} · weights {diff.weights?'MATCH':'CHANGED'}</p>:baselineFile?<p className="text-xs text-[#8194A5]">Run deep analysis to compare the selected baseline.</p>:null}</div>:null}<Limitations items={['Model identity matches structure and weights only; it does NOT prove absence of backdoors or harmful behavior.','WASM inference is a limited canary diagnostic and does not establish operational safety.','External tensor data and custom operator libraries are not loaded.']}/></section>:null}
    {deepIdentity&&!onnx?<section className="ws-panel space-y-3 rounded-lg p-4"><h2 className="text-sm font-semibold text-[#DCEAF2]">Model Identity</h2><Info label="File" value={selectedFile?.name ?? 'Unavailable'}/><Info label="SHA-256" value={deepIdentity.file_sha256} mono/><Info label="Graph AST" value={deepIdentity.graph_ast_digest} mono/><Info label="Weights Merkle" value={deepIdentity.weights_merkle_or_digest} mono/></section>:null}
    {bundle ? (
      <section className="space-y-4">
        <div
          className={`ws-panel flex flex-wrap items-center justify-between gap-3 rounded-lg border p-4 ${
            bundle.verified && bundle.signer_trust_status === 'trusted_key_matched'
              ? 'border-[#18C29C]/40'
              : bundle.verified || bundle.status === 'UNSUPPORTED_SIGNING_PROFILE'
                ? 'border-[#E6A74B]/45'
                : 'border-[#E35D5B]/40'
          }`}
        >
          <div className="flex flex-wrap items-center gap-3">
            <span
              className={`font-mono-tech text-lg font-bold ${
                bundle.verified
                  ? 'text-[#18C29C]'
                  : bundle.status === 'UNSUPPORTED_SIGNING_PROFILE'
                    ? 'text-[#E6A74B]'
                    : 'text-[#E35D5B]'
              }`}
            >
              {bundle.verified
                ? 'Bundle integrity verified'
                : bundle.status === 'UNSUPPORTED_SIGNING_PROFILE'
                  ? 'Unsupported signing profile'
                  : bundle.status}
            </span>
            <span
              className={`rounded border px-2 py-0.5 font-mono-tech text-[11px] ${trustStatusBadgeClass(
                bundle.signer_trust_status,
              )}`}
            >
              {bundle.signer_trust_label}
            </span>
          </div>
          <span className="min-w-0 text-xs text-[#8194A5] [overflow-wrap:anywhere]">
            {selectedFile?.name ?? 'Uploaded bundle'} · {bundle.bundle_id && `${bundle.bundle_id} · `}ZIP safety{' '}
            {formatZipSafetyBadge(bundle.checks.archive_safety)}
          </span>
        </div>

        {bundle.status === 'UNSUPPORTED_SIGNING_PROFILE' && bundle.unsupported_profile ? (
          <section
            role="alert"
            className="rounded-lg border border-[#E6A74B]/50 bg-[#E6A74B]/10 p-4 text-xs text-[#DCEAF2]"
          >
            <h3 className="font-display text-sm font-semibold text-[#E6A74B]">
              Unsupported signing profile in browser
            </h3>
            <p className="mt-1">{bundle.unsupported_profile.message}</p>
            <p className="mt-2 text-[#A9B8C5]">
              Verify multi-actor bundles using the Python CLI instructions:
            </p>
            <pre className="mt-1 overflow-x-auto rounded border border-white/10 bg-[#05090E] p-2 font-mono-tech text-[11px] text-[#13C8E8]">
              {bundle.unsupported_profile.cli_instructions}
            </pre>
            {bundle.unsupported_profile.actor_key_ids.length > 0 ? (
              <p className="mt-2 break-all font-mono-tech text-[11px] text-[#8194A5]">
                Authorized actor keys:{' '}
                {bundle.unsupported_profile.actor_key_ids
                  .map((id) => formatKeyIdFingerprint(id))
                  .join(', ')}
              </p>
            ) : null}
          </section>
        ) : null}

        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4">
            <InfoCard
              title="Cryptographic Checks"
              rows={[
                ['Timestamp anchor', bundle.anchor_status],
                ['Bundle Ed25519', formatCheckStatus(bundle.checks.bundle_signature)],
                ['DAG integrity', formatCheckStatus(bundle.checks.dag_integrity)],
                [
                  'Node hashes',
                  formatVerifiedCountRow(
                    bundle.checks.node_hashes,
                    bundle.hashes_verified,
                    bundle.hashes_total,
                    'verified',
                  ),
                ],
                [
                  'Node signatures',
                  formatVerifiedCountRow(
                    bundle.checks.node_signatures,
                    bundle.signatures_verified,
                    bundle.signatures_total,
                    'verified',
                  ),
                ],
                [
                  'Merkle proofs',
                  formatVerifiedCountRow(
                    bundle.checks.merkle_proofs,
                    bundle.merkle_proofs_verified,
                    bundle.merkle_proofs_total,
                    'fraction',
                  ),
                ],
              ]}
            />
            <InfoCard
              title="Signer & Trust"
              rows={[
                [
                  'Signer fingerprint',
                  formatSignerFingerprintDisplay(bundle.signer_fingerprint, bundle.signer_key_id),
                ],
                ['Key source', formatSignerKeySource(bundle.signer_key_source)],
                ['Trust outcome', bundle.signer_trust_label],
                ...(bundle.trusted_key_fingerprint
                  ? [['Trusted key fingerprint', bundle.trusted_key_fingerprint] as [string, string]]
                  : []),
                ['Signer key ID', bundle.signer_key_id ?? 'Unavailable'],
              ]}
            />
          </div>
          <section className="ws-panel rounded-lg p-4 lg:col-span-2">
            <h3 className="mb-2 text-sm font-semibold text-[#DCEAF2]">
              Provenance Nodes ({bundle.nodes.length})
            </h3>
            {bundle.nodes.length > 0 ? (
              <ul className="max-h-64 space-y-1 overflow-auto font-mono-tech text-[11px] text-[#8194A5]">
                {bundle.nodes.map((n, i) => (
                  <li key={`${n.node_hash}-${i}`}>
                    {n.node_type} · {n.node_hash}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-[#8194A5]">
                Provenance nodes are hidden because verification did not complete on a valid signed
                bundle.
              </p>
            )}
          </section>
        </div>

        {bundle.failures.length ? (
          <section className="ws-panel rounded-lg p-4">
            <h3 className="mb-2 text-sm font-semibold text-[#E35D5B]">Verification Failures</h3>
            {bundle.failures.map((f, i) => (
              <p key={i} className="mb-1 break-all font-mono-tech text-xs text-[#DCEAF2]">
                {f.node_hash ?? 'archive'} · {f.reason}
              </p>
            ))}
          </section>
        ) : null}
      </section>
    ) : null}
  </div>;
}

const ENGINE_LABELS: Record<LiveImageInspectionResult['engine_source'], string> = {
  browser_local: 'Browser (native)',
  local_python_fastapi: 'Python server',
  browser_pyodide_worker: 'Python in browser (Pyodide)',
};

function UploadedImageReview({ image, busy, onRunPython, runPythonLabel, feedback }: {
  image: LiveImageInspectionResult;
  busy: boolean;
  onRunPython: () => void;
  runPythonLabel: string;
  feedback: ReactNode;
}) {
  const { container, forensics } = image;
  const browserContainer = 'segments' in container ? container : null;
  const pythonContainer = 'jpeg_markers_found' in container ? container : null;
  const jpeg = image.format === 'JPEG';
  const overlaysAvailable = Boolean(image.ela_data_url && image.srm_data_url && (!forensics || forensics.spatial_tampering));
  const review = forensics ? reviewFlags(forensics) : [
    ...(jpeg && container.eoi_offset === null ? ['JPEG end-of-image marker was not found.'] : []),
    ...(browserContainer?.unaccounted_trailing_ranges.map(({ reason }) => reason) ?? []),
  ];
  if (image.exif_status === 'unreadable') review.push('EXIF metadata could not be read.');
  const credential = jpeg ? forensics?.c2pa : null;
  const engineLabel = ENGINE_LABELS[image.engine_source] ?? image.engine_source;
  const checked = [
    jpeg ? 'Image decoding and JPEG structure' : 'Image decoding and file format',
    image.blake3 ? 'SHA-256 and BLAKE3 file digests' : 'SHA-256 file digest',
    ...(image.exif_status === 'unreadable' ? [] : [
      image.exif_status === 'absent' ? 'EXIF metadata · none found' : 'EXIF metadata',
    ]),
    ...(overlaysAvailable
      ? [forensics ? 'Full Python ELA and SRM overlays' : 'Approximate ELA and gradient overlays']
      : []),
    ...(forensics
      ? [
          ...(forensics.patch_quality ? ['Patch sharpness and exposure quality'] : []),
          ...(forensics.perceptual_hashes ? ['Perceptual hashes (dHash / pHash)'] : []),
          ...(forensics.kinematics ? ['Telemetry kinematics'] : []),
        ]
      : ['Approximate Laplacian patch sharpness']),
  ];
  const unavailable = [
    ...(!jpeg ? ['JPEG marker and quantization checks for this format'] : []),
    ...(!image.blake3 ? ['BLAKE3 digest'] : []),
    ...(image.exif_status === 'unreadable' ? ['EXIF metadata'] : []),
    ...(!overlaysAvailable ? ['ELA or SRM overlays'] : []),
    ...(forensics
      ? [
          ...(!forensics.patch_quality ? ['Patch sharpness and exposure quality'] : []),
          ...(!forensics.perceptual_hashes ? ['Perceptual hashes (dHash / pHash)'] : []),
          ...(!forensics.kinematics ? ['Flight telemetry kinematics'] : []),
        ]
      : [
          'Thresholded spatial tampering and blur flags',
          'Exposure clipping, entropy, Tenengrad, and FFT sharpness',
          'Perceptual hashes (dHash / pHash)',
          'Flight telemetry kinematics',
        ]),
  ];

  return (
    <section aria-label="Uploaded image inspection" className="min-w-0 space-y-5">
      <div>
        <h2 className="font-display [overflow-wrap:anywhere] text-xl font-semibold">{image.filename}</h2>
        <p className="mt-1 text-sm text-[#A9B8C5]">
          {image.format} · {image.width} × {image.height} · Engine: {engineLabel}
        </p>
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,2.5fr)_minmax(16rem,1fr)]">
        <SplitCurtainViewer liveImage={image} />
        <ImageFindings review={review} checked={checked} unavailable={unavailable} credential={credential} />
      </div>
      <div>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <button type="button" aria-disabled={busy} onClick={() => { if (!busy) onRunPython(); }} className="min-h-10 rounded-md border border-[#13C8E8]/45 px-3 text-sm text-[#DCEAF2] hover:bg-[#13C8E8]/10 aria-disabled:opacity-50">
            {runPythonLabel}
          </button>
          <p className="text-xs text-[#A9B8C5]">Loads the Python runtime on demand and analyzes the file in this browser.</p>
        </div>
        {feedback}
      </div>
      <details className="space-y-4 border-y border-white/10 py-3">
        <summary className="w-fit cursor-pointer font-display text-base font-semibold">Metadata and check details</summary>
        <div className="grid gap-3 sm:grid-cols-2">
          <Info label="SHA-256" value={image.sha256} mono />
          <Info label="BLAKE3" value={image.blake3 ?? 'Unavailable from this engine'} mono />
          <Info label="Engine" value={engineLabel} />
          <Info label="EXIF / GPS" value={image.exif_status === 'present' ? JSON.stringify(image.exif) : image.exif_status === 'unreadable' ? 'Unreadable' : 'Absent'} />
          {overlaysAvailable && <>
            <Info label="Error level (ELA)" value={`${image.ela_label} · Max / median block error ${image.ela_block_max_to_median_ratio}`} />
            <Info label="Noise residual (SRM)" value={`Noise inconsistency ratio ${image.srm_noise_inconsistency_ratio}`} />
          </>}
          {(!forensics || forensics.patch_quality) && <Info label="Patch sharpness" value={`p90 ${image.patch_sharpness.p90} · p50 ${image.patch_sharpness.p50} · sharp fraction ${(image.patch_sharpness.sharp_fraction * 100).toFixed(1)}%`} />}
          {credential && <Info label="C2PA check" value={credential.detail} />}
        </div>
        {jpeg && (
          <div className="grid gap-4 md:grid-cols-2">
            <section className="min-w-0 rounded-lg border border-white/10 p-4">
              <h3 className="mb-2 text-sm font-semibold">JPEG structure</h3>
              <ul className="max-h-52 space-y-1 overflow-auto break-words font-mono-tech text-xs text-[#A9B8C5]">
                {browserContainer?.segments.map((segment, index) => <li key={index}>{segment.marker} {segment.name} · offset {segment.offset} · {segment.length} bytes</li>)}
                {pythonContainer?.jpeg_markers_found.map((marker, index) => <li key={index}>{marker}</li>)}
              </ul>
              {browserContainer?.accounted_trailing_ranges.map(({ start, end, reason }, index) =>
                <p key={index} className="mt-2 text-xs text-[#A9B8C5]">{reason} ({start}–{end})</p>,
              )}
              {browserContainer?.unaccounted_trailing_ranges.map(({ start, end, reason }, index) =>
                <p key={index} className="mt-2 text-xs text-[#E6A74B]">{reason} ({start}–{end})</p>,
              )}
            </section>
            <section className="min-w-0 rounded-lg border border-white/10 p-4">
              <h3 className="mb-2 text-sm font-semibold">JPEG quantization tables</h3>
              {container.dqt_tables.length === 0 && <p className="text-xs text-[#A9B8C5]">No tables available.</p>}
              <ul className="space-y-1 break-words text-xs text-[#A9B8C5]">
                {browserContainer?.dqt_tables.map(({ table_id, nearest_match }, index) => (
                  <li key={index}>Table {table_id}{nearest_match
                    ? ` · ${nearest_match.nearest_table} · distance ${nearest_match.distance} · estimated Q${nearest_match.estimated_quality} · ${nearest_match.exact_match ? 'exact reference match' : 'nearest reference only'}`
                    : ' · no reference comparison'}</li>
                ))}
                {pythonContainer?.dqt_tables.map((table, index) => <li key={index}>Table {table.table_id} · estimated Q{table.estimated_quality} · max distance {table.max_abs_diff_from_standard}</li>)}
              </ul>
            </section>
          </div>
        )}
        {forensics && forensics.flags.length > 0 && (
          <ul aria-label="All forensic flags" className="list-disc space-y-1 pl-4 text-sm text-[#A9B8C5] [overflow-wrap:anywhere]">
            {forensics.flags.map((flag, index) => <li key={index}>{flag.severity} · {flag.code} · {flag.message}</li>)}
          </ul>
        )}
        <Limitations items={image.limitations.length ? image.limitations : LIMITS} />
      </details>
    </section>
  );
}

function trustStatusBadgeClass(status: SignerTrustStatus): string {
  switch (status) {
    case 'trusted_key_matched':
      return 'border-[#18C29C]/40 bg-[#18C29C]/10 text-[#18C29C]';
    case 'signer_identity_unconfirmed':
      return 'border-[#E6A74B]/40 bg-[#E6A74B]/10 text-[#E6A74B]';
    case 'trusted_key_mismatch':
    case 'signature_failed':
    case 'key_invalid':
      return 'border-[#E35D5B]/40 bg-[#E35D5B]/10 text-[#E35D5B]';
    case 'not_checked':
    case 'unavailable':
      return 'border-white/15 bg-white/5 text-[#A9B8C5]';
  }
}

function Info({label,value,mono=false}:{label:string;value:string;mono?:boolean}){return <div><div className="text-[10px] font-semibold uppercase tracking-wider text-[#8194A5]">{label}</div><div className={`mt-0.5 break-all text-xs text-[#DCEAF2] ${mono?'font-mono-tech':''}`}>{value}</div></div>}
function TensorList({title,values}:{title:string;values:Array<{name:string;dtype:number;shape:Array<number|string>}>}){return <section className="rounded border border-white/10 bg-[#0A1119] p-3"><h3 className="mb-1 text-xs font-semibold text-[#8194A5]">{title}</h3>{values.map((v,i)=><p key={`${v.name}-${i}`} className="break-all font-mono-tech text-[11px] text-[#DCEAF2]">{v.name} · dtype {v.dtype} · [{v.shape.join(', ')}]</p>)}</section>}
function InfoCard({title,rows}:{title:string;rows:Array<[string,string]>}){return <section className="ws-panel space-y-3 rounded-lg p-4"><h3 className="text-sm font-semibold text-[#DCEAF2]">{title}</h3>{rows.map(([k,v])=><Info key={k} label={k} value={v}/>)}</section>}
function Limitations({items}:{items:string[]}){return <section className="rounded-lg border border-[#E6A74B]/25 bg-[#E6A74B]/5 p-4"><h3 className="mb-2 text-sm font-semibold text-[#E6A74B]">What This Check Does NOT Prove</h3><ul className="list-disc space-y-1 pl-5 text-xs text-[#DCEAF2]">{items.map((item,i)=><li key={i}>{item}</li>)}</ul></section>}
