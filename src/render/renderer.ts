/** 비파괴 합성기. 재생·편집·내보내기가 모두 이 한 벌을 쓴다. */
import { valueAt } from '../core/anim.ts';
import { ID, type M3, about, mapP, minv, mmul, rotM, scaleM, shift, zoomAt } from '../core/mat.ts';
import { type Anim, type Asset, type Blend, type Clip, type Fx, type Id, type Mask, type Project, type Seq, type Trans, assetOf, durOf, endOf, findClip } from '../core/model.ts';
import { type Frames, between, pickFrame, srcAt } from '../core/speed.ts';
import { type Tick, TPS, floorFrame, fps, frameLen, rate } from '../core/time.ts';
import { hexLin } from '../gpu/color.ts';
import { Gfx } from '../gpu/gfx.ts';
import { type Fmt, Gpu, type PassOpt, type Soon, type Tex, type TriOpt, type Uni } from '../gpu/gpu.ts';
import type { FrameStore } from '../media/store.ts';
import type { Bank, Datum } from './bank.ts';
import type { FlowBank } from './flow.ts';
import { FX, GN, MK, type Param, TR } from './types.ts';
import { beatOf, timeOf, countAt, seqGrid } from '../core/tempo.ts';
import { transWin } from '../core/trans.ts';
export { transWin };

export const BLENDS: Blend[] = ['normal', 'add', 'screen', 'multiply', 'overlay', 'soft', 'hard', 'darken', 'lighten', 'difference', 'exclusion', 'dodge', 'burn', 'subtract', 'luma', 'color'];
/** 그리지 않고 흐름만 따라가는 장치. 필요한 프레임·자료를 모을 때 쓴다. */
class NullGpu extends Gpu {
  /** 곧 그릴 장면이 쓸 셰이더 가운데 처음 보는 것(ahead일 때만 모은다) */ readonly fresh: Soon[] = []; ahead = false; private met = new Set<string>(); private meet(name: string, out: Tex | null, o: TriOpt = {}): void { if (!out || !this.ahead) return; const b = o.blend ?? 'none', k = `${name},${out.fmt},${b},${!!o.depth}`; if (this.met.has(k)) return; this.met.add(k); this.fresh.push([name, out.fmt, b, !!o.depth]); }
  readonly kind = 'webgl2' as const; readonly name = 'null'; readonly maxTex = 16384;
  protected create(w: number, h: number, fmt: Fmt, d: number): Tex { return { id: this.nextId++, w, h, d, fmt, n: null, bytes: 0 }; }
  protected destroy(): void {} put(): void {} putImage(): void {} video(_: any, w: number, h: number): Tex { return this.make(w, h); } run(name: string, out: Tex | null, _t: Tex[], _u: Uni, o?: PassOpt): void { this.meet(name, out, o); } tris(name: string, out: Tex, _v: Float32Array, _n: number, _t: Tex[], _u: Uni, o?: TriOpt): void { this.meet(name, out, o); } async read(): Promise<Uint8Array> { return new Uint8Array(4); } resize(): void {} flush(): void {} async finish(): Promise<void> {} prewarm(): void {}
}
export type Need = { k: 'frame'; a: Id; i: number } | { k: 'data'; id: Id } | { k: 'flow'; a: Id; i: number; j: number; q: string };
export interface View { p: Project; q: Seq; T: Tick; W: number; H: number; s: number; depth: number }
/** 특정 장면에서 원본 프레임 위치 */
export interface At { asset: Asset; f: Frames; t: Tick; rev: boolean; v: number; i: number; x: number }
export interface Canvas2D { canvas: any; ctx: any }
export const canvas2d = (w: number, h: number): Canvas2D => { const c = new OffscreenCanvas(Math.max(1, Math.ceil(w)), Math.max(1, Math.ceil(h))); return { canvas: c, ctx: c.getContext('2d', { willReadFrequently: true })! }; };

