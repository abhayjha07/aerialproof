import type { ImageForensicsReport } from '../types/aerialproof';
import { blake3 } from 'hash-wasm';
import { parseJpegContainer, type BrowserContainerReport } from './jpegContainer';

export const MAX_UPLOAD_BYTES = 52_428_800;
export const MAX_DECODED_PIXELS = 100_000_000;
export const MAX_PROCESS_DIMENSION = 1024;
export interface LiveImageInspectionResult {
  engine_source: 'browser_local' | 'local_python_fastapi' | 'browser_pyodide_worker';
  filename: string;
  diagnostic_size?: [number, number];
  luminance_histogram?: number[];
  format: BrowserContainerReport['format'];
  sha256: string;
  blake3?: string;
  width: number;
  height: number;
  rgb_data_url: string;
  ela_data_url: string;
  srm_data_url: string;
  ela_label: string;
  ela_block_max_to_median_ratio: number;
  srm_noise_inconsistency_ratio: number;
  patch_sharpness: { p90: number; p50: number; sharp_fraction: number };
  exif: Record<string, unknown> | null;
  exif_status: 'present' | 'absent' | 'unreadable';
  container: BrowserContainerReport | ImageForensicsReport['container'];
  forensics?: ImageForensicsReport;
  limitations: string[];
}
export class BrowserInspectionError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
    this.name = 'BrowserInspectionError';
  }
}

function dimensions(b: Uint8Array, parsed: BrowserContainerReport): { width: number; height: number } | null {
  const { format } = parsed;
  if (format === 'PNG' && b.length >= 24)
    return {
      width: (b[16]! << 24) | (b[17]! << 16) | (b[18]! << 8) | b[19]!,
      height: (b[20]! << 24) | (b[21]! << 16) | (b[22]! << 8) | b[23]!,
    };
  if (format === 'JPEG') {
    const sof = parsed.segments.find((s) => {
      const code = Number.parseInt(s.marker.slice(4), 16);
      return code >= 0xc0 && code <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(code);
    });
    if (sof && sof.length >= 9) {
      const i = sof.offset;
      return {
        height: (b[i + 5]! << 8) | b[i + 6]!,
        width: (b[i + 7]! << 8) | b[i + 8]!,
      };
    }
  }
  if (format === 'WEBP' && b.length >= 30) {
    const kind = String.fromCharCode(...b.slice(12, 16));
    if (kind === 'VP8X')
      return {
        width: 1 + b[24]! + (b[25]! << 8) + (b[26]! << 16),
        height: 1 + b[27]! + (b[28]! << 8) + (b[29]! << 16),
      };
    if (kind === 'VP8 ' && b.length >= 30)
      return {
        width: ((b[27]! << 8) | b[26]!) & 0x3fff,
        height: ((b[29]! << 8) | b[28]!) & 0x3fff,
      };
    if (kind === 'VP8L' && b.length >= 25)
      return {
        width: 1 + (((b[22]! & 0x3f) << 8) | b[21]!),
        height: 1 + (((b[24]! & 0x0f) << 10) | (b[23]! << 2) | ((b[22]! >> 6) & 3)),
      };
  }
  return null;
}
const percentile = (a: number[], p: number) => {
  const s = [...a].sort((x, y) => x - y);
  return s[Math.min(s.length - 1, Math.floor((s.length - 1) * p))] ?? 0;
};
function colorMap(v: number, stops: Array<[number, number, number]>): [number, number, number] {
  const x = Math.max(0, Math.min(1, v)) * (stops.length - 1);
  const i = Math.floor(x);
  const f = x - i;
  const a = stops[i] ?? stops[0]!;
  const z = stops[Math.min(stops.length - 1, i + 1)] ?? a;
  return [0, 1, 2].map((k) => Math.round(a[k]! + (z[k]! - a[k]!) * f)) as [number, number, number];
}
const inferno: [
  [number, number, number],
  [number, number, number],
  [number, number, number],
  [number, number, number],
  [number, number, number],
] = [
  [0, 0, 4],
  [87, 15, 109],
  [188, 55, 84],
  [249, 142, 8],
  [252, 255, 164],
];
const turbo: [
  [number, number, number],
  [number, number, number],
  [number, number, number],
  [number, number, number],
  [number, number, number],
] = [
  [48, 18, 59],
  [0, 145, 255],
  [50, 220, 190],
  [255, 220, 50],
  [180, 4, 38],
];
function canvasFor(w: number, h: number) {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  if (!ctx)
    throw new BrowserInspectionError(
      'CANVAS_UNAVAILABLE',
      'Canvas pixel access is unavailable in this browser.',
    );
  return { c, ctx };
}

