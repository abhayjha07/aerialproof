import { describe, expect, it } from 'vitest';
import { MAX_ONNX_BYTES, inspectOnnxModel } from './onnxBrowser';

const varint=(n:number)=>{const out:number[]=[];while(n>127){out.push((n&127)|128);n=Math.floor(n/128);}out.push(n);return out;};
const v=(field:number,value:number)=>[...varint(field*8),...varint(value)];
const b=(field:number,value:number[])=>[...varint(field*8+2),...varint(value.length),...value];
const s=(field:number,value:string)=>b(field,[...new TextEncoder().encode(value)]);
const valueInfo=(name:string,dims:number[])=>{const shape=b(2,dims.flatMap(d=>b(1,v(1,d))));const type=b(1,[...v(1,1),...shape]);return [...s(1,name),...b(2,type)];};
function tinyOnnx(external=false){
  const node=[...s(4,'Add'),...s(1,'x'),...s(1,'bias'),...s(2,'y')];
  const data=new Uint8Array(new Float32Array([0.25,-0.5]).buffer);
  const tensor=[...b(1,[...varint(2)]),...v(2,1),...s(8,'bias'),...b(9,[...data])];
  if(external){tensor.length=0;tensor.push(...b(1,varint(2)),...v(2,1),...s(8,'bias'),...b(13,[...s(1,'location'),...s(2,'../outside.bin')]),...v(14,1));}
  const graph=[...b(1,node),...s(2,'tiny'),...b(5,tensor),...b(11,valueInfo('x',[1,2])),...b(12,valueInfo('y',[1,2]))];
  return new Uint8Array([...v(1,8),...b(7,graph),...b(8,v(2,13))]);
}

describe('bounded ONNX protobuf pre-scan',()=>{
  it('extracts ops, tensor specs and both hashes from a real wire-format ModelProto',async()=>{
    const response=await inspectOnnxModel(tinyOnnx());expect(response.ok).toBe(true);if(!response.ok)return;
    expect(response.result).toMatchObject({ir_version:8,opset_imports:{'ai.onnx':13},op_histogram:{Add:1},external_data_status:'SELF_CONTAINED'});
    expect(response.result.initializers).toEqual([{name:'bias',dtype:1,shape:[2]}]);expect(response.result.inputs).toEqual([{name:'x',dtype:1,shape:[1,2]}]);
    expect(response.result.sha256).toMatch(/^[0-9a-f]{64}$/);expect(response.result.blake3).toMatch(/^[0-9a-f]{64}$/);expect(response.result.inference.status).toBe('SKIPPED');
  });
  it('rejects external tensors and size bombs with structured error codes',async()=>{
    expect(await inspectOnnxModel(tinyOnnx(true))).toMatchObject({ok:false,code:'EXTERNAL_DATA_REJECTED'});
    const tooBig={size:MAX_ONNX_BYTES+1,arrayBuffer:async()=>{throw new Error('must not read');}} as unknown as File;
    expect(await inspectOnnxModel(tooBig)).toMatchObject({ok:false,code:'FILE_TOO_LARGE'});
  });
  it('returns structured malformed-protobuf failures without throwing',async()=>{
    await expect(inspectOnnxModel(new Uint8Array([0x0a,0xff,0xff]))).resolves.toMatchObject({ok:false,code:'MALFORMED_PROTOBUF'});
  });
  it('explains how to recover after selecting an empty model', async () => {
    await expect(inspectOnnxModel(new Uint8Array())).resolves.toEqual({
      ok: false,
      code: 'MALFORMED_PROTOBUF',
      reason: 'The ONNX file is empty. Choose a non-empty .onnx model.',
    });
    await expect(inspectOnnxModel(tinyOnnx())).resolves.toMatchObject({ok: true});
  });
});
