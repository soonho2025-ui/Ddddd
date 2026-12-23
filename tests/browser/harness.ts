/** 브라우저 안에서 도는 시험 틀. run.mjs가 묶어서 연다. */
import { GL2, WGPU, type Gpu, type Tex } from '../../src/gpu/gpu.ts';
import { Gfx } from '../../src/gpu/gfx.ts';

export interface Ctx { gpu: Gpu; g: Gfx; log(...a: any[]): void; note: Record<string, unknown>; save(name: string, data: Uint8Array | ArrayBuffer | Blob): Promise<string>; sh(cmd: 'ffprobe' | 'ffmpeg' | 'sha', args: string[]): Promise<string>; file(path: string): Promise<ArrayBuffer>; precise(on: boolean): void }
interface T { name: string; f: (c: Ctx) => Promise<void> | void; gpu: boolean }
const all: T[] = [];
/** GPU 두 백엔드에서 모두 도는 시험 */
export const bt = (name: string, f: T['f']): void => { all.push({ name, f, gpu: true }); };
/** 백엔드와 무관해 한 번만 도는 시험 */
export const once = (name: string, f: T['f']): void => { all.push({ name, f, gpu: false }); };

export class Fail extends Error {}
export const ok = (v: unknown, m = '조건이 거짓입니다'): void => { if (!v) throw new Fail(m); };
export const eq = (a: unknown, b: unknown, m = ''): void => { const x = JSON.stringify(a), y = JSON.stringify(b); if (x !== y) throw new Fail(`${m} 기대 ${y?.slice(0, 300)} · 실제 ${x?.slice(0, 300)}`); };
export const near = (a: number, b: number, tol: number, m = ''): void => { if (!(Math.abs(a - b) <= tol)) throw new Fail(`${m} 기대 ${b}±${tol} · 실제 ${a}`); };
export const nearAll = (a: ArrayLike<number>, b: ArrayLike<number>, tol: number, m = ''): void => { for (let i = 0; i < b.length; i++) near(a[i]!, b[i]!, tol, `${m}[${i}]`); };

/** 화소 함수로 만든 선형 시험 영상 */
export function img(g: Gfx, w: number, h: number, f: (x: number, y: number) => readonly number[]): Tex {
  const d = new Float32Array(w * h * 4); for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const c = f(x, y), a = c[3] ?? 1; d.set([c[0]! * a, c[1]! * a, c[2]! * a, a], (y * w + x) * 4); }
  const t = g.tmp(w, h); g.gpu.put(t, d); return t;
}
export const gray = (v: number, a = 1): number[] => [v, v, v, a];
export interface Img { w: number; h: number; d: Float32Array; at(x: number, y: number): number[] }
export async function rd(g: Gfx, t: Tex): Promise<Img> { const r = await g.gpu.read(t); const d = r instanceof Float32Array ? r : Float32Array.from(r, v => v / 255); return { w: t.w, h: t.h, d, at: (x, y) => [...d.subarray((y * t.w + x) * 4, (y * t.w + x) * 4 + 4)] }; }
export const lum = (i: Img, x: number, y: number): number => { const c = i.at(x, y); return 0.2126 * c[0]! + 0.7152 * c[1]! + 0.0722 * c[2]!; };
export function centroid(i: Img, ch = 0, x0 = 0, y0 = 0, x1 = i.w, y1 = i.h, thr = 0): [number, number, number] { let s = 0, sx = 0, sy = 0; for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) { const v = i.d[(y * i.w + x) * 4 + ch]!; if (v > thr) { s += v; sx += v * (x + 0.5); sy += v * (y + 0.5); } } return [sx / s, sy / s, s]; }

const b64 = (u: Uint8Array): string => { let s = ''; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode(...u.subarray(i, i + 0x8000)); return btoa(s); };
export async function main(): Promise<void> {
  const q = new URLSearchParams(location.search), back = q.get('b') ?? 'webgl2', filter = q.get('f') ?? '', first = q.get('first') === '1'; const w = globalThis as any;
  let gpu: Gpu | null = null; const results: any[] = [];
  const open = async () => { const c = new OffscreenCanvas(64, 64); gpu = back === 'webgpu' ? await WGPU.create(c) : new GL2(c); if (!gpu) throw new Error('WebGPU 어댑터 없음'); };
  for (const t of all) {
    if (filter && !filter.split(',').some(k => t.name.includes(k))) continue; if (!t.gpu && !first) continue; await w.__begin(t.name); const t0 = performance.now(); const logs: string[] = [], note: Record<string, unknown> = {};
    try {
      if (!gpu || (gpu as Gpu).lost) await open(); const G = gpu!; const g = new Gfx(G); (g as any).stack.push(new Set());
      const base = G.work; const ctx: Ctx = { gpu: G, g, note, log: (...a) => logs.push(a.map(x => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')), precise: on => { G.work = on ? 'rgba32f' : 'rgba16f'; }, file: async p => { const r = await fetch(p); if (!r.ok) throw new Error(`${p} ${r.status}`); return r.arrayBuffer(); }, sh: (c, a) => w.__sh(c, a), save: async (n, d) => { const u = d instanceof Blob ? new Uint8Array(await d.arrayBuffer()) : d instanceof ArrayBuffer ? new Uint8Array(d) : d; const N = 6e6; for (let i = 0; i === 0 || i < u.length; i += N) await w.__save(n, b64(u.subarray(i, i + N)), i === 0); return n; } };
      const n0 = G.idle; void n0; try { await t.f(ctx); } finally { G.work = base; } for (const s of (g as any).stack) for (const x of s) G.free(x); results.push({ name: t.name, ok: true, ms: performance.now() - t0, logs, note });
    } catch (e: any) { results.push({ name: t.name, ok: false, ms: performance.now() - t0, logs, note, err: e instanceof Fail ? e.message : String(e?.stack ?? e).slice(0, 1200) }); if (!(e instanceof Fail)) { try { (gpu as any)?.dispose?.(); } catch { /* 이미 닫힘 */ } gpu = null; } }
    await w.__done(results[results.length - 1]);
  }
  await w.__end(back, (gpu as Gpu | null)?.name ?? '');
}
