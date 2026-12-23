/** 움직임 벡터 보관함과 중간 프레임 합성 */
import type { Asset, Id } from '../core/model.ts';
import type { Tex } from '../gpu/gpu.ts';
import type { Renderer } from './renderer.ts';
export interface FlowBank {
  has(a: Id, i: number, j: number, q: string): boolean; get(a: Id, i: number, j: number, q: string): Tex | null; ensure(a: Id, i: number, j: number, q: string): Promise<void>;
  /** 두 프레임 사이 x 위치의 화면 */ interp(r: Renderer, a: Asset, i: number, j: number, x: number, A: Tex, B: Tex, q: string): Tex;
}
