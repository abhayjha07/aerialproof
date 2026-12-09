import * as ed from '@noble/ed25519';
import { blake3 } from 'hash-wasm';
import { canonicalizeJcsBytes } from './jcs';
export { canonicalizeJcs, canonicalizeJcsBytes, parseStrictJson } from './jcs';
import type {
  DAGResponse,
  MerkleProof,
  ProvenanceNode,
  TamperType,
} from '../types/aerialproof';

const HEX64_RE = /^[0-9a-f]{64}$/;
const HEX128_RE = /^[0-9a-f]{128}$/;

// ASN.1 DER SubjectPublicKeyInfo prefix for Ed25519 (OID 1.3.101.112, 32-byte key):
// 30 2a 30 05 06 03 2b 65 70 03 21 00
const ED25519_SPKI_PREFIX = Uint8Array.from([
  0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00,
]);

const textEncoder = new TextEncoder();
const ED25519_ORDER = BigInt('0x1000000000000000000000000000000014def9dea2f79cd65812631a5cf5d3ed');
const ED25519_FIELD = BigInt('0x7fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffed');
const SMALL_ORDER_KEYS = new Set(['01'+'00'.repeat(31),'c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a','00'.repeat(31)+'80','26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05','ec'+'ff'.repeat(30)+'7f','26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85','00'.repeat(32),'c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa']);
const signatureMessage = (context: string, payload: Uint8Array) => {
  if (!/^[A-Za-z0-9_]+$/.test(context)) throw new Error('Invalid signature context');
  const prefix = textEncoder.encode(`aerialproof/v1/${context}\0`);
  const out = new Uint8Array(prefix.length + payload.length); out.set(prefix); out.set(payload, prefix.length); return out;
};

export async function blake3Hex(data: Uint8Array): Promise<string> { return blake3(data); }

export async function verifyDualDigest(data: Uint8Array, digest: { sha256?: unknown; blake3?: unknown }): Promise<boolean> {
  try {
    if (typeof digest.sha256 !== 'string' || typeof digest.blake3 !== 'string' || !HEX64_RE.test(digest.sha256) || !HEX64_RE.test(digest.blake3)) return false;
    return await sha256Hex(data) === digest.sha256 && await blake3Hex(data) === digest.blake3;
  } catch { return false; }
}

export function hasValidDualDigests(value: unknown): boolean {
  if (Array.isArray(value)) return value.every(hasValidDualDigests);
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    if ('sha256' in record || 'blake3' in record) {
      if (typeof record.sha256 !== 'string' || typeof record.blake3 !== 'string' || !HEX64_RE.test(record.sha256) || !HEX64_RE.test(record.blake3)) return false;
    }
    return Object.values(record).every(hasValidDualDigests);
  }
  return true;
}

export const KEY_FINGERPRINT_FORMAT = 'sha256-spki-der-hex';
export const KEY_FINGERPRINT_PREFIX = 'sha256:';
export const KEY_FINGERPRINT_SPEC = 'SHA-256 of canonical 44-byte X.509 SPKI DER Ed25519 public key';

export function formatKeyIdFingerprint(keyId: string): string {
  const normalized = keyId.trim().toLowerCase();
  if (!HEX64_RE.test(normalized)) {
    throw new Error(`Expected 64-char hex SHA-256 key_id, got ${keyId}`);
  }
  return `${KEY_FINGERPRINT_PREFIX}${normalized}`;
}

export function tryFormatKeyIdFingerprint(keyId: string | null | undefined): string | null {
  if (!keyId) return null;
  const normalized = keyId.trim().toLowerCase();
  return HEX64_RE.test(normalized) ? `${KEY_FINGERPRINT_PREFIX}${normalized}` : null;
}

export interface ParsedEd25519Key {
  rawPublicKey: Uint8Array;
  spkiDer: Uint8Array;
  keyId: string;
  fingerprint: string;
}

export interface ClientVerificationFailure {
  layer: 'signature' | 'dag' | 'merkle' | 'key';
  node_hash: string | null;
  node_type: string | null;
  proof_index: number | null;
  expected_hash: string | null;
  actual_hash: string | null;
  reason: string;
}

export interface ClientVerificationReport {
  verified: boolean;
  status: 'VERIFIED' | 'TAMPERED';
  duration_ms: number;
  node_count: number;
  signatures_verified: number | null;
  hashes_verified: number | null;
  merkle_proofs_verified: number | null;
  merkle_proofs_total: number;
  dag_acyclic: boolean | null;
  trusted_key_id: string;
  merkle_root: string | null;
  failed_node_hashes: string[];
  downstream_affected_hashes: string[];
  failed_proof_indices: number[];
  failures: ClientVerificationFailure[];
}

