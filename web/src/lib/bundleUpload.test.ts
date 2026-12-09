import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import JSZip from 'jszip';
import { describe, expect, it } from 'vitest';
import { mapApiBundleUploadResponse, verifyUploadedBundle } from './bundleUpload';

const __dirname=path.dirname(fileURLToPath(import.meta.url));
const demo=new Uint8Array(readFileSync(path.resolve(__dirname,'../../public/demo/demo_mission.aproof')));
const read16=(b:Uint8Array,p:number)=>b[p]!|(b[p+1]!<<8);
const read32=(b:Uint8Array,p:number)=>(b[p]!|(b[p+1]!<<8)|(b[p+2]!<<16)|(b[p+3]!<<24))>>>0;
function duplicateCentralEntry(bytes:Uint8Array,name:string){
  let eocd=-1;for(let p=bytes.length-22;p>=Math.max(0,bytes.length-65557);p--)if(read32(bytes,p)===0x06054b50){eocd=p;break;}
  if(eocd<0)throw new Error('test ZIP EOCD missing');const count=read16(bytes,eocd+10);const cdSize=read32(bytes,eocd+12);const cdStart=read32(bytes,eocd+16);let pos=cdStart;let record:Uint8Array|null=null;
  for(let i=0;i<count;i++){const n=read16(bytes,pos+28);const x=read16(bytes,pos+30);const c=read16(bytes,pos+32);const end=pos+46+n+x+c;const entryName=new TextDecoder().decode(bytes.slice(pos+46,pos+46+n));if(entryName===name)record=bytes.slice(pos,end);pos=end;}
  if(!record)throw new Error(`central entry ${name} missing`);const out=new Uint8Array(bytes.length+record.length);out.set(bytes.slice(0,eocd));out.set(record,eocd);out.set(bytes.slice(eocd),eocd+record.length);const nextEocd=eocd+record.length;out[nextEocd+8]=((count+1)&255);out[nextEocd+9]=((count+1)>>8)&255;out[nextEocd+10]=((count+1)&255);out[nextEocd+11]=((count+1)>>8)&255;const newSize=cdSize+record.length;for(let i=0;i<4;i++)out[nextEocd+12+i]=(newSize>>>(8*i))&255;return out;
}

