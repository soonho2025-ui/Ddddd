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
/** 한 장을 그림 장치로 보내는 두 길에 든 시간. 0 그림 장치 안에서 옮기기, 1 앱에서 색을 푼 뒤 올리기. 해독이 그림 장치에서 끝난 영상은 0이, 앱에서 푼 영상은 1이 훨씬 빠르다. */
interface Road { pick: 0 | 1 | -1; /** 재는 중 */ busy: boolean }
const roads = new WeakMap<object, Map<string, Road>>();
export const roadOf = (gpu: object, key: string): Road => { let m = roads.get(gpu); if (!m) roads.set(gpu, (m = new Map())); let r = m.get(key); if (!r) m.set(key, (r = { pick: -1, busy: false })); return r; };
const canRaw = (f: VideoFrame): boolean => { try { const v = f.visibleRect; return !!v && f.allocationSize({ format: 'RGBA' } as any) === v.width * v.height * 4; } catch { return false; } };
export const STILL: Frames = { pts: [0], end: Number.MAX_SAFE_INTEGER, tol: 0 };
/** 색 정보: 파일에 표시가 없으면 크기로 추정한다. */
export function colorOf(a: Asset): NonNullable<Asset['color']> { return a.color ?? { prim: 'bt709', trc: 'bt709', mat: (a.h ?? 720) >= 720 ? 'bt709' : 'smpte170m', full: false, guessed: true }; }

