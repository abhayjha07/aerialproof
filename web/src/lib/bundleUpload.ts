import { parseStrictJson } from './jcs';
import {
  parseEd25519SpkiPem,
  sha256Hex,
  tryFormatKeyIdFingerprint,
  verifyDualDigest,
  verifyBundleManifestLocally,
  verifyKeyManifestEntryLocally,
  verifyProvenanceChainLocally,
  type ParsedEd25519Key,
} from './cryptoVerify';
import { merkleRootHex, verifyConsistencyProof, verifySignedTreeHead, type SignedTreeHead } from './merkle';
import type {
  BundleUploadResponse,
  BundleVerificationFailure,
  BundleVerificationReport,
  DAGResponse,
  MerkleProof,
  ProvenanceNode,
  SignerKeySource,
  SignerTrustStatus,
  VerificationCheckStatus,
} from '../types/aerialproof';

export interface BundleUploadLimits {
  maxEntries: number;
  maxEntryBytes: number;
  maxTotalBytes: number;
  maxCompressionRatio: number;
  trustedPublicKeyPem?: string | null;
}
export const DEFAULT_BUNDLE_LIMITS: BundleUploadLimits = {
  maxEntries: 50,
  maxEntryBytes: 25 * 1024 * 1024,
  maxTotalBytes: 50 * 1024 * 1024,
  maxCompressionRatio: 100,
};

export type BundleCheckName =
  | 'archive_safety'
  | 'bundle_signature'
  | 'payload_inventory'
  | 'dag_integrity'
  | 'node_hashes'
  | 'node_signatures'
  | 'signed_tree_head'
  | 'merkle_proofs'
  | 'timestamp_anchor';

export type BundleCheckMap = Record<BundleCheckName, VerificationCheckStatus> & {
  signer_trust_policy?: VerificationCheckStatus;
};

export interface UnsupportedSigningProfileInfo {
  profile: 'multi_actor';
  actor_key_ids: string[];
  cli_instructions: string;
  message: string;
}

export interface BundleUploadVerificationResult {
  status:
    | 'VERIFIED'
    | 'TAMPERED'
    | 'INVALID'
    | 'UNTRUSTED'
    | 'REJECTED_UNSAFE_ARCHIVE'
    | 'UNSUPPORTED_SIGNING_PROFILE';
  verified: boolean;
  zip_safety_checks_passed: boolean;
  bundle_signature_valid: boolean;
  dag_integrity_valid: boolean;
  merkle_proofs_valid: boolean;
  signatures_verified: number | null;
  signatures_total: number | null;
  hashes_verified: number | null;
  hashes_total: number | null;
  merkle_proofs_verified: number | null;
  merkle_proofs_total: number | null;
  checks: BundleCheckMap;
  nodes: ProvenanceNode[];
  failures: BundleVerificationFailure[];
  reasons: string[];
  anchor_status: string;
  bundle_id: string | null;
  merkle_root: string | null;
  signer_key_id: string | null;
  signer_fingerprint: string | null;
  trusted_key_fingerprint: string | null;
  signer_key_source: SignerKeySource;
  signer_trust_status: SignerTrustStatus;
  signer_trust_label: string;
  unsupported_profile?: UnsupportedSigningProfileInfo | null;
}

const ANCHOR = 'anchors/sth_anchor.json';
const ANCHOR_NOT_CHECKED = 'Not checked';
const REQUIRED = [
  'bundle.sig',
  'dag_nodes.json',
  'manifest.json',
  'merkle_proofs.json',
  'public_key.pem',
  'key_manifest.json',
  'signed_tree_heads.json',
];

function createDefaultChecks(overrides: Partial<BundleCheckMap> = {}): BundleCheckMap {
  return {
    archive_safety: 'not_run',
    bundle_signature: 'not_run',
    payload_inventory: 'not_run',
    dag_integrity: 'not_run',
    node_hashes: 'not_run',
    node_signatures: 'not_run',
    signed_tree_head: 'not_run',
    merkle_proofs: 'not_run',
    timestamp_anchor: 'not_run',
    ...overrides,
  };
}

const DEFAULT_TRUST_LABELS: Record<SignerTrustStatus, string> = {
  trusted_key_matched: 'Matched supplied trusted key',
  trusted_key_mismatch: 'Trusted key mismatch',
  signer_identity_unconfirmed: 'Signer identity unconfirmed',
  signature_failed: 'Signature verification failed',
  key_invalid: 'Invalid signing key',
  policy_accepted: 'Accepted by external signer trust policy',
  policy_not_allowlisted: 'Bundle signer is outside the external allowlist',
  policy_key_revoked: 'Revoked signing key rejected by external policy',
  policy_invalid: 'Invalid external signer trust policy',
  not_checked: 'Not checked',
  unavailable: 'Unavailable (verifier did not report signer trust check)',
};

function defaultTrustLabel(status: SignerTrustStatus): string {
  return DEFAULT_TRUST_LABELS[status];
}

