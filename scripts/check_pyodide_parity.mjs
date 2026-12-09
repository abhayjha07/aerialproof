import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import path from 'node:path';
import { blake3 } from '../web/node_modules/hash-wasm/dist/index.esm.js';

const [runtimePath,bundlePath,imagePath,onnxPath,expectedPath]=process.argv.slice(2);
if(!runtimePath||!bundlePath||!imagePath||!onnxPath||!expectedPath)throw new Error('usage: node check_pyodide_parity.mjs <pyodide-package-dir> <engine.zip> <image.jpg> <model.onnx> <native.json>');
const {loadPyodide}=await import(pathToFileURL(path.join(runtimePath,'pyodide.mjs')));
const base='https://cdn.jsdelivr.net/pyodide/v0.27.7/full/';
const localIndex=`${runtimePath.replace(/\/$/,'')}/`;
const py=await loadPyodide({indexURL:localIndex});
await py.loadPackage(['numpy','scipy','Pillow','pydantic','protobuf','cryptography']);
try{await py.loadPackage(['opencv-python']);}catch{console.log('Pyodide OpenCV package unavailable; exercised the SciPy/Pillow fallback.');}
const zip=new Uint8Array(await readFile(bundlePath));await py.unpackArchive(zip,'zip',{extractDir:'/tmp/aerialproof_engine'});await py.runPythonAsync("import sys; sys.path.insert(0, '/tmp/aerialproof_engine')");
const image=new Uint8Array(await readFile(imagePath));const model=new Uint8Array(await readFile(onnxPath));
const imageB3=await blake3(image);const modelB3=await blake3(model);
py.FS.writeFile('/tmp/parity.jpg',image);py.FS.writeFile('/tmp/parity.onnx',model);
py.globals.set('image_b3',imageB3);py.globals.set('model_b3',modelB3);
const output=await py.runPythonAsync(`
import json
from pathlib import Path
from engine.forensics.analyzer import ForensicsEngine
from engine.model_audit.identity import inspect_onnx_model
raw=Path('/tmp/parity.jpg').read_bytes()
r=ForensicsEngine().analyze_image(raw,frame_id='parity',register_hash=False)
m=inspect_onnx_model(Path('/tmp/parity.onnx'),blake3_hex=model_b3)
json.dumps({'image':{'sha256':__import__('hashlib').sha256(raw).hexdigest(),'blake3':image_b3,'eoi_offset':r.container.eoi_offset,'markers':r.container.jpeg_markers_found,'ela_ratio':r.spatial_tampering.ela.ela_block_max_to_median_ratio if r.spatial_tampering else 1.0,'srm_ratio':r.spatial_tampering.srm.noise_inconsistency_ratio if r.spatial_tampering else 1.0,'sharpness_p90':r.patch_quality.p90_laplacian_var if r.patch_quality else 0.0},'model':{'sha256':m.file_sha256,'blake3':m.file_blake3,'graph_ast_digest':m.graph_ast_digest,'weights_merkle_or_digest':m.weights_merkle_or_digest}})
`);
const actual=JSON.parse(String(output));
const expected=JSON.parse(await readFile(expectedPath,'utf8'));
for(const key of ['sha256','blake3','eoi_offset'])if(actual.image[key]!==expected.image[key])throw new Error(`Pyodide image ${key} parity failed: ${actual.image[key]} != ${expected.image[key]}`);
if(JSON.stringify(actual.image.markers)!==JSON.stringify(expected.image.markers))throw new Error('Pyodide JPEG marker list parity failed.');
for(const key of ['sha256','blake3','graph_ast_digest','weights_merkle_or_digest'])if(actual.model[key]!==expected.model[key])throw new Error(`Pyodide ONNX ${key} parity failed.`);
const numericalDifferences={};
for(const key of ['ela_ratio','srm_ratio','sharpness_p90']){const a=actual.image[key],e=expected.image[key];const relative=Math.abs(a-e)/Math.max(Math.abs(e),1);numericalDifferences[key]={native:e,pyodide:a,relative_error:relative};if(relative>0.35)throw new Error(`Pyodide ${key} parity exceeded documented 35% tolerance (${a} vs ${e}; relative error ${relative}).`);}
const attributedParity=[];
for(const item of expected.attributed_jpegs??[]){
  const bytes=new Uint8Array(await readFile(item.path));
  const b3=await blake3(bytes);
  const vpath=`/tmp/${item.name}`;
  py.FS.writeFile(vpath,bytes);
  py.globals.set('attr_path',vpath);
  py.globals.set('attr_b3',b3);
  const out=JSON.parse(String(await py.runPythonAsync(`
import hashlib, json
from pathlib import Path
from engine.forensics.analyzer import ForensicsEngine
raw=Path(attr_path).read_bytes()
r=ForensicsEngine().analyze_image(raw,frame_id='attr-parity',register_hash=False)
json.dumps({'sha256':hashlib.sha256(raw).hexdigest(),'blake3':attr_b3,'eoi_offset':r.container.eoi_offset,'trailing_bytes_count':r.container.trailing_bytes_count,'markers':r.container.jpeg_markers_found,'dqt_table_ids':[t.table_id for t in r.container.dqt_tables],'c2pa_status':r.c2pa.status,'ela_ratio':r.spatial_tampering.ela.ela_block_max_to_median_ratio if r.spatial_tampering else 1.0,'srm_ratio':r.spatial_tampering.srm.noise_inconsistency_ratio if r.spatial_tampering else 1.0,'sharpness_p90':r.patch_quality.p90_laplacian_var if r.patch_quality else 0.0})
`)));
  py.FS.unlink(vpath);
  for(const key of ['sha256','blake3','eoi_offset','trailing_bytes_count','c2pa_status']){
    if(out[key]!==item[key])throw new Error(`Pyodide attributed JPEG ${item.name} ${key} mismatch: ${out[key]} != ${item[key]}`);
  }
  if(JSON.stringify(out.markers)!==JSON.stringify(item.markers)||JSON.stringify(out.dqt_table_ids)!==JSON.stringify(item.dqt_table_ids)){
    throw new Error(`Pyodide attributed JPEG ${item.name} container structure mismatch`);
  }
  const diffs={};
  for(const key of ['ela_ratio','srm_ratio','sharpness_p90']){
    const rel=Math.abs(out[key]-item[key])/Math.max(Math.abs(item[key]),1);
    diffs[key]={native:item[key],pyodide:out[key],relative_error:rel};
    if(rel>0.35)throw new Error(`Pyodide attributed JPEG ${item.name} ${key} exceeded 35% tolerance (${out[key]} vs ${item[key]})`);
  }
  attributedParity.push({name:item.name,sha256:out.sha256,blake3:out.blake3,eoi_offset:out.eoi_offset,c2pa_status:out.c2pa_status,numerical_differences:diffs});
}
console.log(JSON.stringify({status:'REAL_PYODIDE_PARITY_PASS',pyodide:'0.27.7',image:actual.image,model:actual.model,numerical_differences:numericalDifferences,attributed_jpegs:attributedParity,numerical_tolerance:'relative error <= 35% for ELA block ratio, SRM ratio, and p90 sharpness; byte identities and JPEG offsets are exact'},null,2));
