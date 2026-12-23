/** 원본을 차례로 읽으며 추적 자료를 만드는 절차. 원본 좌표는 모두 0..1로 정규화한다. */
import type { Id } from '../core/model.ts';
import type { MatTrack, PointTrack, Series } from '../render/bank.ts';
import type { Lab } from './lab.ts';
import { type Grab, grabSize } from './grab.ts';
export interface Run { side?: number; from?: number; to?: number; progress?: (p: number) => void; stop?: () => boolean; /** 빼고 볼 영역(사람 등): 255=사용 */ mask?: (i: number, w: number, h: number) => Uint8Array | null }
const span = (g: Grab, id: Id, o: Run): { n: number; a: number; b: number; w: number; h: number } => { const e = g.store.entry(id); if (!e) throw new Error('원본 파일이 연결되지 않았습니다'); const n = e.frames.pts.length, [w, h] = grabSize(e.w, e.h, o.side ?? 640); return { n, a: Math.max(0, o.from ?? 0), b: Math.min(n, o.to ?? n), w, h }; };
const tick = (o: Run, k: number, n: number): void => { if (o.stop?.()) throw new Error('작업을 멈췄습니다'); o.progress?.(k / n); };
export async function cameraPath(g: Grab, lab: Lab, id: Id, o: Run & { kind?: 'shift' | 'sim' | 'affine' | 'persp' } = {}): Promise<MatTrack> {
  const { n, a, b, w, h } = span(g, id, o), L = lab.pinned(), m = new Float64Array(n * 9), conf: number[] = []; const kind = { shift: 0, sim: 1, affine: 2, persp: 3 }[o.kind ?? 'persp']; let pm: Uint8Array | null = null;
  try { for (let i = a; i < b; i++) { const f = await g.luma(id, i, w, h), mk = o.mask?.(i, w, h) ?? null; const r = await L.run<{ m: number[]; conf: number }>('camera', { f, w, h, kind, m: mk, pm, first: i === a }); pm = mk; m.set(r.m, i * 9); conf.push(r.conf); tick(o, i - a + 1, b - a); } } finally { if (L !== lab) L.close(); }
  for (let i = 0; i < a; i++) m.set(m.slice(a * 9, a * 9 + 9), i * 9); for (let i = b; i < n; i++) m.set(m.slice(b * 9 - 9, b * 9), i * 9); return { kind: 'mat', n, m, info: { conf: conf.reduce((s, v) => s + v, 0) / Math.max(1, conf.length), low: conf.filter(v => v < 0.35).length } };
}
/** at 프레임에서 고른 점들을 앞뒤로 추적한다. */
export async function trackPoints(g: Grab, lab: Lab, id: Id, pts: [number, number][], at: number, o: Run & { r?: number } = {}): Promise<PointTrack[]> {
  const { n, a, b, w, h } = span(g, id, o); const out = pts.map(() => ({ kind: 'point' as const, n, pts: new Float32Array(n * 2), ok: new Uint8Array(n) })); let done = 0; const put = (i: number, p: number[], ok: number[]) => out.forEach((t, k) => { t.pts[i * 2] = p[k * 2]! / w; t.pts[i * 2 + 1] = p[k * 2 + 1]! / h; t.ok[i] = ok[k]!; });
  for (const d of [1, -1]) { const L = lab.pinned(); try { let i = at; const f0 = await g.luma(id, i, w, h); const s = await L.run('points', { f: f0, w, h, r: o.r ?? 12, set: pts.flatMap(p => [p[0] * w, p[1] * h]) }); put(i, s.p, s.ok); for (i = at + d; i >= a && i < b; i += d) { const r = await L.run('points', { f: await g.luma(id, i, w, h), w, h, r: o.r ?? 12 }); put(i, r.p, r.ok); tick(o, ++done, b - a); } } finally { if (L !== lab) L.close(); } }
  for (const t of out) { for (let i = 0; i < a; i++) { t.pts[i * 2] = t.pts[a * 2]!; t.pts[i * 2 + 1] = t.pts[a * 2 + 1]!; } for (let i = b; i < n; i++) { t.pts[i * 2] = t.pts[b * 2 - 2]!; t.pts[i * 2 + 1] = t.pts[b * 2 - 1]!; } } return out;
}
export async function brightness(g: Grab, lab: Lab, id: Id, rows = 1, o: Run = {}): Promise<Series> { const { n, a, b, w, h } = span(g, id, { side: 160, ...o }); const v = new Float32Array(n * rows).fill(0.18); for (let i = a; i < b; i++) { v.set(await lab.run<Float32Array>('bright', { f: await g.luma(id, i, w, h), w, h, rows }), i * rows); tick(o, i - a + 1, b - a); } return { kind: 'series', n, dim: rows, v, rate: 0 }; }
