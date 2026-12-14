import * as ed from '@noble/ed25519';
import { blake3 } from 'hash-wasm';
import JSZip from 'jszip';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { LiveImageInspectionResult } from '../../lib/browserForensics';
import {
  bytesToHex,
  canonicalizeJcsBytes,
  parseEd25519SpkiPem,
  sha256Hex,
} from '../../lib/cryptoVerify';
import { generateMerkleProof, merkleRootHex } from '../../lib/merkle';
import type { OnnxBrowserInspection } from '../../lib/onnxBrowser';
import { LiveInspectTab } from './LiveInspectTab';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const demoBundleBytes = new Uint8Array(
  readFileSync(path.resolve(__dirname, '../../../public/demo/demo_mission.aproof')),
);
const demoSnapshot = JSON.parse(readFileSync(path.resolve(__dirname, '../../../public/demo/demo_snapshot.json'), 'utf8'));
// The shipped bundle exercises real signature and Merkle verification for every demo node.
const bundleVerificationWait = { timeout: 5_000 };

const fakeImage={engine_source:'browser_local',filename:'scene.jpg',format:'JPEG',sha256:'a'.repeat(64),blake3:'b'.repeat(64),width:32,height:24,rgb_data_url:'data:image/jpeg;base64,AA==',ela_data_url:'data:image/png;base64,AA==',srm_data_url:'data:image/png;base64,AA==',ela_label:'Approximate browser ELA (browser JPEG encoder differs from Pillow)',ela_block_max_to_median_ratio:1,srm_noise_inconsistency_ratio:1,patch_sharpness:{p90:12,p50:5,sharp_fraction:0.1},exif:null,exif_status:'absent',container:{format:'JPEG',segments:[],eoi_offset:8,total_bytes:10,trailing_bytes_count:0,accounted_trailing_ranges:[],unaccounted_trailing_ranges:[],dqt_tables:[]},limitations:[]} as LiveImageInspectionResult;
const fakeOnnx={status:'INSPECTED',sha256:'c'.repeat(64),blake3:'d'.repeat(64),byte_size:42,ir_version:8,opset_imports:{'ai.onnx':13},op_histogram:{Add:1},initializers:[{name:'bias',dtype:1,shape:[2]}],inputs:[{name:'x',dtype:1,shape:[1,2]}],outputs:[{name:'y',dtype:1,shape:[1,2]}],external_data_status:'SELF_CONTAINED',inference:{status:'SKIPPED',reason:'non-image input',input_signatures:[],output_signatures:[]}} as OnnxBrowserInspection;

const mocks=vi.hoisted(()=>({inspectImage:vi.fn(),inspectOnnx:vi.fn(),runPyodide:vi.fn()}));
vi.mock('../../lib/browserForensics',()=>({inspectImageInBrowser:mocks.inspectImage}));
vi.mock('../../lib/onnxBrowser',()=>({inspectOnnxModel:mocks.inspectOnnx}));
vi.mock('../../lib/pyodideClient',()=>({getPyodideClient:()=>({runImageForensics:mocks.runPyodide,inspectOnnxModel:vi.fn()}),}));