/** 펜이나 붓으로 아직 아무것도 그리지 않은 마스크. 화면을 통째로 지우지 않도록 없는 것으로 본다. */ const blank = (m: Mask): boolean => !!MK.get(m.type)?.empty?.(m.p);
const defOf = (list: Param[], k: string): any => list.find(x => x.k === k)?.d;
class Ctx {
  constructor(readonly r: Renderer, readonly v: View, readonly clip: Clip, readonly u: Tick, protected readonly p: Record<string, any>, protected readonly list: Param[]) {}
  /** 자료 항목에 저장된 번호 */ get p_matte(): any { return this.p.matte; } get p_map(): any { return this.p.map; } get p_track(): any { return this.p.track; }
  get g(): Gfx { return this.r.g; } get T(): Tick { return this.v.T; }
  val<X = any>(k: string): X { const x = this.p[k]; return (x === undefined ? defOf(this.list, k) : valueAt(x, this.u)) as X; }
  num(k: string): number { return +this.val<number>(k); }
  bool(k: string): boolean { return !!this.val(k); }
  str(k: string): string { return String(this.val(k) ?? ''); }
  col(k: string): [number, number, number, number] { const x = this.val<any>(k); return typeof x === 'string' ? hexLin(x) : [x[0], x[1], x[2], x[3] ?? 1]; }
  pt(k: string): [number, number] { return this.val<[number, number]>(k); }
  data<X extends Datum>(k: string): X | null { const id = this.val<Id | null>(k); return id ? this.r.datum<X>(id) : null; }
  /** 원본 프레임 번호(소수 부분은 두 프레임 사이 위치) */
  get at(): At | null { return this.r.where(this.v, this.clip, this.u); }
  get frame(): number { return this.at?.x ?? Math.floor((this.u / TPS) * fps(this.v.q.rate)); }
  /** 출력 프레임 길이 */ get fl(): number { return frameLen(this.v.q.rate); }
  /** 시퀀스 시각 기준 초 */ get sec(): number { return this.u / TPS; }
  /** 박자 위치(소수). 박자가 없으면 초당 2박으로 본다. */ get beat(): number { const g = this.r.gridOf(this.v); return g && g.beats.length > 1 ? beatOf(g, this.v.T) : (this.v.T / TPS) * 2; }
  /** 지금 구절(8박)이 시작된 뒤로 흐른 시간. 박자가 없으면 끝없이 이어진 것으로 본다. */ get fresh(): Tick { const g = this.r.gridOf(this.v); if (!g || g.beats.length < 2) return Infinity; const k = countAt(g, this.v.T + 1); return Math.max(0, this.v.T - timeOf(g, k.beat - (k.count - 1))); }
}
export class FxCtx extends Ctx {
  constructor(r: Renderer, v: View, clip: Clip, u: Tick, readonly fx: Fx, readonly n: number, readonly stage: 'src' | 'canvas' | 'mat', readonly k: number, readonly back: Tex | null) { super(r, v, clip, u, fx.p, FX.get(fx.type)!.p); }
  /** 화소 단위 값을 지금 텍스처의 화소로 */ px(k: string): number { return this.num(k) * this.k; }
  /** 이 효과 직전 단계의 화면을 시각 u+dt에서 다시 얻는다. */
  prev(dt: Tick): Tex { return this.stage === 'src' ? this.r.srcTex(this.v, this.clip, this.u + dt, this.n, true) : this.r.canvasTex(this.v, this.clip, this.u + dt, this.n, this.back, true); }
  /** 원본의 앞뒤 프레임(효과 적용 전) */
  srcFrame(d: number): Tex { const a = this.at; return a ? this.r.frameTex(a.asset, Math.max(0, Math.min(a.f.pts.length - 1, a.i + d))) : this.r.rawTex(this.v, this.clip, this.u); }
  flow(d: number): Tex | null { const a = this.at; if (!a) return null; const j = a.i + d; return j < 0 || j >= a.f.pts.length || !d ? null : this.r.flowTex(a.asset, a.i, j); }
  mask(id: Id | null | undefined, u = this.u): Tex | null { return id ? this.r.maskFor(this.v, this.clip, id, u, this.stage === 'canvas') : null; }
  /** 효과에 걸린 마스크. 없으면 undefined, 마스크가 사라졌으면 null */ own(): { t: Tex; inv: number } | null | undefined { const id = this.fx.mask; if (!id) return undefined; const t = this.mask(id.replace(/^!/, '')); return t ? { t, inv: id[0] === '!' ? 1 : 0 } : null; }
  /** 대상 영역(p.mask) 또는 사람 자료(p.matte)에서 알파를 얻는다. */ region(k = 'mask'): Tex | null { return this.mask(this.p[k] as Id); }
  /** 정규화 원본 좌표 → 캔버스 화소 */
  toCanvas(x: number, y: number, u = this.u): [number, number] { const [w, h] = this.r.srcSize(this.v, this.clip); return mapP(this.r.matrix(this.v, this.clip, u).m, x * w, y * h); }
}
export class MaskCtx extends Ctx { constructor(r: Renderer, v: View, clip: Clip, u: Tick, readonly m: Mask, readonly w: number, readonly h: number, readonly k: number) { super(r, v, clip, u, m.p, MK.get(m.type)!.p); } get feather(): number { return valueAt(this.m.feather ?? 0, this.u) * this.k; } get grow(): number { return valueAt(this.m.grow ?? 0, this.u) * this.k; } src(): Tex { return this.r.rawTex(this.v, this.clip, this.u); } /** 스스로 부드러운 경계를 처리했으면 참으로 둔다 */ done = false }
export class TransCtx extends Ctx { constructor(r: Renderer, v: View, readonly a: Clip | null, readonly b: Clip | null, readonly tr: Trans, u: Tick, readonly k: number) { super(r, v, (b ?? a)!, u, tr.p, TR.get(tr.type)!.p); } get w(): number { return this.v.W; } get h(): number { return this.v.H; } px(k: string): number { return this.num(k) * this.k; } mask(side: 'a' | 'b', id: Id): Tex | null { const c = side === 'a' ? this.a : this.b; return c ? this.r.maskFor(this.v, c, id, this.T - c.start, true) : null; } }

