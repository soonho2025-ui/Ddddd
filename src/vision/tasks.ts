/** 작업자가 실행하는 순수 계산 목록 */
import { type Kernel, out } from '../core/kernel.ts';
export interface Done { out: any; move?: Transferable[] }
export const TASKS: Record<string, (k: Kernel, x: any, st: Record<string, any>) => Done> = {
  /** 두 화면의 왕복 움직임 */
  flow(k, x) { const f = new Float32Array(x.w * x.h * 4); k.call('flow2', x.a, x.b, x.w, x.h, x.fine ?? 1, x.stride ?? 4, x.iters ?? 5, out(f)); return { out: f, move: [f.buffer] }; },
  /** 두 화면 사이 t 위치의 움직임장 */
  mid(k, x) { const o = new Float32Array(x.w * x.h * 4); k.call('flow_mid', x.a, x.b, x.f, x.w, x.h, x.t, out(o)); return { out: o, move: [o.buffer] }; },
};
