import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { canonicalizeJcs, parseStrictJson } from './jcs';
import {
  KEY_FINGERPRINT_FORMAT,
  computeSpkiFingerprint,
  formatKeyIdFingerprint,
  parseEd25519SpkiPem,
  sha256Hex,
  verifyDomainSignature,
  verifyEd25519Raw,
  verifyKeyManifestEntryLocally,
  hasValidDualDigests,
  verifyDualDigest,
  verifyMerkleProof,
} from './cryptoVerify';
import { generateConsistencyProof, generateMerkleProof, merkleRootHex, verifyConsistencyProof, verifySignedTreeHead, type SignedTreeHead } from './merkle';
import * as noble from '@noble/ed25519';

const here = path.dirname(fileURLToPath(import.meta.url));
const vectors = JSON.parse(readFileSync(path.resolve(here, '../../../tests/vectors/jcs_vectors.json'), 'utf8')) as {valid:Array<{name:string;input_json:string;canonical:string}>;invalid:Array<{name:string;input_json:string}>};
const edVectors = JSON.parse(readFileSync(path.resolve(here, '../../../tests/vectors/ed25519_vectors.json'), 'utf8')) as {vectors:Array<{name:string;public_key:string;message:string;signature:string;valid:boolean}>};
const merkleVectors = JSON.parse(readFileSync(path.resolve(here, '../../../tests/vectors/merkle_vectors.json'), 'utf8')) as {trees:Array<{tree_size:number;root:string;proofs:Array<{leaf_index:number;leaf:string;leaf_hash:string;steps:Array<{sibling_hash:string;is_left_sibling:boolean}>}>}>;consistency:Array<{old_size:number;new_size:number;old_root:string;new_root:string;proof:string[]}>};
const identityVectors = JSON.parse(readFileSync(path.resolve(here, '../../../tests/vectors/sth_key_manifest_vectors.json'), 'utf8')) as {authority_public_key:string;authority_public_key_pem:string;key_manifest_cases:Array<{name:string;manifest:unknown;key_id:string;timestamp:string;valid:boolean}>;sth:SignedTreeHead;dual_hash_required:boolean;dual_hash_vector:{data_hex:string;sha256:string;blake3:string}};

