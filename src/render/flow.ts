/** 움직임 벡터 보관함과 중간 프레임 합성 */
import type { Asset, Id } from '../core/model.ts';
import type { Tex } from '../gpu/gpu.ts';
import type { FrameStore } from '../media/store.ts';
import type { Lab } from '../vision/lab.ts';
import { Grab, grabSize } from '../vision/grab.ts';
import type { Renderer } from './renderer.ts';
export interface FlowBank {
  has(a: Id, i: number, j: number, q: string): boolean; get(a: Id, i: number, j: number, q: string): Tex | null; ensure(a: Id, i: number, j: number, q: string): Promise<void>;
  /** 두 프레임 사이 x 위치의 화면 */ interp(r: Renderer, a: Asset, i: number, j: number, x: number, A: Tex, B: Tex, q: string): Tex;
}
interface Pair { w: number; h: number; a: Uint8Array; b: Uint8Array; f: Float32Array }
/** 프레임 쌍마다 움직임을 한 번만 계산해 보관한다. q가 'm0.5'처럼 시작하면 그 위치의 중간 움직임장이다. */
export class Flows implements FlowBank {
  private pair = new Map<string, Promise<Pair>>(); private tex = new Map<string, Tex>(); side: number; max = 160; made = 0; private grab: Grab; private lab: Lab; private store: FrameStore;
  constructor(store: FrameStore, lab: Lab, side = 640) { this.store = store; this.lab = lab; this.side = side; this.grab = new Grab(store.g, store); }
  private key(a: Id, i: number, j: number, q: string): string { return `${a}|${i}|${j}|${q}`; }
  has(a: Id, i: number, j: number, q: string): boolean { return this.tex.has(this.key(a, i, j, q)); }
  get(a: Id, i: number, j: number, q: string): Tex | null { const k = this.key(a, i, j, q), t = this.tex.get(k); if (!t) return null; this.tex.delete(k); this.tex.set(k, t); return t; }
  clear(a?: Id): void { for (const [k, t] of this.tex) if (!a || k.startsWith(a + '|')) { this.tex.delete(k); this.store.g.gpu.free(t); } for (const k of this.pair.keys()) if (!a || k.startsWith(a + '|')) this.pair.delete(k); }
  private put(k: string, d: Float32Array, w: number, h: number): void { const t = this.store.g.gpu.make(w, h, 'rgba16f'); this.store.g.gpu.put(t, d); this.tex.set(k, t); if (this.tex.size > this.max) for (const [o, x] of this.tex) { if (this.tex.size <= this.max * 0.9) break; this.tex.delete(o); this.store.g.gpu.free(x); } }
  /** 앞(lo)·뒤(hi) 프레임 사이 양방향 움직임(화소 단위) */
  async both(a: Id, lo: number, hi: number, fine = 1): Promise<Pair> { const k = `${a}|${lo}|${hi}|${fine}`; let p = this.pair.get(k); if (!p) { p = (async () => { const e = this.store.entry(a)!; const [w, h] = grabSize(e.w, e.h, this.side); const x = await this.grab.luma(a, lo, w, h), y = await this.grab.luma(a, hi, w, h); this.made++; return { w, h, a: x, b: y, f: await this.lab.run<Float32Array>('flow', { a: x, b: y, w, h, fine }) }; })(); this.pair.set(k, p); p.catch(() => this.pair.delete(k)); if (this.pair.size > 24) this.pair.delete(this.pair.keys().next().value!); } return p; }
  async ensure(a: Id, i: number, j: number, q: string): Promise<void> {
    const k = this.key(a, i, j, q); if (this.tex.has(k)) return; const lo = Math.min(i, j), hi = Math.max(i, j), p = await this.both(a, lo, hi), n = p.w * p.h; if (this.tex.has(k)) return; const o = new Float32Array(n * 4);
    if (q[0] === 'm') { const m = await this.lab.run<Float32Array>('mid', { a: p.a, b: p.b, f: p.f, w: p.w, h: p.h, t: +q.slice(1) }); for (let z = 0; z < n; z++) { o[z * 4] = m[z * 4]! / p.w; o[z * 4 + 1] = m[z * 4 + 1]! / p.h; o[z * 4 + 2] = m[z * 4 + 2]!; o[z * 4 + 3] = m[z * 4 + 3]!; } }
    else { const s = i < j ? 0 : n * 2; for (let z = 0; z < n; z++) { o[z * 4] = p.f[s + z * 2]! / p.w; o[z * 4 + 1] = p.f[s + z * 2 + 1]! / p.h; o[z * 4 + 3] = 1; } }
    if (!this.tex.has(k)) this.put(k, o, p.w, p.h);
  }
  interp(r: Renderer, a: Asset, i: number, j: number, x: number, A: Tex, B: Tex, q: string): Tex { const m = r.flowTex(a, i, j, `m${x.toFixed(4)}`); return m ? r.g.pass(q === 'neural' && r.neural ? 'interp_nn' : 'interp', q === 'neural' && r.neural ? [A, B, m, r.neural] : [A, B, m], { t: x, k: 0.4 }) : r.g.pass('mixab', [A, B], { w: x }); }
}