afterEach(()=>{cleanup();vi.clearAllMocks();vi.unstubAllGlobals();});
describe('Live Inspect Tier 2 controls',()=>{
  it('offers on-demand Pyodide with progress and makes remote upload opt-in with a warning',async()=>{
    mocks.inspectImage.mockResolvedValue(fakeImage);
    mocks.runPyodide.mockImplementation(async(_bytes:string,_digest:string,onProgress:(p:{stage:string;percent:number;message:string})=>void)=>{onProgress({stage:'loading_runtime',percent:5,message:'Loading Pyodide…'});onProgress({stage:'ready',percent:100,message:'ready'});return {...fakeImage,engine_source:'browser_pyodide_worker'};});
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null}/>);
    const file=new File(['jpeg'], 'scene.jpg', {type:'image/jpeg'});Object.defineProperty(file,'arrayBuffer',{value:async()=>new TextEncoder().encode('jpeg').buffer});fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'),{target:{files:[file]}});
    expect(await screen.findByRole('heading', { name: 'scene.jpg' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Original', pressed: true })).toBeTruthy();
    expect(screen.getByText('C2PA · Credential check unavailable')).toBeTruthy();
    expect(screen.queryByText('Bundle integrity verified')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Error level (ELA)' }));
    const comparison = screen.getByRole('slider', { name: 'Comparison split' });
    fireEvent.change(comparison, { target: { value: '27' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gradient residual' }));
    expect((screen.getByRole('slider', { name: 'Comparison split' }) as HTMLInputElement).value).toBe('27');
    fireEvent.click(await screen.findByRole('button',{name:'Run Full Engine (Pyodide)'}));
    await waitFor(()=>expect(mocks.runPyodide).toHaveBeenCalledTimes(1));expect(await screen.findByText(/Pyodide runtime cached/)).toBeTruthy();
    fireEvent.click(screen.getByText('Analysis engine'));
    fireEvent.click(screen.getByRole('button',{name:'Use Remote Engine'}));
    expect(screen.getByRole('alert').textContent).toContain('Your file will be uploaded');expect(screen.getByLabelText('Remote engine URL')).toBeTruthy();
  });
  it('puts a failed credential in the uploaded image review summary', async () => {
    const forensics = demoSnapshot.samples['smp-000'].forensics;
    mocks.inspectImage.mockResolvedValue({
      ...fakeImage,
      forensics: {
        ...forensics,
        flags: [],
        c2pa: { status: 'invalid', detail: 'C2PA reader reported invalid manifest' },
      },
    });
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    upload('credential.jpg');
    const findings = within(await screen.findByRole('complementary', { name: 'Image findings' }));
    expect(findings.getByText('C2PA · Credential check failed')).toBeTruthy();
    expect(findings.getByText('C2PA reader reported invalid manifest')).toBeTruthy();
    expect(findings.getByText(/request the original image/)).toBeTruthy();
    expect(findings.queryByText(/No review flags/)).toBeNull();
  });

  it('accepts ONNX models in the unified dropzone and shows the Tier 1 structural report',async()=>{
    mocks.inspectOnnx.mockResolvedValue({ok:true,result:fakeOnnx});render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null}/>);
    const file=new File(['model'], 'tiny.onnx',{type:'application/octet-stream'});fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'),{target:{files:[file]}});
    expect(await screen.findByText('ONNX Structural Audit')).toBeTruthy();expect(screen.getByText('Deep AST + Weight Merkle (Pyodide)')).toBeTruthy();
    expect(screen.getByText('Browser (native structural audit)')).toBeTruthy();
    expect(screen.getByText(/ONNX Runtime Web/)).toBeTruthy();
    expect(mocks.inspectOnnx).toHaveBeenCalledWith(file);
  });

  it('recovers after an invalid server ONNX upload and labels the returned identity', async () => {
    const reason = 'The ONNX file is empty or has no model graph. Choose a valid .onnx model.';
    const identity = {
      file_sha256: '1'.repeat(64),
      file_blake3: '2'.repeat(64),
      graph_ast_digest: '3'.repeat(64),
      weights_merkle_or_digest: '4'.repeat(64),
    };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: 'INVALID_ONNX', reason } }), { status: 422 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ identity })));
    vi.stubGlobal('fetch', fetchMock);
    render(<LiveInspectTab mode="LIVE ENGINE" apiBaseUrl="http://localhost:8000" />);
    fireEvent.click(screen.getByRole('button', { name: 'Local Python' }));
    upload('empty.onnx', new Uint8Array());
    expect((await screen.findByRole('alert')).textContent).toContain(reason);
    expect(screen.queryByRole('heading', { name: 'Model Identity' })).toBeNull();

    upload('valid.onnx');
    expect(await screen.findByText('Local Python server')).toBeTruthy();
    for (const digest of Object.values(identity)) expect(screen.getByText(digest)).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(Array(2).fill('http://localhost:8000/api/model-audit/upload'));
  });

  it('displays accurate browser verification results for a valid sample bundle and early rejection', { timeout: 15_000 }, async () => {
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);

    const validFile = new File([demoBundleBytes], 'demo_mission.aproof', { type: 'application/zip' });
    Object.defineProperty(validFile, 'arrayBuffer', {
      value: async () => demoBundleBytes.slice().buffer,
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [validFile] },
    });

    expect(await screen.findByText('Bundle integrity verified', {}, bundleVerificationWait)).toBeTruthy();
    expect(screen.getByText('Not applied. Use the offline CLI.')).toBeTruthy();
    expect(screen.getByText('absent')).toBeTruthy();
    const nodeCount = demoSnapshot.dag.nodes.length;
    expect(screen.getByText(`${nodeCount}/${nodeCount}`)).toBeTruthy();
    expect(screen.getAllByText(`${nodeCount} verified`)).toHaveLength(2);
    expect(screen.getAllByText('PASS').length).toBeGreaterThanOrEqual(2);

    const badBytes = new TextEncoder().encode('not-a-zip');
    const badFile = new File([badBytes], 'corrupt.aproof', { type: 'application/zip' });
    Object.defineProperty(badFile, 'arrayBuffer', {
      value: async () => badBytes.slice().buffer,
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [badFile] },
    });

    expect(await screen.findByText('REJECTED_UNSAFE_ARCHIVE')).toBeTruthy();
    const checksHeading = screen.getByRole('heading', { name: 'Cryptographic Checks' });
    const checksCard = checksHeading.parentElement!;
    expect(within(checksCard).getByText('Not checked')).toBeTruthy();
    expect(within(checksCard).getAllByText('Not run').length).toBeGreaterThanOrEqual(5);
    const trustHeading = screen.getByRole('heading', { name: 'Signer & Trust' });
    const trustCard = trustHeading.parentElement!;
    expect(within(trustCard).getAllByText('Not checked').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText(/0 verified/)).toBeNull();
    expect(screen.queryByText('0/0')).toBeNull();
  });

  it('shares result mapping across local and remote Python paths without inferring missing counts', async () => {
    const partialApiPayload = {
      report: {
        status: 'TAMPERED',
        verified: false,
        bundle_path: 'upload.aproof',
        anchor_status: 'anchor present, not verified offline',
        bundle_id: 'bundle-missing-counts',
        signer_key_id: null,
        merkle_root: null,
        node_count: 10,
        bundle_signature_valid: true,
        dag_integrity_valid: false,
        merkle_proofs_valid: true,
        failed_node_hashes: ['badnode1'],
        failed_proof_indices: [],
        failures: [{ layer: 'dag', reason: 'node_hash mismatch', node_hash: 'badnode1', proof_index: null }],
      },
      nodes: [],
    };
    const fetchMock = vi.fn().mockImplementation(async () => ({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(partialApiPayload),
    }));
    vi.stubGlobal('fetch', fetchMock);

    render(<LiveInspectTab mode="LIVE ENGINE" apiBaseUrl="http://127.0.0.1:8000" />);
    fireEvent.click(screen.getByText('Analysis engine'));
    fireEvent.click(screen.getByRole('button', { name: 'Local Python' }));

    const file = new File(['dummy'], 'sample.aproof', { type: 'application/zip' });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [file] },
    });

    expect(await screen.findByText('TAMPERED')).toBeTruthy();
    const checksHeading = screen.getByRole('heading', { name: 'Cryptographic Checks' });
    const checksCard = checksHeading.parentElement!;
    expect(within(checksCard).getByText('anchor present, not verified offline')).toBeTruthy();
    expect(within(checksCard).getAllByText('Unavailable')).toHaveLength(2);
    const trustCard = screen.getByRole('heading', { name: 'Signer & Trust' }).parentElement!;
    expect(
      within(trustCard).getByText('Unavailable (verifier did not report signer trust check)'),
    ).toBeTruthy();
    expect(screen.queryByText(/9 verified/)).toBeNull();
    expect(screen.queryByText(/10\/10/)).toBeNull();

    // Switch to Remote Engine and confirm identical shared mapping for measured partial failures too.
    const measuredEnginePayload = {
      report: {
        ...partialApiPayload.report,
        anchor_status: 'invalid',
        hashes_verified: 9,
        hashes_total: 10,
        signatures_verified: 10,
        signatures_total: 10,
        merkle_proofs_verified: 9,
        merkle_proofs_total: 10,
        checks: {
          archive_safety: 'pass',
          bundle_signature: 'pass',
          payload_inventory: 'fail',
          dag_integrity: 'fail',
          node_hashes: 'fail',
          node_signatures: 'pass',
          signed_tree_head: 'pass',
          merkle_proofs: 'fail',
          timestamp_anchor: 'fail',
        },
      },
      nodes: [],
    };
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(measuredEnginePayload),
    });

    fireEvent.click(screen.getByRole('button', { name: 'Use Remote Engine' }));
    fireEvent.change(screen.getByLabelText('Remote engine URL'), {
      target: { value: 'https://remote.example.test' },
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [file] },
    });

    expect(await screen.findByText('invalid')).toBeTruthy();
    expect(screen.getByText('9/10 verified · FAIL')).toBeTruthy();
    expect(screen.getByText('10 verified')).toBeTruthy();
    expect(screen.getByText('9/10 · FAIL')).toBeTruthy();
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'http://127.0.0.1:8000/api/bundles/verify-upload',
      expect.any(Object),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      'https://remote.example.test/api/bundles/verify-upload',
      expect.any(Object),
    );
  });

  it('displays embedded signer warning, trusted key match and mismatch in browser upload', { timeout: 15_000 }, async () => {
    const demoPem = readFileSync(path.resolve(__dirname, '../../../public/demo/public_key.pem'), 'utf8');
    const expectedDemoFp = (await parseEd25519SpkiPem(demoPem)).fingerprint;
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} intent="bundle" />);

    const validFile = new File([demoBundleBytes], 'demo_mission.aproof', { type: 'application/zip' });
    Object.defineProperty(validFile, 'arrayBuffer', {
      value: async () => demoBundleBytes.slice().buffer,
    });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [validFile] },
    });

    expect(await screen.findByText('Bundle integrity verified', {}, bundleVerificationWait)).toBeTruthy();
    const trustCard = screen.getByRole('heading', { name: 'Signer & Trust' }).parentElement!;
    expect(within(trustCard).getByText('Signer identity unconfirmed')).toBeTruthy();
    expect(within(trustCard).getByText('Embedded in bundle')).toBeTruthy();
    expect(
      within(trustCard).getByText(expectedDemoFp),
    ).toBeTruthy();

    // Supply matching PEM
    const pemFile = new File([demoPem], 'public_key.pem', { type: 'application/x-pem-file' });
    Object.defineProperty(pemFile, 'text', { value: async () => demoPem });
    fireEvent.change(screen.getByLabelText('Choose trusted public key PEM'), {
      target: { files: [pemFile] },
    });
    await screen.findByText('Trusted key: public_key.pem');

    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [validFile] },
    });
    expect(await screen.findByText('Bundle integrity verified', {}, bundleVerificationWait)).toBeTruthy();
    const matchedTrustCard = screen.getByRole('heading', { name: 'Signer & Trust' }).parentElement!;
    expect(within(matchedTrustCard).getByText('Matched supplied trusted key')).toBeTruthy();
    expect(within(matchedTrustCard).getByText('Trusted key fingerprint')).toBeTruthy();

    // Supply different valid PEM -> Trusted key mismatch
    const kp = (await globalThis.crypto.subtle.generateKey('Ed25519', true, ['sign', 'verify'])) as CryptoKeyPair;
    const spki = new Uint8Array(await globalThis.crypto.subtle.exportKey('spki', kp.publicKey));
    const b64 = Buffer.from(spki).toString('base64');
    const otherPem = `-----BEGIN PUBLIC KEY-----\n${b64}\n-----END PUBLIC KEY-----\n`;
    const otherPemFile = new File([otherPem], 'other.pem', { type: 'application/x-pem-file' });
    Object.defineProperty(otherPemFile, 'text', { value: async () => otherPem });
    fireEvent.change(screen.getByLabelText('Choose trusted public key PEM'), {
      target: { files: [otherPemFile] },
    });
    await screen.findByText('Trusted key: other.pem');

    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
      target: { files: [validFile] },
    });
    expect(await screen.findByText('TAMPERED')).toBeTruthy();
    const mismatchTrustCard = screen.getByRole('heading', { name: 'Signer & Trust' }).parentElement!;
    expect(within(mismatchTrustCard).getByText('Trusted key mismatch')).toBeTruthy();
  });

  it('renders dedicated unsupported signing profile notice with CLI instructions for multi-actor bundles', async () => {
    const spkiPrefix = Uint8Array.from([0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00]);
    const mkKey = async () => {
      const priv = ed.utils.randomPrivateKey();
      const pubRaw = await ed.getPublicKeyAsync(priv);
      const spki = new Uint8Array(spkiPrefix.length + pubRaw.length);
      spki.set(spkiPrefix);
      spki.set(pubRaw, spkiPrefix.length);
      const pem = `-----BEGIN PUBLIC KEY-----\n${Buffer.from(spki).toString('base64')}\n-----END PUBLIC KEY-----\n`;
      const keyId = await sha256Hex(spki);
      const sign = async (ctx: string, payload: Uint8Array) => {
        const prefix = new TextEncoder().encode(`aerialproof/v1/${ctx}\0`);
        const msg = new Uint8Array(prefix.length + payload.length);
        msg.set(prefix);
        msg.set(payload, prefix.length);
        return bytesToHex(await ed.signAsync(msg, priv));
      };
      return { keyId, pem, sign };
    };
    const auth = await mkKey();
    const actor = await mkKey();
    const nodeBody = {
      node_type: 'RawArtifact',
      parent_hashes: [],
      payload: { artifact_id: 'ui-ma', filename: 'x.jpg', byte_size: 1, digest: { sha256: 'a'.repeat(64), blake3: 'b'.repeat(64) } },
      timestamp_utc: '2026-12-01T10:00:00Z',
      actor_id: 'uav-worker',
      key_id: actor.keyId,
    };
    const nodeHash = await sha256Hex(canonicalizeJcsBytes(nodeBody));
    const nodes = [{ ...nodeBody, node_hash: nodeHash, signature: await actor.sign('RawArtifact', canonicalizeJcsBytes(nodeBody)) }];
    const leaf = canonicalizeJcsBytes(nodes[0]);
    const merkleRoot = await merkleRootHex([leaf]);
    const proofs = [await generateMerkleProof([leaf], 0)];
    const mkKm = async (id: { keyId: string; pem: string }, role: string) => {
      const u = { key_id: id.keyId, public_key_pem: id.pem, role, status: 'active', not_before: '2026-01-01T00:00:00Z', not_after: '2027-01-01T00:00:00Z', revoked_at: null };
      return { ...u, signature: await auth.sign('key_manifest', canonicalizeJcsBytes(u)) };
    };
    const keyManifest = { schema_version: '1.0', authority_key_id: auth.keyId, entries: [await mkKm(auth, 'bundle_signer'), await mkKm(actor, 'worker')] };
    const uSth = { tree_size: 1, root_hash: merkleRoot, timestamp_utc: '2026-12-01T10:05:00Z', key_id: auth.keyId };
    const sthRecord = { history: [{ ...uSth, signature: await auth.sign('sth', canonicalizeJcsBytes(uSth)) }], consistency_proofs: [], custody_history: [], custody_leaf_hashes: [] };
    const map = new Map<string, Uint8Array>([
      ['dag_nodes.json', canonicalizeJcsBytes(nodes)],
      ['key_manifest.json', canonicalizeJcsBytes(keyManifest)],
      ['merkle_proofs.json', canonicalizeJcsBytes(proofs)],
      ['public_key.pem', new TextEncoder().encode(auth.pem)],
      ['signed_tree_heads.json', canonicalizeJcsBytes(sthRecord)],
    ]);
    const entries = await Promise.all(
      Array.from(map.entries()).sort(([a], [b]) => a.localeCompare(b)).map(async ([p, data]) => ({
        path: p, size: data.length, sha256: await sha256Hex(data), blake3: await blake3(data),
      })),
    );
    const manifest = {
      schema_version: '2.0', bundle_id: 'ui-multi-actor', created_at_utc: '2026-12-01T10:05:00Z',
      signer_key_id: auth.keyId, merkle_root: merkleRoot, node_count: 1, node_hashes: [nodeHash],
      key_manifest_sha256: await sha256Hex(map.get('key_manifest.json')!),
      sth_sha256: await sha256Hex(map.get('signed_tree_heads.json')!),
      actor_keys_pem: { [actor.keyId]: actor.pem }, entries,
    };
    const zip = new JSZip();
    for (const [p, data] of map.entries()) zip.file(p, data);
    zip.file('manifest.json', canonicalizeJcsBytes(manifest));
    zip.file('bundle.sig', `${await auth.sign('bundle_manifest', canonicalizeJcsBytes(manifest))}\n`);
    const bytes = await zip.generateAsync({ type: 'uint8array' });

    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} intent="bundle" />);
    const file = new File([bytes.slice()], 'multi_actor.aproof', { type: 'application/zip' });
    Object.defineProperty(file, 'arrayBuffer', { value: async () => bytes.slice().buffer });
    fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), { target: { files: [file] } });

    expect(await screen.findByText('Unsupported signing profile')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Unsupported signing profile in browser' })).toBeTruthy();
    expect(screen.getByText(/\.venv\/bin\/aerialproof-verify/)).toBeTruthy();
  });
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((ok, fail) => { resolve = ok; reject = fail; });
  return { promise, resolve, reject };
}

