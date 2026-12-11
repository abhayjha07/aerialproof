import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as ed from '@noble/ed25519';
import { blake3 } from 'hash-wasm';
import JSZip from 'jszip';
import { describe, expect, it } from 'vitest';
import { mapApiBundleUploadResponse, verifyUploadedBundle } from './bundleUpload';
import {
  bytesToHex,
  canonicalizeJcsBytes,
  computeSpkiFingerprint,
  parseEd25519SpkiPem,
  sha256Hex,
} from './cryptoVerify';
import { generateMerkleProof, merkleRootHex } from './merkle';

const ED25519_SPKI_PREFIX = Uint8Array.from([
  0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00,
]);

async function createTestEd25519Identity() {
  const priv = ed.utils.randomPrivateKey();
  const pubRaw = await ed.getPublicKeyAsync(priv);
  const spkiDer = new Uint8Array(ED25519_SPKI_PREFIX.length + pubRaw.length);
  spkiDer.set(ED25519_SPKI_PREFIX);
  spkiDer.set(pubRaw, ED25519_SPKI_PREFIX.length);
  const b64 = Buffer.from(spkiDer).toString('base64');
  const pem = `-----BEGIN PUBLIC KEY-----\n${b64}\n-----END PUBLIC KEY-----\n`;
  const keyId = await sha256Hex(spkiDer);
  const fingerprint = await computeSpkiFingerprint(spkiDer);
  const sign = async (context: string, payload: Uint8Array): Promise<string> => {
    const prefix = new TextEncoder().encode(`aerialproof/v1/${context}\0`);
    const msg = new Uint8Array(prefix.length + payload.length);
    msg.set(prefix);
    msg.set(payload, prefix.length);
    return bytesToHex(await ed.signAsync(msg, priv));
  };
  return { priv, pubRaw, spkiDer, pem, keyId, fingerprint, sign };
}

async function buildSignedMultiActorBundle(options?: {
  tamperKeyManifestSig?: boolean;
  omitActorFromKeyManifest?: boolean;
  omitActorPem?: boolean;
  corruptArchiveJson?: boolean;
}): Promise<Uint8Array> {
  const authority = await createTestEd25519Identity();
  const actor = await createTestEd25519Identity();
  const ts = '2026-12-01T10:00:00Z';

  const nodeBody = {
    node_type: 'RawArtifact',
    parent_hashes: [],
    payload: {
      artifact_id: 'ma-raw-1',
      filename: 'frame.jpg',
      byte_size: 4,
      digest: { sha256: 'a'.repeat(64), blake3: 'b'.repeat(64) },
    },
    timestamp_utc: ts,
    actor_id: 'delegated-uav',
    key_id: actor.keyId,
  };
  const nodeHash = await sha256Hex(canonicalizeJcsBytes(nodeBody));
  const nodeSig = await actor.sign('RawArtifact', canonicalizeJcsBytes(nodeBody));
  const nodes = [{ ...nodeBody, node_hash: nodeHash, signature: nodeSig }];
  const leafBytes = canonicalizeJcsBytes(nodes[0]);
  const merkleRoot = await merkleRootHex([leafBytes]);
  const proofs = [await generateMerkleProof([leafBytes], 0)];

  const makeEntry = async (
    id: { keyId: string; pem: string },
    role: string,
    corruptSig = false,
  ) => {
    const unsigned = {
      key_id: id.keyId,
      public_key_pem: id.pem,
      role,
      status: 'active',
      not_before: '2026-01-01T00:00:00Z',
      not_after: '2027-01-01T00:00:00Z',
      revoked_at: null,
    };
    let sig = await authority.sign('key_manifest', canonicalizeJcsBytes(unsigned));
    if (corruptSig) {
      sig = (sig[0] === 'a' ? 'b' : 'a') + sig.slice(1);
    }
    return { ...unsigned, signature: sig };
  };

  const kmEntries = [await makeEntry(authority, 'bundle_signer')];
  if (!options?.omitActorFromKeyManifest) {
    kmEntries.push(await makeEntry(actor, 'worker', Boolean(options?.tamperKeyManifestSig)));
  }
  const keyManifest = {
    schema_version: '1.0',
    authority_key_id: authority.keyId,
    entries: kmEntries,
  };

  const unsignedSth = {
    tree_size: 1,
    root_hash: merkleRoot,
    timestamp_utc: '2026-12-01T10:05:00Z',
    key_id: authority.keyId,
  };
  const sth = {
    ...unsignedSth,
    signature: await authority.sign('sth', canonicalizeJcsBytes(unsignedSth)),
  };
  const sthRecord = {
    history: [sth],
    consistency_proofs: [],
    custody_history: [],
    custody_leaf_hashes: [],
  };

  const payloadMap = new Map<string, Uint8Array>();
  payloadMap.set(
    'dag_nodes.json',
    options?.corruptArchiveJson
      ? new TextEncoder().encode('{broken-json')
      : canonicalizeJcsBytes(nodes),
  );
  payloadMap.set('merkle_proofs.json', canonicalizeJcsBytes(proofs));
  payloadMap.set('key_manifest.json', canonicalizeJcsBytes(keyManifest));
  payloadMap.set('signed_tree_heads.json', canonicalizeJcsBytes(sthRecord));
  payloadMap.set('public_key.pem', new TextEncoder().encode(authority.pem));

  const entries = [];
  for (const [entryPath, data] of Array.from(payloadMap.entries()).sort(([a], [b]) =>
    a.localeCompare(b),
  )) {
    entries.push({
      path: entryPath,
      size: data.length,
      sha256: await sha256Hex(data),
      blake3: await blake3(data),
    });
  }

  const manifest: Record<string, unknown> = {
    schema_version: '2.0',
    bundle_id: 'multi-actor-test-bundle',
    created_at_utc: '2026-12-01T10:05:00Z',
    signer_key_id: authority.keyId,
    merkle_root: merkleRoot,
    node_count: 1,
    node_hashes: [nodeHash],
    key_manifest_sha256: await sha256Hex(payloadMap.get('key_manifest.json')!),
    sth_sha256: await sha256Hex(payloadMap.get('signed_tree_heads.json')!),
    entries,
  };
  if (!options?.omitActorPem) {
    manifest.actor_keys_pem = { [actor.keyId]: actor.pem };
  }

  const bundleSig = await authority.sign('bundle_manifest', canonicalizeJcsBytes(manifest));
  const zip = new JSZip();
  for (const [entryPath, data] of payloadMap.entries()) {
    zip.file(entryPath, data);
  }
  zip.file('manifest.json', canonicalizeJcsBytes(manifest));
  zip.file('bundle.sig', `${bundleSig}\n`);
  return zip.generateAsync({ type: 'uint8array' });
}