/** 생성 클립: 시퀀스 크기의 투명한 화면에 그린다. k는 시퀀스 화소 → 지금 화소 배율 */
export class GenCtx extends Ctx {
  constructor(r: Renderer, v: View, clip: Clip, u: Tick, readonly w: number, readonly h: number, readonly k: number) { super(r, v, clip, u, clip.gen!.p, GN.get(clip.gen!.type)!.p); }
  px(k: string): number { return this.num(k) * this.k; } get dur(): Tick { return durOf(this.clip); }
  get count(): ReturnType<typeof countAt> | null { const g = this.r.gridOf(this.v); return g && g.beats.length > 1 ? countAt(g, this.v.T) : null; }
}

/** 이 시각에 트랙에서 보이는 클립과 전환 */
export interface Pick { a: Clip | null; b: Clip | null; tr: Trans | null; p: number }
export function pickTrack(clips: readonly Clip[], T: Tick): Pick | null {
  let lo = 0, hi = clips.length; while (lo < hi) { const m = (lo + hi) >> 1; if (clips[m]!.start <= T) lo = m + 1; else hi = m; } const i = lo - 1, c = clips[i], n = clips[i + 1]; const inside = !!c && T < endOf(c); const prev = c && clips[i - 1] && endOf(clips[i - 1]!) === c.start ? clips[i - 1]! : null;
  const test = (tr: Trans | undefined, cut: Tick, a: Clip | null, b: Clip | null): Pick | null => { if (!tr || tr.dur <= 0) return null; const [x, y] = a && b ? transWin(tr, cut) : a ? [cut - tr.dur, cut] : [cut, cut + tr.dur]; return T >= x && T < y ? { a, b, tr, p: (T - x) / tr.dur } : null; };
  if (n && (inside ? endOf(c!) === n.start : false)) { const r = test(n.tin, n.start, c!, n); if (r) return r; } if (c && inside) { const r = test(c.tin, c.start, prev, c); if (r) return r; if (!n || endOf(c) !== n.start) { const z = test(c.tout, endOf(c), c, null); if (z) return z; } return { a: c, b: null, tr: null, p: 0 }; } return null;
}

export interface Opts { lenient?: boolean; hq?: boolean; only?: Id[]; upto?: Id; raw?: boolean; /** 화질을 낮춘 재생: 크게 줄여 그릴 때 표본을 덜 뽑는다(표본 하나가 이미 네 화소를 섞는다) */ fast?: boolean }
export class Renderer {
  g: Gfx; private real: Gfx; private dry: Gfx; private null_ = new NullGpu(); private memo = new Map<string, Tex>(); private held: Tex[] = []; private needs = new Map<string, Need>(); missing = 0; opt: Opts = {}; private blank: Tex | null = null;
  constructor(g: Gfx, readonly store: FrameStore, readonly bank: Bank, readonly flows: FlowBank | null = null) { this.g = this.real = g; this.dry = new Gfx(this.null_); }
  get isDry(): boolean { return this.g === this.dry; }
  need(n: Need): void { this.needs.set(n.k === 'frame' ? `f${n.a}:${n.i}` : n.k === 'data' ? `d${n.id}` : `w${n.a}:${n.i}:${n.j}:${n.q}`, n); }

