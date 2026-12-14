import {UploadedImageReview} from '../UploadedImageReview';
import {Info,Limitations} from '../InspectionFields';
import { useEffect, useState, useRef } from 'react';
import { ShieldCheck, UploadCloud } from 'lucide-react';
import { formatKeyIdFingerprint } from '../../lib/cryptoVerify';
import {
  formatCheckStatus,
  formatSignerFingerprintDisplay,
  formatSignerKeySource,
  formatVerifiedCountRow,
  formatZipSafetyBadge,
} from '../../lib/verificationDisplay';
import { useLiveInspection, type UploadIntent } from '../../hooks/useLiveInspection';
import type { WorkbenchMode } from '../../lib/dataClient';
import type { SignerTrustStatus } from '../../types/aerialproof';

export type { UploadIntent };

export function LiveInspectTab({
  mode,
  apiBaseUrl,
  intent,
}: {
  mode: WorkbenchMode;
  apiBaseUrl: string | null;
  intent?: UploadIntent;
}) {
  const {
    engine,
    remoteActive,
    remoteUrl,
    localPythonAvailable,
    targetApiUrl,
    selectedFile, stage, completion, cancel, remove,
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
    loadSampleBundle, loadSampleImage,
    runFullPython,
    runDeepModel,
    selectBaseline,
    selectTrustedPem,
    clearTrustedPem,
  } = useLiveInspection({ mode, apiBaseUrl, intent });

  const inputRef = useRef<HTMLInputElement | null>(null);
  const baselineRef = useRef<HTMLInputElement | null>(null);
  const trustedPemRef = useRef<HTMLInputElement | null>(null);

  const [dragging,setDragging]=useState(false);
  const [source,setSource]=useState<{file:File;url:string}|null>(null);
  useEffect(()=>{
    if(!selectedFile|| !URL.createObjectURL || !selectedFile.size || selectedFile.size>52428800) return;
    if(image ? image.engine_source!=='browser_local' : !busy || !/^image\/(jpeg|png|webp)$/.test(selectedFile.type))return;
    const url=URL.createObjectURL(selectedFile.slice(0,selectedFile.size,image?'image/'+image.format.toLowerCase():selectedFile.type));
    setSource({file:selectedFile,url});
    return ()=>{URL.revokeObjectURL(url);setSource(null)};
  },[image,selectedFile,busy]);
  useEffect(()=>{
    if(remoteActive || engine!=='browser' || intent==='bundle' || busy) return;
    const paste=(event:ClipboardEvent)=>{
      if (document.querySelector('dialog[open]')) return;
      const file=event.clipboardData?.files[0];
      if(file?.type.startsWith('image/')){event.preventDefault();inspectFile(file);}
    };
    window.addEventListener('paste',paste);
    return ()=>window.removeEventListener('paste',paste);
  },[remoteActive,engine,intent,busy,inspectFile]);

  const onDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    inspectFile(event.dataTransfer.files[0]);
  };

  const diff =
    deepIdentity && baselineIdentity
      ? {
          ast: deepIdentity.graph_ast_digest === baselineIdentity.graph_ast_digest,
          weights: deepIdentity.weights_merkle_or_digest === baselineIdentity.weights_merkle_or_digest,
        }
      : null;

  const inspectionFeedback = (
    <>
      {busy && <p className="mt-2 text-xs text-[#13C8E8]">{progress?.message || stage}</p>}
      {busy && <button className="file-action" onClick={cancel}>Cancel</button>}
      {busy && (
        <progress aria-label="Analysis progress" className="mt-1 h-2 w-full max-w-sm accent-[#13C8E8]" />
      )}
      {pyodideReady && <p className="mt-2 text-xs text-[#A9B8C5]">Pyodide runtime cached for this tab.</p>}
      {error && selectedFile && !image && !onnx && <button className="file-action" onClick={()=>inspectFile(selectedFile)}>Retry file</button>}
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
    {selectedFile&&<div className="file-bar">
      {source?.file===selectedFile&&(busy||image?.engine_source==='browser_local')&&<img width="48" height="36" src={source.url} alt=""/>}
      <span>{!image&&selectedFile.name+' · '}{selectedFile.size.toLocaleString()} bytes {completion&&' · '+completion.elapsedMs+' ms'}</span>
      <button onClick={()=>inputRef.current?.click()}>Replace</button><button onClick={remove}>Remove</button>
    </div>}
    {image && selectedFile && (
      <UploadedImageReview key={selectedFile.name} sourceUrl={image.engine_source==='browser_local'&&source?.file===selectedFile?source.url:undefined} bytes={selectedFile.size} completion={error?null:completion} image={image} busy={busy} onRunPython={() => void runFullPython()}
        runPythonLabel={retryPyodide === 'image' && selectedFile ? `Retry Pyodide for ${selectedFile.name}` : 'Run Full Engine (Pyodide)'}
        feedback={inspectionFeedback} />
    )}
    <section data-drop={image?'compact':dragging?'active':'ready'} onDragLeave={()=>setDragging(false)} onDragOver={e=>{e.preventDefault();setDragging(true)}} onDrop={onDrop} className={image
      ? 'flex flex-wrap items-center gap-3 rounded-lg border border-white/10 px-4 py-3'
      : 'ws-panel rounded-lg border border-dashed border-[rgba(19,200,232,0.42)] bg-[#0A1119] p-6 text-center'}>
      {!image && (
        <>
          <UploadCloud className="mx-auto h-7 w-7 text-[#13C8E8]" aria-hidden="true" />
          <h2 className="mt-2 font-display text-lg font-semibold text-[#DCEAF2]">
            {intent === 'image' ? 'Drop an image here' : intent === 'bundle' ? 'Drop an .aproof bundle here' : 'Drop a file here'}
          </h2>
          <p className="mt-1 text-xs text-[#A9B8C5]">
            {intent === 'image' ? 'JPEG, PNG or WebP · up to 50 MiB'
              : intent === 'bundle' ? 'AerialProof bundle (.aproof) · up to 50 MiB'
              : 'JPEG, PNG, WebP or .aproof · up to 50 MiB. ONNX · up to 100 MiB.'}
          </p>
        </>
      )}
      {!image&&intent!=='bundle'&&!remoteActive&&engine==='browser'&&<p className="mt-2 text-sm text-[#a7bdb6]">Paste an image with ⌘V or Ctrl+V · Minimum 8 × 8 px</p>}
      <div className={`flex flex-wrap gap-2 ${image ? '' : 'mt-4 justify-center'}`}>
        <button type="button" onClick={() => inputRef.current?.click()} className="min-h-10 rounded-md bg-[#13C8E8] px-4 text-sm font-semibold text-[#07151A] hover:bg-[#70E1F3]">
          {image ? 'Choose another file' : intent === 'image' ? 'Choose image' : intent === 'bundle' ? 'Choose bundle' : 'Choose file'}
        </button>
        {!image && !busy && intent!=='bundle' && !remoteActive && engine==='browser' && <button className="file-action" onClick={()=>void loadSampleImage()}>Inspect Ontario sample</button>}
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
                  selectTrustedPem(e.currentTarget.files?.[0]);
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
      <input ref={inputRef} type="file" accept={intent==='image'?'image/jpeg,image/png,image/webp':intent==='bundle'?'.aproof,application/zip':'.jpg,.jpeg,.png,.webp,.aproof,.onnx,image/jpeg,image/png,image/webp,application/zip,application/octet-stream'} className="visually-hidden" tabIndex={-1} aria-label="Choose image, aproof bundle, or ONNX model" onChange={e=>{inspectFile(e.currentTarget.files?.[0]);e.currentTarget.value='';}}/>
      {!image && inspectionFeedback}
    </section>
    <details className="space-y-3 border-b border-white/10 pb-4">
      <summary className="w-fit cursor-pointer text-sm font-semibold text-[#DCEAF2]">Analysis engine</summary>
      <div className="flex flex-wrap gap-2">
        <button type="button" aria-pressed={!remoteActive&&engine==='browser'} onClick={()=>selectEngine('browser')} className="rounded border border-[#13C8E8]/45 px-3 py-2 text-xs text-[#DCEAF2]">Browser</button>
        {localPythonAvailable?<button type="button" aria-pressed={!remoteActive&&engine==='python'} onClick={()=>selectEngine('python')} className="rounded border border-white/15 px-3 py-2 text-xs text-[#DCEAF2]">Local Python</button>:null}
        <button type="button" aria-pressed={remoteActive} onClick={toggleRemote} className="rounded border border-[#E6A74B]/45 px-3 py-2 text-xs text-[#DCEAF2]">{remoteActive?'Disable Remote Engine':'Use Remote Engine'}</button>
      </div>
      {localPythonAvailable&&engine==='python'&&!remoteActive?<p className="text-xs text-[#8194A5]">Selected files are sent only to the local FastAPI server. Uploads are processed in memory or a temporary directory and are not stored as mission records.</p>:null}
      {remoteActive?<label className="block text-xs text-[#E6A74B]">Remote FastAPI / Hugging Face Space URL<input aria-label="Remote engine URL" type="url" value={remoteUrl} onChange={e=>setRemoteUrl(e.target.value)} placeholder="https://your-space.hf.space" className="mt-1 w-full rounded border border-[#E6A74B]/40 bg-[#0A1119] px-3 py-2 text-sm text-[#DCEAF2]"/></label>:null}
    </details>
    {onnx?<section className="ws-panel space-y-4 rounded-lg p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-display text-sm font-semibold text-[#DCEAF2]">ONNX Structural Audit</h2><span className="rounded border border-[#18C29C]/40 bg-[#18C29C]/10 px-2 py-1 text-xs text-[#18C29C]">EXTERNAL DATA {onnx.external_data_status}</span></div><div className="grid gap-3 md:grid-cols-2"><Info label="File" value={selectedFile?.name ?? 'Unavailable'}/><Info label="Engine" value="Browser (native structural audit)"/><Info label="SHA-256" value={onnx.sha256} mono/><Info label="BLAKE3" value={onnx.blake3} mono/><Info label="IR Version" value={String(onnx.ir_version??'unknown')}/><Info label="Opset Imports" value={JSON.stringify(onnx.opset_imports)}/></div><div><h3 className="mb-2 text-xs font-semibold text-[#8194A5]">Operator Histogram</h3><div className="flex flex-wrap gap-2">{Object.entries(onnx.op_histogram).map(([op,n])=><span key={op} className="rounded border border-[#13C8E8]/25 bg-[#13C8E8]/5 px-2 py-1 font-mono-tech text-xs text-[#DCEAF2]">{op} × {n}</span>)}</div></div><div className="grid gap-3 md:grid-cols-2"><TensorList title="Inputs" values={onnx.inputs}/><TensorList title="Outputs" values={onnx.outputs}/><TensorList title="Initializers" values={onnx.initializers}/></div><p className="text-xs text-[#8194A5]">WASM canary (ONNX Runtime Web): {onnx.inference.status==='RAN'?`ran in ${onnx.inference.latency_ms} ms; repeat max Δ ${onnx.inference.self_consistency_max_abs_diff}; ${onnx.inference.perturbations.map(p=>`${p.name} Δ ${p.max_abs_diff}`).join(' · ')}`:onnx.inference.reason}</p><div className="flex flex-wrap items-center gap-2"><button type="button" aria-disabled={busy} onClick={() => { if (!busy) void runDeepModel(); }} className="rounded border border-[#18C29C]/50 bg-[#18C29C]/10 px-3 py-2 text-xs font-semibold text-[#18C29C] aria-disabled:opacity-50">{retryPyodide === 'model' && selectedFile ? `Retry Pyodide for ${selectedFile.name}` : 'Deep AST + Weight Merkle (Pyodide)'}</button><button type="button" onClick={()=>baselineRef.current?.click()} className="rounded border border-white/10 px-3 py-2 text-xs text-[#DCEAF2]">{baselineFile?`Baseline: ${baselineFile.name}`:'Choose Baseline .onnx'}</button><input ref={baselineRef} type="file" accept=".onnx,application/octet-stream" className="visually-hidden" tabIndex={-1} aria-label="Choose baseline ONNX model" onChange={e=>selectBaseline(e.currentTarget.files?.[0])}/></div>{deepIdentity?<div className="space-y-2 rounded border border-[#13C8E8]/20 bg-[#0A1119] p-3"><p className="text-xs font-semibold text-[#13C8E8]">Deep Pyodide identity</p><Info label="Graph AST digest" value={deepIdentity.graph_ast_digest} mono/><Info label="Weight Merkle root" value={deepIdentity.weights_merkle_or_digest} mono/>{diff?<p className="text-xs text-[#DCEAF2]">Baseline diff · graph {diff.ast?'MATCH':'CHANGED'} · weights {diff.weights?'MATCH':'CHANGED'}</p>:baselineFile?<p className="text-xs text-[#8194A5]">Run deep analysis to compare the selected baseline.</p>:null}</div>:null}<Limitations items={['Model identity matches structure and weights only; it does NOT prove absence of backdoors or harmful behavior.','WASM inference is a limited canary diagnostic and does not establish operational safety.','External tensor data and custom operator libraries are not loaded.']}/></section>:null}
    {deepIdentity && !onnx && (
      <section className="ws-panel space-y-3 rounded-lg p-4">
        <h2 className="text-sm font-semibold text-[#DCEAF2]">Model Identity</h2>
        <Info label="Engine" value={remoteActive ? 'Remote Python server' : 'Local Python server'} />
        <Info label="File" value={selectedFile?.name ?? 'Unavailable'} />
        <Info label="SHA-256" value={deepIdentity.file_sha256} mono />
        <Info label="BLAKE3" value={deepIdentity.file_blake3} mono />
        <Info label="Graph AST" value={deepIdentity.graph_ast_digest} mono />
        <Info label="Weights digest" value={deepIdentity.weights_merkle_or_digest} mono />
      </section>
    )}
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
                ['External signer policy', bundle.checks.signer_trust_policy
                  ? formatCheckStatus(bundle.checks.signer_trust_policy)
                  : 'Not applied. Use the offline CLI.'],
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

function trustStatusBadgeClass(status: SignerTrustStatus): string {
  switch (status) {
    case 'trusted_key_matched':
    case 'policy_accepted':
      return 'border-[#18C29C]/40 bg-[#18C29C]/10 text-[#18C29C]';
    case 'signer_identity_unconfirmed':
      return 'border-[#E6A74B]/40 bg-[#E6A74B]/10 text-[#E6A74B]';
    case 'trusted_key_mismatch':
    case 'signature_failed':
    case 'key_invalid':
    case 'policy_not_allowlisted':
    case 'policy_key_revoked':
    case 'policy_invalid':
      return 'border-[#E35D5B]/40 bg-[#E35D5B]/10 text-[#E35D5B]';
    case 'not_checked':
    case 'unavailable':
      return 'border-white/15 bg-white/5 text-[#A9B8C5]';
  }
}

function TensorList({title,values}:{title:string;values:Array<{name:string;dtype:number;shape:Array<number|string>}>}){return <section className="rounded border border-white/10 bg-[#0A1119] p-3"><h3 className="mb-1 text-xs font-semibold text-[#8194A5]">{title}</h3>{values.map((v,i)=><p key={`${v.name}-${i}`} className="break-all font-mono-tech text-[11px] text-[#DCEAF2]">{v.name} · dtype {v.dtype} · [{v.shape.join(', ')}]</p>)}</section>}
function InfoCard({title,rows}:{title:string;rows:Array<[string,string]>}){return <section className="ws-panel space-y-3 rounded-lg p-4"><h3 className="text-sm font-semibold text-[#DCEAF2]">{title}</h3>{rows.map(([k,v])=><Info key={k} label={k} value={v}/>)}</section>}