function buildEarlyFailureResult(params: {
  reason: string;
  layer?: BundleVerificationFailure['layer'];
  status?: BundleUploadVerificationResult['status'];
  zipSafetyPassed?: boolean;
  bundleSignatureValid?: boolean;
  anchorStatus?: string;
  bundleId?: string | null;
  merkleRoot?: string | null;
  signerKeyId?: string | null;
  signerFingerprint?: string | null;
  trustedKeyFingerprint?: string | null;
  signerKeySource?: SignerKeySource;
  signerTrustStatus?: SignerTrustStatus;
  signerTrustLabel?: string;
  unsupportedProfile?: UnsupportedSigningProfileInfo | null;
  checkOverrides?: Partial<BundleCheckMap>;
}): BundleUploadVerificationResult {
  const {
    reason,
    layer = 'archive',
    status = 'REJECTED_UNSAFE_ARCHIVE',
    zipSafetyPassed = false,
    bundleSignatureValid = false,
    anchorStatus = ANCHOR_NOT_CHECKED,
    bundleId = null,
    merkleRoot = null,
    signerKeyId = null,
    signerFingerprint = null,
    trustedKeyFingerprint = null,
    signerKeySource = 'not_checked',
    signerTrustStatus = 'not_checked',
    signerTrustLabel = defaultTrustLabel(signerTrustStatus),
    unsupportedProfile = null,
    checkOverrides = { archive_safety: 'fail' },
  } = params;
  return {
    status,
    verified: false,
    zip_safety_checks_passed: zipSafetyPassed,
    bundle_signature_valid: bundleSignatureValid,
    dag_integrity_valid: false,
    merkle_proofs_valid: false,
    signatures_verified: null,
    signatures_total: null,
    hashes_verified: null,
    hashes_total: null,
    merkle_proofs_verified: null,
    merkle_proofs_total: null,
    checks: createDefaultChecks(checkOverrides),
    nodes: [],
    failures: [{ layer, reason, node_hash: null, proof_index: null }],
    reasons: [reason],
    anchor_status: anchorStatus,
    bundle_id: bundleId,
    merkle_root: merkleRoot,
    signer_key_id: signerKeyId,
    signer_fingerprint: signerFingerprint,
    trusted_key_fingerprint: trustedKeyFingerprint,
    signer_key_source: signerKeySource,
    signer_trust_status: signerTrustStatus,
    signer_trust_label: signerTrustLabel,
    unsupported_profile: unsupportedProfile,
  };
}

const resultError = (reason: string): BundleUploadVerificationResult =>
  buildEarlyFailureResult({ reason });

function anchorCheckStatusFromLabel(anchorStatus: string): VerificationCheckStatus {
  if (anchorStatus === 'VERIFIED_OFFLINE') return 'pass';
  if (anchorStatus === 'invalid') return 'fail';
  if (anchorStatus === ANCHOR_NOT_CHECKED) return 'not_run';
  return 'unavailable';
}

function normalizeReportAnchorStatus(
  report: BundleVerificationReport,
  stoppedBeforeInspection: boolean,
): string {
  if (report.checks?.timestamp_anchor === 'not_run') {
    return report.anchor_status ?? ANCHOR_NOT_CHECKED;
  }
  if (
    !report.checks &&
    stoppedBeforeInspection &&
    (!report.anchor_status ||
      report.anchor_status === 'absent' ||
      report.anchor_status === 'invalid')
  ) {
    return ANCHOR_NOT_CHECKED;
  }
  return report.anchor_status ?? 'Unavailable';
}

/**
 * Shared adapter mapping a local or remote Python API `BundleUploadResponse` into
 * the UI verification result without inferring counts from unrelated failures.
 */
