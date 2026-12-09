import { useRef, useState } from 'react';
import { ShieldCheck, UploadCloud } from 'lucide-react';
import { blake3 } from 'hash-wasm';
import { SplitCurtainViewer, type ForensicOverlayKind } from '../SplitCurtainViewer';
import { inspectImageInBrowser, type LiveImageInspectionResult } from '../../lib/browserForensics';
import { verifyUploadedBundle, type BundleUploadVerificationResult } from '../../lib/bundleUpload';
import { inspectOnnxModel, type OnnxBrowserInspection } from '../../lib/onnxBrowser';
import { getPyodideClient, type PyodideProgress } from '../../lib/pyodideClient';
import type { WorkbenchMode } from '../../lib/dataClient';

export type UploadIntent = 'image' | 'bundle';

type EngineChoice = 'browser' | 'python';
interface DeepIdentity { file_sha256:string; file_blake3:string; graph_ast_digest:string; weights_merkle_or_digest:string; op_histogram:Record<string,number>; inputs:Array<{name:string;elem_type:number;shape:Array<number|string>}>; outputs:Array<{name:string;elem_type:number;shape:Array<number|string>}> }
const LIMITS = ['Browser image inspection is an empirical diagnostic and does not establish capture authenticity.','No hardware root-of-trust or camera attestation is checked.','Patch-sensitivity or spectral checks do not prove a model benign or backdoor-free.'];
const DEFAULT_REMOTE_URL = import.meta.env.VITE_REMOTE_API_URL as string | undefined;
const WASM_PROGRESS:PyodideProgress={stage:'loading_runtime',percent:0,message:''};

