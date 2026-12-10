import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import exifr from 'exifr';
import { blake3 } from 'hash-wasm';
import { describe, expect, it } from 'vitest';
import type { StaticDemoSnapshot } from '../types/aerialproof';
import { parseJpegContainer } from './jpegContainer';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '../../..');

const ATTRIBUTED_FIXTURES = [
  'flood_01_nc_107.jpg',
  'urban_01_ontario_interchange.jpg',
  'water_01_ocean_drone.jpg',
] as const;

async function browserSha256Hex(raw: Uint8Array): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', raw.slice().buffer as ArrayBuffer);
  return [...new Uint8Array(digest)].map((x) => x.toString(16).padStart(2, '0')).join('');
}

describe('AP-21 cross-path comparison on attributed local JPEG fixtures', () => {
  it('agrees on raw-byte SHA-256, BLAKE3, EXIF absence, and JPEG EOI/DQT structure against Python outputs', async () => {
    const snapshot = JSON.parse(
      readFileSync(path.resolve(ROOT, 'web/public/demo/demo_snapshot.json'), 'utf8'),
    ) as StaticDemoSnapshot;

    const rawArtifactDigestsBySha = new Map<
      string,
      { sha256: string; blake3: string; sampleId: string }
    >();
    for (const node of snapshot.dag.nodes) {
      if (node.node_type !== 'RawArtifact') continue;
      const digest = node.payload.digest as { sha256?: string; blake3?: string } | undefined;
      if (digest?.sha256 && digest?.blake3 &&
          typeof node.payload.artifact_id === 'string' && snapshot.samples[node.payload.artifact_id]) {
        rawArtifactDigestsBySha.set(digest.sha256, {
          sha256: digest.sha256,
          blake3: digest.blake3,
          sampleId: node.payload.artifact_id,
        });
      }
    }

    for (const name of ATTRIBUTED_FIXTURES) {
      const raw = new Uint8Array(readFileSync(path.resolve(ROOT, 'assets/demo_uav', name)));
      const sha = await browserSha256Hex(raw);
      const b3 = await blake3(raw);

      // Exact SHA-256 + BLAKE3 agreement with Python RawArtifact digest on identical original bytes.
      const pythonRecord = rawArtifactDigestsBySha.get(sha);
      expect(pythonRecord, `Expected ${name} in demo_snapshot RawArtifact records`).toBeDefined();
      expect(sha).toBe(pythonRecord!.sha256);
      expect(b3).toBe(pythonRecord!.blake3);

      const pythonSample = snapshot.samples[pythonRecord!.sampleId];
      expect(pythonSample).toBeDefined();

      // Browser container parser vs Python inspect_container on the exact same original JPEG bytes.
      const browserContainer = parseJpegContainer(raw);
      expect(browserContainer.format).toBe('JPEG');
      expect(browserContainer.eoi_offset).toBe(pythonSample!.forensics.container.eoi_offset);
      expect(browserContainer.trailing_bytes_count).toBe(
        pythonSample!.forensics.container.trailing_bytes_count,
      );
      expect(browserContainer.unaccounted_trailing_ranges).toHaveLength(0);
      expect(browserContainer.dqt_tables.map((t) => t.table_id)).toEqual(
        pythonSample!.forensics.container.dqt_tables.map((t) => t.table_id),
      );

      // Browser EXIF parser reports no metadata (normalized fixtures omit camera EXIF).
      const parsedExif = await exifr.parse(raw, { gps: true });
      expect(parsedExif ?? undefined).toBeUndefined();
    }
  });
});
