/** 프레임 보관소: 해독한 프레임을 작업 크기의 GPU 텍스처로 보관하고 오래 안 쓴 것부터 비운다. */
import type { Asset, Id } from '../core/model.ts';
import type { Frames } from '../core/speed.ts';
import type { Fmt, Tex } from '../gpu/gpu.ts';
import type { Gfx } from '../gpu/gfx.ts';
import { I3, primMat, rotMat, TRC, yuvIn } from '../gpu/color.ts';
import type { VideoReader } from './reader.ts';

export type Synth = (g: Gfx, idx: number, w: number, h: number) => Tex;
interface Entry { asset: Asset; frames: Frames; w: number; h: number; reader?: VideoReader; bitmap?: ImageBitmap; synth?: Synth; /** 미리보기용 가벼운 사본(번호가 원본과 같다) */ lite?: LiteSrc; /** 곁 보관소가 따온 원래 항목 */ of?: Entry }
export interface LiteSrc { reader: VideoReader; side: number; color?: NonNullable<Asset['color']>; dispose(): void }
/** 영상 프레임을 바로 올리지 못하는 장치(평면 복사로 대신한다) */
const noDirect = new WeakSet<object>();
export const STILL: Frames = { pts: [0], end: Number.MAX_SAFE_INTEGER, tol: 0 };
/** 색 정보: 파일에 표시가 없으면 크기로 추정한다. */
export function colorOf(a: Asset): NonNullable<Asset['color']> { return a.color ?? { prim: 'bt709', trc: 'bt709', mat: (a.h ?? 720) >= 720 ? 'bt709' : 'smpte170m', full: false, guessed: true }; }