export class FrameStore {
  private src = new Map<Id, Entry>(); private cache = new Map<string, Tex>(); private pins = new Set<string>(); bytes = 0; hits = 0; misses = 0; evicted = 0; peak = 0;
  readonly g: Gfx; maxSide: number; precise: boolean; budget: number;
  constructor(g: Gfx, o: { maxSide?: number; precise?: boolean; budget?: number } = {}) { this.g = g; this.maxSide = o.maxSide ?? 1280; this.precise = o.precise ?? false; this.budget = o.budget ?? 5e8; }
  add(asset: Asset, s: { reader?: VideoReader; bitmap?: ImageBitmap; synth?: Synth; frames?: Frames }): void {
    this.remove(asset.id); const e: Entry = { asset, frames: s.frames ?? s.reader?.frames ?? STILL, w: asset.w ?? 1, h: asset.h ?? 1, ...(s.reader ? { reader: s.reader } : {}), ...(s.bitmap ? { bitmap: s.bitmap } : {}), ...(s.synth ? { synth: s.synth } : {}) }; this.src.set(asset.id, e); if (s.reader) this.bind(e, s.reader);
  }
  /** 원본을 돌렸다: 해독기는 그대로 두고 각도와 크기만 바꿔 다시 그린다. 곁 보관소는 다음에 읽을 때 저절로 따라온다. */
  turn(asset: Asset): void { const o = this.src.get(asset.id); if (!o) return; const e: Entry = { ...o, asset, w: asset.w ?? 1, h: asset.h ?? 1 }; this.src.set(asset.id, e); this.drop(asset.id); if (e.reader) this.bind(e, e.reader); if (e.lite) this.bindLite(e, e.lite); }
  /** 끊긴 그림 장치를 쓰던 보관소에서 원본과 해독기를 넘겨받는다. 그림은 쓸 때 새로 올린다. */
  adopt(o: FrameStore): void { for (const [id, e] of o.src) { this.src.set(id, e); if (e.reader) this.bind(e, e.reader); if (e.lite) this.bindLite(e, e.lite); } o.src = new Map(); }
  private bind(e: Entry, r: VideoReader): void { const id = e.asset.id; r.onFrame = (i, f) => this.ingest(e, i, f); r.onExtra = (i, f) => (this.cache.has(`${id}:${i}`) ? false : this.thin || this.precise ? undefined : this.ingest(e, i, f)); }
  private bindLite(e: Entry, l: LiteSrc): void { const id = e.asset.id; l.reader.onFrame = (i, f) => this.ingest(e, i, f, l); l.reader.onExtra = (i, f) => (this.cache.has(`${id}:${i}`) ? false : this.thin ? undefined : this.ingest(e, i, f, l)); }
  remove(id: Id): void { const e = this.src.get(id); if (!e) return; e.reader?.dispose(); e.lite?.dispose(); this.src.delete(id); this.drop(id); }
  /** 가벼운 사본을 잇거나(null이면) 뗀다. 이미 풀어 둔 화면은 그대로 쓴다. 곁 보관소와 정밀 보관소는 언제나 원본을 읽는다. */
  lite(id: Id, l: LiteSrc | null): void { const e = this.src.get(id); if (!e) { l?.dispose(); return; } e.lite?.dispose(); if (!l) { delete e.lite; return; } e.lite = l; this.bindLite(e, l); }
  /** 지금 이 원본을 읽는 해독기: 사본이 화면 크기에 모자라지 않으면 사본 */
  readerOf(id: Id): VideoReader | undefined { const e = this.entry(id); return e && this.light(e) ? e.lite!.reader : e?.reader; }
  private light(e: Entry): boolean { return !!e.lite && !this.precise && e.lite.side >= Math.min(this.maxSide, Math.max(e.w, e.h)) * 0.98; }
  /** 더 필요 없는 요청을 거둔다. */ keep(id: Id, ok: (i: number) => boolean): void { const e = this.entry(id); e?.reader?.cancel(ok); e?.lite?.reader.cancel(ok); }
  /** 걸러 그리는 동안에는 청하지 않은 장을 올리지 않는다 */ thin = false; /** 재생 중: 가장 빠른 길로 올린다(멈춘 화면과 분석은 언제나 같은 길이라 값이 늘 같다) */ brisk = false;
  has(id: Id): boolean { return !!this.entry(id); }
  entry(id: Id): Entry | undefined { const e = this.src.get(id); if (!this.main) return e; const m = this.main.src.get(id); if (e && e.of === m) { e.frames = m!.frames; return e; } if (e) this.remove(id); if (!m) return undefined; this.add(m.asset, { frames: m.frames, ...(m.reader ? { reader: m.reader.twin() } : {}), ...(m.bitmap ? { bitmap: m.bitmap } : {}), ...(m.synth ? { synth: m.synth } : {}) }); const n = this.src.get(id)!; n.of = m; return n; }
  private main: FrameStore | null = null;
  /** 같은 원본을 따로 읽는 곁 보관소. 화면을 훑어도 분석이 끊기지 않고, 분석이 미리보기를 늦추지 않는다. */
  lane(o: { maxSide?: number; precise?: boolean; budget?: number } = {}): FrameStore { const s = new FrameStore(this.g, { maxSide: 1280, budget: 8e7, ...o }); s.main = this.main ?? this; return s; }
  /** 영상 꼴마다 고른 올리기 길(0 그림 장치, 1 앱, -1 아직 재지 못함) */ get ways(): Record<string, number> { return Object.fromEntries([...(roads.get(this.g.gpu) ?? [])].map(([k, r]) => [k, r.pick])); }
  frames(id: Id): Frames | undefined { return this.entry(id)?.frames; }
  /** 프레임 표를 바꾼다(프레임 속도 재해석). */
  setFrames(id: Id, f: Frames): void { const e = this.src.get(id); if (e) e.frames = f; }
  size(id: Id): [number, number] { const e = this.entry(id)!; const k = Math.min(1, this.maxSide / Math.max(e.w, e.h)); return k >= 1 ? [e.w, e.h] : [Math.max(2, Math.round(e.w * k)), Math.max(2, Math.round(e.h * k))]; }
  setQuality(maxSide: number): void { if (maxSide === this.maxSide) return; this.maxSide = maxSide; this.clear(); }
  clear(): void { for (const t of this.cache.values()) this.g.gpu.free(t); this.cache.clear(); this.stale.clear(); this.bytes = 0; this.pins.clear(); }
  drop(id: Id): void { for (const [k, t] of this.cache) if (k.startsWith(id + ':')) { this.cache.delete(k); this.bytes -= t.bytes; this.g.gpu.free(t); } }
  get(id: Id, idx: number): Tex | null { const k = `${id}:${idx}`, t = this.cache.get(k); if (!t) { this.misses++; return null; } this.hits++; this.cache.delete(k); this.cache.set(k, t); return t; }
  peek(id: Id, idx: number): boolean { return this.cache.has(`${id}:${idx}`); }
  /** 가장 가까운(먼저 온) 캐시 프레임: 해독이 늦을 때 화면이 비지 않게 한다. */
  nearest(id: Id, idx: number, span = 90): Tex | null { for (let d = 0; d <= span; d++) for (const i of d ? [idx - d, idx + d] : [idx]) { const t = this.cache.get(`${id}:${i}`); if (t) return t; } return null; }
  /** 이 목록이 화면에 쓰이는 동안에는 비우지 않는다. */
  pin(list: readonly (readonly [Id, number])[]): void { this.pins = new Set(list.map(([a, i]) => `${a}:${i}`)); }
  async ensure(list: readonly (readonly [Id, number])[], firm = false): Promise<void> { const jobs: Promise<void>[] = []; for (const [id, i] of list) { if (this.cache.has(`${id}:${i}`)) continue; const p = this.load(id, i, firm); if (p) jobs.push(p.then(() => this.again(id, i, firm))); } if (jobs.length) await Promise.all(jobs); }
  /** 올라오는 사이에 화질이나 방향이 바뀌어 버려진 장이면 새 크기로 다시 청한다. */ private stale = new Set<string>(); private async again(id: Id, i: number, firm: boolean): Promise<void> { const k = `${id}:${i}`; for (let n = 0; n < 3 && this.stale.delete(k) && !this.cache.has(k) && this.has(id); n++) await this.load(id, i, firm); }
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
    /* 재생할 때는 이 꼴의 영상에 빠른 길로 올린다. 어느 길이 빠른지는 멈춰 있는 동안 한 번 재어 둔다 */ const r = planar && !this.precise && !this.main && canRaw(f) ? roadOf(this.g.gpu, `${f.format}${f.codedWidth * f.codedHeight > 1.2e6 ? '+' : ''}`) : null;
    if (r && this.brisk) { /* 아직 재지 못했으면 앱에서 푼 영상(I420)만 앱에서 올린다 */ if (r.pick === 1 || (r.pick < 0 && f.format === 'I420')) return this.raw(e, i, f, w, h, aa); } else if (r && r.pick < 0 && !r.busy) { r.busy = true; void this.survey(r, f.clone(), e.asset.rot ?? 0, w, h, aa); } return this.direct(e, i, f, w, h, wide, c, aa, !!planar);
  }
  /** 두 길로 번갈아 올려 보고 빠른 쪽을 고른다. 재는 사이에 재생이 시작되면 끝나기를 기다렸다 다시 잰다. 해독기의 그림판을 붙들게 되는 영상이면 놓아주고 다음 기회에 잰다. */
  private async survey(r: Road, f: VideoFrame, rot: number, w: number, h: number, aa: number): Promise<void> {
    const G = this.g.gpu, ms: [number[], number[]] = [[], []], quiet = () => !this.brisk && !G.lost;
    const wait = (t: number) => new Promise<void>(z => setTimeout(z, t));
    try { await wait(150); for (let n = 0; n < 6; n++) { if (!quiet()) { if (f.format !== 'I420' || G.lost) return; await wait(400); ms[0].length = ms[1].length = 0; n = -1; continue; } await G.finish(); const k = n % 2, t = performance.now(), x = k ? await this.rawTex(f, rot, w, h, aa) : this.directTex(f, rot, w, h, aa); await G.finish(); G.free(x); if (n > 1) ms[k as 0 | 1].push(performance.now() - t); } if (quiet()) r.pick = Math.min(...ms[0]) <= Math.min(...ms[1]) * 1.2 ? 0 : 1; }
    catch { r.pick = 0; } finally { f.close(); r.busy = false; }
  }
  private directTex(f: VideoFrame, rot: number, w: number, h: number, aa: number): Tex { const G = this.g.gpu, s = G.video(f, f.displayWidth, f.displayHeight), t = G.make(w, h, this.precise ? undefined : 'srgb8'); G.run('rgb_in', t, [s], { trc: 1, prim: I3, premul: 0, rot: rotMat(rot), aa, gain: 1 }); return t; }
  private direct(e: Entry, i: number, f: VideoFrame, w: number, h: number, wide: boolean, c: NonNullable<Asset['color']>, aa: number, planar: boolean): void | Promise<void> {
    let t: Tex; try { t = this.directTex(f, e.asset.rot ?? 0, w, h, aa); } catch (er) { if (!planar) throw er; noDirect.add(this.g.gpu); return this.planes(e, i, f, w, h, wide, c, aa); }
    /* 하드웨어 해독기는 그림판 몇 장을 돌려쓴다. 옮기는 일이 그림 장치에서 끝나기 전에 놓아주면 뒤의 장이 그 위에 덮여, 100번째 장이 107번째 그림으로 보이는 일이 생긴다(맥에서 확인). 다른 영상도 끝날 때까지 기다려야 미리 풀기가 그림 장치에 끝없이 쌓이지 않는다 */ return this.g.gpu.finish().then(() => this.land(e, i, t));
  }
  /** 기다리는 사이에 원본이 빠졌거나 화질이 바뀌었으면 넣지 않고 버린다. */
  private land(e: Entry, i: number, t: Tex): void { const id = e.asset.id, [w, h] = this.src.get(id) === e ? this.size(id) : [0, 0]; if (t.w === w && t.h === h) this.put(id, i, t); else { this.g.gpu.free(t); if (w) this.stale.add(`${id}:${i}`); } }
  private spare: Uint8Array<ArrayBuffer>[] = [];
  /** 브라우저가 RGB로 풀어 준 화소를 그대로 올린다. 크기가 같으면 그림 장치가 따로 할 일이 없다. */
  private async raw(e: Entry, i: number, f: VideoFrame, w: number, h: number, aa: number): Promise<void> { this.land(e, i, await this.rawTex(f, e.asset.rot ?? 0, w, h, aa)); }
  private async rawTex(f: VideoFrame, rot: number, w: number, h: number, aa: number): Promise<Tex> {
    const G = this.g.gpu, { width: W, height: H } = f.visibleRect!, n = W * H * 4, k = this.spare.findIndex(b => b.length === n), buf = k >= 0 ? this.spare.splice(k, 1)[0]! : new Uint8Array(n); await f.copyTo(buf, { format: 'RGBA' } as any); const t = G.make(w, h, 'srgb8');
    if (W === w && H === h && !rot) G.put(t, buf); else { const s = G.make(W, H, 'rgba8'); G.put(s, buf); G.run('rgb_in', t, [s], { trc: 1, prim: I3, premul: 0, rot: rotMat(rot), aa, gain: 1 }); G.free(s); } if (this.spare.length < 3) this.spare.push(buf); return t;
  }
  private async planes(e: Entry, i: number, f: VideoFrame, w: number, h: number, wide: boolean, c: NonNullable<Asset['color']>, aa: number): Promise<void> {
    const G = this.g.gpu, fm = f.format!, bits = /P10/.test(fm) ? 10 : /P12/.test(fm) ? 12 : 8, r = f.visibleRect ?? { width: f.codedWidth, height: f.codedHeight }; const W = r.width, H = r.height, nv = fm === 'NV12', sx = /422|420|NV12/.test(fm) ? 2 : 1, sy = /420|NV12/.test(fm) ? 2 : 1, bp = bits > 8 ? 2 : 1; const buf = new Uint8Array(f.allocationSize()); const lay = await f.copyTo(buf);
    const plane = (k: number, pw: number, ph: number, ch: number): Tex => { const L = lay[k]!, fmt: Fmt = bits > 8 ? 'r16f' : ch === 2 ? 'rg8' : 'r8'; const t = G.make(pw, ph, fmt), row = pw * ch * bp; if (bits > 8) { const s = new Uint16Array(buf.buffer, L.offset, ((L.stride * (ph - 1) + row) / 2) | 0), o = new Float32Array(pw * ph), m = 1 / (2 ** bits - 1); for (let y = 0; y < ph; y++) { const a = (y * L.stride) >> 1; for (let x = 0; x < pw; x++) o[y * pw + x] = s[a + x]! * m; } G.put(t, o); } else if (L.stride === row) G.put(t, buf.subarray(L.offset, L.offset + row * ph)); else { const o = new Uint8Array(row * ph); for (let y = 0; y < ph; y++) o.set(buf.subarray(L.offset + y * L.stride, L.offset + y * L.stride + row), y * row); G.put(t, o); } return t; };
    const cw = Math.ceil(W / sx), ch = Math.ceil(H / sy); const ty = plane(0, W, H, 1), tu = plane(1, cw, ch, nv ? 2 : 1), tv = nv ? tu : plane(2, cw, ch, 1); const y = yuvIn(c.mat, c.full, bits); const t = G.make(w, h, this.precise || wide ? undefined : 'srgb8');
    G.run('yuv_in', t, [ty, tu, tv], { m: y.m, prim: primMat(c.prim, 'bt709'), off: y.off, trc: TRC[c.trc] ?? 1, scale: y.scale, nv: nv ? 1 : 0, site: [sx === 2 ? 0.5 : 0, 0], size: [W, H], rot: rotMat(e.asset.rot ?? 0), aa, gain: 1 }); for (const x of nv ? [ty, tu] : [ty, tu, tv]) G.free(x); this.land(e, i, t);
  }
}