export async function verifyBundleManifestLocally(manifest: unknown, signatureHex: string, pubkeyPem: string, keyManifest?: unknown): Promise<{ verified: boolean; reason: string }> {
  try {
    const parsed = await parseEd25519SpkiPem(pubkeyPem);
    if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) return { verified: false, reason: 'Manifest must be a JSON object' };
    const record = manifest as Record<string, unknown>;
    if (record.signer_key_id !== parsed.keyId) return { verified: false, reason: 'Manifest signer_key_id does not match embedded public key' };
    if (!/^[0-9a-f]{128}$/i.test(signatureHex)) return { verified: false, reason: 'Malformed bundle.sig Ed25519 hex encoding' };
    const valid = await verifyDomainSignature(parsed.rawPublicKey, canonicalizeJcsBytes(manifest), signatureHex, 'bundle_manifest');
    if (!valid) return {verified:false,reason:'Invalid bundle signature'};
    if (!keyManifest || typeof keyManifest !== 'object' || !Array.isArray((keyManifest as { entries?: unknown }).entries)) return { verified: false, reason: 'Missing or malformed key_manifest.json' };
    if (await sha256Hex(canonicalizeJcsBytes(keyManifest)) !== record.key_manifest_sha256) return { verified: false, reason: 'key_manifest.json digest does not match signed manifest' };
    if (!(await verifyKeyManifestEntryLocally(keyManifest, parsed.rawPublicKey, parsed.keyId, parsed.keyId, String(record.created_at_utc ?? '')))) return { verified: false, reason: 'key_manifest.json signature or signer validity failed' };
    return valid ? { verified: true, reason: 'Bundle manifest Ed25519 signature verified' } : { verified: false, reason: 'bundle.sig Ed25519 signature verification failed' };
  } catch (err) {
    return { verified: false, reason: err instanceof Error ? err.message : 'Unable to verify bundle manifest signature' };
  }
}

export async function verifyKeyManifestEntryLocally(manifest: unknown, authorityPublicKey: Uint8Array, authorityKeyId: string, keyId: string, timestamp: string): Promise<boolean> {
  try {
    if (!manifest || typeof manifest !== 'object') return false;
    const record = manifest as { authority_key_id?: unknown; entries?: unknown };
    if (record.authority_key_id !== authorityKeyId || !Array.isArray(record.entries)) return false;
    const entry = record.entries.find((item) => item && typeof item === 'object' && (item as { key_id?: unknown }).key_id === keyId) as Record<string, unknown> | undefined;
    if (!entry || typeof entry.signature !== 'string' || typeof entry.public_key_pem !== 'string') return false;
    const parsed = await parseEd25519SpkiPem(entry.public_key_pem);
    if (parsed.keyId !== keyId) return false;
    const unsigned = { ...entry }; delete unsigned.signature;
    if (!(await verifyDomainSignature(authorityPublicKey, canonicalizeJcsBytes(unsigned), entry.signature, 'key_manifest'))) return false;
    const isUtcTimestamp = (value: unknown): value is string => typeof value === 'string'
      && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$/.test(value)
      && Number.isFinite(Date.parse(value));
    if (!['active', 'rotated', 'revoked'].includes(String(entry.status))) return false;
    if (!isUtcTimestamp(timestamp) || !isUtcTimestamp(entry.not_before) || !isUtcTimestamp(entry.not_after)) return false;
    if (entry.revoked_at != null && !isUtcTimestamp(entry.revoked_at)) return false;
    const ts = Date.parse(timestamp); const before = Date.parse(entry.not_before); const after = Date.parse(entry.not_after);
    if (ts < before || ts > after || entry.status === 'revoked' && entry.revoked_at == null) return false;
    if (entry.revoked_at != null && ts >= Date.parse(entry.revoked_at)) return false;
    return true;
  } catch { return false; }
}

export async function verifyDomainSignature(publicKey: Uint8Array, payload: Uint8Array, signatureHex: string, context: string): Promise<boolean> {
  return verifyEd25519Raw(publicKey, signatureMessage(context, payload), signatureHex);
}

export async function verifyEd25519Raw(publicKey: Uint8Array, payload: Uint8Array, signatureHex: string): Promise<boolean> {
  if (!HEX128_RE.test(signatureHex) || publicKey.length !== 32) return false;
  try {
    const signature = hexToBytes(signatureHex);
    if (SMALL_ORDER_KEYS.has(bytesToHex(publicKey))) return false;
    const r = signature.slice(0,32); const y = BigInt(`0x${bytesToHex(r.slice().reverse())}`) & ((1n<<255n)-1n);
    if (y >= ED25519_FIELD || (y === 1n || y === ED25519_FIELD - 1n) && (r[31]! & 0x80)!==0) return false;
    const s = signature.slice(32);
    let scalar = 0n; for (let i = s.length - 1; i >= 0; i -= 1) scalar = (scalar << 8n) + BigInt(s[i]!);
    if (scalar >= ED25519_ORDER) return false;
    return await ed.verifyAsync(signature, payload, publicKey, { zip215: false });
  } catch { return false; }
}

export interface LocalTamperSimulation {
  mutatedDag: DAGResponse;
  targetNodeHash: string | null;
  description: string;
}

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  const buf = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(buf).set(bytes);
  return buf;
}