export function mapApiBundleUploadResponse(
  body: BundleUploadResponse,
): BundleUploadVerificationResult {
  const r = body.report;
  const failures = r.failures ?? [];
  const providedChecks = r.checks;

  const hashesVerified = typeof r.hashes_verified === 'number' ? r.hashes_verified : null;
  const hashesTotal =
    typeof r.hashes_total === 'number'
      ? r.hashes_total
      : hashesVerified !== null
        ? r.node_count
        : null;
  const signaturesVerified =
    typeof r.signatures_verified === 'number' ? r.signatures_verified : null;
  const signaturesTotal =
    typeof r.signatures_total === 'number'
      ? r.signatures_total
      : signaturesVerified !== null
        ? r.node_count
        : null;
  const merkleProofsVerified =
    typeof r.merkle_proofs_verified === 'number' ? r.merkle_proofs_verified : null;
  const merkleProofsTotal =
    typeof r.merkle_proofs_total === 'number'
      ? r.merkle_proofs_total
      : merkleProofsVerified !== null
        ? r.node_count
        : null;

  const earlyStoppedBeforeDag =
    !r.bundle_signature_valid &&
    r.node_count === 0 &&
    !r.dag_integrity_valid &&
    !r.merkle_proofs_valid;
  const archiveFailure = failures.some(
    (f) =>
      f.layer === 'archive' &&
      /unsafe|corrupt|missing required|exceed|does not exist|malformed|zip/i.test(f.reason),
  );

  const anchorStatus = normalizeReportAnchorStatus(r, earlyStoppedBeforeDag);

  const archiveSafety: VerificationCheckStatus =
    providedChecks?.archive_safety ??
    (earlyStoppedBeforeDag && archiveFailure
      ? 'fail'
      : r.bundle_signature_valid || r.verified || (!earlyStoppedBeforeDag && r.status !== 'INVALID')
        ? 'pass'
        : r.status === 'INVALID' && failures.some((f) => f.layer === 'archive')
          ? 'fail'
          : 'unavailable');

  const bundleSignature: VerificationCheckStatus =
    providedChecks?.bundle_signature ??
    (archiveSafety === 'fail'
      ? 'not_run'
      : r.bundle_signature_valid
        ? 'pass'
        : failures.some((f) => f.layer === 'signature')
          ? 'fail'
          : r.status === 'INVALID'
            ? 'not_run'
            : 'fail');

  const dagIntegrity: VerificationCheckStatus =
    providedChecks?.dag_integrity ??
    (earlyStoppedBeforeDag ? 'not_run' : r.dag_integrity_valid ? 'pass' : 'fail');

  const nodeHashes: VerificationCheckStatus =
    providedChecks?.node_hashes ??
    (hashesVerified !== null && hashesTotal !== null
      ? hashesVerified === hashesTotal
        ? 'pass'
        : 'fail'
      : earlyStoppedBeforeDag
        ? 'not_run'
        : r.dag_integrity_valid
          ? 'pass'
          : 'unavailable');

  const nodeSignatures: VerificationCheckStatus =
    providedChecks?.node_signatures ??
    (signaturesVerified !== null && signaturesTotal !== null
      ? signaturesVerified === signaturesTotal
        ? 'pass'
        : 'fail'
      : earlyStoppedBeforeDag
        ? 'not_run'
        : r.dag_integrity_valid
          ? 'pass'
          : 'unavailable');

  const merkleProofs: VerificationCheckStatus =
    providedChecks?.merkle_proofs ??
    (merkleProofsVerified !== null && merkleProofsTotal !== null
      ? merkleProofsVerified === merkleProofsTotal
        ? 'pass'
        : 'fail'
      : earlyStoppedBeforeDag
        ? 'not_run'
        : r.merkle_proofs_valid
          ? 'pass'
          : 'fail');

  const payloadInventory: VerificationCheckStatus =
    providedChecks?.payload_inventory ??
    (earlyStoppedBeforeDag
      ? 'not_run'
      : failures.some((f) => f.layer === 'archive' && /inventory/i.test(f.reason))
        ? 'fail'
        : r.verified
          ? 'pass'
          : 'unavailable');

  const signedTreeHead: VerificationCheckStatus =
    providedChecks?.signed_tree_head ??
    (earlyStoppedBeforeDag
      ? 'not_run'
      : failures.some((f) => f.layer === 'signature' && /tree head/i.test(f.reason))
        ? 'fail'
        : r.verified
          ? 'pass'
          : 'unavailable');

  const timestampAnchor: VerificationCheckStatus =
    providedChecks?.timestamp_anchor ?? anchorCheckStatusFromLabel(anchorStatus);

  const checks: BundleCheckMap = {
    archive_safety: archiveSafety,
    bundle_signature: bundleSignature,
    payload_inventory: payloadInventory,
    dag_integrity: dagIntegrity,
    node_hashes: nodeHashes,
    node_signatures: nodeSignatures,
    signed_tree_head: signedTreeHead,
    merkle_proofs: merkleProofs,
    timestamp_anchor: timestampAnchor,
    ...(providedChecks?.signer_trust_policy ? { signer_trust_policy: providedChecks.signer_trust_policy } : {}),
  };

  const uiStatus: BundleUploadVerificationResult['status'] =
    r.status === 'INVALID' && archiveSafety === 'fail' ? 'REJECTED_UNSAFE_ARCHIVE' : r.status;

  const signerKeyId = r.signer_key_id ?? null;
  const signerFingerprint = r.signer_fingerprint ?? tryFormatKeyIdFingerprint(signerKeyId);
  const trustedKeyFingerprint = r.trusted_key_fingerprint ?? null;

  let signerKeySource: SignerKeySource;
  let signerTrustStatus: SignerTrustStatus;
  let signerTrustLabel: string;

  if (r.signer_key_source && r.signer_trust_status) {
    signerKeySource = r.signer_key_source;
    signerTrustStatus = r.signer_trust_status;
    signerTrustLabel = r.signer_trust_label ?? defaultTrustLabel(r.signer_trust_status);
  } else if (earlyStoppedBeforeDag && !r.bundle_signature_valid) {
    signerKeySource = r.signer_key_source ?? 'not_checked';
    signerTrustStatus = r.signer_trust_status ?? 'not_checked';
    signerTrustLabel = r.signer_trust_label ?? 'Not checked';
  } else {
    // Do not infer remote trust settings from selected engine or VERIFIED verdict.
    signerKeySource = r.signer_key_source ?? 'unavailable';
    signerTrustStatus = r.signer_trust_status ?? 'unavailable';
    signerTrustLabel = r.signer_trust_label ?? defaultTrustLabel(signerTrustStatus);
  }

  return {
    status: uiStatus,
    verified: r.verified,
    zip_safety_checks_passed: archiveSafety === 'pass',
    bundle_signature_valid: r.bundle_signature_valid,
    dag_integrity_valid: r.dag_integrity_valid,
    merkle_proofs_valid: r.merkle_proofs_valid,
    signatures_verified: signaturesVerified,
    signatures_total: signaturesTotal,
    hashes_verified: hashesVerified,
    hashes_total: hashesTotal,
    merkle_proofs_verified: merkleProofsVerified,
    merkle_proofs_total: merkleProofsTotal,
    checks,
    nodes: body.nodes ?? [],
    failures,
    reasons: failures.map((f) => f.reason),
    anchor_status: anchorStatus,
    bundle_id: r.bundle_id,
    merkle_root: r.merkle_root ?? null,
    signer_key_id: signerKeyId,
    signer_fingerprint: signerFingerprint,
    trusted_key_fingerprint: trustedKeyFingerprint,
    signer_key_source: signerKeySource,
    signer_trust_status: signerTrustStatus,
    signer_trust_label: signerTrustLabel,
    unsupported_profile: null,
  };
}

