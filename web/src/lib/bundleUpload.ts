import JSZip from 'jszip';
import { parseStrictJson } from './jcs';
import { parseEd25519SpkiPem, sha256Hex, verifyBundleManifestLocally, verifyKeyManifestEntryLocally, verifyProvenanceChainLocally } from './cryptoVerify';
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
  bundle_id:string|null;
}
const REQUIRED=['bundle.sig','dag_nodes.json','manifest.json','merkle_proofs.json','public_key.pem','key_manifest.json','signed_tree_heads.json'];
const resultError=(reason:string):BundleUploadVerificationResult=>({status:'REJECTED_UNSAFE_ARCHIVE',verified:false,zip_safety_checks_passed:false,bundle_signature_valid:false,signatures_verified:0,hashes_verified:0,merkle_proofs_verified:0,merkle_proofs_total:0,nodes:[],failures:[{layer:'archive',reason,node_hash:null,proof_index:null}],reasons:[reason],bundle_id:null});
function read32(b:Uint8Array,p:number){return (b[p]!|(b[p+1]!<<8)|(b[p+2]!<<16)|(b[p+3]!<<24))>>>0;}
function preflight(bytes:Uint8Array,limits:BundleUploadLimits):string|null{
  let eocd=-1;const start=Math.max(0,bytes.length-65557);for(let p=bytes.length-22;p>=start;p--){if(read32(bytes,p)===0x06054b50){eocd=p;break;}}
  if(eocd<0||eocd+22>bytes.length)return 'Malformed ZIP: end-of-central-directory record is missing.';
  const count=bytes[eocd+10]!|(bytes[eocd+11]!<<8);const cdSize=read32(bytes,eocd+12);const cdOffset=read32(bytes,eocd+16);
  if(count===0xffff||cdSize===0xffffffff||cdOffset===0xffffffff)return 'Unsafe archive: ZIP64 archives are not accepted in this upload tier.';
  if(count>limits.maxEntries)return `Unsafe archive: entry count ${count} exceeds limit ${limits.maxEntries}.`;
  if(cdOffset+cdSize>eocd||cdOffset+cdSize>bytes.length)return 'Malformed ZIP: central directory range is invalid.';
  let pos=cdOffset,total=0;const names=new Set<string>();const decoder=new TextDecoder('utf-8',{fatal:false});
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
    pos=end;
  }
  if(pos!==cdOffset+cdSize)return 'Malformed ZIP: central directory size/count mismatch.';
  const missing=REQUIRED.filter(name=>!names.has(name));if(missing.length)return `Invalid .aproof archive: required entries missing: ${missing.join(', ')}.`;
  const extra=[...names].filter(name=>!REQUIRED.includes(name));if(extra.length)return `Unsafe archive: unlisted entries are not allowed: ${extra.join(', ')}.`;
  return null;
}
const decodeJson=<T>(bytes:Uint8Array,name:string):T=>{try{return parseStrictJson(new TextDecoder().decode(bytes)) as T;}catch(err){throw new Error(`Invalid ${name}: ${err instanceof Error?err.message:'JSON parse failed'}`);}};