  // ── 준비 ──
  /** 이 장면에 필요한 것. ahead는 조금 뒤에 그릴 장면이라는 뜻으로, 처음 쓰는 셰이더를 그리기 전에 만들기 시작한다(처음 나오는 효과 앞에서 그림이 멈칫하지 않는다) */ collect(p: Project, q: Seq, T: Tick, W: number, H: number, ahead = false): Need[] { this.null_.ahead = ahead; const g = this.g, m = this.memo, h = this.held; this.g = this.dry; this.memo = new Map(); this.held = []; this.needs = new Map(); this.bank.dry = true; try { this.dry.scope(() => { this.draw(p, q, T, W, H); return null; }); } finally { this.g = g; this.memo = m; this.held = h; this.bank.dry = false; } const l = this.null_.fresh, G = this.real.gpu; if (l.length) G.prewarm(l.splice(0).map(([n, f, b, z]): Soon => [n, f === this.null_.work ? G.work : f, b, z])); return [...this.needs.values()]; }
  missingOf(ns: Need[]): Need[] { return ns.filter(n => (n.k === 'frame' ? !this.store.peek(n.a, n.i) : n.k === 'data' ? !this.bank.has(n.id) : !this.flows?.has(n.a, n.i, n.j, n.q))); }
  async prepare(p: Project, q: Seq, T: Tick, W: number, H: number, firm = true): Promise<void> {
    for (let k = 0; k < 8; k++) { const ns = this.collect(p, q, T, W, H); this.store.pin(ns.filter(n => n.k === 'frame').map(n => [n.a, n.i] as const)); const ms = this.missingOf(ns); if (!ms.length) return; await Promise.all(ms.filter(n => n.k === 'data').map(n => this.bank.ensure(n.id))); await this.store.ensure(ms.filter(n => n.k === 'frame').map(n => [n.a, n.i] as const), firm); for (const n of ms) if (n.k === 'flow') await this.flows!.ensure(n.a, n.i, n.j, n.q); }
    throw new Error('장면 준비가 끝나지 않습니다');
  }
  /** 준비된 자료로 한 장을 그린다. 결과는 호출한 쪽이 release()해야 한다. */
  frame(p: Project, q: Seq, T: Tick, W: number, H: number, opt: Opts = {}): Tex { this.missing = 0; this.opt = opt; this.needs = new Map(); try { return this.g.scope(() => { const t = this.draw(p, q, T, W, H); return this.g.detach(t); }); } finally { for (const t of this.held) this.g.gpu.free(t); this.held = []; this.memo.clear(); this.opt = {}; } }
  release(t: Tex): void { this.g.gpu.free(t); } /** 잠깐 쓰고 버리는 그리기 도구를 치운다 */ close(): void { if (this.blank) this.real.gpu.free(this.blank); this.blank = null; }
  async still(p: Project, q: Seq, T: Tick, W: number, H: number, opt: Opts = {}): Promise<Tex> { await this.prepare(p, q, T, W, H); return this.frame(p, q, T, W, H, opt); }
  /** 한 장을 그리는 동안 다시 쓰기 위해 잡아 둔다. */
  private keep(k: string, f: () => Tex): Tex { const e = this.memo.get(k); if (e) return e; const store = new Set(this.held); const t = this.g.scope(f); if (!store.has(t) && this.owned(t)) { this.g.detach(t); this.held.push(t); } this.memo.set(k, t); return t; }
  private owned(t: Tex): boolean { return (this.g as any).stack.some((s: Set<Tex>) => s.has(t)); }

  // ── 자료 ──
  frameTex(a: Asset, i: number): Tex { this.need({ k: 'frame', a: a.id, i }); if (this.isDry) { if (!this.store.has(a.id)) return this.none(); const [w, h] = this.store.size(a.id); return { id: 0, w, h, d: 0, fmt: 'srgb8', n: null, bytes: 0 }; } const t = this.store.get(a.id, i); if (t) return t; this.missing++; return (this.opt.lenient ? this.store.nearest(a.id, i) : null) ?? this.none(); }
  none(): Tex { if (this.isDry) return { id: 0, w: 16, h: 16, d: 0, fmt: 'rgba8', n: null, bytes: 0 }; return (this.blank ??= (() => { const t = this.real.gpu.make(16, 16, 'rgba8'); this.real.gpu.put(t, new Uint8Array(1024)); return t; })()); }
  datum<X extends Datum>(id: Id): X | null { this.need({ k: 'data', id }); return this.bank.get<X>(id); }
  flowTex(a: Asset, i: number, j: number, q = 'std'): Tex | null { this.need({ k: 'flow', a: a.id, i, j, q }); if (this.isDry) { this.frameTex(a, i); this.frameTex(a, j); return { id: 0, w: 64, h: 36, d: 0, fmt: 'rgba16f', n: null, bytes: 0 }; } const t = this.flows?.get(a.id, i, j, q) ?? null; if (!t) this.missing++; return t; }

  private grids = new WeakMap<Seq, ReturnType<typeof seqGrid>>(); gridOf(v: View): ReturnType<typeof seqGrid> { let g = this.grids.get(v.q); if (g === undefined) { g = seqGrid(v.p, v.q); this.grids.set(v.q, g); } return g; }
  clipOf(v: View, id: Id): Clip | null { return findClip(v.q, id)?.clip ?? null; }
  /** 이 순간에 보이는 그 클립. 컷으로 나뉘었으면 같은 트랙에서 같은 원본을 쓰는 클립으로 이어 간다. */
  liveOf(v: View, id: Id, T: Tick): Clip | null { const f = findClip(v.q, id); if (!f) return null; if (T >= f.clip.start && T < endOf(f.clip)) return f.clip; return f.track.clips.find(c => c.asset === f.clip.asset && !!c.asset && T >= c.start && T < endOf(c)) ?? f.clip; }
  /** 가림의 주인 클립. 컷으로 나뉘었으면 같은 트랙에서 지금 보이는, 같은 마스크를 가진 조각을 쓴다. */
  private host(v: View, id: Id, T: Tick, mask?: Id): Clip | null { const f = findClip(v.q, id); if (f && T >= f.clip.start && T < endOf(f.clip)) return f.clip; if (mask) for (const t of v.q.tracks) for (const c of t.clips) if (T >= c.start && T < endOf(c) && c.masks?.some(m => m.id === mask)) return c; return f?.clip ?? null; }
  inv(m: M3): M3 { return minv(m); }