export function bytesToHex(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i += 1) {
    const b = bytes[i] ?? 0;
    out += b.toString(16).padStart(2, '0');
  }
  return out;
}

export function hexToBytes(hex: string): Uint8Array {
  const clean = hex.trim().toLowerCase();
  if (clean.length % 2 !== 0 || !/^[0-9a-f]*$/.test(clean)) {
    throw new Error('Invalid hexadecimal byte string');
  }
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i += 1) {
    out[i] = Number.parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

export async function sha256(data: Uint8Array): Promise<Uint8Array> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) {
    throw new Error('Web Crypto API (crypto.subtle) is unavailable in this environment');
  }
  const digest = await subtle.digest('SHA-256', toArrayBuffer(data));
  return new Uint8Array(digest);
}

export async function sha256Hex(data: Uint8Array): Promise<string> {
  return bytesToHex(await sha256(data));
}

function decodeBase64(b64: string): Uint8Array {
  const clean = b64.replace(/\s+/g, '');
  const bin = globalThis.atob(clean);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    out[i] = bin.charCodeAt(i);
  }
  return out;
}

/**
 * Parse a SubjectPublicKeyInfo PEM Ed25519 public key into its raw 32-byte key and SPKI key_id.
 */
export async function parseEd25519SpkiPem(pem: string): Promise<ParsedEd25519Key> {
  const beginMarker = '-----BEGIN PUBLIC KEY-----';
  const endMarker = '-----END PUBLIC KEY-----';
  const start = pem.indexOf(beginMarker);
  const end = pem.indexOf(endMarker);
  if (start === -1 || end === -1 || end <= start) {
    throw new Error('Invalid SPKI PEM format: missing BEGIN/END PUBLIC KEY boundaries');
  }
  const b64Body = pem.slice(start + beginMarker.length, end);
  const spkiDer = decodeBase64(b64Body);
  if (spkiDer.length !== 44) {
    throw new Error(`Expected 44-byte Ed25519 SPKI DER payload, got ${spkiDer.length} bytes`);
  }
  for (let i = 0; i < ED25519_SPKI_PREFIX.length; i += 1) {
    if (spkiDer[i] !== ED25519_SPKI_PREFIX[i]) {
      throw new Error('SPKI DER header does not match Ed25519 OID (1.3.101.112)');
    }
  }
  const rawPublicKey = spkiDer.slice(ED25519_SPKI_PREFIX.length);
  const keyId = await sha256Hex(spkiDer);
  const fingerprint = formatKeyIdFingerprint(keyId);
  return { rawPublicKey, spkiDer, keyId, fingerprint };
}

export async function computeSpkiFingerprint(spkiDer: Uint8Array): Promise<string> {
  return formatKeyIdFingerprint(await sha256Hex(spkiDer));
}

function concatBytes(prefixByte: number, a: Uint8Array, b?: Uint8Array): Uint8Array {
  const out = new Uint8Array(1 + a.length + (b ? b.length : 0));
  out[0] = prefixByte;
  out.set(a, 1);
  if (b) {
    out.set(b, 1 + a.length);
  }
  return out;
}

function largestPowerOfTwoLessThan(n: number): number {
  let bit = 1;
  while (bit * 2 < n) {
    bit *= 2;
  }
  return bit;
}

function expectedMerkleDirections(index: number, treeSize: number): boolean[] {
  if (treeSize < 1 || index < 0 || index >= treeSize) {
    throw new Error(`Invalid Merkle coordinates (index=${index}, tree_size=${treeSize})`);
  }
  const dirs: boolean[] = [];
  let idx = index;
  let size = treeSize;
  while (size > 1) {
    const k = largestPowerOfTwoLessThan(size);
    if (idx < k) {
      dirs.push(false);
      size = k;
    } else {
      dirs.push(true);
      idx -= k;
      size -= k;
    }
  }
  dirs.reverse();
  return dirs;
}

/**
 * Stateless RFC 6962 domain-separated Merkle inclusion proof verification (`0x00` leaf, `0x01` internal).
 */
