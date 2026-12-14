import { expect, it } from 'vitest';
import { zoomAt } from './InspectionStage';
import { outline, residual } from '../lib/lensLayers';
it('preserves the pixel beneath the zoom anchor', () => {
  const point = { x: 110, y: 65 };
  const view = { x: 30, y: -25, zoom: 2 };
  const next = zoomAt(view, point, 6);
  expect((point.x - next.x) / next.zoom).toBe((point.x - view.x) / view.zoom);
  expect((point.y - next.y) / next.zoom).toBe((point.y - view.y) / view.zoom);
});
it('shows local contrast on a step and leaves flat areas at the floor', () => {
  const data = new Uint8ClampedArray(7 * 5 * 4);
  for (let i = 0; i < 35; i++) if (i % 7 >= 4) data.fill(255, i * 4, i * 4 + 4);
  outline(data, 7, 5);
  expect(data[4 * 15]).toEqual(data[4 * 19]);
  expect(data[4 * 17]!).toBeGreaterThan(data[4 * 15]!);
});
it('never compares the left border to the previous scanline', () => {
  const output = new Uint8ClampedArray(16);
  residual(output, new Uint8ClampedArray([0, 10, 0, 255, 0, 30, 0, 255, 0, 50, 0, 255, 0, 50, 0, 255]), 2);
  expect([output[0], output[4], output[8], output[12]]).toEqual([0, 120, 0, 0]);
});