export function LiveInspectTab({ mode, apiBaseUrl, intent }: { mode: WorkbenchMode; apiBaseUrl: string | null; intent?: UploadIntent }) {
  const [engine,setEngine]=useState<EngineChoice>('browser');
  const [remoteActive,setRemoteActive]=useState(false);
  const [remoteUrl,setRemoteUrl]=useState(DEFAULT_REMOTE_URL??'');
  const [image,setImage]=useState<LiveImageInspectionResult|null>(null);
  const [bundle,setBundle]=useState<BundleUploadVerificationResult|null>(null);
  const [onnx,setOnnx]=useState<OnnxBrowserInspection|null>(null);
  const [deepIdentity,setDeepIdentity]=useState<DeepIdentity|null>(null);
  const [baselineFile,setBaselineFile]=useState<File|null>(null);
  const [baselineIdentity,setBaselineIdentity]=useState<DeepIdentity|null>(null);
  const [overlay,setOverlay]=useState<ForensicOverlayKind>('ela');
  const [busy,setBusy]=useState(false);const [error,setError]=useState<string|null>(null);
  const [progress,setProgress]=useState<PyodideProgress|null>(null);const [pyodideReady,setPyodideReady]=useState(false);
  const inputRef=useRef<HTMLInputElement|null>(null);const baselineRef=useRef<HTMLInputElement|null>(null);
  const localPythonAvailable=mode==='LIVE ENGINE'&&Boolean(apiBaseUrl);

  const remoteRequest=async(endpoint:string,file:File)=>{
    const base=remoteUrl.trim().replace(/\/$/,'');if(!base)throw new Error('Enter a remote engine URL before enabling Remote Engine.');
    const form=new FormData();form.append('file',file);const response=await fetch(`${base}${endpoint}`,{method:'POST',body:form});
    const body=await response.json();if(!response.ok)throw new Error(body.detail?.reason??body.detail??`Remote upload failed (${response.status}).`);return body;
  };
  const resetResults=()=>{setImage(null);setBundle(null);setOnnx(null);setDeepIdentity(null);setBaselineIdentity(null);setError(null);setProgress(null);};
  const selectFile=async(file:File)=>{
    resetResults();setBusy(true);
    try{
      const name=file.name.toLowerCase();
      if(name.endsWith('.onnx')){
        if(remoteActive){const body=await remoteRequest('/api/model-audit/upload',file);setDeepIdentity(body.identity as DeepIdentity);return;}
        if(engine==='python'&&apiBaseUrl){const form=new FormData();form.append('file',file);const response=await fetch(`${apiBaseUrl}/api/model-audit/upload`,{method:'POST',body:form});const body=await response.json();if(!response.ok)throw new Error(body.detail?.reason??body.detail??`Upload failed (${response.status}).`);setDeepIdentity(body.identity as DeepIdentity);return;}
        const result=await inspectOnnxModel(file);if(!result.ok)throw new Error(`${result.code}: ${result.reason}`);setOnnx(result.result);return;
      }
      if(name.endsWith('.aproof')){
        if(remoteActive){const body=await remoteRequest('/api/bundles/verify-upload',file);const r=body.report;setBundle({anchor_status:r.anchor_status,status:r.status==='VERIFIED'?'VERIFIED':r.status==='INVALID'?'REJECTED_UNSAFE_ARCHIVE':'TAMPERED',verified:r.verified,zip_safety_checks_passed:r.status!=='INVALID',bundle_signature_valid:r.bundle_signature_valid,signatures_verified:r.node_count-r.failed_node_hashes.length,hashes_verified:r.node_count-r.failed_node_hashes.length,merkle_proofs_verified:r.merkle_proofs_valid?r.node_count:0,merkle_proofs_total:r.node_count,nodes:body.nodes??[],failures:r.failures??[],reasons:(r.failures??[]).map((f:{reason:string})=>f.reason),bundle_id:r.bundle_id});return;}
        if(engine==='python'&&apiBaseUrl){const form=new FormData();form.append('file',file);const response=await fetch(`${apiBaseUrl}/api/bundles/verify-upload`,{method:'POST',body:form});const body=await response.json();if(!response.ok)throw new Error(body.detail?.reason??body.detail??`Upload failed (${response.status}).`);const r=body.report;setBundle({anchor_status:r.anchor_status,status:r.status==='VERIFIED'?'VERIFIED':r.status==='INVALID'?'REJECTED_UNSAFE_ARCHIVE':'TAMPERED',verified:r.verified,zip_safety_checks_passed:r.status!=='INVALID',bundle_signature_valid:r.bundle_signature_valid,signatures_verified:r.node_count-r.failed_node_hashes.length,hashes_verified:r.node_count-r.failed_node_hashes.length,merkle_proofs_verified:r.merkle_proofs_valid?r.node_count:0,merkle_proofs_total:r.node_count,nodes:body.nodes??[],failures:r.failures??[],reasons:(r.failures??[]).map((f:{reason:string})=>f.reason),bundle_id:r.bundle_id});return;}
        setBundle(await verifyUploadedBundle(file));return;
      }
      if(remoteActive){const body=await remoteRequest('/api/forensics/upload',file);setImage(body as LiveImageInspectionResult);return;}
      if(engine==='python'&&apiBaseUrl){const form=new FormData();form.append('file',file);const response=await fetch(`${apiBaseUrl}/api/forensics/upload`,{method:'POST',body:form});const body=await response.json();if(!response.ok)throw new Error(body.detail?.reason??body.detail??`Upload failed (${response.status}).`);setImage(body as LiveImageInspectionResult);return;}
      setImage(await inspectImageInBrowser(file));
    }catch(err){setError(err instanceof Error?err.message:'Inspection failed.');}finally{setBusy(false);}
  };
  const loadSampleBundle=async()=>{try{const response=await fetch('./demo/demo_mission.aproof');if(!response.ok)throw new Error(`Could not load sample bundle (${response.status}).`);await selectFile(new File([await response.blob()],'demo_mission.aproof',{type:'application/zip'}));}catch(err){setError(err instanceof Error?err.message:'Sample bundle load failed.');}};
  const runFullPython=async()=>{if(!imageFileRef.current)return;setBusy(true);setError(null);setProgress(WASM_PROGRESS);try{const file=imageFileRef.current;const raw=new Uint8Array(await file.arrayBuffer());const digest=await blake3(raw);const result=await getPyodideClient().runImageForensics(raw.slice().buffer as ArrayBuffer,digest,p=>{setProgress(p);if(p.stage==='ready')setPyodideReady(true);});setImage(result as LiveImageInspectionResult);}catch(err){setError(err instanceof Error?err.message:'Pyodide image analysis failed.');}finally{setBusy(false);}};
  const runDeepModel=async()=>{if(!modelFileRef.current)return;setBusy(true);setError(null);setProgress(WASM_PROGRESS);try{const inspect=async(file:File)=>{const raw=new Uint8Array(await file.arrayBuffer());const digest=await blake3(raw);return await getPyodideClient().inspectOnnxModel(raw.slice().buffer as ArrayBuffer,digest,p=>{setProgress(p);if(p.stage==='ready')setPyodideReady(true);}) as DeepIdentity;};const main=await inspect(modelFileRef.current);setDeepIdentity(main);if(baselineFile){const base=await inspect(baselineFile);setBaselineIdentity(base);}}catch(err){setError(err instanceof Error?err.message:'Pyodide model identity failed.');}finally{setBusy(false);}};
  const imageFileRef=useRef<File|null>(null);const modelFileRef=useRef<File|null>(null);
  const onFile=(file?:File)=>{if(!file)return;if(file.name.toLowerCase().endsWith('.onnx'))modelFileRef.current=file;else if(!file.name.toLowerCase().endsWith('.aproof'))imageFileRef.current=file;void selectFile(file);};
  const onDrop=(e:React.DragEvent<HTMLDivElement>)=>{e.preventDefault();onFile(e.dataTransfer.files[0]);};
  const setBaseline=(file?:File)=>{if(file?.name.toLowerCase().endsWith('.onnx')){setBaselineFile(file);setBaselineIdentity(null);}};
  const segments=(image?.container as unknown as {segments?:Array<{marker:string;name:string;offset:number;length:number}>;jpeg_markers_found?:string[]}|undefined);
  const dqt=(image?.container as unknown as {dqt_tables?:Array<{nearest_table?:string|null;distance?:number;estimated_quality?:number;exact_match?:boolean}>}|undefined)?.dqt_tables??[];
  const ranges=(image?.container as unknown as {accounted_trailing_ranges?:Array<{start:number;end:number;reason:string}>}|undefined)?.accounted_trailing_ranges??[];
  const unexplained=(image?.container as unknown as {unaccounted_trailing_ranges?:Array<{start:number;end:number;reason:string}>}|undefined)?.unaccounted_trailing_ranges??[];
  const diff=deepIdentity&&baselineIdentity?{ast:deepIdentity.graph_ast_digest===baselineIdentity.graph_ast_digest,weights:deepIdentity.weights_merkle_or_digest===baselineIdentity.weights_merkle_or_digest}:null;

  return <div className="space-y-5">
    {remoteActive ? (
      <section role="alert" className="rounded-md border border-[#E6A74B]/50 bg-[#E6A74B]/10 px-4 py-3 text-sm text-[#E6A74B]">
        Remote engine active. Your file will be uploaded to <span className="break-all">{remoteUrl.trim() || 'the configured remote URL'}</span> for analysis. Switch to Browser to keep files on this device.
      </section>
    ) : (
      <p className="flex items-center gap-2 text-sm text-[#A9B8C5]">
        <ShieldCheck className="h-4 w-4 shrink-0 text-[#13C8E8]" aria-hidden="true" />
        {engine === 'python' ? 'Files are processed by the local Python engine.' : 'Browser analysis keeps files on this device.'}
      </p>
    )}
    <section onDragOver={e=>e.preventDefault()} onDrop={onDrop} className="ws-panel rounded-lg border border-dashed border-[rgba(19,200,232,0.42)] bg-[#0A1119] p-6 text-center">
      <UploadCloud className="mx-auto h-7 w-7 text-[#13C8E8]" aria-hidden="true" />
      <h2 className="mt-2 font-display text-lg font-semibold text-[#DCEAF2]">
        {intent === 'image' ? 'Drop an image here' : intent === 'bundle' ? 'Drop an .aproof bundle here' : 'Drop a file here'}
      </h2>
      <p className="mt-1 text-xs text-[#A9B8C5]">
        {intent === 'image' ? 'JPEG, PNG or WebP · up to 50 MB'
          : intent === 'bundle' ? 'AerialProof bundle (.aproof) · up to 50 MB'
          : 'JPEG, PNG, WebP or .aproof · up to 50 MB. ONNX · up to 100 MB.'}
      </p>
      <div className="mt-4 flex flex-wrap justify-center gap-2">
        <button type="button" onClick={() => inputRef.current?.click()} className="min-h-10 rounded-md bg-[#13C8E8] px-4 text-sm font-semibold text-[#07151A] hover:bg-[#70E1F3]">
          {intent === 'image' ? 'Choose image' : intent === 'bundle' ? 'Choose bundle' : 'Choose file'}
        </button>
        {intent !== 'image' && (
          <button type="button" disabled={busy} onClick={() => void loadSampleBundle()} className="min-h-10 rounded-md px-3 text-sm text-[#A9B8C5] underline underline-offset-4 hover:text-[#13C8E8] disabled:opacity-50">
            Load sample bundle
          </button>
        )}
      </div>
      <input ref={inputRef} type="file" accept=".jpg,.jpeg,.png,.webp,.aproof,.onnx,image/jpeg,image/png,image/webp,application/zip,application/octet-stream" className="visually-hidden" aria-label="Choose image, aproof bundle, or ONNX model" onChange={e=>{onFile(e.currentTarget.files?.[0]);e.currentTarget.value='';}}/>
      {busy?<p role="status" className="mt-3 text-xs text-[#13C8E8]">{progress?.message||'Inspecting locally…'}</p>:null}
      {progress&&busy?<div className="mx-auto mt-2 max-w-xl"><div className="h-2 overflow-hidden rounded bg-[#0E1722]"><div className="h-full bg-[#13C8E8] transition-all" style={{width:`${progress.percent}%`}}/></div><p className="mt-1 text-left font-mono-tech text-[10px] uppercase text-[#8194A5]">{progress.stage.replaceAll('_',' ')} · {progress.percent}%</p></div>:null}
      {pyodideReady?<p className="mt-2 text-xs text-[#18C29C]">Pyodide runtime cached · repeated runs reuse the loaded packages.</p>:null}
      {error?<p role="alert" className="mt-3 text-xs text-[#E35D5B]">{error}</p>:null}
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
    {image?<section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><p className="text-xs font-semibold text-[#DCEAF2]">Full Python WASM analysis runs in a local worker when requested.</p><p className="mt-1 text-[11px] text-[#8194A5]">Files never leave this device. Pyodide loads on the first click and remains cached for this tab.</p></div><button type="button" disabled={busy} onClick={()=>void runFullPython()} className="rounded border border-[#18C29C]/50 bg-[#18C29C]/10 px-3 py-2 text-xs font-semibold text-[#18C29C] disabled:opacity-50">Run Full Engine (Pyodide)</button></div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(340px,1fr)]"><div className="space-y-2"><div className="flex gap-2"><button onClick={()=>setOverlay('ela')} className="rounded border border-white/10 px-3 py-1.5 text-xs text-[#DCEAF2]">ELA</button><button onClick={()=>setOverlay('srm')} className="rounded border border-white/10 px-3 py-1.5 text-xs text-[#DCEAF2]">SRM Residual</button></div><SplitCurtainViewer liveImage={image} overlayKind={overlay}/></div>
        <section className="ws-panel space-y-3 rounded-lg p-4"><h2 className="font-display text-sm font-semibold text-[#DCEAF2]">Live Image Summary</h2><Info label="SHA-256" value={image.sha256} mono/><Info label="BLAKE3" value={image.blake3??'Unavailable from remote engine'} mono/><Info label="Source" value={image.engine_source}/><Info label="Image" value={`${image.format} · ${image.width} × ${image.height}`}/><Info label="ELA" value={image.ela_label}/><Info label="Patch Sharpness" value={`p90 ${image.patch_sharpness.p90} · p50 ${image.patch_sharpness.p50} · sharp fraction ${(image.patch_sharpness.sharp_fraction*100).toFixed(1)}%`}/><Info label="ELA Block Max / Median" value={String(image.ela_block_max_to_median_ratio)}/><Info label="SRM Noise Inconsistency" value={String(image.srm_noise_inconsistency_ratio)}/><Info label="EXIF / GPS" value={image.exif_status==='absent'?'Absent (INFO)':JSON.stringify(image.exif)}/></section></div>
      <div className="grid gap-4 lg:grid-cols-2"><section className="ws-panel rounded-lg p-4"><h3 className="mb-2 text-sm font-semibold text-[#DCEAF2]">Container Segment Map</h3><ul className="max-h-56 space-y-1 overflow-auto font-mono-tech text-[11px] text-[#8194A5]">{segments?.segments?.map((s,i)=><li key={`${s.offset}-${i}`}>{s.marker} {s.name} · offset {s.offset} · {s.length} bytes</li>)}{segments?.jpeg_markers_found?.map((s,i)=><li key={`${s}-${i}`}>{s}</li>)}</ul>{ranges.map((r,i)=><p key={i} className="mt-2 text-xs text-[#13C8E8]">INFO · {r.reason} ({r.start}–{r.end})</p>)}{unexplained.map((r,i)=><p key={i} className="mt-2 text-xs text-[#E35D5B]">FLAG · {r.reason} ({r.start}–{r.end})</p>)}</section><section className="ws-panel rounded-lg p-4"><h3 className="mb-2 text-sm font-semibold text-[#DCEAF2]">Nearest Known DQT Table</h3>{dqt.map((t,i)=><p key={i} className="mb-1 text-xs text-[#8194A5]">{t.nearest_table??'Unknown'} · distance {t.distance??'—'} · estimated Q{t.estimated_quality??'—'} · {t.exact_match?'exact match':'INFO · nearest reference only'}</p>)}</section></div>
      <Limitations items={image.limitations.length?image.limitations:LIMITS}/>
    </section>:null}
    {onnx?<section className="ws-panel space-y-4 rounded-lg p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-display text-sm font-semibold text-[#DCEAF2]">ONNX Structural Audit</h2><span className="rounded border border-[#18C29C]/40 bg-[#18C29C]/10 px-2 py-1 text-xs text-[#18C29C]">EXTERNAL DATA {onnx.external_data_status}</span></div><div className="grid gap-3 md:grid-cols-2"><Info label="SHA-256" value={onnx.sha256} mono/><Info label="BLAKE3" value={onnx.blake3} mono/><Info label="IR Version" value={String(onnx.ir_version??'unknown')}/><Info label="Opset Imports" value={JSON.stringify(onnx.opset_imports)}/></div><div><h3 className="mb-2 text-xs font-semibold text-[#8194A5]">Operator Histogram</h3><div className="flex flex-wrap gap-2">{Object.entries(onnx.op_histogram).map(([op,n])=><span key={op} className="rounded border border-[#13C8E8]/25 bg-[#13C8E8]/5 px-2 py-1 font-mono-tech text-xs text-[#DCEAF2]">{op} × {n}</span>)}</div></div><div className="grid gap-3 md:grid-cols-2"><TensorList title="Inputs" values={onnx.inputs}/><TensorList title="Outputs" values={onnx.outputs}/><TensorList title="Initializers" values={onnx.initializers}/></div><p className="text-xs text-[#8194A5]">WASM canary: {onnx.inference.status==='RAN'?`ran in ${onnx.inference.latency_ms} ms; repeat max Δ ${onnx.inference.self_consistency_max_abs_diff}; ${onnx.inference.perturbations.map(p=>`${p.name} Δ ${p.max_abs_diff}`).join(' · ')}`:onnx.inference.reason}</p><div className="flex flex-wrap items-center gap-2"><button type="button" disabled={busy} onClick={()=>void runDeepModel()} className="rounded border border-[#18C29C]/50 bg-[#18C29C]/10 px-3 py-2 text-xs font-semibold text-[#18C29C] disabled:opacity-50">Deep AST + Weight Merkle (Pyodide)</button><button type="button" onClick={()=>baselineRef.current?.click()} className="rounded border border-white/10 px-3 py-2 text-xs text-[#DCEAF2]">{baselineFile?`Baseline: ${baselineFile.name}`:'Choose Baseline .onnx'}</button><input ref={baselineRef} type="file" accept=".onnx,application/octet-stream" className="visually-hidden" aria-label="Choose baseline ONNX model" onChange={e=>setBaseline(e.currentTarget.files?.[0])}/></div>{deepIdentity?<div className="space-y-2 rounded border border-[#13C8E8]/20 bg-[#0A1119] p-3"><p className="text-xs font-semibold text-[#13C8E8]">Deep Pyodide identity</p><Info label="Graph AST digest" value={deepIdentity.graph_ast_digest} mono/><Info label="Weight Merkle root" value={deepIdentity.weights_merkle_or_digest} mono/>{diff?<p className="text-xs text-[#DCEAF2]">Baseline diff · graph {diff.ast?'MATCH':'CHANGED'} · weights {diff.weights?'MATCH':'CHANGED'}</p>:baselineFile?<p className="text-xs text-[#8194A5]">Run deep analysis to compare the selected baseline.</p>:null}</div>:null}<Limitations items={['Model identity matches structure and weights only; it does NOT prove absence of backdoors or harmful behavior.','WASM inference is a limited canary diagnostic and does not establish operational safety.','External tensor data and custom operator libraries are not loaded.']}/></section>:null}
    {deepIdentity&&!onnx?<section className="ws-panel space-y-3 rounded-lg p-4"><h2 className="text-sm font-semibold text-[#DCEAF2]">Model Identity</h2><Info label="Graph AST" value={deepIdentity.graph_ast_digest} mono/><Info label="Weights Merkle" value={deepIdentity.weights_merkle_or_digest} mono/></section>:null}
    {bundle?<section className="space-y-4"><div className={`ws-panel flex flex-wrap items-center gap-3 rounded-lg border p-4 ${bundle.verified?'border-[#18C29C]/40':'border-[#E35D5B]/40'}`}><span className={`font-mono-tech text-lg font-bold ${bundle.verified?'text-[#18C29C]':'text-[#E35D5B]'}`}>{bundle.verified ? 'Bundle integrity verified' : bundle.status}</span><span className="text-xs text-[#8194A5]">{bundle.bundle_id??'Uploaded bundle'} · ZIP safety {bundle.zip_safety_checks_passed?'PASSED':'REJECTED'}</span></div><div className="grid gap-4 lg:grid-cols-3"><InfoCard title="Cryptographic Checks" rows={ [['Timestamp anchor',bundle.anchor_status??'unknown'],['Bundle Ed25519',bundle.bundle_signature_valid?'PASS':'FAIL'],['Node hashes',`${bundle.hashes_verified} verified`],['Node signatures',`${bundle.signatures_verified} verified`],['Merkle proofs',`${bundle.merkle_proofs_verified}/${bundle.merkle_proofs_total}`]]}/><section className="ws-panel rounded-lg p-4 lg:col-span-2"><h3 className="mb-2 text-sm font-semibold text-[#DCEAF2]">Provenance Nodes ({bundle.nodes.length})</h3><ul className="max-h-64 space-y-1 overflow-auto font-mono-tech text-[11px] text-[#8194A5]">{bundle.nodes.map((n,i)=><li key={`${n.node_hash}-${i}`}>{n.node_type} · {n.node_hash}</li>)}</ul></section></div>{bundle.failures.length?<section className="ws-panel rounded-lg p-4"><h3 className="mb-2 text-sm font-semibold text-[#E35D5B]">Verification Failures</h3>{bundle.failures.map((f,i)=><p key={i} className="mb-1 break-all font-mono-tech text-xs text-[#DCEAF2]">{f.node_hash??'archive'} · {f.reason}</p>)}</section>:null}</section>:null}
  </div>;
}