export async function verifyMerkleProof(
  leafBytes: Uint8Array,
  proof: MerkleProof,
  expectedRootHex: string,
): Promise<{ valid: boolean; recomputedLeafHash: string; recomputedRootHex: string | null; reason?: string }> {
  if (!HEX64_RE.test(expectedRootHex)) {
    return {
      valid: false,
      recomputedLeafHash: '',
      recomputedRootHex: null,
      reason: 'Expected Merkle root is not a valid 64-char hex SHA-256 digest',
    };
  }
  let dirs: boolean[];
  try {
    dirs = expectedMerkleDirections(proof.leaf_index, proof.tree_size);
  } catch (err) {
    return {
      valid: false,
      recomputedLeafHash: '',
      recomputedRootHex: null,
      reason: err instanceof Error ? err.message : 'Invalid Merkle proof tree coordinates',
    };
  }

  const leafDigest = await sha256(concatBytes(0x00, leafBytes));
  const recomputedLeafHash = bytesToHex(leafDigest);
  if (recomputedLeafHash !== proof.leaf_hash) {
    return {
      valid: false,
      recomputedLeafHash,
      recomputedRootHex: null,
      reason: `Leaf digest mismatch (${recomputedLeafHash.slice(0, 12)}... != proof.leaf_hash ${proof.leaf_hash.slice(0, 12)}...)`,
    };
  }

  if (proof.steps.length !== dirs.length) {
    return {
      valid: false,
      recomputedLeafHash,
      recomputedRootHex: null,
      reason: `Merkle proof step count mismatch (${proof.steps.length} vs expected ${dirs.length})`,
    };
  }

  let current = leafDigest;
  for (let i = 0; i < proof.steps.length; i += 1) {
    const step = proof.steps[i];
    if (!step || !HEX64_RE.test(step.sibling_hash) || step.is_left_sibling !== dirs[i]) {
      return {
        valid: false,
        recomputedLeafHash,
        recomputedRootHex: null,
        reason: `Malformed Merkle step orientation or sibling hash at step ${i}`,
      };
    }
    const sibling = hexToBytes(step.sibling_hash);
    current = step.is_left_sibling
      ? await sha256(concatBytes(0x01, sibling, current))
      : await sha256(concatBytes(0x01, current, sibling));
  }

  const recomputedRootHex = bytesToHex(current);
  if (recomputedRootHex !== expectedRootHex) {
    return {
      valid: false,
      recomputedLeafHash,
      recomputedRootHex,
      reason: `Recomputed Merkle root ${recomputedRootHex.slice(0, 12)}... != manifest root ${expectedRootHex.slice(0, 12)}...`,
    };
  }
  return { valid: true, recomputedLeafHash, recomputedRootHex };
}

function detectCycleNodes(nodes: ProvenanceNode[], nodesByHash: Map<string, ProvenanceNode>): string[] {
  const state = new Map<string, 0 | 1 | 2>();
  const cycleSet = new Set<string>();
  const sortedHashes = nodes.map((n) => n.node_hash).sort();

  const dfs = (current: string, stack: string[]) => {
    state.set(current, 1);
    stack.push(current);
    const node = nodesByHash.get(current);
    if (node) {
      for (const p of node.parent_hashes) {
        if (!nodesByHash.has(p)) {
          continue;
        }
        const st = state.get(p) ?? 0;
        if (st === 1) {
          const idx = stack.indexOf(p);
          if (idx !== -1) {
            for (const item of stack.slice(idx)) {
              cycleSet.add(item);
            }
          }
        } else if (st === 0) {
          dfs(p, stack);
        }
      }
    }
    stack.pop();
    state.set(current, 2);
  };

  for (const h of sortedHashes) {
    if ((state.get(h) ?? 0) === 0) {
      dfs(h, []);
    }
  }
  return Array.from(cycleSet).sort();
}

export async function validateLoadedNodes(nodes: ProvenanceNode[]): Promise<void> {
  const byHash = new Map(nodes.map(node => [node.node_hash, node]));
  if (byHash.size !== nodes.length) throw new Error('Duplicate DAG identity');
  for (const node of nodes) {
    if (node.parent_hashes.some(parent => !byHash.has(parent))) throw new Error('Missing DAG parent');
  }
  if (detectCycleNodes(nodes, byHash).length) throw new Error('Cyclic DAG');
  for (const node of nodes) {
    const digest = await sha256Hex(canonicalizeJcsBytes(computeNodeCanonicalBody(node)));
    if (node.node_hash !== digest) throw new Error('DAG node hash mismatch');
  }
}

export function computeNodeCanonicalBody(node: ProvenanceNode): Record<string, unknown> {
  return {
    node_type: node.node_type,
    parent_hashes: [...node.parent_hashes],
    payload: node.payload,
    timestamp_utc: node.timestamp_utc,
    actor_id: node.actor_id,
    key_id: node.key_id,
  };
}

/**
 * Verify every ProvenanceNode's RFC 8785 canonical node_hash, Ed25519 signature, parent topology,
 * DAG acyclicity, and RFC 6962 Merkle inclusion proofs directly in the browser.
 */