describe('safe client-side .aproof verification',()=>{
  it('verifies the checked-in demo bundle and the bundle manifest signature',async()=>{
    const result=await verifyUploadedBundle(demo);
    expect(result.status).toBe('VERIFIED');
    expect(result.verified).toBe(true);
    expect(result.zip_safety_checks_passed).toBe(true);
    expect(result.bundle_signature_valid).toBe(true);
    expect(result.hashes_verified).toBe(100);
    expect(result.signatures_verified).toBe(100);
    expect(result.merkle_proofs_verified).toBe(100);
    expect(result.merkle_proofs_total).toBe(100);
    expect(result.anchor_status).toBe('absent');
    expect(result.checks.archive_safety).toBe('pass');
    expect(result.checks.bundle_signature).toBe('pass');
    expect(result.checks.dag_integrity).toBe('pass');
    expect(result.checks.merkle_proofs).toBe('pass');
    expect(result.checks.timestamp_anchor).toBe('unavailable');
    expect(result.nodes).toHaveLength(100);
  });
  it('returns structured failures for traversal, extra, duplicate, ratio-bomb and garbage archives',async()=>{
    const traversal=(await JSZip.loadAsync(demo)).file('../traversal.txt','bad');
    const traversalBytes=await traversal.generateAsync({type:'uint8array'});
    const extra=(await JSZip.loadAsync(demo)).file('unlisted.txt','bad');
    const extraBytes=await extra.generateAsync({type:'uint8array'});
    const duplicate=duplicateCentralEntry(demo,'manifest.json');
    const bomb=(await JSZip.loadAsync(demo)).file('bomb.bin','0'.repeat(30_000));
    const bombBytes=await bomb.generateAsync({type:'uint8array',compression:'DEFLATE',compressionOptions:{level:9}});
    for(const bytes of [traversalBytes,extraBytes,duplicate,bombBytes,new Uint8Array([1,2,3,4])]){
      const result=await verifyUploadedBundle(bytes);
      expect(result).toMatchObject({
        status:'REJECTED_UNSAFE_ARCHIVE',
        verified:false,
        zip_safety_checks_passed:false,
        anchor_status:'Not checked',
        hashes_verified:null,
        signatures_verified:null,
        merkle_proofs_verified:null,
      });
      expect(result.checks.archive_safety).toBe('fail');
      expect(result.checks.bundle_signature).toBe('not_run');
      expect(result.checks.dag_integrity).toBe('not_run');
      expect(result.checks.timestamp_anchor).toBe('not_run');
      expect(result.reasons.length).toBeGreaterThan(0);
    }
  });
  it('reports optional RFC 3161 evidence separately from bundle verification',async()=>{
    const timestamped=new Uint8Array(readFileSync(path.resolve(__dirname,'../../../tests/vectors/anchored_test.aproof')));
    expect(await verifyUploadedBundle(timestamped)).toMatchObject({verified:true,anchor_status:'anchor present, not verified offline'});
    expect(await verifyUploadedBundle(demo)).toMatchObject({verified:true,anchor_status:'absent'});
    const zip=await JSZip.loadAsync(timestamped);
    zip.remove('anchors/sth_anchor.json');
    const stripped = await verifyUploadedBundle(await zip.generateAsync({type:'uint8array'}));
    expect(stripped.verified).toBe(false);
    expect(stripped.anchor_status).toBe('invalid');
    expect(stripped.checks.timestamp_anchor).toBe('fail');
  });
  it('rejects a BOM-prefixed archive name even when its payload is authentic', async () => {
    const zip = await JSZip.loadAsync(demo);
    const payload = await zip.file('manifest.json')!.async('uint8array');
    zip.remove('manifest.json');
    zip.file('___manifest.json', payload);
    const bytes = await zip.generateAsync({ type: 'uint8array' });
    const placeholder = new TextEncoder().encode('___manifest.json');
    const matches = [];
    for (let i = 0; i < bytes.length; i++) {
      if (bytes[i] === placeholder[0] && placeholder.every((value, j) => bytes[i+j] === value)) matches.push(i);
    }
    expect(matches).toHaveLength(2);
    for (const offset of matches) bytes.set([0xef, 0xbb, 0xbf], offset);
    expect((await verifyUploadedBundle(bytes)).status).toBe('REJECTED_UNSAFE_ARCHIVE');
  });
  it('rejects altered payload bytes even with a matching ZIP CRC while preserving earlier check state',async()=>{
    const zip=await JSZip.loadAsync(demo);
    const original=await zip.file('public_key.pem')!.async('string');
    zip.file('public_key.pem', original+'\n');
    const res = await verifyUploadedBundle(await zip.generateAsync({type:'uint8array'}));
    expect(res.reasons.join(' ')).toMatch(/digest mismatch/);
    expect(res.zip_safety_checks_passed).toBe(true);
    expect(res.bundle_signature_valid).toBe(true);
    expect(res.checks.archive_safety).toBe('pass');
    expect(res.checks.bundle_signature).toBe('pass');
    expect(res.checks.payload_inventory).toBe('fail');
    expect(res.checks.dag_integrity).toBe('not_run');
    expect(res.anchor_status).toBe('Not checked');
    expect(res.hashes_verified).toBeNull();
    expect(res.signatures_verified).toBeNull();
  });
  it('marks early bundle.sig rejection with Not checked anchor even on an anchored archive', async () => {
    const timestamped = new Uint8Array(readFileSync(path.resolve(__dirname, '../../../tests/vectors/anchored_test.aproof')));
    const zip = await JSZip.loadAsync(timestamped);
    const origSig = await zip.file('bundle.sig')!.async('string');
    zip.file('bundle.sig', (origSig[0] === 'a' ? 'b' : 'a') + origSig.slice(1));
    const res = await verifyUploadedBundle(await zip.generateAsync({ type: 'uint8array' }));
    expect(res.status).toBe('TAMPERED');
    expect(res.zip_safety_checks_passed).toBe(true);
    expect(res.checks.bundle_signature).toBe('fail');
    expect(res.checks.dag_integrity).toBe('not_run');
    expect(res.checks.timestamp_anchor).toBe('not_run');
    expect(res.anchor_status).toBe('Not checked');
    expect(res.hashes_verified).toBeNull();
    expect(res.signatures_verified).toBeNull();
    expect(res.merkle_proofs_verified).toBeNull();
  });
  it('maps API responses without inferring counts when measurements are absent', () => {
    const partialReport = mapApiBundleUploadResponse({
      report: {
        status: 'TAMPERED',
        verified: false,
        bundle_path: 'upload.aproof',
        anchor_status: 'absent',
        bundle_id: 'b-partial',
        signer_key_id: null,
        merkle_root: null,
        node_count: 10,
        bundle_signature_valid: true,
        dag_integrity_valid: false,
        merkle_proofs_valid: true,
        failed_node_hashes: ['deadbeef'],
        failed_proof_indices: [],
        failures: [{ layer: 'dag', reason: 'DAG failure', node_hash: 'deadbeef', proof_index: null }],
      },
      nodes: [],
    });
    expect(partialReport.hashes_verified).toBeNull();
    expect(partialReport.signatures_verified).toBeNull();
    expect(partialReport.merkle_proofs_verified).toBeNull();
    expect(partialReport.checks.bundle_signature).toBe('pass');
    expect(partialReport.checks.dag_integrity).toBe('fail');
    expect(partialReport.checks.merkle_proofs).toBe('pass');
    expect(partialReport.checks.node_hashes).toBe('unavailable');
    expect(partialReport.checks.node_signatures).toBe('unavailable');

    const legacyEarly = mapApiBundleUploadResponse({
      report: {
        status: 'INVALID',
        verified: false,
        bundle_path: 'upload.aproof',
        anchor_status: 'absent',
        bundle_id: null,
        signer_key_id: null,
        merkle_root: null,
        node_count: 0,
        bundle_signature_valid: false,
        dag_integrity_valid: false,
        merkle_proofs_valid: false,
        failed_node_hashes: [],
        failed_proof_indices: [],
        failures: [{ layer: 'archive', reason: 'Corrupt ZIP archive', node_hash: null, proof_index: null }],
      },
      nodes: [],
    });
    expect(legacyEarly.status).toBe('REJECTED_UNSAFE_ARCHIVE');
    expect(legacyEarly.anchor_status).toBe('Not checked');
    expect(legacyEarly.checks.bundle_signature).toBe('not_run');
  });
  it('honors entry-count, entry-size and total-size limits',async()=>{
    expect((await verifyUploadedBundle(demo,{maxEntries:4})).status).toBe('REJECTED_UNSAFE_ARCHIVE');
    expect((await verifyUploadedBundle(demo,{maxEntryBytes:100})).status).toBe('REJECTED_UNSAFE_ARCHIVE');
    expect((await verifyUploadedBundle(demo,{maxTotalBytes:100})).status).toBe('REJECTED_UNSAFE_ARCHIVE');
  });
});
