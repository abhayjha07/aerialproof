/// <reference lib="webworker" />
type Operation='run_image_forensics'|'inspect_onnx_model';
interface RequestMessage{id:number;operation:Operation;bytes:ArrayBuffer;blake3:string;assetBaseUrl:string}
interface Progress{id:number;type:'progress';stage:'loading_runtime'|'loading_packages'|'installing_engine'|'running_analysis'|'ready'|'error';percent:number;message:string}
const VERSION='0.27.7';const BASE=`https://cdn.jsdelivr.net/pyodide/v${VERSION}/full/`;
type Runtime = {
  loadPackage(names: string[]): Promise<void>;
  unpackArchive(archive: Uint8Array, format: string, options: { extractDir: string }): Promise<unknown>;
  FS: { writeFile(path: string, data: Uint8Array): void; unlink(path: string): void };
  runPythonAsync(code: string): Promise<unknown>;
  globals: { set(name: string, value: unknown): void };
};
let runtime: Runtime | undefined;

function progress(id: number, stage: Progress['stage'], percent: number, message: string) {
  self.postMessage({ id, type: 'progress', stage, percent, message } satisfies Progress);
}

async function ensureRuntime(req: RequestMessage): Promise<Runtime> {
  if (runtime) return runtime;
  progress(req.id, 'loading_runtime', 5, `Loading Pyodide ${VERSION} from the official CDN…`);
  const mod = await import(/* @vite-ignore */ `${BASE}pyodide.mjs`) as {
    loadPyodide(options: { indexURL: string }): Promise<Runtime>;
  };
  const pyodide = await mod.loadPyodide({ indexURL: BASE });
  progress(req.id, 'loading_packages', 22, 'Loading NumPy, SciPy, Pillow, Pydantic, protobuf, and cryptography…');
  await pyodide.loadPackage(['numpy', 'scipy', 'Pillow', 'pydantic', 'protobuf', 'cryptography']);
  progress(req.id, 'loading_packages', 44, 'Checking optional OpenCV support; the Python fallback remains available…');
  try { await pyodide.loadPackage(['opencv-python']); } catch { /* Optional native acceleration */ }

  progress(req.id, 'installing_engine', 63, 'Verifying and installing the local AerialProof engine bundle…');
  const manifestRes = await fetch(new URL('pyodide/manifest.json', req.assetBaseUrl));
  if (!manifestRes.ok) throw new Error(`Pyodide manifest fetch failed (${manifestRes.status}).`);
  const manifest = await manifestRes.json() as {
    pyodide_version: string; bundle_filename: string; bundle_sha256: string;
  };
  if (manifest.pyodide_version !== VERSION) {
    throw new Error(`Engine assets target Pyodide ${manifest.pyodide_version}; worker is ${VERSION}.`);
  }
  const bundleRes = await fetch(new URL(`pyodide/${manifest.bundle_filename}`, req.assetBaseUrl));
  if (!bundleRes.ok) throw new Error(`Engine bundle fetch failed (${bundleRes.status}).`);
  const bundle = new Uint8Array(await bundleRes.arrayBuffer());
  const digest = await crypto.subtle.digest('SHA-256', bundle);
  const actual = [...new Uint8Array(digest)].map(n => n.toString(16).padStart(2, '0')).join('');
  if (actual !== manifest.bundle_sha256) throw new Error('Engine bundle SHA-256 did not match its manifest.');
  await pyodide.unpackArchive(bundle, 'zip', { extractDir: '/tmp/aerialproof_engine' });
  await pyodide.runPythonAsync("import sys; sys.path.insert(0, '/tmp/aerialproof_engine')");
  runtime = pyodide;
  return runtime;
}