export async function verifyProvenanceChainLocally(
  dagData: DAGResponse,
  pubkeyPem: string,
): Promise<ClientVerificationReport> {
  const t0 = performance.now();
  const failures: ClientVerificationFailure[] = [];
  const failedNodeSet = new Set<string>();
  const failedProofIndices: number[] = [];

  let parsedKey: ParsedEd25519Key;
  try {
    parsedKey = await parseEd25519SpkiPem(pubkeyPem);
  } catch (err) {
    return {
      verified: false,
      status: 'TAMPERED',
      duration_ms: Number((performance.now() - t0).toFixed(2)),
      node_count: dagData.nodes.length,
      signatures_verified: null,
      hashes_verified: null,
      merkle_proofs_verified: null,
      merkle_proofs_total: dagData.merkle_proofs.length,
      dag_acyclic: null,
      trusted_key_id: '',
      merkle_root: dagData.bundle_verification.merkle_root,
      failed_node_hashes: [],
      downstream_affected_hashes: [],
      failed_proof_indices: [],
      failures: [
        {
          layer: 'key',
          node_hash: null,
          node_type: null,
          proof_index: null,
          expected_hash: null,
          actual_hash: null,
          reason: err instanceof Error ? err.message : 'Failed to parse Ed25519 public key PEM',
        },
      ],
    };
  }

  const nodes = dagData.nodes;
  const sthHistory = dagData.signed_tree_heads ?? [];
  const transitions = dagData.consistency_proofs ?? [];
  if (sthHistory.length === 0) failures.push({ layer: 'signature', node_hash: null, node_type: null, proof_index: null, expected_hash: dagData.bundle_verification.merkle_root, actual_hash: null, reason: 'Signed Tree Head history is missing' });
  if (transitions.length !== Math.max(0, sthHistory.length - 1)) failures.push({ layer: 'merkle', node_hash: null, node_type: null, proof_index: null, expected_hash: null, actual_hash: null, reason: 'Signed Tree Head consistency proof history is incomplete' });
  let priorSth: NonNullable<typeof sthHistory[number]> | undefined;
  for (let i = 0; i < sthHistory.length; i += 1) {
    const head = sthHistory[i]!;
    const leaves = nodes.slice(0, head.tree_size).map((node) => canonicalizeJcsBytes(node));
    const root = head.tree_size > 0 && head.tree_size <= nodes.length ? await merkleRootFromBytes(leaves) : null;
    const lifecycleValid = dagData.key_manifest !== undefined && head.key_id === parsedKey.keyId && await verifyKeyManifestEntryLocally(dagData.key_manifest, parsedKey.rawPublicKey, parsedKey.keyId, head.key_id, head.timestamp_utc);
    const { signature, ...unsigned } = head;
    const signatureValid = lifecycleValid && await verifyDomainSignature(parsedKey.rawPublicKey, canonicalizeJcsBytes(unsigned), signature, 'sth');
    if (!signatureValid || root !== head.root_hash || (i === sthHistory.length - 1 && (head.tree_size !== nodes.length || head.root_hash !== dagData.bundle_verification.merkle_root))) {
      failures.push({ layer: 'signature', node_hash: null, node_type: null, proof_index: null, expected_hash: root ?? dagData.bundle_verification.merkle_root, actual_hash: head.root_hash, reason: 'Missing or invalid Signed Tree Head signature, root, key, or tree size' });
    }
    if (priorSth) {
      const proof = transitions[i - 1];
      if (!proof || !(await verifyConsistencyHashes(priorSth.root_hash, priorSth.tree_size, head.root_hash, head.tree_size, proof))) failures.push({ layer: 'merkle', node_hash: null, node_type: null, proof_index: i - 1, expected_hash: head.root_hash, actual_hash: null, reason: 'Signed Tree Head consistency proof verification failed' });
    }
    priorSth = head;
  }
  const custodyHistory = dagData.custody_tree_heads ?? [];
  const custodyLeaves = dagData.custody_leaf_hashes ?? [];
  let priorCustody: (typeof custodyHistory)[number]['sth'] | undefined;
  for (let i = 0; i < custodyHistory.length; i += 1) {
    const record = custodyHistory[i]!;
    const head = record.sth;
    const leafPrefix = custodyLeaves.slice(0, head.tree_size).map((value) => textEncoder.encode(value));
    const root = head.tree_size > 0 && head.tree_size <= custodyLeaves.length ? await merkleRootFromBytes(leafPrefix) : null;
    const lifecycleValid = dagData.key_manifest !== undefined && head.key_id === parsedKey.keyId && await verifyKeyManifestEntryLocally(dagData.key_manifest, parsedKey.rawPublicKey, parsedKey.keyId, head.key_id, head.timestamp_utc);
    const { signature, ...unsigned } = head;
    const signatureValid = lifecycleValid && await verifyDomainSignature(parsedKey.rawPublicKey, canonicalizeJcsBytes(unsigned), signature, 'sth');
    if (!signatureValid || root !== head.root_hash) failures.push({ layer: 'signature', node_hash: null, node_type: null, proof_index: null, expected_hash: root, actual_hash: head.root_hash, reason: 'Custody Signed Tree Head signature, root, or key validity failed' });
    if (priorCustody) {
      if (!(await verifyConsistencyHashes(priorCustody.root_hash, priorCustody.tree_size, head.root_hash, head.tree_size, record.consistency_proof))) failures.push({ layer: 'merkle', node_hash: null, node_type: null, proof_index: i - 1, expected_hash: head.root_hash, actual_hash: null, reason: 'Custody Signed Tree Head consistency proof verification failed' });
    } else if (record.consistency_proof.length !== 0) failures.push({ layer: 'merkle', node_hash: null, node_type: null, proof_index: i, expected_hash: null, actual_hash: null, reason: 'First custody Signed Tree Head must not include a consistency proof' });
    priorCustody = head;
  }
  const nodesByHash = new Map<string, ProvenanceNode>();
  const childrenMap = new Map<string, string[]>();

  for (const n of nodes) {
    if (nodesByHash.has(n.node_hash)) {
      failedNodeSet.add(n.node_hash);
      failures.push({
        layer: 'dag',
        node_hash: n.node_hash,
        node_type: n.node_type,
        proof_index: null,
        expected_hash: null,
        actual_hash: null,
        reason: `Duplicate node_hash detected in DAG: ${n.node_hash}`,
      });
    } else {
      nodesByHash.set(n.node_hash, n);
    }
    for (const p of n.parent_hashes) {
      const list = childrenMap.get(p) ?? [];
      list.push(n.node_hash);
      childrenMap.set(p, list);
    }
  }

  const cycleNodes = detectCycleNodes(nodes, nodesByHash);
  const cycleSet = new Set(cycleNodes);
  for (const h of cycleNodes) {
    failedNodeSet.add(h);
    const node = nodesByHash.get(h);
    failures.push({
      layer: 'dag',
      node_hash: h,
      node_type: node?.node_type ?? null,
      proof_index: null,
      expected_hash: null,
      actual_hash: null,
      reason: 'Node participates in a topological cycle',
    });
  }

  let hashesVerified = 0;
  let signaturesVerified = 0;

  for (let i = 0; i < nodes.length; i += 1) {
    const node = nodes[i];
    if (!node) {
      continue;
    }
    if (!hasValidDualDigests(node.payload)) {
      failedNodeSet.add(node.node_hash);
      failures.push({ layer: 'dag', node_hash: node.node_hash, node_type: node.node_type, proof_index: null, expected_hash: null, actual_hash: null, reason: 'Dual digest downgrade or malformed digest: both sha256 and blake3 are required' });
    }

    // 1. Canonical RFC 8785 node_hash verification
    let recomputedHash = '';
    try {
      recomputedHash = await sha256Hex(canonicalizeJcsBytes(computeNodeCanonicalBody(node)));
    } catch (err) {
      failedNodeSet.add(node.node_hash);
      failures.push({
        layer: 'dag',
        node_hash: node.node_hash,
        node_type: node.node_type,
        proof_index: null,
        expected_hash: node.node_hash,
        actual_hash: null,
        reason: err instanceof Error ? err.message : 'RFC 8785 JCS canonicalization failed',
      });
    }

    if (recomputedHash) {
      if (recomputedHash !== node.node_hash) {
        failedNodeSet.add(node.node_hash);
        failures.push({
          layer: 'dag',
          node_hash: node.node_hash,
          node_type: node.node_type,
          proof_index: null,
          expected_hash: node.node_hash,
          actual_hash: recomputedHash,
          reason: 'node_hash mismatch after RFC 8785 re-canonicalization & SHA-256 recomputation',
        });
      } else {
        hashesVerified += 1;
      }
    }

    // 2. Public key fingerprint binding + Ed25519 signature over UTF-8(node_hash)
    if (node.key_id !== parsedKey.keyId) {
      failedNodeSet.add(node.node_hash);
      failures.push({
        layer: 'signature',
        node_hash: node.node_hash,
        node_type: node.node_type,
        proof_index: null,
        expected_hash: parsedKey.keyId,
        actual_hash: node.key_id,
        reason: `Untrusted key_id=${node.key_id.slice(0, 12)}... (trusted key_id=${parsedKey.keyId.slice(0, 12)}...)`,
      });
    } else if (!HEX128_RE.test(node.signature)) {
      failedNodeSet.add(node.node_hash);
      failures.push({
        layer: 'signature',
        node_hash: node.node_hash,
        node_type: node.node_type,
        proof_index: null,
        expected_hash: null,
        actual_hash: null,
        reason: 'Malformed Ed25519 signature hex encoding (expected 128 chars)',
      });
    } else {
      let sigOk = false;
      try {
        const msgBytes = textEncoder.encode(node.node_hash);
        const lifecycleValid = dagData.key_manifest !== undefined && await verifyKeyManifestEntryLocally(dagData.key_manifest, parsedKey.rawPublicKey, parsedKey.keyId, node.key_id, node.timestamp_utc);
        sigOk = lifecycleValid && await verifyDomainSignature(parsedKey.rawPublicKey, msgBytes, node.signature, node.node_type);
      } catch {
        sigOk = false;
      }
      if (!sigOk) {
        failedNodeSet.add(node.node_hash);
        failures.push({
          layer: 'signature',
          node_hash: node.node_hash,
          node_type: node.node_type,
          proof_index: null,
          expected_hash: node.node_hash,
          actual_hash: null,
          reason: 'Ed25519 signature verification failed against trusted SPKI public key',
        });
      } else {
        signaturesVerified += 1;
      }
    }

    // 3. Parent referential integrity
    for (const parentHash of node.parent_hashes) {
      if (parentHash === node.node_hash) {
        failedNodeSet.add(node.node_hash);
        failures.push({
          layer: 'dag',
          node_hash: node.node_hash,
          node_type: node.node_type,
          proof_index: null,
          expected_hash: null,
          actual_hash: null,
          reason: 'Self-referential parent_hash cycle',
        });
      } else if (!nodesByHash.has(parentHash)) {
        failedNodeSet.add(node.node_hash);
        failures.push({
          layer: 'dag',
          node_hash: node.node_hash,
          node_type: node.node_type,
          proof_index: null,
          expected_hash: parentHash,
          actual_hash: null,
          reason: `Missing parent node_hash=${parentHash.slice(0, 12)}...`,
        });
      }
    }
  }

  // 4. RFC 6962 Merkle proof verification against bundle manifest root
  let merkleProofsVerified: number | null = nodes.length === 0 && (dagData.merkle_proofs ?? []).length === 0 ? 0 : null;
  const expectedRoot = dagData.bundle_verification.merkle_root;
  const proofs = dagData.merkle_proofs ?? [];
  if (nodes.length > 0 || proofs.length > 0) {
    if (!expectedRoot) {
      failures.push({
        layer: 'merkle',
        node_hash: null,
        node_type: null,
        proof_index: null,
        expected_hash: null,
        actual_hash: null,
        reason: 'Merkle root absent in bundle_verification',
      });
    } else if (proofs.length !== nodes.length) {
      failures.push({
        layer: 'merkle',
        node_hash: null,
        node_type: null,
        proof_index: null,
        expected_hash: null,
        actual_hash: null,
        reason: `Merkle proof count (${proofs.length}) does not match DAG node count (${nodes.length})`,
      });
    } else {
      merkleProofsVerified = 0;
      for (let i = 0; i < proofs.length; i += 1) {
        const proof = proofs[i];
        const node = nodes[i];
        if (!proof || !node) {
          continue;
        }
        if (proof.leaf_index !== i || proof.tree_size !== nodes.length) {
          failedProofIndices.push(i);
          failedNodeSet.add(node.node_hash);
          failures.push({
            layer: 'merkle',
            node_hash: node.node_hash,
            node_type: node.node_type,
            proof_index: i,
            expected_hash: expectedRoot,
            actual_hash: null,
            reason: `Merkle leaf metadata mismatch at proof_index=${i}`,
          });
          continue;
        }
        const leafBytes = canonicalizeJcsBytes(node);
        const res = await verifyMerkleProof(leafBytes, proof, expectedRoot);
        if (!res.valid) {
          failedProofIndices.push(i);
          failedNodeSet.add(node.node_hash);
          failures.push({
            layer: 'merkle',
            node_hash: node.node_hash,
            node_type: node.node_type,
            proof_index: i,
            expected_hash: expectedRoot,
            actual_hash: res.recomputedRootHex ?? res.recomputedLeafHash,
            reason: res.reason ?? `RFC 6962 Merkle proof verification failed at leaf ${i}`,
          });
        } else {
          merkleProofsVerified += 1;
        }
      }
    }
  }

  // BFS downstream descendants of directly compromised nodes for provenance blast-radius highlighting
  const downstreamSet = new Set<string>();
  const bfsQueue = Array.from(failedNodeSet);
  while (bfsQueue.length > 0) {
    const curr = bfsQueue.shift();
    if (!curr) {
      continue;
    }
    const kids = childrenMap.get(curr) ?? [];
    for (const kid of kids) {
      if (!failedNodeSet.has(kid) && !downstreamSet.has(kid)) {
        downstreamSet.add(kid);
        bfsQueue.push(kid);
      }
    }
  }

  const verified = failures.length === 0 && cycleSet.size === 0;
  return {
    verified,
    status: verified ? 'VERIFIED' : 'TAMPERED',
    duration_ms: Number((performance.now() - t0).toFixed(2)),
    node_count: nodes.length,
    signatures_verified: signaturesVerified,
    hashes_verified: hashesVerified,
    merkle_proofs_verified: merkleProofsVerified,
    merkle_proofs_total: proofs.length,
    dag_acyclic: cycleSet.size === 0,
    trusted_key_id: parsedKey.keyId,
    merkle_root: expectedRoot,
    failed_node_hashes: Array.from(failedNodeSet),
    downstream_affected_hashes: Array.from(downstreamSet),
    failed_proof_indices: failedProofIndices,
    failures,
  };
}

