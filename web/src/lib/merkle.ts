import { canonicalizeJcsBytes } from './jcs';
import { bytesToHex, hexToBytes, parseEd25519SpkiPem, sha256, verifyDomainSignature } from './cryptoVerify';

const HEX64 = /^[0-9a-f]{64}$/;
const internal = async (left: Uint8Array, right: Uint8Array) => sha256(concat([Uint8Array.of(1), left, right]));
const leafHash = async (leaf: Uint8Array) => sha256(concat([Uint8Array.of(0), leaf]));
function concat(parts: Uint8Array[]): Uint8Array { const out = new Uint8Array(parts.reduce((n,p)=>n+p.length,0)); let at=0; for(const part of parts){out.set(part,at);at+=part.length;}return out; }
function largestPowerLessThan(n:number):number { let k=1;while(k*2<n)k*=2;return k; }
async function rootDigests(leaves:Uint8Array[]):Promise<Uint8Array>{if(leaves.length===1)return leafHash(leaves[0]!);const k=largestPowerLessThan(leaves.length);return internal(await rootDigests(leaves.slice(0,k)),await rootDigests(leaves.slice(k)));}
export async function merkleRootHex(leaves:Uint8Array[]):Promise<string>{if(!leaves.length)throw new Error('Merkle tree requires a non-empty leaf list');return bytesToHex(await rootDigests(leaves));}
export interface InteropProof {leaf_index:number;tree_size:number;leaf_hash:string;steps:Array<{sibling_hash:string;is_left_sibling:boolean}>}
async function proofPath(leaves:Uint8Array[],index:number):Promise<InteropProof['steps']>{if(leaves.length===1)return[];const k=largestPowerLessThan(leaves.length);if(index<k)return [...await proofPath(leaves.slice(0,k),index),{sibling_hash:bytesToHex(await rootDigests(leaves.slice(k))),is_left_sibling:false}];return [...await proofPath(leaves.slice(k),index-k),{sibling_hash:bytesToHex(await rootDigests(leaves.slice(0,k))),is_left_sibling:true}];}
export async function generateMerkleProof(leaves:Uint8Array[],index:number):Promise<InteropProof>{if(index<0||index>=leaves.length)throw new Error('Merkle leaf index out of range');return{leaf_index:index,tree_size:leaves.length,leaf_hash:bytesToHex(await leafHash(leaves[index]!)),steps:await proofPath(leaves,index)};}
export async function generateConsistencyProof(leaves:Uint8Array[],oldSize:number,newSize:number):Promise<string[]>{
  if(oldSize<1||newSize<oldSize||newSize>leaves.length)throw new Error('Require 1 <= old_size <= new_size <= leaves.length');
  const sub=async(part:Uint8Array[],m:number,complete:boolean):Promise<string[]>=>{const n=part.length;if(m===n)return complete?[]:[bytesToHex(await rootDigests(part))];const k=largestPowerLessThan(n);if(m<=k)return [...await sub(part.slice(0,k),m,complete),bytesToHex(await rootDigests(part.slice(k)))];return [...await sub(part.slice(k),m-k,false),bytesToHex(await rootDigests(part.slice(0,k)))]};
  return oldSize===newSize?[]:sub(leaves.slice(0,newSize),oldSize,true);
}
function proofLength(m:number,n:number,complete:boolean):number{if(m===n)return complete?0:1;const k=largestPowerLessThan(n);return m<=k?proofLength(m,k,complete)+1:proofLength(m-k,n-k,false)+1;}
export async function verifyConsistencyProof(oldRoot:string,oldSize:number,newRoot:string,newSize:number,proof:string[]):Promise<boolean>{
  try{
    if(!HEX64.test(oldRoot)||!HEX64.test(newRoot)||oldSize<1||newSize<oldSize||proof.length!==proofLength(oldSize,newSize,true)||proof.some(p=>!HEX64.test(p)))return false;
    if(oldSize===newSize)return proof.length===0&&oldRoot===newRoot;
    let fn=oldSize-1,sn=newSize-1;while(fn&1){fn>>=1;sn>>=1;}
    let at=0;let fr:Uint8Array,sr:Uint8Array;if(fn===0){fr=hexToBytes(oldRoot);sr=hexToBytes(oldRoot);}else{fr=hexToBytes(proof[0]!);sr=fr;at=1;}
    for(;at<proof.length;at++){if(sn===0)return false;const sibling=hexToBytes(proof[at]!);if((fn&1)!==0||fn===sn){fr=await internal(sibling,fr);sr=await internal(sibling,sr);while(fn!==0&&(fn&1)===0){fn>>=1;sn>>=1;}}else sr=await internal(sr,sibling);fn>>=1;sn>>=1;}
    return fn===0&&bytesToHex(fr)===oldRoot&&bytesToHex(sr)===newRoot;
  }catch{return false;}
}
export interface SignedTreeHead {tree_size:number;root_hash:string;timestamp_utc:string;key_id:string;signature:string}
export async function verifySignedTreeHead(sth:SignedTreeHead,pem:string,expectedRoot?:string):Promise<boolean>{try{const key=await parseEd25519SpkiPem(pem);if(key.keyId!==sth.key_id||expectedRoot&&sth.root_hash!==expectedRoot)return false;const {signature,...unsigned}=sth;return verifyDomainSignature(key.rawPublicKey,canonicalizeJcsBytes(unsigned),signature,'sth');}catch{return false;}}
