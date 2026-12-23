/** GPU에 있는 원본 프레임을 분석 크기의 바이트 배열로 읽어 온다. */
import type { Id } from '../core/model.ts';
import type { Tex } from '../gpu/gpu.ts';
import type { Gfx } from '../gpu/gfx.ts';
import type { FrameStore } from '../media/store.ts';
/** 가로 4의 배수, 긴 변 side 이하의 분석 크기 */
export function grabSize(w: number, h: number, side: number): [number, number] { const k = Math.min(1, side / Math.max(w, h)); return [Math.max(16, Math.round((w * k) / 4) * 4), Math.max(16, Math.round(h * k))]; }
export class Grab {
  readonly g: Gfx; readonly store: FrameStore; constructor(g: Gfx, store: FrameStore) { this.g = g; this.store = store; }
  private shrink(t: Tex, w: number, h: number): Tex { let s = t; while (s.w >= w * 2 && s.h >= h * 2) s = this.g.pass('half', [s], { k: 1 }, Math.ceil(s.w / 2), Math.ceil(s.h / 2)); return s; }
  async tex(id: Id, i: number): Promise<Tex> { let t = this.store.peek(id, i) ? this.store.get(id, i) : null; for (let k = 0; !t && k < 4; k++) { await this.store.ensure([[id, i]]); t = this.store.get(id, i); } if (!t) throw new Error('프레임을 읽지 못했습니다'); return t; }
  /** 밝기(표시 기준 0..255) */
  async luma(id: Id, i: number, w: number, h: number): Promise<Uint8Array> { const t = await this.tex(id, i); return this.lumaOf(t, w, h); }
  async lumaOf(t: Tex, w: number, h: number): Promise<Uint8Array> { const o = this.g.gpu.make(w / 4, h, 'rgba8'); try { this.g.scope(() => { this.g.into('luma4', o, [this.shrink(t, w, h)], { w }); return null; }); return (await this.g.gpu.read(o)) as Uint8Array; } finally { this.g.gpu.free(o); } }
  /** 표시 색 RGBA */
  async rgba(id: Id, i: number, w: number, h: number): Promise<Uint8Array> { const t = await this.tex(id, i); return this.rgbaOf(t, w, h); }
  async rgbaOf(t: Tex, w: number, h: number): Promise<Uint8Array> { const o = this.g.gpu.make(w, h, 'rgba8'); try { this.g.scope(() => { this.g.into('rgb8', o, [this.shrink(t, w, h)], { k: 1 }); return null; }); return (await this.g.gpu.read(o)) as Uint8Array; } finally { this.g.gpu.free(o); } }
}