  // ── 원본 표본 ──
  where(v: View, c: Clip, u: Tick): At | null { const a = assetOf(v.p, c.asset); if (!a || (a.kind !== 'video' && a.kind !== 'gen')) return null; const f = this.store.frames(a.id); if (!f || !f.pts.length) return null; if (c.hold) u = floorFrame(u, rate(Math.round(c.hold * 1000), 1000)); const s = srcAt(c.map, u); const t = Math.max(0, Math.min(f.end - 1, s.t)); const b = between(f, t, s.rev); return { asset: a, f, t, rev: s.rev, v: s.v, i: b.a, x: b.a + b.w }; }
  srcSize(v: View, c: Clip): [number, number] { if (c.kind === 'seq') { const q = v.p.seqs.find(s => s.id === c.seq); return q ? [q.w, q.h] : [v.q.w, v.q.h]; } const a = assetOf(v.p, c.asset); return a?.w ? [a.w, a.h!] : [v.q.w, v.q.h]; }
  private raw(v: View, c: Clip, u: Tick): Tex {
    if (c.kind === 'seq') { const q = v.p.seqs.find(s => s.id === c.seq); if (!q || v.depth > 6) return this.none(); const s = srcAt(c.map, u), m = Math.min(1, Math.max(v.W / v.q.w, 0.1)); return this.composite({ p: v.p, q, T: Math.max(0, s.t), W: Math.round(q.w * m), H: Math.round(q.h * m), s: m, depth: v.depth + 1 }, true); }
    if (c.kind === 'solid') return this.g.fill(8, 8, hexLin((c.gen?.p.color as string) ?? '#000000'));
    if (c.kind === 'text' || c.kind === 'shape' || (c.kind === 'gen' && c.gen)) { if (!GN.has(c.gen!.type)) return this.none(); const z = Math.min(3, Math.max(1, Math.ceil(Math.max(Math.abs(valueAt(c.tf.sx, u)), Math.abs(valueAt(c.tf.sy, u))) * 2) / 2)), w = Math.min(this.real.gpu.maxTex, Math.round(v.q.w * v.s * z)), h = Math.min(this.real.gpu.maxTex, Math.round(v.q.h * v.s * z)); return this.g.scope(() => GN.get(c.gen!.type)!.run(new GenCtx(this, v, c, u, w, h, w / v.q.w))); }
    const a = assetOf(v.p, c.asset); if (!a) return this.none(); if (a.kind === 'image') return this.frameTex(a, 0); const w = this.where(v, c, u); if (!w) { this.missing++; return this.none(); }
    const mode = c.sample ?? 'near', x = w.x - w.i; if (mode === 'near' || x < 1e-6 || w.i + 1 >= w.f.pts.length) { const i = pickFrame(w.f, w.t, w.rev); return this.frameTex(a, i); }
    const A = this.frameTex(a, w.i), B = this.frameTex(a, w.i + 1); if (mode === 'blend' || !this.flows) return this.g.pass('mixab', [A, B], { w: x });
    return this.flows.interp(this, a, w.i, w.i + 1, x, A, B, mode === 'neural' ? 'neural' : 'std');
  }
  /** 원본 단계 효과 n개까지 적용한 화면 */
  srcTex(v: View, c: Clip, u: Tick, n = Infinity, hold = false): Tex {
    const list = c.fx.filter(f => f.on && FX.get(f.type)?.stage === 'src'); n = Math.min(n, list.length); const f = (): Tex => { if (n === 0) return this.clean(v, c, u); return this.apply(v, c, u, list[n - 1]!, n - 1, 'src', this.srcTex(v, c, u, n - 1), null); }; return hold && n ? this.keep(`${v.depth}|${c.id}|s${n}|${u}`, f) : f();
  }
  /** 효과도 마스크도 거치지 않은 원본 화면. 마스크는 늘 이것을 보고 만든다 */
  rawTex(v: View, c: Clip, u: Tick): Tex { return this.keep(`${v.depth}|${c.id}|r|${u}`, () => this.raw(v, c, u)); }
  /** 오려 낸 클립이면 가장자리에 섞인 옛 배경색을 뺀 화면. 색 보정 같은 효과는 그 위에 걸린다 */
  private clean(v: View, c: Clip, u: Tick): Tex { const l = c.asset ? (c.masks ?? []).filter(m => m.on && m.use !== 'fx' && !m.inv && m.op !== 'sub' && MK.get(m.type)?.wash?.(m.p) && !blank(m)) : []; return l.length ? this.keep(`${v.depth}|${c.id}|w|${u}`, () => l.reduce((s, m) => this.g.pass('e_wash', [s, this.maskRaw(v, c, m, u)], { k: 1 }), this.rawTex(v, c, u))) : this.rawTex(v, c, u); }
  private apply(v: View, c: Clip, u: Tick, f: Fx, n: number, stage: 'src' | 'canvas', s: Tex, back: Tex | null): Tex {
    const d = FX.get(f.type)!; const k = stage === 'canvas' ? v.s : s.w / this.srcSize(v, c)[0]; const x = new FxCtx(this, v, c, u, f, n, stage, k, back); const mix = valueAt(f.mix ?? 1, u); if (mix <= 0 || d.off?.(x)) return s;
    return this.g.scope(() => { const o = d.run!(x, s); if (o === s) return s; const id = d.selfMask ? null : (f.mask ?? null); const m = id ? this.maskFor(v, c, id.replace(/^!/, ''), u, stage === 'canvas') : null; if (id && !m) return s; return m ? this.g.pass('mixmask', [s, o, m], { w: mix, inv: id![0] === '!' ? 1 : 0, ch: 0 }) : mix < 1 ? this.g.pass('mixab', [s, o], { w: mix }) : o; });
  }

