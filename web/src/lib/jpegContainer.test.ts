import { describe, expect, it } from 'vitest';
import { parseJpegContainer } from './jpegContainer';

const u16=(n:number)=>[n>>8,n&255];
const segment=(marker:number,payload:number[])=>[0xff,marker,...u16(payload.length+2),...payload];
function jpeg({tail=[],mpf=false,dqt=1}:{tail?:number[];mpf?:boolean;dqt?:number}={}){
  const app1=segment(0xe1,[...new TextEncoder().encode('Exif\0\0'),0xff,0xd9]);
  const app2=mpf?segment(0xe2,[...new TextEncoder().encode('MPF\0')]):[];
  const quant=segment(0xdb,[0,...Array(64).fill(dqt)]);
  const sof=segment(0xc0,[8,0,8,0,8,1,1,0x11,0]);
  const sos=segment(0xda,[1,1,0,0,63,0]);
  return new Uint8Array([0xff,0xd8,...app1,...app2,...quant,...sof,...sos,0x12,0xff,0x00,0xd9,0xff,0xd0,0x34,0xff,0xd9,...tail]);
}

describe('JPEG marker walk and DQT lookup',()=>{
  it('walks stuffed entropy bytes and restart markers, ignoring EOI bytes inside APP1 payload',()=>{
    const bytes=jpeg({tail:[0x41,0x42]});const report=parseJpegContainer(bytes);
    expect(report.format).toBe('JPEG');expect(report.eoi_offset).toBe(bytes.length-4);
    expect(report.segments.some(s=>s.name==='APP1')).toBe(true);expect(report.segments.some(s=>s.name==='RST0')).toBe(true);
    expect(report.unaccounted_trailing_ranges).toEqual([{start:bytes.length-2,end:bytes.length,severity:'FLAG',reason:'Unexplained bytes after JPEG EOI'}]);
  });
  it('classifies MPF additional image bytes as informational rather than tampering',()=>{
    const report=parseJpegContainer(jpeg({mpf:true,tail:[0xff,0xd8,1,2,0xff,0xd9]}));
    expect(report.accounted_trailing_ranges).toHaveLength(1);expect(report.accounted_trailing_ranges[0]?.severity).toBe('INFO');expect(report.unaccounted_trailing_ranges).toHaveLength(0);
  });
  it('returns nearest DQT profile and marks unlisted tables INFO',()=>{
    const report=parseJpegContainer(jpeg({dqt:7}));const match=report.dqt_tables[0]?.nearest_match;
    expect(match).toMatchObject({severity:'INFO',exact_match:false});expect(match?.nearest_table).toBeTruthy();expect(match?.distance).toBeGreaterThan(0);
  });
});
