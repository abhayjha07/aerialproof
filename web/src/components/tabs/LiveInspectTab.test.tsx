import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { LiveImageInspectionResult } from '../../lib/browserForensics';
import type { OnnxBrowserInspection } from '../../lib/onnxBrowser';
import { LiveInspectTab } from './LiveInspectTab';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const demoBundleBytes = new Uint8Array(
  readFileSync(path.resolve(__dirname, '../../../public/demo/demo_mission.aproof')),
);

const fakeImage={engine_source:'browser_local',filename:'scene.jpg',format:'JPEG',sha256:'a'.repeat(64),blake3:'b'.repeat(64),width:32,height:24,rgb_data_url:'data:image/jpeg;base64,AA==',ela_data_url:'data:image/png;base64,AA==',srm_data_url:'data:image/png;base64,AA==',ela_label:'Approximate browser ELA (browser JPEG encoder differs from Pillow)',ela_block_max_to_median_ratio:1,srm_noise_inconsistency_ratio:1,patch_sharpness:{p90:12,p50:5,sharp_fraction:0.1},exif:null,exif_status:'absent',container:{format:'JPEG',segments:[],eoi_offset:8,total_bytes:10,trailing_bytes_count:0,accounted_trailing_ranges:[],unaccounted_trailing_ranges:[],dqt_tables:[]},limitations:[]} as LiveImageInspectionResult;
const fakeOnnx={status:'INSPECTED',sha256:'c'.repeat(64),blake3:'d'.repeat(64),byte_size:42,ir_version:8,opset_imports:{'ai.onnx':13},op_histogram:{Add:1},initializers:[{name:'bias',dtype:1,shape:[2]}],inputs:[{name:'x',dtype:1,shape:[1,2]}],outputs:[{name:'y',dtype:1,shape:[1,2]}],external_data_status:'SELF_CONTAINED',inference:{status:'SKIPPED',reason:'non-image input',input_signatures:[],output_signatures:[]}} as OnnxBrowserInspection;

const mocks=vi.hoisted(()=>({inspectImage:vi.fn(),inspectOnnx:vi.fn(),runPyodide:vi.fn()}));
vi.mock('../../lib/browserForensics',()=>({inspectImageInBrowser:mocks.inspectImage}));
vi.mock('../../lib/onnxBrowser',()=>({inspectOnnxModel:mocks.inspectOnnx}));
vi.mock('../../lib/pyodideClient',()=>({getPyodideClient:()=>({runImageForensics:mocks.runPyodide,inspectOnnxModel:vi.fn()}),}));