  // ── 배치 ──
  baseMatrix(v: View, c: Clip, u: Tick): M3 {
    const t = c.tf, [w, h] = this.srcSize(v, c), q = v.q; const val = (a: Anim) => valueAt(a, u); const pn = t.pane ? (valueAt(t.pane as any, u) as [number, number, number, number]) : [0, 0, q.w, q.h] as const; const cr = t.crop ?? [0, 0, 0, 0], cw = w * (1 - cr[0] - cr[2]), ch = h * (1 - cr[1] - cr[3]);
    let fx = 1, fy = 1; if (t.fit === 'stretch') { fx = pn[2] / cw; fy = pn[3] / ch; } else if (t.fit !== 'none') fx = fy = t.fit === 'cover' ? Math.max(pn[2] / cw, pn[3] / ch) : Math.min(pn[2] / cw, pn[3] / ch);
    const ax = val(t.ax), ay = val(t.ay), sx = val(t.sx) * (t.flip ? -1 : 1), sy = val(t.sy); return mmul(shift(pn[0] + pn[2] / 2 + val(t.x), pn[1] + pn[3] / 2 + val(t.y)), about(ax, ay, mmul(rotM(val(t.rot)), scaleM(sx, sy))), scaleM(fx, fy), shift(-(cr[0] * w + cw / 2), -(cr[1] * h + ch / 2)));
  }
  /** 원본 화소 → 캔버스 화소 행렬(행렬형 효과 포함) */
  matrix(v: View, c: Clip, u: Tick): { m: M3; mirror: boolean } {
    let L = ID, R = ID, mir = false; c.fx.forEach((f, n) => { const d = FX.get(f.type); if (!f.on || !d?.mat) return; const r = d.mat(new FxCtx(this, v, c, u, f, n, 'mat', 1, null)); if (!r) return; const mix = valueAt(f.mix ?? 1, u); let m = Array.isArray(r) ? r : r.m; if (!Array.isArray(r) && r.mirror) mir = true; if (mix < 1) m = m.map((x, i) => ID[i]! + (x / m[8]! - ID[i]!) * mix); if (d.stage === 'mat') L = mmul(m, L); else R = mmul(R, m); }); return { m: mmul(L, this.baseMatrix(v, c, u), R), mirror: mir };
  }
  place(v: View, c: Clip, u: Tick, s: Tex, o: { op?: number; add?: Tex } = {}): Tex {
    const [w, h] = this.srcSize(v, c), { m, mirror } = this.matrix(v, c, u); const full = mmul(scaleM(v.s), m, scaleM(w, h)), inv = minv(full); const mid = mapP(inv, v.W / 2, v.H / 2), z = Math.max(zoomAt(mmul(scaleM(s.w, s.h), inv), v.W / 2, v.H / 2), 0.01); void mid; const cr = c.tf.crop ?? [0, 0, 0, 0];
    const uni = { inv, op: o.op ?? 1, crop: [cr[0], cr[1], 1 - cr[2], 1 - cr[3]], edge: z, aa: this.opt.fast ? Math.max(1, z / 2.2) : z > 1.05 ? z : 1, mir: mirror ? 1 : 0, kernel: this.opt.hq && z < 0.98 ? 1 : 0 }; if (o.add) { this.g.into('place', o.add, [s], uni, { blend: 'add', keep: true }); return o.add; } return this.g.pass('place', [s], uni, v.W, v.H);
  }
  /** 배치하고 캔버스 단계 효과 n개까지 적용한 화면 */
  canvasTex(v: View, c: Clip, u: Tick, n = Infinity, back: Tex | null = null, hold = false): Tex {
    const list = c.fx.filter(f => f.on && FX.get(f.type)?.stage === 'canvas'); n = Math.min(n, list.length); const f = (): Tex => { if (n > 0) return this.apply(v, c, u, list[n - 1]!, n - 1, 'canvas', this.canvasTex(v, c, u, n - 1, back), back); if (c.kind === 'adjust') return back ?? this.none(); return this.g.scope(() => this.placed(v, c, u)); }; return hold ? this.keep(`${v.depth}|${c.id}|c${n}|${u}`, f) : f();
  }
  private placed(v: View, c: Clip, u: Tick): Tex {
    const cut = this.cut(v, c, u), src = (): Tex => { const s = this.srcTex(v, c, u); return cut ? this.g.pass('cutmask', [s, cut], { inv: 0, k: 1 }) : s; }; const s = src(); const mb = c.fx.find(f => f.on && f.type === 'motionblur'); let o: Tex;
    if (mb) { const sh = valueAt(mb.p.shutter ?? 180, u) / 360, ns = Math.max(2, Math.min(64, Math.round(valueAt(mb.p.samples ?? 12, u)))), fl = frameLen(v.q.rate); const m0 = this.matrix(v, c, u - fl * sh / 2).m, m1 = this.matrix(v, c, u + fl * sh / 2).m, m = this.matrix(v, c, u).m, [w, h] = this.srcSize(v, c); const mv = Math.max(...[[0, 0], [w, 0], [0, h], [w, h], [w / 2, h / 2]].map(([x, y]) => { const a = mapP(m0, x!, y!), b = mapP(m1, x!, y!), z = mapP(m, x!, y!); return Math.hypot(a[0] - z[0], a[1] - z[1]) + Math.hypot(b[0] - z[0], b[1] - z[1]); })) * v.s; if (mv > 0.3) { const N = Math.min(ns, Math.max(2, Math.ceil(mv))); o = this.g.fill(v.W, v.H, [0, 0, 0, 0]); for (let i = 0; i < N; i++) this.place(v, c, u + Math.round(((i + 0.5) / N - 0.5) * sh * fl), s, { op: 1 / N, add: o }); } else o = this.place(v, c, u, s); } else o = this.place(v, c, u, s);
    if (c.tf.pane) { const p = valueAt(c.tf.pane as any, u) as number[]; o = this.g.pass('panecut', [o], { box: p.map(x => x * v.s), r: valueAt(c.tf.round ?? 0, u) * v.s }); } return o;
  }