describe('shared Python and TypeScript JCS vectors', () => {
  it('matches every canonical UTF-8 vector byte for byte', () => {
    for (const vector of vectors.valid) expect(canonicalizeJcs(parseStrictJson(vector.input_json)), vector.name).toBe(vector.canonical);
  });
  it('rejects all strict JSON/JCS downgrade and parser cases', () => {
    for (const vector of vectors.invalid) expect(() => parseStrictJson(vector.input_json), vector.name).toThrow();
    expect(() => canonicalizeJcs(9007199254740992)).toThrow(/safe integer/);
  });

  it('matches strict RFC 8032 and Wycheproof Ed25519 vectors and blocks cross-context replay', async () => {
    for (const vector of edVectors.vectors) expect(await verifyEd25519Raw(bytes(vector.public_key),bytes(vector.message),vector.signature),vector.name).toBe(vector.valid);
    const seed=bytes('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60');
    const payload=new TextEncoder().encode('node hash');
    const prefix=new TextEncoder().encode('aerialproof/v1/RawArtifact\0');
    const msg=new Uint8Array(prefix.length+payload.length);msg.set(prefix);msg.set(payload,prefix.length);
    const signature=await noble.signAsync(msg,seed);
    const publicKey=await noble.getPublicKeyAsync(seed);
    expect(await verifyDomainSignature(publicKey,payload,toHex(signature),'RawArtifact')).toBe(true);
    expect(await verifyDomainSignature(publicKey,payload,toHex(signature),'FinalReport')).toBe(false);
  });

  it('matches RFC 6962 tree roots, boundary proofs, exact proof depth and consistency vectors', async () => {
    const leaves=Array.from({length:33},(_,i)=>new TextEncoder().encode(`leaf-${i}`));
    for(const tree of merkleVectors.trees){
      expect(await merkleRootHex(leaves.slice(0,tree.tree_size))).toBe(tree.root);
      for(const item of tree.proofs){
        const proof=await generateMerkleProof(leaves.slice(0,tree.tree_size),item.leaf_index);
        expect(proof).toEqual({leaf_index:item.leaf_index,tree_size:tree.tree_size,leaf_hash:item.leaf_hash,steps:item.steps});
        expect((await verifyMerkleProof(leaves[item.leaf_index]!,proof,tree.root)).valid).toBe(true);
        expect((await verifyMerkleProof(leaves[item.leaf_index]!,{...proof,steps:[...proof.steps,{sibling_hash:'0'.repeat(64),is_left_sibling:false}]},tree.root)).valid).toBe(false);
      }
    }
    for(const item of merkleVectors.consistency){
      expect(await generateConsistencyProof(leaves,item.old_size,item.new_size)).toEqual(item.proof);
      expect(await verifyConsistencyProof(item.old_root,item.old_size,item.new_root,item.new_size,item.proof)).toBe(true);
      expect(await verifyConsistencyProof(item.old_root,item.old_size,item.new_root,item.new_size,[...item.proof,'0'.repeat(64)])).toBe(false);
    }
  });

  it('matches STH, key lifecycle window and dual-hash downgrade vectors', async () => {
    for(const item of identityVectors.key_manifest_cases) expect(await verifyKeyManifestEntryLocally(item.manifest,bytes(identityVectors.authority_public_key),item.key_id,item.key_id,item.timestamp),item.name).toBe(item.valid);
    expect(await verifySignedTreeHead(identityVectors.sth,identityVectors.authority_public_key_pem,identityVectors.sth.root_hash)).toBe(true);
    expect(await verifySignedTreeHead(identityVectors.sth,identityVectors.authority_public_key_pem,'0'.repeat(64))).toBe(false);
    expect(identityVectors.dual_hash_required).toBe(true);
    for(const bad of [{sha256:'a'.repeat(64)},{blake3:'b'.repeat(64)}]) expect(hasValidDualDigests({digest:bad})).toBe(false);
    expect(hasValidDualDigests({digest:{sha256:'a'.repeat(64),blake3:'b'.repeat(64)}})).toBe(true);
    const data=bytes(identityVectors.dual_hash_vector.data_hex);
    expect(await verifyDualDigest(data,identityVectors.dual_hash_vector)).toBe(true);
    expect(await verifyDualDigest(data,{sha256:identityVectors.dual_hash_vector.sha256,blake3:'0'.repeat(64)})).toBe(false);
  });

  it('computes identical canonical sha256 SPKI DER key fingerprints across vectors and sample key', async () => {
    expect(KEY_FINGERPRINT_FORMAT).toBe('sha256-spki-der-hex');
    const authParsed = await parseEd25519SpkiPem(identityVectors.authority_public_key_pem);
    expect(authParsed.fingerprint).toBe(formatKeyIdFingerprint(authParsed.keyId));
    expect(authParsed.fingerprint).toBe(await computeSpkiFingerprint(authParsed.spkiDer));
    expect(authParsed.fingerprint).toBe(`sha256:${await sha256Hex(authParsed.spkiDer)}`);

    const demoPem = readFileSync(path.resolve(here, '../../public/demo/public_key.pem'), 'utf8');
    const demoParsed = await parseEd25519SpkiPem(demoPem);
    expect(demoParsed.fingerprint).toBe(formatKeyIdFingerprint(demoParsed.keyId));
    expect(demoParsed.fingerprint).toBe(await computeSpkiFingerprint(demoParsed.spkiDer));
    expect(demoParsed.fingerprint).toBe(`sha256:${await sha256Hex(demoParsed.spkiDer)}`);
  });
});

function bytes(hex:string):Uint8Array { if(hex.length%2)throw new Error('odd hex');return new Uint8Array(hex.match(/.{2}/g)?.map(v=>parseInt(v,16))??[]); }
function toHex(value:Uint8Array):string { return Array.from(value,v=>v.toString(16).padStart(2,'0')).join(''); }
