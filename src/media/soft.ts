/** 브라우저가 해독하지 못하는 형식(ProRes)을 엔진으로 직접 푼다. VideoDecoder와 같은 모양이라 읽기 도구가 그대로 쓴다. */
import { type Kernel, out } from '../core/kernel.ts';
/** VideoFrame처럼 평면을 복사해 주는 화면 */
export class PlaneFrame {
  readonly format: string; readonly codedWidth: number; readonly codedHeight: number; readonly timestamp: number; readonly planes: Uint16Array[]; readonly cw: number; readonly visibleRect: { x: number; y: number; width: number; height: number };
  constructor(format: string, w: number, h: number, ts: number, planes: Uint16Array[], cw: number) { this.format = format; this.codedWidth = w; this.codedHeight = h; this.timestamp = ts; this.planes = planes; this.cw = cw; this.visibleRect = { x: 0, y: 0, width: w, height: h }; }
  get displayWidth(): number { return this.codedWidth; } get displayHeight(): number { return this.codedHeight; }
  allocationSize(): number { return this.planes.reduce((a, p) => a + p.byteLength, 0); }
  async copyTo(d: Uint8Array): Promise<{ offset: number; stride: number }[]> { let o = 0; return this.planes.map((p, i) => { d.set(new Uint8Array(p.buffer, p.byteOffset, p.byteLength), o); const r = { offset: o, stride: (i ? this.cw : this.codedWidth) * 2 }; o += p.byteLength; return r; }); }
  close(): void { this.planes.length = 0; }
}
export interface ProresInfo { w: number; h: number; c444: boolean; inter: number; prim: number; trc: number; mat: number; alpha: number }
export function proresInfo(k: Kernel, d: Uint8Array): ProresInfo | null { const o = new Int32Array(8); return k.call('prores_info', d, d.length, out(o)) ? { w: o[0]!, h: o[1]!, c444: !!o[2], inter: o[3]!, prim: o[4]!, trc: o[5]!, mat: o[6]!, alpha: o[7]! } : null; }
export function proresDecode(k: Kernel, d: Uint8Array, ts = 0): PlaneFrame { const f = proresInfo(k, d); if (!f) throw new Error('ProRes 프레임을 읽지 못했습니다'); const cw = f.c444 ? f.w : Math.ceil(f.w / 2); const y = new Uint16Array(f.w * f.h), u = new Uint16Array(cw * f.h), v = new Uint16Array(cw * f.h); if (!k.call('prores_dec', d, d.length, out(y), out(u), out(v), y.length, u.length)) throw new Error('손상된 ProRes 프레임입니다'); return new PlaneFrame(f.c444 ? 'I444P10' : 'I422P10', f.w, f.h, ts, [y, u, v], cw); }
export const soft: { k: Kernel | null } = { k: null };
export class SoftDecoder {
  state: 'unconfigured' | 'configured' | 'closed' = 'unconfigured'; decodeQueueSize = 0; private chain: Promise<void> = Promise.resolve(); private o: { output: (f: any) => void; error: (e: any) => void };
  constructor(o: SoftDecoder['o']) { this.o = o; } configure(_: unknown): void { this.state = 'configured'; }
  decode(c: { byteLength: number; timestamp: number; copyTo(d: Uint8Array): void }): void { const d = new Uint8Array(c.byteLength); c.copyTo(d); this.decodeQueueSize++; this.chain = this.chain.then(() => new Promise<void>(z => setTimeout(z, 0))).then(() => { if (this.state === 'closed') return; try { const f = proresDecode(soft.k!, d, c.timestamp); this.decodeQueueSize--; this.o.output(f); } catch (e) { this.decodeQueueSize--; this.state = 'closed'; this.o.error(e); } }); }
  flush(): Promise<void> { return this.chain; } close(): void { this.state = 'closed'; }
}