function Info({label,value,mono=false}:{label:string;value:string;mono?:boolean}){return <div><div className="text-[10px] font-semibold uppercase tracking-wider text-[#8194A5]">{label}</div><div className={`mt-0.5 break-all text-xs text-[#DCEAF2] ${mono?'font-mono-tech':''}`}>{value}</div></div>}
function TensorList({title,values}:{title:string;values:Array<{name:string;dtype:number;shape:Array<number|string>}>}){return <section className="rounded border border-white/10 bg-[#0A1119] p-3"><h3 className="mb-1 text-xs font-semibold text-[#8194A5]">{title}</h3>{values.map((v,i)=><p key={`${v.name}-${i}`} className="break-all font-mono-tech text-[11px] text-[#DCEAF2]">{v.name} · dtype {v.dtype} · [{v.shape.join(', ')}]</p>)}</section>}
function InfoCard({title,rows}:{title:string;rows:Array<[string,string]>}){return <section className="ws-panel space-y-3 rounded-lg p-4"><h3 className="text-sm font-semibold text-[#DCEAF2]">{title}</h3>{rows.map(([k,v])=><Info key={k} label={k} value={v}/>)}</section>}
function Limitations({items}:{items:string[]}){return <section className="rounded-lg border border-[#E6A74B]/25 bg-[#E6A74B]/5 p-4"><h3 className="mb-2 text-sm font-semibold text-[#E6A74B]">What This Check Does NOT Prove</h3><ul className="list-disc space-y-1 pl-5 text-xs text-[#DCEAF2]">{items.map((item,i)=><li key={i}>{item}</li>)}</ul></section>}
