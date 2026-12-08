export type PyodideStage='loading_runtime'|'loading_packages'|'installing_engine'|'running_analysis'|'ready'|'error';
export interface PyodideProgress{stage:PyodideStage;percent:number;message:string}
export type PyodideOperation='run_image_forensics'|'inspect_onnx_model';
interface Pending{resolve:(value:unknown)=>void;reject:(error:Error)=>void;onProgress?:(event:PyodideProgress)=>void}
interface WorkerMessage{id:number;type:'progress'|'result'|'error';stage?:PyodideStage;percent?:number;message?:string;result?:unknown;error?:string}
type WorkerFactory=()=>Worker;

export class PyodideClient{
  private worker:Worker|null=null;private nextId=1;private pending=new Map<number,Pending>();private cached=false;
  constructor(private readonly factory:WorkerFactory=()=>new Worker(new URL('../workers/pyodideWorker.ts',import.meta.url),{type:'module'})){}
  get isReady(){return this.cached;}
  runImageForensics(bytes:ArrayBuffer,blake3:string,onProgress?:(p:PyodideProgress)=>void){return this.request('run_image_forensics',bytes,blake3,onProgress);}
  inspectOnnxModel(bytes:ArrayBuffer,blake3:string,onProgress?:(p:PyodideProgress)=>void){return this.request('inspect_onnx_model',bytes,blake3,onProgress);}
  private request(operation:PyodideOperation,bytes:ArrayBuffer,blake3:string,onProgress?: (p:PyodideProgress)=>void):Promise<unknown>{
    const worker=this.ensureWorker();const id=this.nextId++;return new Promise((resolve,reject)=>{this.pending.set(id,{resolve,reject,onProgress});worker.postMessage({id,operation,bytes,blake3,assetBaseUrl:new URL('./',document.baseURI).toString()},[bytes]);});
  }
  private ensureWorker(){if(this.worker)return this.worker;const worker=this.factory();worker.addEventListener('message',event=>this.handle(event.data as WorkerMessage));worker.addEventListener('error',event=>{for(const pending of this.pending.values())pending.reject(new Error(event.message||'Pyodide worker failed.'));this.pending.clear();});this.worker=worker;return worker;}
  private handle(message:WorkerMessage){const pending=this.pending.get(message.id);if(!pending)return;if(message.type==='progress'){if(message.stage==='ready')this.cached=true;pending.onProgress?.({stage:message.stage??'error',percent:message.percent??0,message:message.message??''});return;}this.pending.delete(message.id);if(message.type==='error')pending.reject(new Error(message.error??'Pyodide worker failed.'));else pending.resolve(message.result);}
  dispose(){this.worker?.terminate();this.worker=null;this.cached=false;for(const pending of this.pending.values())pending.reject(new Error('Pyodide worker disposed.'));this.pending.clear();}
}

let sharedClient:PyodideClient|undefined;
export function getPyodideClient(){sharedClient??=new PyodideClient();return sharedClient;}
export function resetPyodideClientForTests(){sharedClient?.dispose();sharedClient=undefined;}
