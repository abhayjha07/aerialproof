import { it, expect } from 'vitest';
import { canaryInput } from './canaryInput';
it.each([0, 1, 2, 3])(
  'fills rectangular NHWC and NCHW views with identical probe %i',
  (variant) => {
    const a = canaryInput(5, 7, true, variant),
      b = canaryInput(5, 7, false, variant);
    expect(a).toHaveLength(105);
    for (let pixel = 0; pixel < 35; pixel++)
      for (let channel = 0; channel < 3; channel++) {
        expect(a[pixel * 3 + channel]).toBe(b[channel * 35 + pixel]);
      }
    expect(a[104]).toBeGreaterThan(0);
  },
);
it('weights the center twice and clamps horizontal blur at both ends', () => {
  const a = canaryInput(5, 7, true, 3);
  expect(a[0]).toBeCloseTo(17 / 1020);
  expect(a[18]).toBeCloseTo((85 + 3 * 102) / 1020);
});
