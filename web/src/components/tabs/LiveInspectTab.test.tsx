import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { LiveImageInspectionResult } from '../../lib/browserForensics';
import type { OnnxBrowserInspection } from '../../lib/onnxBrowser';
import { LiveInspectTab } from './LiveInspectTab';

const fakeImage={engine_source:'browser_local',filename:'scene.jpg',format:'JPEG',sha256:'a'.repeat(64),blake3:'b'.repeat(64),width:32,height:24,rgb_data_url:'data:image/jpeg;base64,AA==',ela_data_url:'data:image/png;base64,AA==',srm_data_url:'data:image/png;base64,AA==',ela_label:'Approximate browser ELA (browser JPEG encoder differs from Pillow)',ela_block_max_to_median_ratio:1,srm_noise_inconsistency_ratio:1,patch_sharpness:{p90:12,p50:5,sharp_fraction:0.1},exif:null,exif_status:'absent',container:{format:'JPEG',segments:[],eoi_offset:8,total_bytes:10,trailing_bytes_count:0,accounted_trailing_ranges:[],unaccounted_trailing_ranges:[],dqt_tables:[]},limitations:[]} as LiveImageInspectionResult;
const fakeOnnx={status:'INSPECTED',sha256:'c'.repeat(64),blake3:'d'.repeat(64),byte_size:42,ir_version:8,opset_imports:{'ai.onnx':13},op_histogram:{Add:1},initializers:[{name:'bias',dtype:1,shape:[2]}],inputs:[{name:'x',dtype:1,shape:[1,2]}],outputs:[{name:'y',dtype:1,shape:[1,2]}],external_data_status:'SELF_CONTAINED',inference:{status:'SKIPPED',reason:'non-image input',input_signatures:[],output_signatures:[]}} as OnnxBrowserInspection;

const mocks=vi.hoisted(()=>({inspectImage:vi.fn(),inspectOnnx:vi.fn(),runPyodide:vi.fn()}));
vi.mock('../../lib/browserForensics',()=>({inspectImageInBrowser:mocks.inspectImage}));
vi.mock('../../lib/onnxBrowser',()=>({inspectOnnxModel:mocks.inspectOnnx}));
vi.mock('../../lib/pyodideClient',()=>({getPyodideClient:()=>({runImageForensics:mocks.runPyodide,inspectOnnxModel:vi.fn()}),}));

afterEach(()=>{cleanup();vi.clearAllMocks();});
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
});
