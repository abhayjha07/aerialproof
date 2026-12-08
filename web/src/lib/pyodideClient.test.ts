import { describe, expect, it, vi } from 'vitest';
import { PyodideClient, type PyodideProgress } from './pyodideClient';

class FakeWorker extends EventTarget {
  terminated=false;calls:Array<{id:number;operation:string}> = [];
  postMessage(message:{id:number;operation:string}){this.calls.push(message);queueMicrotask(()=>{this.dispatchEvent(new MessageEvent('message',{data:{id:message.id,type:'progress',stage:'loading_runtime',percent:5,message:'runtime'}}));this.dispatchEvent(new MessageEvent('message',{data:{id:message.id,type:'progress',stage:'ready',percent:100,message:'ready'}}));this.dispatchEvent(new MessageEvent('message',{data:{id:message.id,type:'result',result:{ok:true}}}));});}
  terminate(){this.terminated=true;}
}
const factory=(worker:FakeWorker)=>()=>worker as unknown as Worker;

describe('lazy Pyodide worker client',()=>{
  it('creates the worker only on demand, reports progress, and reuses the cached worker',async()=>{
    const worker=new FakeWorker();const makeWorker=vi.fn(factory(worker));const client=new PyodideClient(makeWorker);expect(makeWorker).not.toHaveBeenCalled();
    const events:PyodideProgress[]=[];const first=await client.runImageForensics(new ArrayBuffer(4),'a'.repeat(64),p=>events.push(p));
    const second=await client.inspectOnnxModel(new ArrayBuffer(4),'b'.repeat(64));
    expect(first).toEqual({ok:true});expect(second).toEqual({ok:true});expect(makeWorker).toHaveBeenCalledTimes(1);expect(worker.calls).toHaveLength(2);expect(client.isReady).toBe(true);expect(events.map(e=>e.stage)).toEqual(['loading_runtime','ready']);
    client.dispose();expect(worker.terminated).toBe(true);
  });
  it('turns worker errors into rejected promises and emits the error state',async()=>{
    const worker=new FakeWorker();worker.postMessage=(message:{id:number;operation:string})=>queueMicrotask(()=>{worker.dispatchEvent(new MessageEvent('message',{data:{id:message.id,type:'progress',stage:'error',percent:0,message:'blocked'}}));worker.dispatchEvent(new MessageEvent('message',{data:{id:message.id,type:'error',error:'CDN unavailable'}}));});
    const client=new PyodideClient(factory(worker));const progress:PyodideProgress[]=[];await expect(client.runImageForensics(new ArrayBuffer(0),'c'.repeat(64),p=>progress.push(p))).rejects.toThrow('CDN unavailable');expect(progress.at(-1)?.stage).toBe('error');client.dispose();
  });
});