export async function verifyUploadedBundle(input:File|ArrayBuffer|Uint8Array,overrides:Partial<BundleUploadLimits>={}):Promise<BundleUploadVerificationResult>{
  const limits={...DEFAULT_BUNDLE_LIMITS,...overrides};
  try{
    const bytes=typeof File!=='undefined'&&input instanceof File?new Uint8Array(await input.arrayBuffer()):input instanceof Uint8Array?new Uint8Array(input.buffer,input.byteOffset,input.byteLength):new Uint8Array(input as ArrayBuffer);
    const safety=preflight(bytes,limits);if(safety)return resultError(safety);
    const zip=await JSZip.loadAsync(bytes,{checkCRC32:true,createFolders:false});
    const payloads=await Promise.all(REQUIRED.map(async name=>{const f=zip.file(name);if(!f)throw new Error(`Missing archive entry ${name}`);return [name,await f.async('uint8array')] as const;}));
    const files=new Map(payloads);const manifest=decodeJson<Record<string,unknown>>(files.get('manifest.json')!,'manifest.json');const keyManifest=decodeJson<Record<string,unknown>>(files.get('key_manifest.json')!,'key_manifest.json');const sthRecord=decodeJson<{history:SignedTreeHead[];consistency_proofs:string[][];custody_history:Array<{sth:SignedTreeHead;consistency_proof:string[]}>;custody_leaf_hashes:string[]}>(files.get('signed_tree_heads.json')!,'signed_tree_heads.json');const nodes=decodeJson<ProvenanceNode[]>(files.get('dag_nodes.json')!,'dag_nodes.json');const proofs=decodeJson<MerkleProof[]>(files.get('merkle_proofs.json')!,'merkle_proofs.json');const pem=new TextDecoder().decode(files.get('public_key.pem')!);const signature=new TextDecoder().decode(files.get('bundle.sig')!).trim();
    if(!Array.isArray(nodes)||!Array.isArray(proofs))return resultError('Malformed bundle: dag_nodes.json and merkle_proofs.json must be arrays.');
    const signatureCheck=await verifyBundleManifestLocally(manifest,signature,pem,keyManifest);
    const sth=sthRecord.history?.at(-1);
    let sthValid=Boolean(sth&&await sha256Hex(files.get('signed_tree_heads.json')!)===manifest.sth_sha256&&await verifySignedTreeHead(sth,pem,String(manifest.merkle_root))&&sth.tree_size===nodes.length);
    let previous:SignedTreeHead|undefined;
    for(const record of sthRecord.custody_history??[]){
      const head=record.sth;const leaves=(sthRecord.custody_leaf_hashes??[]).slice(0,head.tree_size).map(value=>new TextEncoder().encode(value));
      const parsedAuthority=await parseEd25519SpkiPem(pem);
      const lifecycleValid=await verifyKeyManifestEntryLocally(keyManifest,parsedAuthority.rawPublicKey,parsedAuthority.keyId,head.key_id,head.timestamp_utc);
      if(head.tree_size>(sthRecord.custody_leaf_hashes??[]).length||!lifecycleValid||!(await verifySignedTreeHead(head,pem,await merkleRootHex(leaves)))||(previous&&!(await verifyConsistencyProof(previous.root_hash,previous.tree_size,head.root_hash,head.tree_size,record.consistency_proof))))sthValid=false;
      previous=head;
    }
    const dagData={mission_id:String(manifest.bundle_id??'uploaded-bundle'),nodes,edges:[],merkle_proofs:proofs,key_manifest:keyManifest,signed_tree_heads:sthRecord.history,consistency_proofs:sthRecord.consistency_proofs,bundle_verification:{status:'INVALID',verified:false,bundle_path:'uploaded',bundle_id:String(manifest.bundle_id??''),signer_key_id:String(manifest.signer_key_id??''),merkle_root:String(manifest.merkle_root??''),node_count:nodes.length,bundle_signature_valid:signatureCheck.verified,dag_integrity_valid:false,merkle_proofs_valid:false,failed_node_hashes:[],failed_proof_indices:[],failures:[]},ledger_verified:false,ledger_event_count:0,public_key_pem:pem} as unknown as DAGResponse;
    const chain=await verifyProvenanceChainLocally(dagData,pem);const listed=Array.isArray(manifest.node_hashes)?manifest.node_hashes:[];const manifestHashesMatch=nodes.length===Number(manifest.node_count)&&nodes.length===listed.length&&nodes.every((node,i)=>node.node_hash===listed[i]);
    const verified=signatureCheck.verified&&chain.verified&&manifestHashesMatch&&sthValid;
    const failures:BundleVerificationFailure[]=[...chain.failures.map(f=>({layer:f.layer==='key'?'signature':f.layer,reason:f.reason,node_hash:f.node_hash,proof_index:f.proof_index} as BundleVerificationFailure))];
    if(!signatureCheck.verified)failures.unshift({layer:'signature',reason:signatureCheck.reason,node_hash:null,proof_index:null});
    if(!sthValid)failures.push({layer:'signature',reason:'Signed Tree Head signature, root, tree size, or digest verification failed',node_hash:null,proof_index:null});
    if(!manifestHashesMatch)failures.push({layer:'dag',reason:'manifest node_count/node_hashes do not match dag_nodes.json',node_hash:null,proof_index:null});
    return {status:verified?'VERIFIED':'TAMPERED',verified,zip_safety_checks_passed:true,bundle_signature_valid:signatureCheck.verified,signatures_verified:chain.signatures_verified,hashes_verified:chain.hashes_verified,merkle_proofs_verified:chain.merkle_proofs_verified,merkle_proofs_total:chain.merkle_proofs_total,nodes,failures,reasons:failures.map(f=>f.reason),bundle_id:String(manifest.bundle_id??'')||null};
  }catch(err){return resultError(err instanceof Error?`Archive rejected: ${err.message}`:'Archive rejected: unknown ZIP or JSON parsing failure.');}
}
