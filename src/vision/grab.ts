/** GPU에 있는 원본 프레임을 분석 크기의 바이트 배열로 읽어 온다. */
import type { Id } from '../core/model.ts';
import type { Tex } from '../gpu/gpu.ts';
import type { Gfx } from '../gpu/gfx.ts';
import type { FrameStore } from '../media/store.ts';
import type { VideoReader } from '../media/reader.ts';
import { shrinkLuma } from './luma.ts';
/** 가로 4의 배수, 긴 변 side 이하의 분석 크기 */
export function grabSize(w: number, h: number, side: number): [number, number] { const k = Math.min(1, side / Math.max(w, h)); return [Math.max(16, Math.round((w * k) / 4) * 4), Math.max(16, Math.round(h * k))]; }
interface Ask { w: number; h: number; ok: (b: Uint8Array) => void; no: (e: Error) => void }
export class Grab {
  readonly g: Gfx; readonly store: FrameStore; constructor(g: Gfx, store: FrameStore) { this.g = g; this.store = store; }
  private shrink(t: Tex, w: number, h: number): Tex { let s = t; while (s.w >= w * 2 && s.h >= h * 2) s = this.g.pass('half', [s], { k: 1 }, Math.ceil(s.w / 2), Math.ceil(s.h / 2)); return s; }
  async tex(id: Id, i: number): Promise<Tex> { let t = this.store.peek(id, i) ? this.store.get(id, i) : null; for (let k = 0; !t && k < 4; k++) { await this.store.ensure([[id, i]], true); t = this.store.get(id, i); } if (!t) throw new Error('프레임을 읽지 못했습니다'); return t; }
  /** 다른 해독기로 같은 원본의 다른 곳을 함께 읽는다. */ fork(): Grab { return new Grab(this.g, this.store.lane()); }
  /** 해독기를 놓아준다. */ close(): void { for (const d of this.direct.values()) d.r?.dispose(); this.direct.clear(); }
  private direct = new Map<Id, { of: object; r: VideoReader | null; want: Map<number, Ask[]>; pool: Uint8Array[] }>();
  /** 밝기(표시 기준 0..255). 해독한 프레임의 밝기 면을 바로 읽을 수 있으면 화면 장치를 거치지 않는다. */
  async luma(id: Id, i: number, w: number, h: number): Promise<Uint8Array> { const b = await this.plane(id, i, w, h).catch(() => null); if (b) return b; const t = await this.tex(id, i); return this.lumaOf(t, w, h); }
  private plane(id: Id, i: number, w: number, h: number): Promise<Uint8Array | null> {
    const e = this.store.entry(id), src = this.store.readerOf(id); if (!e || !src || /^(smpte2084|pq|arib-std-b67|hlg)$/.test(e.asset.color?.trc ?? '')) return Promise.resolve(null); let d = this.direct.get(id); if (d && d.of !== src) { d.r?.dispose(); d = undefined; }
    if (!d) { const r = src.twin(); r.patient = true; const n = { of: src as object, r: r as VideoReader | null, want: new Map<number, Ask[]>(), pool: [] as Uint8Array[] }; d = n; this.direct.set(id, n);
      r.onFrame = async (k, f) => { const q = n.want.get(k); if (!q) return; n.want.delete(k); try { if (!f.format || !/^(I420|I420A|NV12|I422|I444)$/.test(f.format)) throw new Error('밝기 면 없음'); const z = f.visibleRect ?? { width: f.codedWidth, height: f.codedHeight }, need = f.allocationSize(); let b = n.pool.pop(); if (!b || b.length < need) b = new Uint8Array(need); const lay = await f.copyTo(b), L = lay[0]!; const y = b.subarray(L.offset); for (const a of q) a.ok(shrinkLuma(y, L.stride, z.width, z.height, a.w, a.h, { full: f.colorSpace?.fullRange ?? false, rot: this.store.entry(id)?.asset.rot ?? 0 })); if (n.pool.length < 4) n.pool.push(b); } catch (x) { if (n.r) { n.r = null; setTimeout(() => r.dispose(), 0); } for (const v of [q, ...n.want.values()].flat()) v.no(x as Error); n.want.clear(); } };
      r.onExtra = null; }
    const D = d; if (!D.r) return Promise.resolve(null); return new Promise((ok, no) => { const a: Ask = { w, h, ok, no }; D.want.set(i, [...(D.want.get(i) ?? []), a]); /* 같은 장이 막 건너간 참이면 이 청은 그때 빠졌으므로 다시 청한다 */ const go = (n = 0): void => { D.r!.need(i).then(() => { if (D.want.get(i)?.includes(a) && D.r && n < 3) go(n + 1); }, no); }; go(); });
  }
  async lumaOf(t: Tex, w: number, h: number): Promise<Uint8Array> { const o = this.g.gpu.make(w / 4, h, 'rgba8'); try { this.g.scope(() => { this.g.into('luma4', o, [this.shrink(t, w, h)], { w }); return null; }); return (await this.g.gpu.read(o)) as Uint8Array; } finally { this.g.gpu.free(o); } }
  /** 표시 색 RGBA */
  async rgba(id: Id, i: number, w: number, h: number): Promise<Uint8Array> { const t = await this.tex(id, i); return this.rgbaOf(t, w, h); }
  async rgbaOf(t: Tex, w: number, h: number): Promise<Uint8Array> { const o = this.g.gpu.make(w, h, 'rgba8'); try { this.g.scope(() => { this.g.into('rgb8', o, [this.shrink(t, w, h)], { k: 1 }); return null; }); return (await this.g.gpu.read(o)) as Uint8Array; } finally { this.g.gpu.free(o); } }
}
/** 장을 차례로 읽는다. 앞으로 갈 때는 다음 장들을 미리 풀어 계산과 겹치고, 뒤로 갈 때는 묶음째 풀어 같은 자리를 되풀이해 풀지 않는다. */
export async function* walk(g: Pick<Grab, 'luma' | 'rgba' | 'store'>, id: Id, from: number, to: number, w: number, h: number, kind: 'luma' | 'rgba' = 'luma', step = 1): AsyncGenerator<[number, Uint8Array]> {
  const read = (i: number): Promise<Uint8Array> => { const p = g[kind](id, i, w, h); p.catch(() => {}); return p; };
  if (step < 0) { for (let hi = from; hi > to; hi += 32 * step) { const l: number[] = []; for (let i = hi; i > to && l.length < 32; i += step) l.push(i); const f = l.reverse().map(read); for (let k = l.length - 1; k >= 0; k--) yield [l[k]!, await f[k]!]; } return; }
  const q: Promise<Uint8Array>[] = []; let k = from; const more = (): void => { while (q.length < 8 && k < to) { q.push(read(k)); k += step; } }; more(); for (let i = from; i < to; i += step) { const f = await q.shift()!; more(); yield [i, f]; }
}