  // ── 마스크 ──
  /** 클립을 잘라 내는 마스크들의 합성 */
  private cut(v: View, c: Clip, u: Tick): Tex | null { const ms = (c.masks ?? []).filter(m => m.on && m.use !== 'fx' && !blank(m)); if (!ms.length) return null; let r: Tex | null = null; for (const m of ms) { const t = this.maskTex(v, c, m, u); r = r ? this.g.pass('m_op', [r, t], { mode: ['add', 'sub', 'int', 'max'].indexOf(m.op) }) : m.op === 'sub' ? this.g.pass('m_inv', [t], { inv: 1, k: 1 }) : t; } return r; }
  /** 원본 좌표계의 마스크(빨강 채널) */
  private maskCtx(v: View, c: Clip, m: Mask, u: Tick): MaskCtx { const [w, h] = this.srcSize(v, c), st = c.asset && this.store.has(c.asset) ? this.store.size(c.asset) : null, W = st ? st[0] : Math.round(w * v.s), H = st ? st[1] : Math.round(h * v.s); return new MaskCtx(this, v, c, u, m, W, H, W / w); }
  /** 키우기·번짐·뒤집기를 하기 전의 마스크 */ private maskRaw(v: View, c: Clip, m: Mask, u: Tick): Tex { return this.keep(`${v.depth}|${c.id}|n${m.id}|${u}`, () => MK.get(m.type)!.run(this.maskCtx(v, c, m, u))); }
  maskTex(v: View, c: Clip, m: Mask, u: Tick): Tex {
    return this.keep(`${v.depth}|${c.id}|m${m.id}|${u}`, () => { const d = MK.get(m.type); if (!d) return this.none(); const x = this.maskCtx(v, c, m, u); let t = m.away ? this.g.fill(x.w, x.h, [0, 0, 0, 1]) : d.wash?.(m.p) ? this.maskRaw(v, c, m, u) : d.run(x); if (!m.away && !x.done && (Math.abs(x.grow) > 0.05 || x.feather > 0.05)) t = Math.abs(x.grow) > 0.05 ? this.g.scope(() => this.sdf(t, Math.abs(x.grow) + x.feather + 2, s => this.g.pass('m_edge', [s], { grow: x.grow, feather: Math.max(x.feather, 0.5) }))) : this.g.blur(t, x.feather / 1.5); const op = valueAt(m.op_ ?? 1, u); return m.inv || op < 1 ? this.g.pass('m_inv', [t], { inv: m.inv ? 1 : 0, k: op }) : t; });
  }
  /** 부호 있는 거리(안쪽 +) 텍스처를 만들어 f에 넘긴다. */
  sdf(m: Tex, max: number, f: (s: Tex) => Tex): Tex { return this.g.scope(() => { let t = this.g.pass('jfa0', [m], { far: 4096 }); let s = 1; while (s < max) s *= 2; for (; s >= 1; s = Math.floor(s / 2)) t = this.g.pass('jfa1', [t], { step: s }); t = this.g.pass('jfa1', [t], { step: 1 }); return f(this.g.pass('jfa2', [t, m], { k: 1 })); }); }
  maskFor(v: View, c: Clip, id: Id, u: Tick, canvas: boolean): Tex | null { const m = c.masks?.find(x => x.id === id); if (!m) return null; const l = c.masks!.filter(x => (x === m || x.with === id) && x.on && !blank(x)); if (!l.length) return null; const t = l.length === 1 ? this.maskTex(v, c, l[0]!, u) : this.keep(`${v.depth}|${c.id}|W${id}|${u}`, () => l.map(x => this.maskTex(v, c, x, u)).reduce((a, b) => this.g.pass('m_op', [a, b], { mode: 0 }))); if (!canvas || c.kind === 'adjust') return t; return this.keep(`${v.depth}|${c.id}|M${id}|${u}`, () => this.place(v, { ...c, tf: { ...c.tf } }, u, t)); }