const IMAGE_PY=`
import base64,hashlib,io,json
import numpy as np
from PIL import Image,ExifTags
from scipy import signal
from engine.forensics.analyzer import ForensicsEngine
from engine.forensics.spatial import _SRM_KV_KERNEL,_DERIV_H_KERNEL,_DERIV_V_KERNEL,extract_luminance
raw=open(input_path,'rb').read()
with Image.open(io.BytesIO(raw)) as im:
 fmt=(im.format or 'UNKNOWN').upper();allowed={'Make','Model','DateTimeOriginal','DateTime','LensModel','ISOSpeedRatings','ExposureTime','FNumber','GPSInfo','Orientation'};meta={};exif_status='absent'
 try:
  ex=im.getexif();meta={ExifTags.TAGS.get(k,str(k)):str(v) for k,v in ex.items() if ExifTags.TAGS.get(k,str(k)) in allowed};exif_status='present' if meta else 'absent'
 except Exception:
  meta={};exif_status='unreadable'
 rgb=np.asarray(im.convert('RGB'),dtype=np.uint8)
report=ForensicsEngine().analyze_image(raw,frame_id='pyodide-upload',register_hash=False)
scale=min(1.0,1024/max(rgb.shape[:2]));small=np.asarray(Image.fromarray(rgb).resize((max(1,round(rgb.shape[1]*scale)),max(1,round(rgb.shape[0]*scale))),Image.Resampling.LANCZOS)) if scale<1 else rgb
def url(arr,fmt):
 b=io.BytesIO();Image.fromarray(arr).save(b,format=fmt);return 'data:image/'+fmt.lower()+';base64,'+base64.b64encode(b.getvalue()).decode()
ela=report.spatial_tampering.ela.ela_map if report.spatial_tampering else np.zeros(small.shape[:2],dtype=np.float32);ela_rgb=np.stack([np.clip(ela*255,0,255).astype(np.uint8)]*3,axis=2);ela_rgb=np.asarray(Image.fromarray(ela_rgb).resize((small.shape[1],small.shape[0]),Image.Resampling.BILINEAR))
lum=extract_luminance(small) if min(small.shape[:2])>=8 else small.astype(float) @ np.array([.299,.587,.114]);res=np.abs(.6*signal.convolve2d(lum,_SRM_KV_KERNEL,mode='same',boundary='symm')+.2*signal.convolve2d(lum,_DERIV_H_KERNEL,mode='same',boundary='symm')+.2*signal.convolve2d(lum,_DERIV_V_KERNEL,mode='same',boundary='symm'));res=np.clip(res/(float(res.max())+1e-9)*255,0,255).astype(np.uint8);srm=np.stack([res,np.minimum(255,res.astype(np.uint16)*2).astype(np.uint8),255-res],axis=2)
patch=report.patch_quality.patches if report.patch_quality else [];sharp=sorted(float(p.laplacian_var) for p in patch);pick=lambda q:sharp[min(len(sharp)-1,int((len(sharp)-1)*q))] if sharp else 0
result={'engine_source':'browser_pyodide_worker','filename':file_name,'format':fmt,'sha256':hashlib.sha256(raw).hexdigest(),'blake3':precomputed_b3,'width':int(rgb.shape[1]),'height':int(rgb.shape[0]),'rgb_data_url':url(small,'JPEG'),'ela_data_url':url(ela_rgb,'PNG'),'srm_data_url':url(srm,'PNG'),'ela_label':'Full AerialProof Python ELA (Pyodide)','ela_block_max_to_median_ratio':report.spatial_tampering.ela.ela_block_max_to_median_ratio if report.spatial_tampering else 1.0,'srm_noise_inconsistency_ratio':report.spatial_tampering.srm.noise_inconsistency_ratio if report.spatial_tampering else 1.0,'patch_sharpness':{'p90':pick(.9),'p50':pick(.5),'sharp_fraction':sum(v>=50 for v in sharp)/len(sharp) if sharp else 0.0},'exif':meta or None,'exif_status':exif_status,'container':report.container.model_dump(mode='json'),'forensics':report.model_dump(mode='json'),'limitations':['Full AerialProof Python forensics ran locally in a Pyodide WASM worker (BLAKE3 computed in browser over the same bytes).','C2PA checks in Pyodide inspect JPEG APP11 JUMBF marker presence without native SDK trust validation.','ELA and SRM overlays highlight areas for manual review without establishing how or when an image was edited.','No hardware root-of-trust or camera attestation is checked.']}
json.dumps(result,separators=(',',':'))
`;
const MODEL_PY=`
import json
from pathlib import Path
from engine.model_audit.identity import inspect_onnx_model
json.dumps(inspect_onnx_model(Path(input_path),blake3_hex=precomputed_b3).model_dump(mode='json'),separators=(',',':'))
`;

async function run(req: RequestMessage) {
  try {
    const pyodide = await ensureRuntime(req);
    const isImage = req.operation === 'run_image_forensics';
    progress(req.id, 'running_analysis', 78, isImage
      ? 'Running full Python forensics in WASM…'
      : 'Computing ONNX AST and weights identity in Python/WASM…');
    const path = isImage ? '/tmp/aerialproof_upload.bin' : '/tmp/aerialproof_model.onnx';
    pyodide.FS.writeFile(path, new Uint8Array(req.bytes));
    let result: unknown;
    try {
      pyodide.globals.set('input_path', path);
      pyodide.globals.set('precomputed_b3', req.blake3);
      pyodide.globals.set('file_name', isImage ? 'browser-upload' : 'uploaded.onnx');
      // Keep decoded arrays and report objects out of the cached interpreter's globals.
      const lines = (isImage ? IMAGE_PY : MODEL_PY).trim().split('\n');
      const expression = lines.pop();
      const code = ['def inspect_upload():', ...lines.map(line => '    ' + line),
        '    return ' + expression, 'inspect_upload()'].join('\n');
      result = JSON.parse(String(await pyodide.runPythonAsync(code)));
    } finally {
      pyodide.FS.unlink(path);
    }
    progress(req.id, 'ready', 100, 'Pyodide analysis complete. Runtime and packages are cached.');
    self.postMessage({ id: req.id, type: 'result', result });
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown Pyodide worker error';
    progress(req.id, 'error', 0, message);
    self.postMessage({ id: req.id, type: 'error', error: message });
  }
}

// Python globals and the virtual filesystem are shared by requests.
let queue = Promise.resolve();
self.addEventListener('message', (event: MessageEvent<RequestMessage>) => {
  queue = queue.then(() => run(event.data));
});
export {};
