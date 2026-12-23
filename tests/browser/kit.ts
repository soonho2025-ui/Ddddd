/** 합성기 시험 도구: 화소 함수로 만든 원본을 타임라인에 올려 실제 합성 경로로 그린다. */
import '../../src/fx/index.ts';
import { type Ctx, type Img, rd } from './harness.ts';
import { type Asset, type Clip, type Fx, type Mask, type Project, type Seq, type Trans, mediaClip, newFx, newMask, newProject, newSeq, uid } from '../../src/core/model.ts';
import { type Rate, type Tick, frameLen, frameStart, rate, sec } from '../../src/core/time.ts';
import { cfrFrames } from '../../src/core/speed.ts';
import { FrameStore } from '../../src/media/store.ts'; import { Bank } from '../../src/render/bank.ts'; import { Renderer, type Opts } from '../../src/render/renderer.ts'; import type { FlowBank } from '../../src/render/flow.ts'; import type { Tex } from '../../src/gpu/gpu.ts';
export type Px = (x: number, y: number, i: number) => readonly number[];
export class Kit {
  p: Project; q: Seq; store: FrameStore; bank: Bank; r: Renderer; readonly c: Ctx; readonly rate: Rate;
  constructor(c: Ctx, w: number, h: number, r: Rate = rate(30), flows: ((k: Kit) => FlowBank) | null = null) { this.c = c; this.rate = r; const q = newSeq('t', w, h, r); this.q = { ...q, bg: '#000000' }; this.p = newProject('t', this.q); this.store = new FrameStore(c.g, { maxSide: 8192, precise: true }); this.bank = new Bank(c.g); this.r = new Renderer(c.g, this.store, this.bank, flows ? flows(this) : null); }
  asset(w: number, h: number, n: number, f: Px, r: Rate = this.rate): Asset { const a: Asset = { id: uid('a'), kind: 'gen', name: 's', dur: frameStart(n, r), w, h, rate: r, frames: n, src: {} }; this.p.assets.push(a); this.store.add(a, { frames: cfrFrames(n, r), synth: (g, i, W, H) => { const d = new Float32Array(W * H * 4); for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { const c = f(x, y, i), al = c[3] ?? 1, o = (y * W + x) * 4; d[o] = c[0]! * al; d[o + 1] = c[1]! * al; d[o + 2] = c[2]! * al; d[o + 3] = al; } const t = g.tmp(W, H); g.gpu.put(t, d); return t; } }); return a; }
  /** 트랙 번호에 원본 클립을 놓는다. */
  add(a: Asset, o: Partial<Clip> & { track?: number; fxs?: [string, Record<string, any>?, Partial<Fx>?][]; ms?: [string, Record<string, any>?, Partial<Mask>?][]; f0?: number; n?: number } = {}): Clip { const { track = 0, fxs, ms, f0 = 0, n, ...x } = o; const c = mediaClip(a, x.start ?? 0, frameStart(f0, this.rate), n ? frameStart(n, this.rate) : a.dur - frameStart(f0, this.rate), x); if (fxs) c.fx = fxs.map(([t, p, e]) => newFx(t, p ?? {}, e)); if (ms) c.masks = ms.map(([t, p, e]) => newMask(t, p ?? {}, e)); this.push(track, c); return c; }
  push(track: number, c: Clip): void { const v = this.q.tracks.filter(t => t.kind === 'video'); while (v.length <= track) { const t = { ...v[0]!, id: uid('t'), clips: [], role: 'overlay' as const }; this.q.tracks.push(t); v.push(t); } v[track]!.clips.push(c); v[track]!.clips.sort((a, b) => a.start - b.start); }
  async draw(T: Tick, W = this.q.w, opt: Opts = {}): Promise<Img> { const H = Math.round((W * this.q.h) / this.q.w); const t = await this.r.still(this.p, this.q, T, W, H, opt); if (this.r.missing) throw new Error(`빠진 자료 ${this.r.missing}`); const i = await rd(this.c.g, t); this.r.release(t); return i; }
  async tex(T: Tick, opt: Opts = {}): Promise<Tex> { return this.r.still(this.p, this.q, T, this.q.w, this.q.h, opt); }
  at(f: number): Tick { return frameStart(f, this.rate); }
  get fl(): number { return frameLen(this.rate); }
}
export const tr = (type: string, dur: Tick, p: Record<string, any> = {}, align: Trans['align'] = 'center'): Trans => ({ type, dur, align, p });
export const solid = (r: number, g = r, b = r, a = 1) => (): number[] => [r, g, b, a];
export { sec };