const __dirname=path.dirname(fileURLToPath(import.meta.url));
const DEMO_PEM = readFileSync(path.resolve(__dirname, '../../public/demo/public_key.pem'), 'utf8');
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
    const snapshot = JSON.parse(readFileSync(path.resolve(__dirname, '../../public/demo/demo_snapshot.json'), 'utf8'));
    const nodeCount = snapshot.dag.nodes.length;
    const result=await verifyUploadedBundle(demo);
    expect(result.status).toBe('VERIFIED');
    expect(result.verified).toBe(true);
    expect(result.zip_safety_checks_passed).toBe(true);
    expect(result.bundle_signature_valid).toBe(true);
    expect(result.hashes_verified).toBe(nodeCount);
    expect(result.signatures_verified).toBe(nodeCount);
    expect(result.merkle_proofs_verified).toBe(nodeCount);
    expect(result.merkle_proofs_total).toBe(nodeCount);
    expect(result.anchor_status).toBe('absent');
    expect(result.checks.archive_safety).toBe('pass');
    expect(result.checks.bundle_signature).toBe('pass');
    expect(result.checks.dag_integrity).toBe('pass');
    expect(result.checks.merkle_proofs).toBe('pass');
    expect(result.checks.timestamp_anchor).toBe('unavailable');
    expect(result.nodes).toHaveLength(nodeCount);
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

  it('distinguishes embedded-only trust, trusted key match, and trusted key mismatch', async () => {
    const expectedDemoFp = (await parseEd25519SpkiPem(DEMO_PEM)).fingerprint;
    const embeddedOnly = await verifyUploadedBundle(demo);
    expect(embeddedOnly.verified).toBe(true);
    expect(embeddedOnly.signer_key_source).toBe('embedded');
    expect(embeddedOnly.signer_trust_status).toBe('signer_identity_unconfirmed');
    expect(embeddedOnly.signer_trust_label).toBe('Signer identity unconfirmed');
    expect(embeddedOnly.trusted_key_fingerprint).toBeNull();
    expect(embeddedOnly.signer_fingerprint).toBe(expectedDemoFp);

    const matched = await verifyUploadedBundle(demo, { trustedPublicKeyPem: DEMO_PEM });
    expect(matched.verified).toBe(true);
    expect(matched.signer_key_source).toBe('trusted_file');
    expect(matched.signer_trust_status).toBe('trusted_key_matched');
    expect(matched.signer_trust_label).toBe('Matched supplied trusted key');
    expect(matched.trusted_key_fingerprint).toBe(matched.signer_fingerprint);

    const otherKey = await createTestEd25519Identity();
    const mismatch = await verifyUploadedBundle(demo, { trustedPublicKeyPem: otherKey.pem });
    expect(mismatch.verified).toBe(false);
    expect(mismatch.status).toBe('TAMPERED');
    expect(mismatch.signer_key_source).toBe('trusted_file');
    expect(mismatch.signer_trust_status).toBe('trusted_key_mismatch');
    expect(mismatch.signer_trust_label).toBe('Trusted key mismatch');
    expect(mismatch.trusted_key_fingerprint).toBe(otherKey.fingerprint);
    expect(mismatch.signer_fingerprint).not.toBe(otherKey.fingerprint);
  });

  it('never infers remote trust settings from VERIFIED when trust metadata is omitted', () => {
    const omittedTrust = mapApiBundleUploadResponse({
      report: {
        status: 'VERIFIED',
        verified: true,
        bundle_path: 'upload.aproof',
        anchor_status: 'absent',
        bundle_id: 'remote-no-trust-meta',
        signer_key_id: 'a'.repeat(64),
        merkle_root: 'b'.repeat(64),
        node_count: 1,
        bundle_signature_valid: true,
        dag_integrity_valid: true,
        merkle_proofs_valid: true,
        failed_node_hashes: [],
        failed_proof_indices: [],
        failures: [],
      },
      nodes: [],
    });
    expect(omittedTrust.signer_key_source).toBe('unavailable');
    expect(omittedTrust.signer_trust_status).toBe('unavailable');
    expect(omittedTrust.signer_trust_label).toContain('Unavailable');
    expect(omittedTrust.signer_fingerprint).toBe(`sha256:${'a'.repeat(64)}`);

    const explicitEmbedded = mapApiBundleUploadResponse({
      report: {
        status: 'VERIFIED',
        verified: true,
        bundle_path: 'upload.aproof',
        anchor_status: 'absent',
        bundle_id: 'remote-embedded-meta',
        signer_key_id: 'a'.repeat(64),
        signer_fingerprint: `sha256:${'a'.repeat(64)}`,
        signer_key_source: 'embedded',
        signer_trust_status: 'signer_identity_unconfirmed',
        signer_trust_label: 'Signer identity unconfirmed',
        merkle_root: 'b'.repeat(64),
        node_count: 1,
        bundle_signature_valid: true,
        dag_integrity_valid: true,
        merkle_proofs_valid: true,
        failed_node_hashes: [],
        failed_proof_indices: [],
        failures: [],
      },
      nodes: [],
    });
    expect(explicitEmbedded.signer_key_source).toBe('embedded');
    expect(explicitEmbedded.signer_trust_status).toBe('signer_identity_unconfirmed');
    expect(explicitEmbedded.signer_trust_label).toBe('Signer identity unconfirmed');
  });

  it('preserves a shared policy rejection and successful integrity checks', () => {
    const result = mapApiBundleUploadResponse({
      report: {
        status: 'UNTRUSTED',
        verified: false,
        bundle_path: 'upload.aproof',
        bundle_id: 'revoked-signer',
        signer_key_id: 'a'.repeat(64),
        merkle_root: 'b'.repeat(64),
        node_count: 1,
        bundle_signature_valid: true,
        dag_integrity_valid: true,
        merkle_proofs_valid: true,
        signer_key_source: 'embedded',
        signer_trust_status: 'policy_key_revoked',
        checks: { bundle_signature: 'pass', signer_trust_policy: 'fail' },
        failed_node_hashes: [],
        failed_proof_indices: [],
        failures: [{ layer: 'trust', reason: 'Revoked signer', node_hash: null, proof_index: null }],
      },
      nodes: [],
    });
    expect(result.status).toBe('UNTRUSTED');
    expect(result.verified).toBe(false);
    expect(result.checks.bundle_signature).toBe('pass');
    expect(result.checks.signer_trust_policy).toBe('fail');
    expect(result.signer_trust_label).toBe('Revoked signing key rejected by external policy');
  });

  it('recognizes authenticated multi-actor bundles as UNSUPPORTED_SIGNING_PROFILE while keeping rogue or malformed bundles distinct', async () => {
    const validMultiActor = await buildSignedMultiActorBundle();
    const unsupported = await verifyUploadedBundle(validMultiActor);
    expect(unsupported.status).toBe('UNSUPPORTED_SIGNING_PROFILE');
    expect(unsupported.verified).toBe(false);
    expect(unsupported.bundle_signature_valid).toBe(true);
    expect(unsupported.signer_key_source).toBe('embedded');
    expect(unsupported.signer_trust_label).toBe('Signer identity unconfirmed');
    expect(unsupported.unsupported_profile?.profile).toBe('multi_actor');
    expect(unsupported.unsupported_profile?.cli_instructions).toContain('aerialproof-verify');

    // Forged key_manifest authorization or missing actor authorization must report TAMPERED, not unsupported profile.
    const badKeyManifest = await verifyUploadedBundle(
      await buildSignedMultiActorBundle({ tamperKeyManifestSig: true }),
    );
    expect(badKeyManifest.status).toBe('TAMPERED');
    expect(badKeyManifest.unsupported_profile).toBeNull();

    const rogueActor = await verifyUploadedBundle(
      await buildSignedMultiActorBundle({ omitActorFromKeyManifest: true }),
    );
    expect(rogueActor.status).toBe('TAMPERED');
    expect(rogueActor.unsupported_profile).toBeNull();

    const missingPem = await verifyUploadedBundle(
      await buildSignedMultiActorBundle({ omitActorPem: true }),
    );
    expect(missingPem.status).toBe('TAMPERED');
    expect(missingPem.unsupported_profile).toBeNull();

    // Malformed archive content remains INVALID, not UNSUPPORTED_SIGNING_PROFILE.
    const malformed = await verifyUploadedBundle(
      await buildSignedMultiActorBundle({ corruptArchiveJson: true }),
    );
    expect(malformed.status).toBe('INVALID');
    expect(malformed.unsupported_profile).toBeNull();
  });
});