async function verifyConsistencyHashes(oldRoot: string, oldSize: number, newRoot: string, newSize: number, proof: string[]): Promise<boolean> {
  try {
    if (!HEX64_RE.test(oldRoot) || !HEX64_RE.test(newRoot) || oldSize < 1 || newSize < oldSize || proof.length !== consistencyProofLength(oldSize, newSize, true) || proof.some((p) => !HEX64_RE.test(p))) return false;
    if (oldSize === newSize) return proof.length === 0 && oldRoot === newRoot;
    let fn = oldSize - 1; let sn = newSize - 1; while (fn & 1) { fn >>= 1; sn >>= 1; }
    let at = 0; let fr: Uint8Array; let sr: Uint8Array;
    if (fn === 0) { fr = hexToBytes(oldRoot); sr = hexToBytes(oldRoot); } else { fr = hexToBytes(proof[0] ?? ''); sr = fr; at = 1; }
    for (; at < proof.length; at += 1) {
      if (sn === 0) return false;
      const sibling = hexToBytes(proof[at]!);
      if ((fn & 1) !== 0 || fn === sn) {
        fr = await sha256(concatBytes(0x01, sibling, fr));
        sr = await sha256(concatBytes(0x01, sibling, sr));
        while (fn !== 0 && (fn & 1) === 0) { fn >>= 1; sn >>= 1; }
      } else sr = await sha256(concatBytes(0x01, sr, sibling));
      fn >>= 1; sn >>= 1;
    }
    return fn === 0 && bytesToHex(fr) === oldRoot && bytesToHex(sr) === newRoot;
  } catch { return false; }
}

