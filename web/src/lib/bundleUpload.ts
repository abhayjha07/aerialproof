import { parseStrictJson } from './jcs';
import { parseEd25519SpkiPem, sha256Hex, verifyDualDigest, verifyBundleManifestLocally, verifyKeyManifestEntryLocally, verifyProvenanceChainLocally } from './cryptoVerify';
import { merkleRootHex, verifyConsistencyProof, verifySignedTreeHead, type SignedTreeHead } from './merkle';
import type { BundleVerificationFailure, DAGResponse, MerkleProof, ProvenanceNode } from '../types/aerialproof';

export interface BundleUploadLimits { maxEntries:number; maxEntryBytes:number; maxTotalBytes:number; maxCompressionRatio:number }
export const DEFAULT_BUNDLE_LIMITS:BundleUploadLimits={maxEntries:50,maxEntryBytes:25*1024*1024,maxTotalBytes:50*1024*1024,maxCompressionRatio:100};
export interface BundleUploadVerificationResult {
  status:'VERIFIED'|'TAMPERED'|'REJECTED_UNSAFE_ARCHIVE';
  verified:boolean;
  zip_safety_checks_passed:boolean;
  bundle_signature_valid:boolean;
  signatures_verified:number;
  hashes_verified:number;
  merkle_proofs_verified:number;
  merkle_proofs_total:number;
  nodes:ProvenanceNode[];
  failures:BundleVerificationFailure[];
  reasons:string[];
  anchor_status?:string;
  bundle_id:string|null;
}
const ANCHOR = 'anchors/sth_anchor.json';
const REQUIRED=['bundle.sig','dag_nodes.json','manifest.json','merkle_proofs.json','public_key.pem','key_manifest.json','signed_tree_heads.json'];
const resultError=(reason:string):BundleUploadVerificationResult=>({status:'REJECTED_UNSAFE_ARCHIVE',verified:false,zip_safety_checks_passed:false,bundle_signature_valid:false,signatures_verified:0,hashes_verified:0,merkle_proofs_verified:0,merkle_proofs_total:0,nodes:[],failures:[{layer:'archive',reason,node_hash:null,proof_index:null}],reasons:[reason],bundle_id:null});
function read32(b:Uint8Array,p:number){return (b[p]!|(b[p+1]!<<8)|(b[p+2]!<<16)|(b[p+3]!<<24))>>>0;}
interface Member { name: string; start: number; end: number; size: number; crc: number; method: number; offset: number }
const read16 = (b: Uint8Array, p: number) => b[p]! | b[p+1]! << 8;
function preflight(bytes:Uint8Array,limits:BundleUploadLimits,members:Member[]):string|null{
  let eocd=-1;const start=Math.max(0,bytes.length-65557);for(let p=bytes.length-22;p>=start;p--){if(read32(bytes,p)===0x06054b50){eocd=p;break;}}
  if(eocd<0||eocd+22>bytes.length)return 'Malformed ZIP: end-of-central-directory record is missing.';
  const count=bytes[eocd+10]!|(bytes[eocd+11]!<<8);const cdSize=read32(bytes,eocd+12);const cdOffset=read32(bytes,eocd+16);
  if (read32(bytes,eocd+4) || read16(bytes,eocd+8)!==count || read16(bytes,eocd+20)!==0 || eocd+22!==bytes.length || cdSize>65536 || cdOffset+cdSize!==eocd) return 'Malformed or multi-disk ZIP';
  if(count===0xffff||cdSize===0xffffffff||cdOffset===0xffffffff)return 'Unsafe archive: ZIP64 archives are not accepted in this upload tier.';
  if(count>limits.maxEntries)return `Unsafe archive: entry count ${count} exceeds limit ${limits.maxEntries}.`;
  if(cdOffset+cdSize>eocd||cdOffset+cdSize>bytes.length)return 'Malformed ZIP: central directory range is invalid.';
  let pos=cdOffset,total=0;const names=new Set<string>();
  // A leading BOM is part of a ZIP name. Preserve it for exact allowlist checks.
  const decoder=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
  for(let i=0;i<count;i++){
    if(pos+46>cdOffset+cdSize||read32(bytes,pos)!==0x02014b50)return 'Malformed ZIP: invalid central directory entry.';
    const flags=bytes[pos+8]!|(bytes[pos+9]!<<8);const compressed=read32(bytes,pos+20);const size=read32(bytes,pos+24);const nameLen=bytes[pos+28]!|(bytes[pos+29]!<<8);const extraLen=bytes[pos+30]!|(bytes[pos+31]!<<8);const commentLen=bytes[pos+32]!|(bytes[pos+33]!<<8);const ext=read32(bytes,pos+38);const end=pos+46+nameLen+extraLen+commentLen;
    if(end>cdOffset+cdSize)return 'Malformed ZIP: truncated central directory entry.';
    const name=decoder.decode(bytes.slice(pos+46,pos+46+nameLen));const normalized=name.replace(/\\/g,'/');
    if(flags&1)return `Unsafe archive: encrypted member ${name} is not allowed.`;
    if(normalized.startsWith('/')||/^[A-Za-z]:/.test(normalized)||normalized.split('/').some(part=>part==='..'))return `Unsafe archive: prohibited member path ${JSON.stringify(name)}.`;
    if(names.has(name))return `Unsafe archive: duplicate member name ${JSON.stringify(name)}.`;names.add(name);
    const unixMode=(ext>>>16)&0xffff;if((unixMode&0xf000)===0xa000)return `Unsafe archive: symlink member ${JSON.stringify(name)} is not allowed.`;
    if(size>limits.maxEntryBytes)return `Unsafe archive: member ${JSON.stringify(name)} exceeds ${limits.maxEntryBytes} uncompressed bytes.`;
    total+=size;if(total>limits.maxTotalBytes)return `Unsafe archive: total uncompressed size exceeds ${limits.maxTotalBytes} bytes.`;
    const ratio=compressed===0?(size?Infinity:1):size/compressed;if(ratio>limits.maxCompressionRatio)return `Unsafe archive: member ${JSON.stringify(name)} compression ratio exceeds ${limits.maxCompressionRatio}:1.`;
    const offset=read32(bytes,pos+42);
    const method=read16(bytes,pos+10);
    const crc=read32(bytes,pos+16);
    const start=offset+30+nameLen;
    if (flags & ~0x800 || extraLen || read16(bytes,pos+34) || ![0,8].includes(method) ||
        read32(bytes,offset)!==0x04034b50 || read16(bytes,offset+6)!==flags ||
        read16(bytes,offset+8)!==method || read32(bytes,offset+14)!==crc ||
        read32(bytes,offset+18)!==compressed || read32(bytes,offset+22)!==size ||
        read16(bytes,offset+26)!==nameLen || read16(bytes,offset+28)!==0 ||
        start+compressed>cdOffset || decoder.decode(bytes.subarray(offset+30,start))!==name)
      return 'Malformed or unsupported ZIP local header';
    members.push({name,start,end:start+compressed,size,crc,method,offset});
    pos=end;
  }
  if(pos!==cdOffset+cdSize)return 'Malformed ZIP: central directory size/count mismatch.';
  let cursor=0;
  for (const entry of members.sort((a,b)=>a.offset-b.offset)) {
    if(entry.offset!==cursor) return 'Overlapping or unlisted ZIP data';
    cursor=entry.end;
  }
  if(cursor!==cdOffset) return 'Unlisted ZIP data';
  const missing=REQUIRED.filter(name=>!names.has(name));if(missing.length)return `Invalid .aproof archive: required entries missing: ${missing.join(', ')}.`;
  const extra=[...names].filter(name=>!REQUIRED.includes(name) && name!==ANCHOR);if(extra.length)return `Unsafe archive: unlisted entries are not allowed: ${extra.join(', ')}.`;
  return null;
}
const crcTable = Uint32Array.from({length:256}, (_, n) => {
  for (let bit=0; bit<8; bit++) n = (n>>>1) ^ ((n&1) ? 0xedb88320 : 0);
  return n>>>0;
});
async function readMember(bytes:Uint8Array, member:Member):Promise<Uint8Array> {
  const compressed=bytes.subarray(member.start,member.end);
  const result=new Uint8Array(member.size);
  if (member.method===0) {
    if(compressed.length!==result.length) throw new Error('Stored size mismatch');
    result.set(compressed);
  } else {
    const reader=new Response(new Uint8Array(compressed)).body!
      .pipeThrough(new DecompressionStream('deflate-raw')).getReader();
    let size=0;
    for (;;) {
      const {done,value}=await reader.read();
      if(done) break;
      if(size+value.length>result.length) {
        await reader.cancel();
        throw new Error('Inflated size exceeds budget');
      }
      result.set(value,size);
      size+=value.length;
    }
    if(size!==result.length) throw new Error('Inflated size mismatch');
  }
  let crc=0xffffffff;
  for(const b of result) crc=(crc>>>8)^crcTable[(crc^b)&255]!;
  if(((~crc)>>>0)!==member.crc) throw new Error('ZIP CRC mismatch');
  return result;
}

