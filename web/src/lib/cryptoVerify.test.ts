import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import type { StaticDemoSnapshot } from '../types/aerialproof';
import {
  canonicalizeJcs,
  parseEd25519SpkiPem,
  validateLoadedNodes,
  simulateLocalTamper,
  verifyProvenanceChainLocally,
} from './cryptoVerify';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DEMO_SNAPSHOT_PATH = path.resolve(__dirname, '../../public/demo/demo_snapshot.json');

function loadRealDemoSnapshot(): StaticDemoSnapshot {
  const raw = readFileSync(DEMO_SNAPSHOT_PATH, 'utf-8');
  return JSON.parse(raw) as StaticDemoSnapshot;
}

describe('RFC 8785 JCS Canonicalization', () => {
  it('sorts object keys deterministically by UTF-16 code units with no whitespace and canonical numbers', () => {
    const objA = {
      z: 1.0,
      b: [true, false, null, -0, 1e-7],
      a: {
        '\u2603': 'snowman',
        A: 42,
        a: 'lower',
      },
    };
    const objB = {
      a: {
        a: 'lower',
        A: 42,
        '\u2603': 'snowman',
      },
      b: [true, false, null, 0, 0.0000001],
      z: 1,
    };

    const canonA = canonicalizeJcs(objA);
    const canonB = canonicalizeJcs(objB);
    expect(canonA).toBe(canonB);
    expect(canonA).toBe('{"a":{"A":42,"a":"lower","☃":"snowman"},"b":[true,false,null,0,1e-7],"z":1}');
  });

  it('rejects non-finite floating point numbers per RFC 8785', () => {
    expect(() => canonicalizeJcs({ bad: Number.NaN })).toThrow();
    expect(() => canonicalizeJcs({ bad: Number.POSITIVE_INFINITY })).toThrow();
  });
});

describe('Cross-Language Ed25519 + RFC 6962 Merkle + JCS Chain Verification', () => {
  it('verifies every node hash, Ed25519 signature, and RFC 6962 Merkle proof in real Python demo_snapshot.json', async () => {
    const snapshot = loadRealDemoSnapshot();
    const parsedKey = await parseEd25519SpkiPem(snapshot.dag.public_key_pem);
    expect(parsedKey.keyId).toBe(snapshot.dag.bundle_verification.signer_key_id);

    const report = await verifyProvenanceChainLocally(
      snapshot.dag,
      snapshot.dag.public_key_pem,
    );

    expect(report.verified).toBe(true);
    expect(report.status).toBe('VERIFIED');
    expect(report.dag_acyclic).toBe(true);
    expect(report.node_count).toBe(snapshot.dag.nodes.length);
    expect(report.hashes_verified).toBe(snapshot.dag.nodes.length);
    expect(report.signatures_verified).toBe(snapshot.dag.nodes.length);
    expect(report.merkle_proofs_total).toBe(snapshot.dag.nodes.length);
    expect(report.merkle_proofs_verified).toBe(snapshot.dag.nodes.length);
    expect(report.failures).toHaveLength(0);
    expect(report.failed_node_hashes).toHaveLength(0);
    expect(report.failed_proof_indices).toHaveLength(0);
  });

  it('detects all 4 tamper attacks immediately and pinpoints exact offending node_hash', async () => {
    const snapshot = loadRealDemoSnapshot();

    for (const tamperType of [
      'flip_raw_byte',
      'mutate_confidence',
      'swap_model_hash',
      'alter_timestamp',
    ] as const) {
      const sim = simulateLocalTamper(snapshot.dag, tamperType);
      expect(sim.targetNodeHash).toBeTruthy();

      const report = await verifyProvenanceChainLocally(
        sim.mutatedDag,
        snapshot.dag.public_key_pem,
      );

      expect(report.verified).toBe(false);
      expect(report.status).toBe('TAMPERED');
      expect(report.failed_node_hashes).toContain(sim.targetNodeHash);
      expect(report.failed_proof_indices.length).toBeGreaterThanOrEqual(1);
      expect(report.failures.length).toBeGreaterThanOrEqual(1);
    }
  });
});

it('marks unexecuted chain metrics as null when PEM parsing fails', async () => {
  const snapshot = loadRealDemoSnapshot();
  const report = await verifyProvenanceChainLocally(snapshot.dag, 'not-a-valid-pem');
  expect(report.verified).toBe(false);
  expect(report.hashes_verified).toBeNull();
  expect(report.signatures_verified).toBeNull();
  expect(report.merkle_proofs_verified).toBeNull();
  expect(report.dag_acyclic).toBeNull();
});

it('rejects altered, duplicate, dangling and cyclic nodes at the workspace boundary', async () => {
  const original = loadRealDemoSnapshot().dag.nodes[0]!;
  await expect(validateLoadedNodes([original])).resolves.toBeUndefined();
  await expect(validateLoadedNodes([{ ...original, actor_id: 'other' }])).rejects.toThrow(/hash/);
  await expect(validateLoadedNodes([original, original])).rejects.toThrow(/Duplicate/);
  await expect(validateLoadedNodes([{ ...original, parent_hashes: ['missing'] }])).rejects.toThrow(/parent/);
  await expect(validateLoadedNodes([{ ...original, parent_hashes: [original.node_hash] }])).rejects.toThrow(/Cyclic/);
});
