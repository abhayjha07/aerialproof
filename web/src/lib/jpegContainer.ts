import qtableDatabase from '../data/device_qtables.json';

export type ContainerSeverity = 'INFO' | 'FLAG';
export interface ContainerRange { start: number; end: number; severity: ContainerSeverity; reason: string }
export interface DqtMatch { nearest_table: string; distance: number; estimated_quality: number; exact_match: boolean; severity:'INFO' }
export interface ParsedDqt { table_id: number; precision: number; values: number[]; nearest_match: DqtMatch | null }
export interface BrowserContainerReport {
  format: 'JPEG' | 'PNG' | 'WEBP' | 'UNKNOWN';
  segments: Array<{ marker: string; name: string; offset: number; length: number }>;
  eoi_offset: number | null;
  total_bytes: number;
  trailing_bytes_count: number;
  accounted_trailing_ranges: ContainerRange[];
  unaccounted_trailing_ranges: ContainerRange[];
  dqt_tables: ParsedDqt[];
}

const entries = qtableDatabase.entries as Array<{ id: string; family: string; quality: number; luminance: number[] }>;
const zigzag = [0,1,8,16,9,2,3,10,17,24,32,25,18,11,4,5,12,19,26,33,40,48,41,34,27,20,13,6,7,14,21,28,35,42,49,56,57,50,43,36,29,22,15,23,30,37,44,51,58,59,52,45,38,31,39,46,53,60,61,54,47,55,62,63];
const hex = (n: number) => `0x${n.toString(16).padStart(2, '0').toUpperCase()}`;

function nearestDqt(values: number[]): DqtMatch {
  let best = { nearest_table: '', distance: Number.POSITIVE_INFINITY, estimated_quality: 0, exact_match: false, severity:'INFO' as const };
  for (const entry of entries) {
    const distance = values.reduce((sum, value, i) => sum + Math.abs(value - (entry.luminance[i] ?? 0)), 0);
    if (distance < best.distance) best = { nearest_table: entry.family, distance, estimated_quality: entry.quality, exact_match: distance === 0, severity:'INFO' };
  }
  return best;
}

function detectFormat(b: Uint8Array): BrowserContainerReport['format'] {
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return 'JPEG';
  if (b.length >= 8 && [137,80,78,71,13,10,26,10].every((v,i) => b[i] === v)) return 'PNG';
  if (b.length >= 12 && String.fromCharCode(...b.slice(0,4)) === 'RIFF' && String.fromCharCode(...b.slice(8,12)) === 'WEBP') return 'WEBP';
  return 'UNKNOWN';
}