function upload(filename: string, bytes = new TextEncoder().encode(filename)) {
  const file = new File([bytes.slice()], filename);
  Object.defineProperty(file, 'arrayBuffer', { value: async () => bytes.slice().buffer });
  fireEvent.change(screen.getByLabelText('Choose image, aproof bundle, or ONNX model'), {
    target: { files: [file] },
  });
}

describe('inspection request ownership', () => {
  it.each(['result', 'error'])('keeps file B when file A delivers a late %s', async terminal => {
    const first = deferred<LiveImageInspectionResult>();
    const second = deferred<LiveImageInspectionResult>();
    mocks.inspectImage.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    upload('a.jpg');
    upload('b.jpg');

    await act(async () => second.resolve({ ...fakeImage, sha256: '2'.repeat(64) }));
    expect(screen.getByRole('heading', { name: 'b.jpg' })).toBeTruthy();
    await act(async () => {
      if (terminal === 'result') first.resolve({ ...fakeImage, sha256: '1'.repeat(64) });
      else first.reject(new Error('obsolete failure'));
    });
    expect(screen.getByRole('heading', { name: 'b.jpg' })).toBeTruthy();
    expect(screen.getByText('2'.repeat(64))).toBeTruthy();
    expect(screen.queryByText('1'.repeat(64))).toBeNull();
    expect(screen.queryByText('obsolete failure')).toBeNull();
    expect(screen.getByRole('status').textContent).toBe('Inspection complete for b.jpg.');
  });

  it('aborts a switched engine request and does not upload the previous file on remote opt-in', async () => {
    const local = deferred<Response>();
    const fetchMock = vi.fn().mockReturnValue(local.promise);
    vi.stubGlobal('fetch', fetchMock);
    mocks.inspectImage.mockResolvedValue({ ...fakeImage, sha256: '3'.repeat(64) });
    const { unmount } = render(<LiveInspectTab mode="LIVE ENGINE" apiBaseUrl="http://localhost:8000" />);
    fireEvent.click(screen.getByRole('button', { name: 'Local Python' }));
    upload('local.jpg');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const signal = fetchMock.mock.calls[0]![1].signal as AbortSignal;
    fireEvent.click(screen.getByRole('button', { name: 'Browser' }));
    expect(signal.aborted).toBe(true);
    upload('browser.jpg');
    await screen.findByRole('heading', { name: 'browser.jpg' });

    await act(async () => local.resolve(new Response(JSON.stringify(fakeImage))));
    expect(screen.getByRole('heading', { name: 'browser.jpg' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'local.jpg' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Use Remote Engine' }));
    fireEvent.change(screen.getByLabelText('Remote engine URL'), {
      target: { value: 'https://remote.example.test' },
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const pending = deferred<Response>();
    fetchMock.mockReturnValueOnce(pending.promise);
    upload('remote.jpg');
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const remoteSignal = fetchMock.mock.calls[1]![1].signal as AbortSignal;
    unmount();
    expect(remoteSignal.aborted).toBe(true);
    await act(async () => pending.reject(new Error('aborted upload')));
  });

  it.each(['result', 'error'])('ignores Pyodide progress and a late %s after switching to a bundle', async terminal => {
    const pyodide = deferred<LiveImageInspectionResult>();
    mocks.inspectImage.mockResolvedValue(fakeImage);
    mocks.runPyodide.mockReturnValue(pyodide.promise);
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    upload('a.jpg');
    await screen.findByRole('heading', { name: 'a.jpg' });
    fireEvent.click(screen.getByRole('button', { name: 'Run Full Engine (Pyodide)' }));
    await waitFor(() => expect(mocks.runPyodide).toHaveBeenCalledTimes(1));

    const [, , lateProgress, signal] = mocks.runPyodide.mock.calls[0]!;
    upload('b.aproof', demoBundleBytes);
    expect(signal.aborted).toBe(true);
    await screen.findByText('Bundle integrity verified', {}, bundleVerificationWait);

    await act(async () => {
      lateProgress({ stage: 'ready', percent: 100, message: 'obsolete progress' });
      if (terminal === 'result') pyodide.resolve({ ...fakeImage, engine_source: 'browser_pyodide_worker' });
      else pyodide.reject(new Error('obsolete Pyodide failure'));
    });
    expect(screen.getByText('Bundle integrity verified')).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'a.jpg' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Run Full Engine|Retry Pyodide/ })).toBeNull();
    expect(screen.queryByText(/obsolete|runtime cached/)).toBeNull();
  });

  it('aborts pending work and clears image-only controls when intent switches from image to bundle', async () => {
    const pyodide = deferred<LiveImageInspectionResult>();
    mocks.inspectImage.mockResolvedValue(fakeImage);
    mocks.runPyodide.mockReturnValue(pyodide.promise);
    const { rerender } = render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} intent="image" />);
    upload('a.jpg');
    await screen.findByRole('heading', { name: 'a.jpg' });
    fireEvent.click(screen.getByRole('button', { name: 'Run Full Engine (Pyodide)' }));
    await waitFor(() => expect(mocks.runPyodide).toHaveBeenCalledTimes(1));
    const signal = mocks.runPyodide.mock.calls[0]![3] as AbortSignal;

    rerender(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} intent="bundle" />);
    expect(signal.aborted).toBe(true);
    expect(screen.queryByRole('heading', { name: 'a.jpg' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Run Full Engine|Retry Pyodide/ })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Drop an .aproof bundle here' })).toBeTruthy();
  });

  it('cancels the sample download when the user chooses a file', async () => {
    const sample = deferred<Response>();
    const fetchMock = vi.fn().mockReturnValue(sample.promise);
    vi.stubGlobal('fetch', fetchMock);
    mocks.inspectImage.mockResolvedValue(fakeImage);
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    fireEvent.click(screen.getByRole('button', { name: 'Load sample bundle' }));
    const signal = fetchMock.mock.calls[0]![1].signal as AbortSignal;
    upload('current.jpg');
    expect(signal.aborted).toBe(true);
    await screen.findByRole('heading', { name: 'current.jpg' });
    await act(async () => sample.resolve(new Response(demoBundleBytes.slice())));
    expect(screen.getByRole('heading', { name: 'current.jpg' })).toBeTruthy();
    expect(screen.queryByText('Bundle integrity verified')).toBeNull();
  });

  it('keeps the current request busy when a superseded request finishes', async () => {
    const first = deferred<LiveImageInspectionResult>();
    const second = deferred<LiveImageInspectionResult>();
    mocks.inspectImage.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    upload('a.jpg');
    upload('b.jpg');
    await act(async () => first.reject(new Error('obsolete failure')));
    expect(screen.getByRole('status').textContent).toBe('Inspecting file…');
    expect(screen.queryByRole('alert')).toBeNull();
    await act(async () => second.resolve(fakeImage));
    expect(screen.getByRole('heading', { name: 'b.jpg' })).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('Inspection complete for b.jpg.');
  });

  it('keeps the browser result on Pyodide failure and retries the same file', async () => {
    mocks.inspectImage.mockResolvedValue(fakeImage);
    mocks.runPyodide.mockRejectedValueOnce(new Error('CDN unavailable'))
      .mockResolvedValueOnce({ ...fakeImage, filename: 'worker-placeholder', sha256: '4'.repeat(64) });
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    upload('selected.jpg');
    await screen.findByRole('heading', { name: 'selected.jpg' });
    fireEvent.click(screen.getByRole('button', { name: 'Run Full Engine (Pyodide)' }));
    expect((await screen.findByRole('alert')).textContent).toContain('CDN unavailable');
    expect(screen.getByText(fakeImage.sha256)).toBeTruthy();

    const retry = screen.getByRole('button', { name: 'Retry Pyodide for selected.jpg' });
    retry.focus();
    fireEvent.click(retry);
    expect(await screen.findByText('4'.repeat(64))).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'selected.jpg' })).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(mocks.runPyodide.mock.calls[0]![1]).toBe(mocks.runPyodide.mock.calls[1]![1]);
    expect(document.activeElement).toBe(retry);
  });

  it('identifies engine source and completed vs unavailable checks across browser, FastAPI, and Pyodide results', async () => {
    const snapshot = JSON.parse(
      readFileSync(path.resolve(__dirname, '../../../public/demo/demo_snapshot.json'), 'utf8'),
    );
    const fullForensics = snapshot.samples['smp-000'].forensics;

    // 1. Browser-native result
    mocks.inspectImage.mockResolvedValueOnce(fakeImage);
    render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null} />);
    upload('browser_sample.jpg');
    expect(await screen.findByText(/Engine: Browser \(native\)/)).toBeTruthy();
    let findings = within(screen.getByRole('complementary', { name: 'Image findings' }));
    expect(findings.getByText('SHA-256 and BLAKE3 file digests')).toBeTruthy();
    expect(findings.getByText('Approximate ELA and gradient overlays')).toBeTruthy();
    expect(findings.getByText('Approximate Laplacian patch sharpness')).toBeTruthy();
    expect(findings.getByText('C2PA · Credential check unavailable')).toBeTruthy();
    expect(findings.getByText('Perceptual hashes (dHash / pHash)')).toBeTruthy();
    expect(findings.getByText(/ELA and SRM to locate areas for review/)).toBeTruthy();

    // 2. Pyodide WASM worker result
    mocks.runPyodide.mockResolvedValueOnce({
      ...fakeImage,
      engine_source: 'browser_pyodide_worker',
      ela_label: 'Full AerialProof Python ELA (Pyodide)',
      forensics: { ...fullForensics, kinematics: null },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Run Full Engine (Pyodide)' }));
    expect(await screen.findByText(/Engine: Python in browser \(Pyodide\)/)).toBeTruthy();
    findings = within(screen.getByRole('complementary', { name: 'Image findings' }));
    expect(findings.getByText('SHA-256 and BLAKE3 file digests')).toBeTruthy();
    expect(findings.getByText('Full Python ELA and SRM overlays')).toBeTruthy();
    expect(findings.getByText('Patch sharpness and exposure quality')).toBeTruthy();
    expect(findings.getByText('Perceptual hashes (dHash / pHash)')).toBeTruthy();
    expect(findings.getByText('Flight telemetry kinematics')).toBeTruthy();

    // 3. Local Python FastAPI result (omits BLAKE3)
    cleanup();
    const fetchMock = vi.fn().mockResolvedValueOnce({
      ok: true,
      status: 200,
      text: async () =>
        JSON.stringify({
          ...fakeImage,
          engine_source: 'local_python_fastapi',
          sha256: await sha256Hex(new TextEncoder().encode('api_sample.jpg')),
          blake3: undefined,
          ela_label: 'Python engine ELA (Pillow JPEG encoder)',
          forensics: { ...fullForensics, kinematics: null },
        }),
    });
    vi.stubGlobal('fetch', fetchMock);
    render(<LiveInspectTab mode="LIVE ENGINE" apiBaseUrl="http://127.0.0.1:8000" />);
    fireEvent.click(screen.getByText('Analysis engine'));
    fireEvent.click(screen.getByRole('button', { name: 'Local Python' }));
    upload('api_sample.jpg');
    expect(await screen.findByText(/Engine: Python server/)).toBeTruthy();
    findings = within(screen.getByRole('complementary', { name: 'Image findings' }));
    expect(findings.getByText('SHA-256 file digest')).toBeTruthy();
    expect(findings.getByText('Full Python ELA and SRM overlays')).toBeTruthy();
    expect(findings.getByText('BLAKE3 digest')).toBeTruthy();
    expect(findings.getByText('Flight telemetry kinematics')).toBeTruthy();
  });
});

it('rejects a server report for a different file and never enables export',async()=>{
  const result={...fakeImage,engine_source:'local_python_fastapi',forensics:demoSnapshot.samples['smp-000'].forensics};
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify(result))))
  render(<LiveInspectTab mode="LIVE ENGINE" apiBaseUrl="http://localhost:8000"/>)
  fireEvent.click(screen.getByText('Analysis engine'))
  fireEvent.click(screen.getByRole('button',{name:'Local Python'}))
  upload('different.jpg')
  expect((await screen.findByRole('alert')).textContent).toContain('digest does not match')
  expect(screen.queryByRole('button',{name:'Report preview'})).toBeNull()
})

it('cancels analysis and discards a late result after removal',async()=>{
  const pending=deferred<LiveImageInspectionResult>()
  mocks.inspectImage.mockReturnValueOnce(pending.promise)
  render(<LiveInspectTab mode="STATIC DEMO" apiBaseUrl={null}/>)
  upload('private.jpg')
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}))
  fireEvent.click(screen.getByRole('button',{name:'Remove'}))
  await act(async()=>pending.resolve(fakeImage))
  expect(screen.queryByText(/private.jpg/)).toBeNull()
  expect(screen.queryByRole('button',{name:'Report preview'})).toBeNull()
})
