import { createHash } from 'node:crypto';
import { expect, it } from 'vitest';
import { eligible, verifyGraph } from './localScene';
import { tensor } from './sceneInference';
import lab from '../data/lab.json';
it('requires declared scale and exactly sized context', () => {
  expect(eligible('v3', 128, 128, true, '0.125')).toBe(true);
  expect(eligible('v2', 64, 64, true, '0.125')).toBe(true);
  for (const scale of ['', '1', 'NaN', '0.25']) expect(eligible('v3', 128, 128, true, scale)).toBe(false);
  expect(eligible('v3', 128, 128, false, '0.125')).toBe(false);
  expect(eligible('v3', 64, 64, true, '0.125')).toBe(false);
});
it('refuses a substituted file', async () => {
  await expect(verifyGraph(new File(['fake'], 'candidate.onnx'), 'v3')).rejects.toThrow(/Integrity/);
});
it('preserves channel layout and normalization', () => {
  const t = tensor(new Uint8ClampedArray([255, 0, 0, 255]), 1);
  expect(t[0]).toBeCloseTo((1 - 0.485) / 0.229);
  expect(t[224 * 224]).toBeCloseTo(-0.456 / 0.224);
});
it('keeps comparison populations aligned and missing support explicit', () => {
  for (const c of lab.cohorts)
    for (const m of Object.values(c.models)) {
      expect(m.raw.n).toBe(Object.values(c.models)[0]!.scaled.n);
      expect(m.scaled.confusion.flat().reduce((a: number, b: number) => a + b, 0)).toBe(m.scaled.n);
    }
  expect(lab.cohorts[2]!.models.V3!.scaled.per_class[1]!.recall).toBeNull();
});
// Byte-for-byte fixtures from training.registry.tensor on a synthetic striped RGB grid.
it.each([
  [64, 'f7408633c252055eb057dc04a02a62186c27131a30440d89d596c5da71173213'],
  [128, '0ee28b68610f5b7cc4e05feac68e50fa4356cc672fe00d3afcd9d64ebcdb188a'],
] as const)('matches Python float32 preprocessing at width %i', (n, hash) => {
  const rgba = Uint8ClampedArray.from({ length: n * n * 4 }, (_, i) =>
    i % 4 === 3 ? 255 : ((Math.floor(i / 4) * 3 + (i % 4)) * 37 + 11) % 256,
  );
  expect(createHash('sha256').update(tensor(rgba, n)).digest('hex')).toEqual(hash);
});
it('does not report a detail-rejected crop as eligible', async () => {
  const { describe, initialScene } = await import('./localScene');
  expect(
    describe(
      { ...initialScene, aerial: true, scale: '0.125', status: 'Inconclusive · insufficient detail' },
      128,
      128,
      true,
    ).eligible,
  ).toBe(false);
});