afterEach(()=>{cleanup();vi.clearAllMocks();vi.unstubAllGlobals();});
describe('Live Inspect Tier 2 controls',()=>{
  it('offers on-demand Pyodide with progress and makes remote upload opt-in with a warning',async()=>{
    mocks.inspectImage.mockResolvedValue(fakeImage);
    mocks.runPyodide.mockImplementation(async(_bytes:string,_digest:string,onProgress:(p:{stage:string;percent:number;message:string})=>void)=>{onProgress({stage:'loading_runtime',percent:5,message:'Loading Pyodide…'});onProgress({stage:'ready',percent:100,message:'ready'});return {...fakeImage,engine_source:'browser_pyodide_worker'};});
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null}/>);
    const file=new File(['jpeg'], 'scene.jpg', {type:'image/jpeg'});Object.defineProperty(file,'arrayBuffer',{value:async()=>new TextEncoder().encode('jpeg').buffer});fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'),{target:{files:[file]}});
    expect(await screen.findByRole('heading', { name: 'scene.jpg' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Original', pressed: true })).toBeTruthy();
    expect(screen.queryByText(/C2PA ·/)).toBeNull();
    expect(screen.queryByText('Bundle integrity verified')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Error level (ELA)' }));
    const comparison = screen.getByRole('slider', { name: 'Comparison split' });
    fireEvent.change(comparison, { target: { value: '27' } });
    fireEvent.click(screen.getByRole('button', { name: 'Noise residual (SRM)' }));
    expect((screen.getByRole('slider', { name: 'Comparison split' }) as HTMLInputElement).value).toBe('27');
    fireEvent.click(await screen.findByRole('button',{name:'Run Full Engine (Pyodide)'}));
    await waitFor(()=>expect(mocks.runPyodide).toHaveBeenCalledTimes(1));expect(await screen.findByText(/Pyodide runtime cached/)).toBeTruthy();
    fireEvent.click(screen.getByText('Analysis engine'));
    fireEvent.click(screen.getByRole('button',{name:'Use Remote Engine'}));
    expect(screen.getByRole('alert').textContent).toContain('Your file will be uploaded');expect(screen.getByLabelText('Remote engine URL')).toBeTruthy();
  });
  it('accepts ONNX models in the unified dropzone and shows the Tier 1 structural report',async()=>{
    mocks.inspectOnnx.mockResolvedValue({ok:true,result:fakeOnnx});render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null}/>);
    const file=new File(['model'], 'tiny.onnx',{type:'application/octet-stream'});fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'),{target:{files:[file]}});
    expect(await screen.findByText('ONNX Structural Audit')).toBeTruthy();expect(screen.getByText('Deep AST + Weight Merkle (Pyodide)')).toBeTruthy();
    expect(mocks.inspectOnnx).toHaveBeenCalledWith(file);
  });

  it('displays accurate browser verification results for a valid sample bundle and early rejection', async () => {
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);

    const validFile = new File([demoBundleBytes], 'demo_mission.aproof', { type: 'application/zip' });
    Object.defineProperty(validFile, 'arrayBuffer', {
      value: async () => demoBundleBytes.slice().buffer,
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [validFile] },
    });

    expect(await screen.findByText('Bundle integrity verified')).toBeTruthy();
    expect(screen.getByText('absent')).toBeTruthy();
    expect(screen.getByText('100/100')).toBeTruthy();
    expect(screen.getAllByText('100 verified')).toHaveLength(2);
    expect(screen.getAllByText('PASS').length).toBeGreaterThanOrEqual(2);

    const badBytes = new TextEncoder().encode('not-a-zip');
    const badFile = new File([badBytes], 'corrupt.aproof', { type: 'application/zip' });
    Object.defineProperty(badFile, 'arrayBuffer', {
      value: async () => badBytes.slice().buffer,
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [badFile] },
    });

    expect(await screen.findByText('REJECTED_UNSAFE_ARCHIVE')).toBeTruthy();
    expect(screen.getByText('Not checked')).toBeTruthy();
    expect(screen.getAllByText('Not run').length).toBeGreaterThanOrEqual(5);
    expect(screen.queryByText(/0 verified/)).toBeNull();
    expect(screen.queryByText('0/0')).toBeNull();
  });

  it('shares result mapping across local and remote Python paths without inferring missing counts', async () => {
    const partialApiPayload = {
      report: {
        status: 'TAMPERED',
        verified: false,
        bundle_path: 'upload.aproof',
        anchor_status: 'anchor present, not verified offline',
        bundle_id: 'bundle-missing-counts',
        signer_key_id: null,
        merkle_root: null,
        node_count: 10,
        bundle_signature_valid: true,
        dag_integrity_valid: false,
        merkle_proofs_valid: true,
        failed_node_hashes: ['badnode1'],
        failed_proof_indices: [],
        failures: [{ layer: 'dag', reason: 'node_hash mismatch', node_hash: 'badnode1', proof_index: null }],
      },
      nodes: [],
    };
    const fetchMock = vi.fn().mockImplementation(async () => ({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(partialApiPayload),
    }));
    vi.stubGlobal('fetch', fetchMock);

    render(<LiveInspectTab mode="LIVE ENGINE" apiBaseUrl="http://127.0.0.1:8000" />);
    fireEvent.click(screen.getByText('Analysis engine'));
    fireEvent.click(screen.getByRole('button', { name: 'Local Python' }));

    const file = new File(['dummy'], 'sample.aproof', { type: 'application/zip' });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [file] },
    });

    expect(await screen.findByText('TAMPERED')).toBeTruthy();
    expect(screen.getByText('anchor present, not verified offline')).toBeTruthy();
    expect(screen.getAllByText('Unavailable')).toHaveLength(2);
    expect(screen.queryByText(/9 verified/)).toBeNull();
    expect(screen.queryByText(/10\/10/)).toBeNull();

    // Switch to Remote Engine and confirm identical shared mapping for measured partial failures too.
    const measuredEnginePayload = {
      report: {
        ...partialApiPayload.report,
        anchor_status: 'invalid',
        hashes_verified: 9,
        hashes_total: 10,
        signatures_verified: 10,
        signatures_total: 10,
        merkle_proofs_verified: 9,
        merkle_proofs_total: 10,
        checks: {
          archive_safety: 'pass',
          bundle_signature: 'pass',
          payload_inventory: 'fail',
          dag_integrity: 'fail',
          node_hashes: 'fail',
          node_signatures: 'pass',
          signed_tree_head: 'pass',
          merkle_proofs: 'fail',
          timestamp_anchor: 'fail',
        },
      },
      nodes: [],
    };
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(measuredEnginePayload),
    });

    fireEvent.click(screen.getByRole('button', { name: 'Use Remote Engine' }));
    fireEvent.change(screen.getByLabelText('Remote engine URL'), {
      target: { value: 'https://remote.example.test' },
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [file] },
    });

    expect(await screen.findByText('invalid')).toBeTruthy();
    expect(screen.getByText('9/10 verified · FAIL')).toBeTruthy();
    expect(screen.getByText('10 verified')).toBeTruthy();
    expect(screen.getByText('9/10 · FAIL')).toBeTruthy();
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'http://127.0.0.1:8000/api/bundles/verify-upload',
      expect.any(Object),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      'https://remote.example.test/api/bundles/verify-upload',
      expect.any(Object),
    );
  });
});
