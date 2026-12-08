/**
 * Detect raster container format from a base64 payload so both synthetic PNG maps
 * (live offline mode) and curated JPEG/PNG photography render identically.
 */
export function imageDataUri(b64: string): string {
  if (!b64) {
    return '';
  }
  if (b64.startsWith('data:')) {
    return b64;
  }
  if (b64.startsWith('/9j/')) {
    return `data:image/jpeg;base64,${b64}`;
  }
  if (b64.startsWith('UklGR')) {
    return `data:image/webp;base64,${b64}`;
  }
  return `data:image/png;base64,${b64}`;
}
