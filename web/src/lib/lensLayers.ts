// Central differences, measured in 8-bit display luma per pixel.
export function outline(data: Uint8ClampedArray, w: number, h: number) {
  const luma = new Float32Array(w * h);
  for (let i = 0; i < luma.length; i++)
    luma[i] = 0.299 * data[4 * i]! + 0.587 * data[4 * i + 1]! + 0.114 * data[4 * i + 2]!;
  for (let i = 0; i < luma.length; i++) {
    const boundary = i < w || i >= w * (h - 1) || i % w === 0 || i % w === w - 1;
    const gradient = boundary ? 0 : Math.hypot(luma[i + 1]! - luma[i - 1]!, luma[i + w]! - luma[i - w]!) / 2;
    const t = Math.min(gradient / 55, 1);
    data.set([6 + t * 102, 22 + t * 222, 23 + t * 182, 255], 4 * i);
  }
}

// One-sided horizontal green-channel difference, false coloured for display.
export function residual(out: Uint8ClampedArray, source: Uint8ClampedArray, width: number) {
  for (let i = 0; i < source.length; i += 4) {
    const v = i % (4 * width) === 0 ? 0 : Math.min(255, Math.abs(source[i + 1]! - source[i - 3]!) * 6);
    out.set([v, v * 0.77, v * 0.43, 255], i);
  }
}