const decodeJson=<T>(bytes:Uint8Array,name:string):T=>{try{return parseStrictJson(new TextDecoder('utf-8',{fatal:true}).decode(bytes)) as T;}catch(err){throw new Error(`Invalid ${name}: ${err instanceof Error?err.message:'JSON parse failed'}`);}};

export async function verifyUploadedBundle(input:File|ArrayBuffer|Uint8Array,overrides:Partial<BundleUploadLimits>={}):Promise<BundleUploadVerificationResult>{
  const limits={...DEFAULT_BUNDLE_LIMITS,...overrides};
  try{
    const inputSize = typeof File !== 'undefined' && input instanceof File ? input.size : (input as ArrayBuffer).byteLength;
    if(inputSize > limits.maxTotalBytes + 65536) return resultError('Archive exceeds input size cap');
    const bytes=typeof File!=='undefined'&&input instanceof File?new Uint8Array(await input.arrayBuffer()):input instanceof Uint8Array?new Uint8Array(input.buffer,input.byteOffset,input.byteLength):new Uint8Array(input as ArrayBuffer);
    const members:Member[]=[];
    const safety=preflight(bytes,limits,members);if(safety)return resultError(safety);
    const files=new Map<string,Uint8Array>();
    for(const member of members) files.set(member.name,await readMember(bytes,member));
    const manifest=decodeJson<Record<string,unknown>>(files.get('manifest.json')!,'manifest.json');const keyManifest=decodeJson<Record<string,unknown>>(files.get('key_manifest.json')!,'key_manifest.json');const sthRecord=decodeJson<{history:SignedTreeHead[];consistency_proofs:string[][];custody_history:Array<{sth:SignedTreeHead;consistency_proof:string[]}>;custody_leaf_hashes:string[]}>(files.get('signed_tree_heads.json')!,'signed_tree_heads.json');const nodes=decodeJson<ProvenanceNode[]>(files.get('dag_nodes.json')!,'dag_nodes.json');const proofs=decodeJson<MerkleProof[]>(files.get('merkle_proofs.json')!,'merkle_proofs.json');const pem=new TextDecoder().decode(files.get('public_key.pem')!);const signature=new TextDecoder().decode(files.get('bundle.sig')!).trim();
    if(!Array.isArray(nodes)||!Array.isArray(proofs))return resultError('Malformed bundle: dag_nodes.json and merkle_proofs.json must be arrays.');
    const signatureCheck=await verifyBundleManifestLocally(manifest,signature,pem,keyManifest);
    if(!signatureCheck.verified) return {...resultError(signatureCheck.reason),status:'TAMPERED',zip_safety_checks_passed:true};
    if(manifest.schema_version!=='2.0' || !Array.isArray(manifest.entries)) return resultError('Unsupported manifest version or missing payload inventory');
    const pending=new Set([...files.keys()].filter(name=>name!=='manifest.json' && name!=='bundle.sig'));
    for(const entry of manifest.entries){
      if(!entry || !pending.delete(entry.path)) return resultError('Invalid or duplicate manifest entry');
      const data=files.get(entry.path)!;
      if(data.length!==entry.size || !(await verifyDualDigest(data,entry)))
        return {...resultError('Signed payload size or digest mismatch: '+entry.path),status:'TAMPERED'};
    }
    if(pending.size) return resultError('Incomplete signed payload inventory');
    const sth=sthRecord.history?.at(-1);
    let sthValid=Boolean(sth&&await sha256Hex(files.get('signed_tree_heads.json')!)===manifest.sth_sha256&&await verifySignedTreeHead(sth,pem,String(manifest.merkle_root))&&sth.tree_size===nodes.length);
    let previous:SignedTreeHead|undefined;
    for(const record of sthRecord.custody_history??[]){
      if (previous ? record.sth.tree_size<=previous.tree_size : record.consistency_proof.length!==0) sthValid=false;
      const head=record.sth;const leaves=(sthRecord.custody_leaf_hashes??[]).slice(0,head.tree_size).map(value=>new TextEncoder().encode(value));
      const parsedAuthority=await parseEd25519SpkiPem(pem);
      const lifecycleValid=await verifyKeyManifestEntryLocally(keyManifest,parsedAuthority.rawPublicKey,parsedAuthority.keyId,head.key_id,head.timestamp_utc);
      if(head.tree_size>(sthRecord.custody_leaf_hashes??[]).length||!lifecycleValid||!(await verifySignedTreeHead(head,pem,await merkleRootHex(leaves)))||(previous&&!(await verifyConsistencyProof(previous.root_hash,previous.tree_size,head.root_hash,head.tree_size,record.consistency_proof))))sthValid=false;
      previous=head;
    }
    if ((previous?.tree_size??0)!==(sthRecord.custody_leaf_hashes??[]).length) sthValid=false;
    const dagData={mission_id:String(manifest.bundle_id??'uploaded-bundle'),nodes,edges:[],merkle_proofs:proofs,key_manifest:keyManifest,signed_tree_heads:sthRecord.history,consistency_proofs:sthRecord.consistency_proofs,bundle_verification:{status:'INVALID',verified:false,bundle_path:'uploaded',bundle_id:String(manifest.bundle_id??''),signer_key_id:String(manifest.signer_key_id??''),merkle_root:String(manifest.merkle_root??''),node_count:nodes.length,bundle_signature_valid:signatureCheck.verified,dag_integrity_valid:false,merkle_proofs_valid:false,failed_node_hashes:[],failed_proof_indices:[],failures:[]},ledger_verified:false,ledger_event_count:0,public_key_pem:pem} as unknown as DAGResponse;
    const chain=await verifyProvenanceChainLocally(dagData,pem);const listed=Array.isArray(manifest.node_hashes)?manifest.node_hashes:[];const manifestHashesMatch=nodes.length===Number(manifest.node_count)&&nodes.length===listed.length&&nodes.every((node,i)=>node.node_hash===listed[i]);
    const verified=signatureCheck.verified&&chain.verified&&manifestHashesMatch&&sthValid;
    const failures:BundleVerificationFailure[]=[...chain.failures.map(f=>({layer:f.layer==='key'?'signature':f.layer,reason:f.reason,node_hash:f.node_hash,proof_index:f.proof_index} as BundleVerificationFailure))];
    if(!signatureCheck.verified)failures.unshift({layer:'signature',reason:signatureCheck.reason,node_hash:null,proof_index:null});
    if(!sthValid)failures.push({layer:'signature',reason:'Signed Tree Head signature, root, tree size, or digest verification failed',node_hash:null,proof_index:null});
    if(!manifestHashesMatch)failures.push({layer:'dag',reason:'manifest node_count/node_hashes do not match dag_nodes.json',node_hash:null,proof_index:null});
    return {anchor_status:files.has(ANCHOR)?'anchor present, not verified offline':'absent',status:verified?'VERIFIED':'TAMPERED',verified,zip_safety_checks_passed:true,bundle_signature_valid:signatureCheck.verified,signatures_verified:chain.signatures_verified,hashes_verified:chain.hashes_verified,merkle_proofs_verified:chain.merkle_proofs_verified,merkle_proofs_total:chain.merkle_proofs_total,nodes,failures,reasons:failures.map(f=>f.reason),bundle_id:String(manifest.bundle_id??'')||null};
  }catch(err){return resultError(err instanceof Error?`Archive rejected: ${err.message}`:'Archive rejected: unknown ZIP or JSON parsing failure.');}
}
