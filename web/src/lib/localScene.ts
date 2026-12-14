import registry from '../data/registry.json';
export type Version = keyof typeof registry;
export const classes = ['Building', 'Grass', 'Road', 'Water'];
export function eligible(version: Version, w: number, h: number, aerial: boolean, scale: string) {
  return aerial && Number(scale) === 0.125 && w === h && w === (version === 'v3' ? 128 : 64);
}
export async function verifyGraph(file: File, v: Version) {
  if (file.size !== registry[v].bytes) throw Error('Integrity verification failed');
  const data = await file.arrayBuffer();
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), (x) =>
    x.toString(16).padStart(2, '0'),
  ).join('');
  if (digest !== registry[v].sha256) throw Error('Integrity verification failed');
  return data;
}
export async function classify(graph: ArrayBuffer, v: Version, url: string) {
  return (await import('./sceneInference')).classify(graph, v, url);
}
export type Scene = {
  version: Version;
  status: string;
  aerial: boolean;
  scale: string;
  result?: Awaited<ReturnType<typeof classify>>;
};
export const initialScene: Scene = { version: 'v3', status: 'Model unavailable', aerial: false, scale: '' };
export const displayScore = (score: number) => (score >= 0.9995 ? '>0.999' : score.toFixed(3));
export function describe(s: Scene, w: number, h: number, source: boolean) {
  const v = s.version;
  return {
    ...s,
    model: 'MobileNetV3-Small ' + v.toUpperCase(),
    ...registry[v],
    ms: s.result?.ms,
    eligible:
      source && eligible(v, w, h, s.aerial, s.scale) && !/^(Incompatible|Inconclusive)/.test(s.status),
    processing: 'Browser · experimental',
    declarations: 'Aerial and scale fields are user declarations only',
    limitations: 'Scene only. Geographic transfer unreliable, especially water. No authenticity inference.',
  };
}