  // ── 합성 ──
  /** 클립 한 개의 완성된 층(불투명도·섞기 전) */
  layer(v: View, c: Clip, T: Tick, back: Tex | null): Tex {
    return this.g.scope(() => { let t = this.canvasTex(v, c, T - c.start, Infinity, back); if (c.kind === 'adjust') { const m = this.cut(v, c, T - c.start); if (m) t = this.g.pass('cutmask', [t, m], { inv: 0, k: 1 }); } if (c.matte) { const o = this.host(v, c.matte.clip, T, c.matte.mask); if (o) { if (c.matte.mode === 'mask') { const m = c.matte.mask ? this.maskFor(v, o, c.matte.mask, T - o.start, true) : null; if (m) t = this.g.pass('cutmask', [t, m], { inv: c.matte.inv ? 1 : 0, k: 1 }); } else if (o.id !== c.id) { const l = this.keep(`${v.depth}|${o.id}|L|${T}`, () => this.canvasTex(v, o, T - o.start, Infinity, null)); t = this.g.pass('matte', [t, l], { luma: c.matte.mode === 'luma' ? 1 : 0, inv: c.matte.inv ? 1 : 0 }); } } } return t; });
  }
  private draw(p: Project, q: Seq, T: Tick, W: number, H: number): Tex { return this.composite({ p, q, T, W: Math.round(W), H: Math.round(H), s: W / q.w, depth: 0 }, false); }
  composite(v: View, alpha: boolean): Tex {
    const only = v.depth === 0 ? this.opt.only : undefined; let o = this.g.fill(v.W, v.H, alpha ? [0, 0, 0, 0] : hexLin(v.q.bg)); const solo = v.q.tracks.some(t => t.kind === 'video' && t.solo);
    for (const t of v.q.tracks) {
      if (t.kind !== 'video' || !t.on || (solo && !t.solo)) continue; const k = pickTrack(t.clips, v.T); if (!k) continue; const a = k.a, b = k.b, c = (b && (!a || k.p >= 0.5) ? b : a)!; const hid = (x: Clip | null) => !x || !x.on || (only && !only.includes(x.id)); if (hid(a) && hid(b)) continue;
      const op = (x: Clip) => valueAt(x.tf.op, v.T - x.start);
      const n = this.g.scope(() => { let l: Tex, w = 1; if (k.tr && TR.has(k.tr.type)) { const e = () => this.g.fill(v.W, v.H, [0, 0, 0, 0]); const side = (x: Clip | null) => { if (hid(x)) return e(); const y = this.layer(v, x!, v.T, o), q = op(x!); return q < 1 ? this.g.pass('mixab', [e(), y], { w: q }) : y; }; const A = side(a), B = side(b); l = TR.get(k.tr.type)!.run(new TransCtx(this, v, a, b, k.tr, v.T - c.start, v.s), A, B, k.p); } else { l = this.layer(v, c, v.T, o); w = op(c); } if (l === o && w >= 1) return o; return this.g.pass('over', [o, l], { mode: c.kind === 'adjust' ? 0 : BLENDS.indexOf(c.blend), op: w }); });
      if (n !== o) { this.g.drop(o); o = n; }
    } return o;
  }
}
export { durOf };