export async function verifyBundleViaApi(
  apiBaseUrl: string,
  file: File,
  fetchFn: typeof fetch = fetch,
  signal?: AbortSignal,
): Promise<BundleUploadVerificationResult> {
  const form = new FormData();
  form.append('file', file);
  const base = apiBaseUrl.trim().replace(/\/+$/, '');
  const response = await fetchFn(`${base}/api/bundles/verify-upload`, {
    method: 'POST',
    redirect: 'error',
    body: form,
    signal,
  });
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = parseStrictJson(text);
    } catch {
      body = null;
    }
  }
  if (!response.ok) {
    const detailObj = body as { detail?: { reason?: string } | string } | null;
    const reason =
      typeof detailObj?.detail === 'string'
        ? detailObj.detail
        : detailObj?.detail?.reason;
    throw new Error(reason ?? `Bundle upload failed (${response.status}).`);
  }
  return mapApiBundleUploadResponse(body as BundleUploadResponse);
}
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

export async function verifyUploadedBundle(
  input: File | ArrayBuffer | Uint8Array,
  overrides: Partial<BundleUploadLimits> = {},
): Promise<BundleUploadVerificationResult> {
  const limits = { ...DEFAULT_BUNDLE_LIMITS, ...overrides };
  try {
    const inputSize =
      typeof File !== 'undefined' && input instanceof File
        ? input.size
        : (input as ArrayBuffer).byteLength;
    if (inputSize > limits.maxTotalBytes + 65536) {
      return resultError('Archive exceeds input size cap');
    }
    const bytes =
      typeof File !== 'undefined' && input instanceof File
        ? new Uint8Array(await input.arrayBuffer())
        : input instanceof Uint8Array
          ? new Uint8Array(input.buffer, input.byteOffset, input.byteLength)
          : new Uint8Array(input as ArrayBuffer);
    const members: Member[] = [];
    const safety = preflight(bytes, limits, members);
    if (safety) return resultError(safety);

    const files = new Map<string, Uint8Array>();
    for (const member of members) {
      files.set(member.name, await readMember(bytes, member));
    }

    let manifest: Record<string, unknown>;
    let keyManifest: Record<string, unknown>;
    let sthRecord: {
      history: SignedTreeHead[];
      consistency_proofs: string[][];
      custody_history: Array<{ sth: SignedTreeHead; consistency_proof: string[] }>;
      custody_leaf_hashes: string[];
    };
    let nodes: ProvenanceNode[];
    let proofs: MerkleProof[];
    let pem: string;
    let signature: string;

    try {
      manifest = decodeJson<Record<string, unknown>>(files.get('manifest.json')!, 'manifest.json');
      keyManifest = decodeJson<Record<string, unknown>>(
        files.get('key_manifest.json')!,
        'key_manifest.json',
      );
      sthRecord = decodeJson(files.get('signed_tree_heads.json')!, 'signed_tree_heads.json');
      nodes = decodeJson<ProvenanceNode[]>(files.get('dag_nodes.json')!, 'dag_nodes.json');
      proofs = decodeJson<MerkleProof[]>(files.get('merkle_proofs.json')!, 'merkle_proofs.json');
      pem = new TextDecoder().decode(files.get('public_key.pem')!);
      signature = new TextDecoder().decode(files.get('bundle.sig')!).trim();
    } catch (err) {
      return buildEarlyFailureResult({
        reason:
          err instanceof Error
            ? `Archive rejected: ${err.message}`
            : 'Archive rejected: unknown JSON parsing failure.',
        layer: 'archive',
        status: 'INVALID',
        zipSafetyPassed: true,
        checkOverrides: { archive_safety: 'pass' },
      });
    }

    if (!Array.isArray(nodes) || nodes.length === 0 || !Array.isArray(proofs)) {
      return buildEarlyFailureResult({
        reason: 'Malformed bundle: dag_nodes.json (non-empty) and merkle_proofs.json must be JSON arrays.',
        layer: 'dag',
        status: 'INVALID',
        zipSafetyPassed: true,
        checkOverrides: {
          archive_safety: 'pass',
          dag_integrity: !Array.isArray(nodes) || nodes.length === 0 ? 'fail' : 'not_run',
          merkle_proofs: !Array.isArray(proofs) ? 'fail' : 'not_run',
        },
      });
    }

    const bundleId = String(manifest.bundle_id ?? '') || null;
    const merkleRoot = typeof manifest.merkle_root === 'string' ? manifest.merkle_root : null;
    const manifestSignerId =
      typeof manifest.signer_key_id === 'string' && /^[0-9a-f]{64}$/.test(manifest.signer_key_id)
        ? manifest.signer_key_id
        : null;

    let embeddedParsed: ParsedEd25519Key | null = null;
    try {
      embeddedParsed = await parseEd25519SpkiPem(pem);
    } catch {
      embeddedParsed = null;
    }

    const trustedPemRaw = overrides.trustedPublicKeyPem?.trim() ?? '';
    const hasTrustedInput = trustedPemRaw.length > 0;
    let trustedParsed: ParsedEd25519Key | null = null;
    if (hasTrustedInput) {
      try {
        trustedParsed = await parseEd25519SpkiPem(trustedPemRaw);
      } catch (err) {
        const reason =
          err instanceof Error
            ? `Failed to load supplied trusted public key: ${err.message}`
            : 'Failed to load supplied trusted public key PEM.';
        const bundleKeyId = manifestSignerId ?? embeddedParsed?.keyId ?? null;
        return buildEarlyFailureResult({
          reason,
          layer: 'signature',
          status: 'INVALID',
          zipSafetyPassed: true,
          bundleSignatureValid: false,
          bundleId,
          merkleRoot,
          signerKeyId: bundleKeyId,
          signerFingerprint: tryFormatKeyIdFingerprint(bundleKeyId),
          trustedKeyFingerprint: null,
          signerKeySource: 'trusted_file',
          signerTrustStatus: 'key_invalid',
          signerTrustLabel: 'Failed to load supplied trusted key',
          checkOverrides: { archive_safety: 'pass', bundle_signature: 'not_run' },
        });
      }
    }

    const bundleKeyId = manifestSignerId ?? embeddedParsed?.keyId ?? null;
    const signerFingerprint = tryFormatKeyIdFingerprint(bundleKeyId);
    const trustedKeyFingerprint = trustedParsed?.fingerprint ?? null;
    const signerKeySource: SignerKeySource = hasTrustedInput ? 'trusted_file' : 'embedded';

    if (embeddedParsed === null) {
      return buildEarlyFailureResult({
        reason: 'Invalid embedded public_key.pem: unable to parse Ed25519 SPKI public key',
        layer: 'signature',
        status: 'TAMPERED',
        zipSafetyPassed: true,
        bundleSignatureValid: false,
        bundleId,
        merkleRoot,
        signerKeyId: bundleKeyId,
        signerFingerprint,
        trustedKeyFingerprint,
        signerKeySource,
        signerTrustStatus: 'key_invalid',
        signerTrustLabel: 'Invalid embedded public key',
        checkOverrides: { archive_safety: 'pass', bundle_signature: 'fail' },
      });
    }

    if (
      trustedParsed !== null &&
      (embeddedParsed.keyId !== trustedParsed.keyId ||
        (manifestSignerId !== null && manifestSignerId !== trustedParsed.keyId))
    ) {
      return buildEarlyFailureResult({
        reason: `Trusted public key mismatch: supplied key ${trustedParsed.fingerprint} does not match bundle signer ${signerFingerprint ?? embeddedParsed.fingerprint}`,
        layer: 'signature',
        status: 'TAMPERED',
        zipSafetyPassed: true,
        bundleSignatureValid: false,
        bundleId,
        merkleRoot,
        signerKeyId: bundleKeyId,
        signerFingerprint,
        trustedKeyFingerprint,
        signerKeySource: 'trusted_file',
        signerTrustStatus: 'trusted_key_mismatch',
        signerTrustLabel: 'Trusted key mismatch',
        checkOverrides: { archive_safety: 'pass', bundle_signature: 'fail' },
      });
    }

    const verificationPem = trustedParsed !== null ? trustedPemRaw : pem;
    const signatureCheck = await verifyBundleManifestLocally(
      manifest,
      signature,
      verificationPem,
      keyManifest,
    );
    if (!signatureCheck.verified) {
      const embeddedManifestMismatch =
        !hasTrustedInput &&
        manifestSignerId !== null &&
        manifestSignerId !== embeddedParsed.keyId;
      const failTrustStatus: SignerTrustStatus = embeddedManifestMismatch
        ? 'trusted_key_mismatch'
        : 'signature_failed';
      const failTrustLabel = embeddedManifestMismatch
        ? 'Manifest signer_key_id mismatches embedded public key'
        : hasTrustedInput
          ? 'Signature verification failed (supplied trusted key)'
          : 'Signature verification failed (embedded key)';
      return buildEarlyFailureResult({
        reason: signatureCheck.reason,
        layer: 'signature',
        status: 'TAMPERED',
        zipSafetyPassed: true,
        bundleSignatureValid: false,
        bundleId,
        merkleRoot,
        signerKeyId: bundleKeyId,
        signerFingerprint,
        trustedKeyFingerprint,
        signerKeySource,
        signerTrustStatus: failTrustStatus,
        signerTrustLabel: failTrustLabel,
        checkOverrides: { archive_safety: 'pass', bundle_signature: 'fail' },
      });
    }

    const validTrustStatus: SignerTrustStatus = hasTrustedInput
      ? 'trusted_key_matched'
      : 'signer_identity_unconfirmed';
    const validTrustLabel = hasTrustedInput
      ? 'Matched supplied trusted key'
      : 'Signer identity unconfirmed';

    if (manifest.schema_version !== '2.0' || !Array.isArray(manifest.entries)) {
      return buildEarlyFailureResult({
        reason: 'Unsupported manifest version or missing payload inventory',
        layer: 'archive',
        status: 'INVALID',
        zipSafetyPassed: true,
        bundleSignatureValid: true,
        bundleId,
        merkleRoot,
        signerKeyId: bundleKeyId,
        signerFingerprint,
        trustedKeyFingerprint,
        signerKeySource,
        signerTrustStatus: validTrustStatus,
        signerTrustLabel: validTrustLabel,
        checkOverrides: {
          archive_safety: 'pass',
          bundle_signature: 'pass',
          payload_inventory: 'fail',
        },
      });
    }

    const pending = new Set(
      [...files.keys()].filter((name) => name !== 'manifest.json' && name !== 'bundle.sig'),
    );
    for (const entry of manifest.entries as Array<{
      path?: string;
      size?: number;
      sha256?: unknown;
      blake3?: unknown;
    }>) {
      if (!entry || typeof entry.path !== 'string' || !pending.delete(entry.path)) {
        const missingAnchor = entry?.path === ANCHOR;
        return buildEarlyFailureResult({
          reason: 'Invalid or duplicate manifest entry',
          layer: 'archive',
          status: 'TAMPERED',
          zipSafetyPassed: true,
          bundleSignatureValid: true,
          bundleId,
          merkleRoot,
          signerKeyId: bundleKeyId,
          signerFingerprint,
          trustedKeyFingerprint,
          signerKeySource,
          signerTrustStatus: validTrustStatus,
          signerTrustLabel: validTrustLabel,
          anchorStatus: missingAnchor ? 'invalid' : ANCHOR_NOT_CHECKED,
          checkOverrides: {
            archive_safety: 'pass',
            bundle_signature: 'pass',
            payload_inventory: 'fail',
            ...(missingAnchor ? { timestamp_anchor: 'fail' } : {}),
          },
        });
      }
      const data = files.get(entry.path)!;
      if (data.length !== entry.size || !(await verifyDualDigest(data, entry))) {
        const tamperedAnchor = entry.path === ANCHOR;
        return buildEarlyFailureResult({
          reason: 'Signed payload size or digest mismatch: ' + entry.path,
          layer: 'archive',
          status: 'TAMPERED',
          zipSafetyPassed: true,
          bundleSignatureValid: true,
          bundleId,
          merkleRoot,
          signerKeyId: bundleKeyId,
          signerFingerprint,
          trustedKeyFingerprint,
          signerKeySource,
          signerTrustStatus: validTrustStatus,
          signerTrustLabel: validTrustLabel,
          anchorStatus: tamperedAnchor ? 'invalid' : ANCHOR_NOT_CHECKED,
          checkOverrides: {
            archive_safety: 'pass',
            bundle_signature: 'pass',
            payload_inventory: 'fail',
            ...(tamperedAnchor ? { timestamp_anchor: 'fail' } : {}),
          },
        });
      }
    }
    if (pending.size > 0) {
      return buildEarlyFailureResult({
        reason: 'Incomplete signed payload inventory',
        layer: 'archive',
        status: 'TAMPERED',
        zipSafetyPassed: true,
        bundleSignatureValid: true,
        bundleId,
        merkleRoot,
        signerKeyId: bundleKeyId,
        signerFingerprint,
        trustedKeyFingerprint,
        signerKeySource,
        signerTrustStatus: validTrustStatus,
        signerTrustLabel: validTrustLabel,
        checkOverrides: {
          archive_safety: 'pass',
          bundle_signature: 'pass',
          payload_inventory: 'fail',
        },
      });
    }

    // Detect genuine authenticated multi-actor signing profile before single-signer chain checks.
    const authorityParsed = trustedParsed ?? embeddedParsed;
    const actorKeysMap =
      manifest.actor_keys_pem &&
      typeof manifest.actor_keys_pem === 'object' &&
      !Array.isArray(manifest.actor_keys_pem)
        ? (manifest.actor_keys_pem as Record<string, unknown>)
        : {};
    const delegatedItems: Array<{ keyId: string; timestamp: string }> = [];
    for (const node of nodes) {
      if (typeof node.key_id === 'string' && node.key_id !== authorityParsed.keyId) {
        delegatedItems.push({ keyId: node.key_id, timestamp: node.timestamp_utc });
      }
    }
    for (const head of [
      ...(sthRecord.history ?? []),
      ...(sthRecord.custody_history ?? []).map((item) => item.sth),
    ]) {
      if (head && typeof head.key_id === 'string' && head.key_id !== authorityParsed.keyId) {
        delegatedItems.push({ keyId: head.key_id, timestamp: head.timestamp_utc });
      }
    }
    if (delegatedItems.length > 0) {
      const delegatedKeyIds = Array.from(new Set(delegatedItems.map((item) => item.keyId)));
      let allAuthorized = true;
      for (const kid of delegatedKeyIds) {
        const actorPem = actorKeysMap[kid];
        if (typeof actorPem !== 'string') {
          allAuthorized = false;
          break;
        }
        try {
          const parsedActor = await parseEd25519SpkiPem(actorPem);
          if (parsedActor.keyId !== kid) {
            allAuthorized = false;
            break;
          }
        } catch {
          allAuthorized = false;
          break;
        }
      }
      if (allAuthorized) {
        for (const item of delegatedItems) {
          const ok = await verifyKeyManifestEntryLocally(
            keyManifest,
            authorityParsed.rawPublicKey,
            authorityParsed.keyId,
            item.keyId,
            item.timestamp,
          );
          if (!ok) {
            allAuthorized = false;
            break;
          }
        }
      }
      if (allAuthorized) {
        const message =
          'Unsupported signing profile in browser: this bundle uses separate actor keys authorized by the bundle signer (multi-actor profile). Browser verification supports single-signer Ed25519 bundles only; use the Python CLI instructions in README.md ("Python CLI" and "Verification and trust") to verify multi-actor bundles.';
        return buildEarlyFailureResult({
          reason: message,
          layer: 'signature',
          status: 'UNSUPPORTED_SIGNING_PROFILE',
          zipSafetyPassed: true,
          bundleSignatureValid: true,
          bundleId,
          merkleRoot,
          signerKeyId: bundleKeyId,
          signerFingerprint,
          trustedKeyFingerprint,
          signerKeySource,
          signerTrustStatus: validTrustStatus,
          signerTrustLabel: validTrustLabel,
          unsupportedProfile: {
            profile: 'multi_actor',
            actor_key_ids: delegatedKeyIds,
            cli_instructions: '.venv/bin/aerialproof-verify <bundle.aproof> --pubkey <trusted.pem> --json',
            message,
          },
          checkOverrides: {
            archive_safety: 'pass',
            bundle_signature: 'pass',
            payload_inventory: 'pass',
          },
        });
      }
    }

    const sth = sthRecord.history?.at(-1);
    let sthValid = Boolean(
      sth &&
        (await sha256Hex(files.get('signed_tree_heads.json')!)) === manifest.sth_sha256 &&
        (await verifySignedTreeHead(sth, verificationPem, String(manifest.merkle_root))) &&
        sth.tree_size === nodes.length,
    );
    let previous: SignedTreeHead | undefined;
    for (const record of sthRecord.custody_history ?? []) {
      if (previous ? record.sth.tree_size <= previous.tree_size : record.consistency_proof.length !== 0) {
        sthValid = false;
      }
      const head = record.sth;
      const leaves = (sthRecord.custody_leaf_hashes ?? [])
        .slice(0, head.tree_size)
        .map((value) => new TextEncoder().encode(value));
      const lifecycleValid = await verifyKeyManifestEntryLocally(
        keyManifest,
        authorityParsed.rawPublicKey,
        authorityParsed.keyId,
        head.key_id,
        head.timestamp_utc,
      );
      if (
        head.tree_size > (sthRecord.custody_leaf_hashes ?? []).length ||
        !lifecycleValid ||
        !(await verifySignedTreeHead(head, verificationPem, await merkleRootHex(leaves))) ||
        (previous &&
          !(await verifyConsistencyProof(
            previous.root_hash,
            previous.tree_size,
            head.root_hash,
            head.tree_size,
            record.consistency_proof,
          )))
      ) {
        sthValid = false;
      }
      previous = head;
    }
    if ((previous?.tree_size ?? 0) !== (sthRecord.custody_leaf_hashes ?? []).length) {
      sthValid = false;
    }

    const dagData = {
      mission_id: bundleId ?? 'uploaded-bundle',
      nodes,
      edges: [],
      merkle_proofs: proofs,
      key_manifest: keyManifest,
      signed_tree_heads: sthRecord.history,
      consistency_proofs: sthRecord.consistency_proofs,
      bundle_verification: {
        status: 'INVALID',
        verified: false,
        bundle_path: 'uploaded',
        bundle_id: String(manifest.bundle_id ?? ''),
        signer_key_id: String(manifest.signer_key_id ?? ''),
        merkle_root: String(manifest.merkle_root ?? ''),
        node_count: nodes.length,
        bundle_signature_valid: signatureCheck.verified,
        dag_integrity_valid: false,
        merkle_proofs_valid: false,
        failed_node_hashes: [],
        failed_proof_indices: [],
        failures: [],
      },
      ledger_verified: false,
      ledger_event_count: 0,
      public_key_pem: verificationPem,
    } as unknown as DAGResponse;

    const chain = await verifyProvenanceChainLocally(dagData, verificationPem);
    const listed = Array.isArray(manifest.node_hashes) ? manifest.node_hashes : [];
    const manifestHashesMatch =
      nodes.length === Number(manifest.node_count) &&
      nodes.length === listed.length &&
      nodes.every((node, i) => node.node_hash === listed[i]);
    const verified = signatureCheck.verified && chain.verified && manifestHashesMatch && sthValid;

    const failures: BundleVerificationFailure[] = [
      ...chain.failures.map(
        (f) =>
          ({
            layer: f.layer === 'key' ? 'signature' : f.layer,
            reason: f.reason,
            node_hash: f.node_hash,
            proof_index: f.proof_index,
          }) as BundleVerificationFailure,
      ),
    ];
    if (!signatureCheck.verified) {
      failures.unshift({
        layer: 'signature',
        reason: signatureCheck.reason,
        node_hash: null,
        proof_index: null,
      });
    }
    if (!sthValid) {
      failures.push({
        layer: 'signature',
        reason: 'Signed Tree Head signature, root, tree size, or digest verification failed',
        node_hash: null,
        proof_index: null,
      });
    }
    if (!manifestHashesMatch) {
      failures.push({
        layer: 'dag',
        reason: 'manifest node_count/node_hashes do not match dag_nodes.json',
        node_hash: null,
        proof_index: null,
      });
    }

    const dagIntegrityValid =
      manifestHashesMatch &&
      chain.dag_acyclic === true &&
      !chain.failures.some(
        (f) => f.layer === 'dag' || f.layer === 'key' || (f.layer === 'signature' && f.node_hash !== null),
      );
    const merkleProofsValid =
      proofs.length === nodes.length && !chain.failures.some((f) => f.layer === 'merkle');

    const anchorStatus = !sthValid
      ? ANCHOR_NOT_CHECKED
      : files.has(ANCHOR)
        ? 'anchor present, not verified offline'
        : 'absent';

    const checks: BundleCheckMap = {
      archive_safety: 'pass',
      bundle_signature: signatureCheck.verified ? 'pass' : 'fail',
      payload_inventory: 'pass',
      dag_integrity: dagIntegrityValid ? 'pass' : 'fail',
      node_hashes:
        chain.hashes_verified === null
          ? 'not_run'
          : chain.hashes_verified === nodes.length
            ? 'pass'
            : 'fail',
      node_signatures:
        chain.signatures_verified === null
          ? 'not_run'
          : chain.signatures_verified === nodes.length
            ? 'pass'
            : 'fail',
      signed_tree_head: sthValid ? 'pass' : 'fail',
      merkle_proofs: merkleProofsValid ? 'pass' : 'fail',
      timestamp_anchor: !sthValid ? 'not_run' : 'unavailable',
    };

    return {
      anchor_status: anchorStatus,
      status: verified ? 'VERIFIED' : 'TAMPERED',
      verified,
      zip_safety_checks_passed: true,
      bundle_signature_valid: signatureCheck.verified,
      dag_integrity_valid: dagIntegrityValid,
      merkle_proofs_valid: merkleProofsValid,
      signatures_verified: chain.signatures_verified,
      signatures_total: chain.signatures_verified !== null ? nodes.length : null,
      hashes_verified: chain.hashes_verified,
      hashes_total: chain.hashes_verified !== null ? nodes.length : null,
      merkle_proofs_verified: chain.merkle_proofs_verified,
      merkle_proofs_total: chain.merkle_proofs_total,
      checks,
      nodes,
      failures,
      reasons: failures.map((f) => f.reason),
      bundle_id: bundleId,
      merkle_root: merkleRoot,
      signer_key_id: bundleKeyId,
      signer_fingerprint: signerFingerprint,
      trusted_key_fingerprint: trustedKeyFingerprint,
      signer_key_source: signerKeySource,
      signer_trust_status: validTrustStatus,
      signer_trust_label: validTrustLabel,
      unsupported_profile: null,
    };
  } catch (err) {
    return resultError(
      err instanceof Error
        ? `Archive rejected: ${err.message}`
        : 'Archive rejected: unknown ZIP or JSON parsing failure.',
    );
  }
}