function consistencyProofLength(oldSize: number, newSize: number, complete: boolean): number {
  if (oldSize === newSize) return complete ? 0 : 1;
  let split = 1;
  while (split * 2 < newSize) split *= 2;
  return oldSize <= split
    ? consistencyProofLength(oldSize, split, complete) + 1
    : consistencyProofLength(oldSize - split, newSize - split, false) + 1;
}

async function merkleRootFromBytes(leaves: Uint8Array[]): Promise<string> {
  const root = async (items: Uint8Array[]): Promise<Uint8Array> => {
    if (items.length === 1) return sha256(concatBytes(0x00, items[0]!));
    let split = 1;
    while (split * 2 < items.length) split *= 2;
    return sha256(concatBytes(0x01, await root(items.slice(0, split)), await root(items.slice(split))));
  };
  if (leaves.length === 0) throw new Error('Merkle tree requires at least one leaf');
  return bytesToHex(await root(leaves));
}

/**
 * Non-destructive client-side tamper simulator cloning DAGResponse and applying one of the 4 attacks.
 */
export function simulateLocalTamper(
  dagData: DAGResponse,
  tamperType: TamperType,
  targetNodeHash?: string,
): LocalTamperSimulation {
  const cloned: DAGResponse = structuredClone(dagData);
  const pickNode = (): ProvenanceNode => {
    if (targetNodeHash) {
      const exact = cloned.nodes.find((n) => n.node_hash === targetNodeHash);
      if (exact) {
        return exact;
      }
    }
    const preferredType =
      tamperType === 'mutate_confidence' || tamperType === 'swap_model_hash'
        ? 'InferenceRecord'
        : tamperType === 'alter_timestamp'
          ? 'FinalReport'
          : 'FinalReport';
    const match = cloned.nodes.find((n) => n.node_type === preferredType);
    const fallback = cloned.nodes[cloned.nodes.length - 1];
    if (match) {
      return match;
    }
    if (!fallback) {
      throw new Error('Cannot tamper an empty Provenance DAG');
    }
    return fallback;
  };

  const chosen = pickNode();
  const hash = chosen.node_hash;
  let description = '';

  if (tamperType === 'flip_raw_byte') {
    const first = chosen.signature[0] ?? '0';
    const flipped = first === 'f' ? 'e' : 'f';
    chosen.signature = flipped + chosen.signature.slice(1);
    description = `Flipped 1 hex nibble (byte 0) in Ed25519 signature on ${chosen.node_type} (${hash.slice(0, 12)}...)`;
  } else if (tamperType === 'mutate_confidence') {
    const prev = chosen.payload.confidence_summary;
    chosen.payload.confidence_summary = 0.01;
    description = `Mutated confidence_summary (${String(prev)} -> 0.01) in ${chosen.node_type} without re-signing (${hash.slice(0, 12)}...)`;
  } else if (tamperType === 'swap_model_hash') {
    const prev = String(chosen.payload.model_registration_hash ?? '');
    chosen.payload.model_registration_hash = 'f'.repeat(64);
    description = `Swapped model_registration_hash (${prev.slice(0, 12)}... -> ffff...) on ${chosen.node_type} (${hash.slice(0, 12)}...)`;
  } else {
    const prev = chosen.timestamp_utc;
    chosen.timestamp_utc = '1999-01-01T00:00:00+00:00';
    description = `Backdated timestamp_utc (${prev} -> 1999-01-01T00:00:00+00:00) on ${chosen.node_type} (${hash.slice(0, 12)}...)`;
  }

  return {
    mutatedDag: cloned,
    targetNodeHash: hash,
    description,
  };
}