function parseJpeg(b: Uint8Array): Pick<BrowserContainerReport, 'segments'|'eoi_offset'|'dqt_tables'|'accounted_trailing_ranges'|'unaccounted_trailing_ranges'> {
  const segments: BrowserContainerReport['segments'] = [{ marker: '0xFFD8', name: 'SOI', offset: 0, length: 2 }];
  const dqt_tables: ParsedDqt[] = [];
  const metadataHints: string[] = [];
  let eoi_offset: number | null = null;
  let pos = 2;
  const readMarker = (from: number): { marker: number; start: number; after: number } | null => {
    let i = from;
    while (i < b.length && b[i] !== 0xff) i++;
    if (i >= b.length) return null;
    const start = i;
    while (i < b.length && b[i] === 0xff) i++;
    if (i >= b.length) return null;
    return { marker: b[i]!, start, after: i + 1 };
  };
  while (pos < b.length) {
    const found = readMarker(pos);
    if (!found) break;
    const { marker, start, after } = found;
    if (marker === 0x00) { pos = after; continue; }
    if (marker === 0xd9) { eoi_offset = start; segments.push({ marker: '0xFFD9', name: 'EOI', offset: start, length: after - start }); pos = after; break; }
    const standalone = marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7);
    if (standalone) { segments.push({ marker: `0xFF${marker.toString(16).padStart(2,'0').toUpperCase()}`, name: marker >= 0xd0 && marker <= 0xd7 ? `RST${marker - 0xd0}` : marker === 0xd8 ? 'SOI' : 'TEM', offset: start, length: after - start }); pos = after; continue; }
    if (after + 1 >= b.length) break;
    const segLen = ((b[after]! << 8) | b[after + 1]!);
    if (segLen < 2 || after + segLen > b.length) break;
    const dataStart = after + 2;
    const dataEnd = after + segLen;
    const name = marker === 0xdb ? 'DQT' : marker === 0xe1 ? 'APP1' : marker === 0xe2 ? 'APP2' : marker === 0xda ? 'SOS' : marker === 0xc0 ? 'SOF0' : marker === 0xc2 ? 'SOF2' : marker === 0xc4 ? 'DHT' : `MARKER_${hex(marker)}`;
    segments.push({ marker: `0xFF${marker.toString(16).padStart(2,'0').toUpperCase()}`, name, offset: start, length: (after + segLen) - start });
    const ascii = String.fromCharCode(...b.slice(dataStart, Math.min(dataEnd, dataStart + 4096)));
    if (marker === 0xe1 || marker === 0xe2) {
      if (ascii.includes('hdrgm:Version') || ascii.includes('GContainer:Directory')) metadataHints.push('Ultra HDR / gain-map metadata');
      if (ascii.includes('MotionPhoto') || ascii.includes('MicroVideo')) metadataHints.push('Motion Photo metadata');
      if (marker === 0xe2 && ascii.startsWith('MPF\0')) metadataHints.push('MPF multi-picture metadata');
    }
    if (marker === 0xdb) {
      let p = dataStart;
      while (p < dataEnd) {
        const spec = b[p++]!; const precision = spec >> 4; const table_id = spec & 0x0f; const bytes = precision === 0 ? 1 : 2;
        if (precision > 1 || p + 64 * bytes > dataEnd) break;
        const values = new Array<number>(64);
        for (let i=0;i<64;i++) { const v = bytes === 1 ? b[p]! : (b[p]! << 8) | b[p+1]!; p += bytes; values[zigzag[i]!] = v; }
        dqt_tables.push({ table_id, precision, values, nearest_match: table_id === 0 ? nearestDqt(values) : null });
      }
    }
    pos = dataEnd;
    if (marker === 0xda) {
      let i = pos;
      while (i < b.length) {
        if (b[i] !== 0xff) { i++; continue; }
        const markerStart = i;
        i++;
        while (i < b.length && b[i] === 0xff) i++;
        if (i >= b.length) { i = b.length; break; }
        const entropyMarker = b[i]!;
        if (entropyMarker === 0x00) { i++; continue; }
        if (entropyMarker >= 0xd0 && entropyMarker <= 0xd7) {
          segments.push({ marker: `0xFF${entropyMarker.toString(16).padStart(2,'0').toUpperCase()}`, name: `RST${entropyMarker - 0xd0}`, offset: markerStart, length: i + 1 - markerStart });
          i++;
          continue;
        }
        pos = markerStart;
        break;
      }
      if (i >= b.length) break;
    }
  }
  const accounted_trailing_ranges: ContainerRange[] = [];
  const unaccounted_trailing_ranges: ContainerRange[] = [];
  if (eoi_offset !== null && eoi_offset + 2 < b.length) {
    const start = eoi_offset + 2;
    const tail = b.slice(start);
    const tailText = String.fromCharCode(...tail.slice(0, Math.min(tail.length, 4096)));
    const mpf = metadataHints.some(h => h.startsWith('MPF')) && tail[0] === 0xff && tail[1] === 0xd8;
    const motion = metadataHints.some(h => h.startsWith('Motion Photo')) && tailText.includes('ftyp');
    const gain = metadataHints.some(h => h.startsWith('Ultra HDR')) && tail[0] === 0xff && tail[1] === 0xd8;
    if (mpf || motion || gain) accounted_trailing_ranges.push({ start, end: b.length, severity: 'INFO', reason: mpf ? 'MPF-declared additional picture data' : motion ? 'Motion Photo appended video payload' : 'Ultra HDR / gain-map companion image' });
    else unaccounted_trailing_ranges.push({ start, end: b.length, severity: 'FLAG', reason: 'Unexplained bytes after JPEG EOI' });
  }
  return { segments, eoi_offset, dqt_tables, accounted_trailing_ranges, unaccounted_trailing_ranges };
}

export function parseJpegContainer(input: ArrayBuffer | Uint8Array): BrowserContainerReport {
  const b = input instanceof Uint8Array ? input : new Uint8Array(input);
  const format = detectFormat(b);
  if (format === 'JPEG') { const parsed=parseJpeg(b); return { format, total_bytes: b.length, trailing_bytes_count: parsed.unaccounted_trailing_ranges.concat(parsed.accounted_trailing_ranges).reduce((n,r)=>n+r.end-r.start,0), ...parsed }; }
  const segments: BrowserContainerReport['segments'] = [];
  if (format === 'PNG') {
    let pos=8; while (pos+12<=b.length) { const len=(b[pos]!<<24)|(b[pos+1]!<<16)|(b[pos+2]!<<8)|b[pos+3]!; const name=String.fromCharCode(...b.slice(pos+4,pos+8)); segments.push({marker:name,name,offset:pos,length:Math.max(12,len+12)}); pos+=Math.max(12,len+12); if(name==='IEND') break; }
  } else if (format === 'WEBP' && b.length >= 12) {
    let pos=12; while(pos+8<=b.length){const name=String.fromCharCode(...b.slice(pos,pos+4)); const len=b[pos+4]!|(b[pos+5]!<<8)|(b[pos+6]!<<16)|(b[pos+7]!<<24); const total=len+(len&1)+8; segments.push({marker:name,name,offset:pos,length:total});pos+=total;}
  }
  return { format, segments, eoi_offset:null,total_bytes:b.length,trailing_bytes_count:0,accounted_trailing_ranges:[],unaccounted_trailing_ranges:[],dqt_tables:[] };
}