export class FrameStore {
  private src = new Map<Id, Entry>(); private cache = new Map<string, Tex>(); private pins = new Set<string>(); bytes = 0; hits = 0; misses = 0; evicted = 0; peak = 0;
  readonly g: Gfx; maxSide: number; precise: boolean; budget: number;
  constructor(g: Gfx, o: { maxSide?: number; precise?: boolean; budget?: number } = {}) { this.g = g; this.maxSide = o.maxSide ?? 1280; this.precise = o.precise ?? false; this.budget = o.budget ?? 5e8; }
  add(asset: Asset, s: { reader?: VideoReader; bitmap?: ImageBitmap; synth?: Synth; frames?: Frames }): void {
    this.remove(asset.id); const e: Entry = { asset, frames: s.frames ?? s.reader?.frames ?? STILL, w: asset.w ?? 1, h: asset.h ?? 1, ...(s.reader ? { reader: s.reader } : {}), ...(s.bitmap ? { bitmap: s.bitmap } : {}), ...(s.synth ? { synth: s.synth } : {}) }; this.src.set(asset.id, e); if (s.reader) { s.reader.onFrame = (i, f) => this.ingest(e, i, f); s.reader.onExtra = (i, f) => (!this.precise && !this.cache.has(`${asset.id}:${i}`) ? this.ingest(e, i, f) : undefined); }
  }
  remove(id: Id): void { const e = this.src.get(id); if (!e) return; e.reader?.dispose(); e.lite?.dispose(); this.src.delete(id); this.drop(id); }
  /** 가벼운 사본을 잇거나(null이면) 뗀다. 이미 풀어 둔 화면은 그대로 쓴다. 곁 보관소와 정밀 보관소는 언제나 원본을 읽는다. */
  lite(id: Id, l: LiteSrc | null): void { const e = this.src.get(id); if (!e) { l?.dispose(); return; } e.lite?.dispose(); if (!l) { delete e.lite; return; } e.lite = l; l.reader.onFrame = (i, f) => this.ingest(e, i, f, l); l.reader.onExtra = (i, f) => (this.cache.has(`${id}:${i}`) ? undefined : this.ingest(e, i, f, l)); }
  /** 지금 이 원본을 읽는 해독기: 사본이 화면 크기에 모자라지 않으면 사본 */
  readerOf(id: Id): VideoReader | undefined { const e = this.entry(id); return e && this.light(e) ? e.lite!.reader : e?.reader; }
  private light(e: Entry): boolean { return !!e.lite && !this.precise && e.lite.side >= Math.min(this.maxSide, Math.max(e.w, e.h)) * 0.98; }
  /** 더 필요 없는 요청을 거둔다. */ keep(id: Id, ok: (i: number) => boolean): void { const e = this.entry(id); e?.reader?.cancel(ok); e?.lite?.reader.cancel(ok); }
  has(id: Id): boolean { return !!this.entry(id); }
  entry(id: Id): Entry | undefined { const e = this.src.get(id); if (!this.main) return e; const m = this.main.src.get(id); if (e && e.of === m) { e.frames = m!.frames; return e; } if (e) this.remove(id); if (!m) return undefined; this.add(m.asset, { frames: m.frames, ...(m.reader ? { reader: m.reader.twin() } : {}), ...(m.bitmap ? { bitmap: m.bitmap } : {}), ...(m.synth ? { synth: m.synth } : {}) }); const n = this.src.get(id)!; n.of = m; return n; }
  private main: FrameStore | null = null;
  /** 같은 원본을 따로 읽는 곁 보관소. 화면을 훑어도 분석이 끊기지 않고, 분석이 미리보기를 늦추지 않는다. */
  lane(o: { maxSide?: number; precise?: boolean; budget?: number } = {}): FrameStore { const s = new FrameStore(this.g, { maxSide: 1280, budget: 8e7, ...o }); s.main = this.main ?? this; return s; }
  frames(id: Id): Frames | undefined { return this.entry(id)?.frames; }
  /** 프레임 표를 바꾼다(프레임 속도 재해석). */
  setFrames(id: Id, f: Frames): void { const e = this.src.get(id); if (e) e.frames = f; }
  size(id: Id): [number, number] { const e = this.entry(id)!; const k = Math.min(1, this.maxSide / Math.max(e.w, e.h)); return k >= 1 ? [e.w, e.h] : [Math.max(2, Math.round(e.w * k)), Math.max(2, Math.round(e.h * k))]; }
  setQuality(maxSide: number): void { if (maxSide === this.maxSide) return; this.maxSide = maxSide; this.clear(); }
  clear(): void { for (const t of this.cache.values()) this.g.gpu.free(t); this.cache.clear(); this.bytes = 0; this.pins.clear(); }
  drop(id: Id): void { for (const [k, t] of this.cache) if (k.startsWith(id + ':')) { this.cache.delete(k); this.bytes -= t.bytes; this.g.gpu.free(t); } }
  get(id: Id, idx: number): Tex | null { const k = `${id}:${idx}`, t = this.cache.get(k); if (!t) { this.misses++; return null; } this.hits++; this.cache.delete(k); this.cache.set(k, t); return t; }
  peek(id: Id, idx: number): boolean { return this.cache.has(`${id}:${idx}`); }
  /** 가장 가까운(먼저 온) 캐시 프레임: 해독이 늦을 때 화면이 비지 않게 한다. */
  nearest(id: Id, idx: number, span = 90): Tex | null { for (let d = 0; d <= span; d++) for (const i of d ? [idx - d, idx + d] : [idx]) { const t = this.cache.get(`${id}:${i}`); if (t) return t; } return null; }
  /** 이 목록이 화면에 쓰이는 동안에는 비우지 않는다. */
  pin(list: readonly (readonly [Id, number])[]): void { this.pins = new Set(list.map(([a, i]) => `${a}:${i}`)); }
  async ensure(list: readonly (readonly [Id, number])[], firm = false): Promise<void> { const jobs: Promise<void>[] = []; for (const [id, i] of list) { if (this.cache.has(`${id}:${i}`)) continue; const p = this.load(id, i, firm); if (p) jobs.push(p); } if (jobs.length) await Promise.all(jobs); }
  private load(id: Id, i: number, firm = false): Promise<void> | null {
    const e = this.entry(id); if (!e) return Promise.reject(new Error('원본 파일이 연결되지 않았습니다')); const [w, h] = this.size(id);
    if (e.synth) { const t = this.g.scope(() => this.g.detach(e.synth!(this.g, i, w, h))); this.put(id, i, t); return null; }
    if (e.bitmap) { const s = this.g.gpu.make(e.bitmap.width, e.bitmap.height, 'rgba8'); this.g.gpu.putImage(s, e.bitmap); const t = this.g.gpu.make(w, h, 'srgb8'); this.g.gpu.run('rgb_in', t, [s], { trc: 1, prim: I3, premul: 0, rot: rotMat(e.asset.rot ?? 0), aa: e.w / w, gain: 1 }); this.g.gpu.free(s); this.put(id, i, t); return null; }
    if (this.light(e)) return e.lite!.reader.need(i, firm).catch(x => { if ((x as Error).message === '취소' || !e.reader) throw x; /* 사본이 망가졌으면 원본으로 돌아간다 */ this.lite(id, null); return e.reader.need(i, firm); }); return e.reader ? e.reader.need(i, firm) : Promise.reject(new Error('원본을 읽을 수 없습니다'));
  }
  private put(id: Id, i: number, t: Tex): void {
    const k = `${id}:${i}`, o = this.cache.get(k); if (o) { this.bytes -= o.bytes; this.cache.delete(k); this.g.gpu.free(o); } this.cache.set(k, t); this.bytes += t.bytes;
    if (this.bytes > this.budget) for (const [q, x] of this.cache) { if (this.bytes <= this.budget * 0.9) break; if (this.pins.has(q) || q === k) continue; this.cache.delete(q); this.bytes -= x.bytes; this.g.gpu.free(x); this.evicted++; } this.peak = Math.max(this.peak, this.bytes);
  }
  private ingest(e: Entry, i: number, f: VideoFrame, l?: LiteSrc): void | Promise<void> {
    const [w, h] = this.size(e.asset.id), c = l?.color ?? colorOf(e.asset), aa = Math.max(Math.max(f.displayWidth, f.displayHeight) / Math.max(w, h), 1), hdr = c.trc === 'smpte2084' || c.trc === 'pq' || c.trc === 'arib-std-b67' || c.trc === 'hlg', wide = hdr || (c.bits ?? 8) > 8; const planar = f.format && /^(I420|NV12|I422|I444|I420P10|I420P12|I422P10|I444P10)$/.test(f.format);
    if (planar && (this.precise || wide || noDirect.has(this.g.gpu))) return this.planes(e, i, f, w, h, wide, c, aa);
    let s: Tex; try { s = this.g.gpu.video(f, f.displayWidth, f.displayHeight); } catch (er) { if (!planar) throw er; noDirect.add(this.g.gpu); return this.planes(e, i, f, w, h, wide, c, aa); } const t = this.g.gpu.make(w, h, this.precise ? undefined : 'srgb8'); this.g.gpu.run('rgb_in', t, [s], { trc: 1, prim: I3, premul: 0, rot: rotMat(e.asset.rot ?? 0), aa, gain: 1 }); this.put(e.asset.id, i, t);
  }
  private async planes(e: Entry, i: number, f: VideoFrame, w: number, h: number, wide: boolean, c: NonNullable<Asset['color']>, aa: number): Promise<void> {
    const G = this.g.gpu, fm = f.format!, bits = /P10/.test(fm) ? 10 : /P12/.test(fm) ? 12 : 8, r = f.visibleRect ?? { width: f.codedWidth, height: f.codedHeight }; const W = r.width, H = r.height, nv = fm === 'NV12', sx = /422|420|NV12/.test(fm) ? 2 : 1, sy = /420|NV12/.test(fm) ? 2 : 1, bp = bits > 8 ? 2 : 1; const buf = new Uint8Array(f.allocationSize()); const lay = await f.copyTo(buf);
    const plane = (k: number, pw: number, ph: number, ch: number): Tex => { const L = lay[k]!, fmt: Fmt = bits > 8 ? 'r16f' : ch === 2 ? 'rg8' : 'r8'; const t = G.make(pw, ph, fmt), row = pw * ch * bp; if (bits > 8) { const s = new Uint16Array(buf.buffer, L.offset, ((L.stride * (ph - 1) + row) / 2) | 0), o = new Float32Array(pw * ph), m = 1 / (2 ** bits - 1); for (let y = 0; y < ph; y++) { const a = (y * L.stride) >> 1; for (let x = 0; x < pw; x++) o[y * pw + x] = s[a + x]! * m; } G.put(t, o); } else if (L.stride === row) G.put(t, buf.subarray(L.offset, L.offset + row * ph)); else { const o = new Uint8Array(row * ph); for (let y = 0; y < ph; y++) o.set(buf.subarray(L.offset + y * L.stride, L.offset + y * L.stride + row), y * row); G.put(t, o); } return t; };
    const cw = Math.ceil(W / sx), ch = Math.ceil(H / sy); const ty = plane(0, W, H, 1), tu = plane(1, cw, ch, nv ? 2 : 1), tv = nv ? tu : plane(2, cw, ch, 1); const y = yuvIn(c.mat, c.full, bits); const t = G.make(w, h, this.precise || wide ? undefined : 'srgb8');
    G.run('yuv_in', t, [ty, tu, tv], { m: y.m, prim: primMat(c.prim, 'bt709'), off: y.off, trc: TRC[c.trc] ?? 1, scale: y.scale, nv: nv ? 1 : 0, site: [sx === 2 ? 0.5 : 0, 0], size: [W, H], rot: rotMat(e.asset.rot ?? 0), aa, gain: 1 }); for (const x of nv ? [ty, tu] : [ty, tu, tv]) G.free(x); this.put(e.asset.id, i, t);
  }
}