export async function inspectImageInBrowser(
  file: File,
  signal?: AbortSignal,
  stage?: (message: string) => void,
): Promise<LiveImageInspectionResult> {
  if (file.size > MAX_UPLOAD_BYTES)
    throw new BrowserInspectionError(
      'FILE_TOO_LARGE',
      `File exceeds the ${MAX_UPLOAD_BYTES} byte upload limit.`,
    );
  stage?.('Reading file and checking dimensions…');
  const raw = new Uint8Array(await file.arrayBuffer());
  signal?.throwIfAborted();
  const container = parseJpegContainer(raw);
  if (container.format === 'UNKNOWN')
    throw new BrowserInspectionError('UNSUPPORTED_FORMAT', 'Select a JPEG, PNG, or WebP image.');
  // Animated files would keep changing under a static diagnostic overlay.
  if (container.format === 'WEBP' && raw[15] === 88 && (raw[20] ?? 0) & 2)
    throw new BrowserInspectionError('ANIMATION', 'Choose a still WebP frame.');
  if (container.format === 'PNG') {
    const view = new DataView(raw.buffer);
    for (let at = 8; at + 12 <= raw.length; at += 12 + view.getUint32(at)) {
      const tag = view.getUint32(at + 4);
      if (tag === 0x49444154) break; // IDAT
      if (tag === 0x6163544c) throw new BrowserInspectionError('ANIMATION', 'Choose a still PNG frame.');
    }
  }
  const dim = dimensions(raw, container);
  if (!dim || dim.width < 8 || dim.height < 8)
    throw new BrowserInspectionError(
      'INVALID_IMAGE_DIMENSIONS',
      'Choose a decodable image at least 8 × 8 pixels.',
    );
  if (dim.width * dim.height > MAX_DECODED_PIXELS)
    throw new BrowserInspectionError(
      'PIXEL_LIMIT_EXCEEDED',
      `Image dimensions exceed the ${MAX_DECODED_PIXELS.toLocaleString()} pixel safety limit.`,
    );
  stage?.('Hashing file and reading metadata…');
  const digest = await crypto.subtle.digest('SHA-256', raw.buffer);
  const sha256 = [...new Uint8Array(digest)].map((x) => x.toString(16).padStart(2, '0')).join('');
  const b3 = await blake3(raw);
  let exif: Record<string, unknown> | null = null;
  let exif_status: LiveImageInspectionResult['exif_status'] = 'absent';
  try {
    const { default: exifr } = await import('exifr');
    const parsed = await exifr.parse(file, { gps: true });
    if (parsed && typeof parsed === 'object') {
      const p = parsed as Record<string, unknown>;
      const allowed = [
        'Make',
        'Model',
        'Orientation',
        'DateTimeOriginal',
        'CreateDate',
        'LensModel',
        'ISO',
        'FNumber',
        'ExposureTime',
        'GPSLatitude',
        'GPSLongitude',
        'GPSAltitude',
      ];
      const out: Record<string, unknown> = {};
      for (const k of allowed) if (p[k] !== undefined) out[k] = p[k];
      exif = out;
      exif_status = Object.keys(out).length ? 'present' : 'absent';
    }
  } catch {
    exif_status = 'unreadable';
  }
  signal?.throwIfAborted();
  stage?.('Decoding image…');
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new BrowserInspectionError('IMAGE_DECODE_FAILED', 'The browser could not decode this image.');
  }
  try {
    signal?.throwIfAborted();
    stage?.('Computing compression and residual maps…');
    const scale = Math.min(1, MAX_PROCESS_DIMENSION / Math.max(bitmap.width, bitmap.height));
    const w = Math.max(1, Math.round(bitmap.width * scale));
    const h = Math.max(1, Math.round(bitmap.height * scale));
    const { c, ctx } = canvasFor(w, h);
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(bitmap, 0, 0, w, h);
    const rgb = ctx.getImageData(0, 0, w, h);
    const rgbUrl = c.toDataURL('image/jpeg', 0.88);
    const encoded = await new Promise<Blob | null>((resolve) => c.toBlob(resolve, 'image/jpeg', 0.9));
    let elaRatio = 1;
    const elaCanvas = document.createElement('canvas');
    elaCanvas.width = w;
    elaCanvas.height = h;
    const ectx = elaCanvas.getContext('2d', { willReadFrequently: true });
    if (!encoded || !ectx)
      throw new BrowserInspectionError('CANVAS_ENCODE_FAILED', 'Approximate ELA could not be generated.');
    const redecoded = await createImageBitmap(encoded);
    ectx.drawImage(redecoded, 0, 0, w, h);
    redecoded.close();
    signal?.throwIfAborted();
    const rec = ectx.getImageData(0, 0, w, h);
    const diff = new Float32Array(w * h);
    for (let i = 0, j = 0; i < diff.length; i++, j += 4)
      diff[i] =
        (Math.abs(rgb.data[j]! - rec.data[j]!) +
          Math.abs(rgb.data[j + 1]! - rec.data[j + 1]!) +
          Math.abs(rgb.data[j + 2]! - rec.data[j + 2]!)) /
        3;
    const blocks: number[] = [];
    for (let by = 0; by < 8; by++)
      for (let bx = 0; bx < 8; bx++) {
        let sum = 0,
          n = 0;
        for (let y = Math.floor((by * h) / 8); y < Math.floor(((by + 1) * h) / 8); y++)
          for (let x = Math.floor((bx * w) / 8); x < Math.floor(((bx + 1) * w) / 8); x++) {
            sum += diff[y * w + x] ?? 0;
            n++;
          }
        blocks.push(n ? sum / n : 0);
      }
    const med = percentile(blocks, 0.5);
    elaRatio = percentile(blocks, 1) / (med + 1e-6);
    const eimg = ectx.createImageData(w, h);
    let maxDiff = 1;
    for (let i = 0; i < diff.length; i++) if (diff[i]! > maxDiff) maxDiff = diff[i]!;
    for (let i = 0, j = 0; i < diff.length; i++, j += 4) {
      const col = colorMap((diff[i] ?? 0) / maxDiff, inferno);
      eimg.data[j] = col[0];
      eimg.data[j + 1] = col[1];
      eimg.data[j + 2] = col[2];
      eimg.data[j + 3] = 255;
    }
    ectx.putImageData(eimg, 0, 0);
    const elaUrl = elaCanvas.toDataURL('image/png');
    const lum = new Float32Array(w * h);
    for (let i = 0, j = 0; i < lum.length; i++, j += 4)
      lum[i] = 0.299 * rgb.data[j]! + 0.587 * rgb.data[j + 1]! + 0.114 * rgb.data[j + 2]!;
    const residual = new Float32Array(w * h);
    for (let y = 1; y < h - 1; y++)
      for (let x = 1; x < w - 1; x++) {
        const i = y * w + x;
        residual[i] =
          Math.abs(2 * lum[i]! - lum[i - 1]! - lum[i + 1]!) +
          Math.abs(2 * lum[i]! - lum[i - w]! - lum[i + w]!);
      }
    const noiseBlocks: number[] = [];
    for (let by = 0; by < 8; by++)
      for (let bx = 0; bx < 8; bx++) {
        let sum = 0,
          sq = 0,
          n = 0;
        for (let y = Math.floor((by * h) / 8); y < Math.floor(((by + 1) * h) / 8); y++)
          for (let x = Math.floor((bx * w) / 8); x < Math.floor(((bx + 1) * w) / 8); x++) {
            const v = residual[y * w + x] ?? 0;
            sum += v;
            sq += v * v;
            n++;
          }
        noiseBlocks.push(Math.sqrt(Math.max(0, sq / Math.max(1, n) - (sum / Math.max(1, n)) ** 2)));
      }
    const noiseMedian = percentile(noiseBlocks, 0.5);
    const noiseRatio = percentile(noiseBlocks, 1) / (noiseMedian + 1e-6);
    const sCanvas = document.createElement('canvas');
    sCanvas.width = w;
    sCanvas.height = h;
    const sctx = sCanvas.getContext('2d');
    if (!sctx) throw new BrowserInspectionError('CANVAS_UNAVAILABLE', 'Canvas pixel access is unavailable.');
    const simg = sctx.createImageData(w, h);
    let maxR = 1;
    for (let i = 0; i < residual.length; i++) if (residual[i]! > maxR) maxR = residual[i]!;
    for (let i = 0, j = 0; i < residual.length; i++, j += 4) {
      const col = colorMap((residual[i] ?? 0) / maxR, turbo);
      simg.data[j] = col[0];
      simg.data[j + 1] = col[1];
      simg.data[j + 2] = col[2];
      simg.data[j + 3] = 255;
    }
    sctx.putImageData(simg, 0, 0);
    const sharp: number[] = [];
    for (let by = 0; by < 8; by++)
      for (let bx = 0; bx < 8; bx++) {
        const vals: number[] = [];
        for (
          let y = Math.max(1, Math.floor((by * h) / 8));
          y < Math.min(h - 1, Math.floor(((by + 1) * h) / 8));
          y++
        )
          for (
            let x = Math.max(1, Math.floor((bx * w) / 8));
            x < Math.min(w - 1, Math.floor(((bx + 1) * w) / 8));
            x++
          ) {
            const i = y * w + x;
            vals.push(4 * lum[i]! - lum[i - 1]! - lum[i + 1]! - lum[i - w]! - lum[i + w]!);
          }
        const mean = vals.reduce((a, v) => a + v, 0) / Math.max(1, vals.length);
        sharp.push(vals.reduce((a, v) => a + (v - mean) ** 2, 0) / Math.max(1, vals.length));
      }
    const histogram = Array<number>(256).fill(0);
    for (const value of lum) histogram[Math.round(value)]!++;
    return {
      engine_source: 'browser_local',
      diagnostic_size: [w, h],
      luminance_histogram: histogram,
      filename: file.name,
      format: container.format,
      sha256,
      blake3: b3,
      width: bitmap.width,
      height: bitmap.height,
      rgb_data_url: rgbUrl,
      ela_data_url: elaUrl,
      srm_data_url: sCanvas.toDataURL('image/png'),
      ela_label: 'Approximate browser ELA (browser JPEG encoder differs from Pillow)',
      ela_block_max_to_median_ratio: Number(elaRatio.toFixed(4)),
      srm_noise_inconsistency_ratio: Number(noiseRatio.toFixed(4)),
      patch_sharpness: {
        p90: Number(percentile(sharp, 0.9).toFixed(3)),
        p50: Number(percentile(sharp, 0.5).toFixed(3)),
        sharp_fraction: Number((sharp.filter((v) => v >= 50).length / sharp.length).toFixed(4)),
      },
      exif,
      exif_status,
      container,
      limitations: [
        `Diagnostics at ${w} × ${h} pixels, first frame, transparency composited on black. RGB report preview uses JPEG.`,
        'ELA and gradient overlays are manual review aids; browser JPEG encoding differs from Pillow and other encoders.',
        'No hardware root-of-trust or camera attestation is checked.',
        'C2PA credentials, perceptual hashes, clipping/entropy metrics, and thresholded forensic flags are not computed in browser-native mode.',
        'This does not prove the image is authentic or free of edits, generative inpainting, or sensor spoofing.',
      ],
    };
  } finally {
    bitmap.close();
  }
}
