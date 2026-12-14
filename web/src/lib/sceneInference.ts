import registry from '../data/registry.json';
import { classes, type Version } from './localScene';
// Replicate separate horizontal and vertical Pillow bilinear passes on opaque RGB.
export function tensor(data: Uint8ClampedArray, n: number) {
  const f = new Float32Array(3 * 224 * 224),
    mean = [0.485, 0.456, 0.406],
    sd = [0.229, 0.224, 0.225];
  const coords = Array.from(
    { length: 224 },
    (_, i) =>
      // Pillow uses 22 fractional bits in its 8-bit resampling coefficients.
      Math.round(Math.max(0, Math.min(n - 1, ((i + 0.5) * n) / 224 - 0.5)) * 2 ** 22) / 2 ** 22,
  );
  coords.forEach((y, j) =>
    coords.forEach((x, i) => {
      const a = Math.floor(x),
        b = Math.floor(y);
      for (let c = 0; c < 3; c++) {
        const at = (row: number, col: number) => data[(row * n + col) * 4 + c]!;
        const line = (r: number) => Math.round(at(r, a) * (1 - x + a) + at(r, Math.ceil(x)) * (x - a));
        const pixel = Math.round(line(b) * (1 - y + b) + line(Math.ceil(y)) * (y - b));
        f[c * 224 * 224 + j * 224 + i] =
          Math.fround(Math.fround(pixel * Math.fround(1 / 255)) - Math.fround(mean[c]!)) /
          Math.fround(sd[c]!);
      }
    }),
  );
  return f;
}
export async function classify(graph: ArrayBuffer, v: Version, url: string) {
  const img = new Image();
  img.src = url;
  await img.decode();
  const canvas = document.createElement('canvas'),
    n = v === 'v3' ? 128 : 64;
  if (img.naturalWidth !== n || img.naturalHeight !== n) throw Error('Incompatible input');
  canvas.width = canvas.height = n;
  const ctx = canvas.getContext('2d')!;
  ctx.drawImage(img, 0, 0);
  const rgba = ctx.getImageData(0, 0, n, n).data;
  if (rgba.some((a, i) => i % 4 === 3 && a !== 255)) throw Error('Incompatible input · transparency');
  const spread = [0, 1, 2].map((c) => {
    let sum = 0,
      sq = 0;
    for (let i = c; i < rgba.length; i += 4) {
      sum += rgba[i]!;
      sq += rgba[i]! ** 2;
    }
    return Math.sqrt(Math.max(0, sq / n / n - (sum / n / n) ** 2));
  });
  if (Math.max(...spread) < 2) throw Error('Inconclusive · insufficient detail');
  const ort = await import('onnxruntime-web/wasm');
  ort.env.wasm.numThreads = 1;
  const session = await ort.InferenceSession.create(graph.slice(0), { executionProviders: ['wasm'] });
  try {
    const images = new ort.Tensor('float32', tensor(rgba, n), [1, 3, 224, 224]);
    const t = performance.now();
    const result = await session.run({ images });
    const ms = performance.now() - t;
    const z = Array.from(result.logits!.data as Float32Array);
    if (z.length !== 4 || !z.every(Number.isFinite)) throw Error('Invalid model output');
    const max = Math.max(...z),
      score = 1 / z.reduce((s, x) => s + Math.exp((x - max) / registry[v].temperature), 0);
    return {
      ms,
      score,
      decision: score >= registry[v].threshold ? classes[z.indexOf(max)]! : 'Inconclusive',
    };
  } finally {
    await session.release();
  }
}
