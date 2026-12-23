/** 효과·전환·마스크 정의 형식 */
import { type Tex } from '../gpu/gpu.ts';
import type { M3 } from '../core/mat.ts';
import type { FxCtx, GenCtx, MaskCtx, TransCtx } from './renderer.ts';
export type PType = 'num' | 'pct' | 'px' | 'deg' | 'ms' | 'beat' | 'color' | 'bool' | 'enum' | 'point' | 'points' | 'path' | 'curve' | 'lut' | 'data' | 'mask' | 'clip' | 'text' | 'seed' | 'rect' | 'strokes';
export interface Param { k: string; n: string; t: PType; d: any; min?: number; max?: number; step?: number; u?: string; o?: readonly (readonly [string, string])[]; still?: boolean; tip?: string; kind?: string }
interface Base { id: string; tech: string[]; name: string; p: Param[]; tip?: string }
export interface FxDef extends Base {
  cat: string;
  /** src: 원본 화면, canvas: 배치 뒤 화면, mat: 배치 행렬, smat: 원본 쪽 행렬 */ stage: 'src' | 'canvas' | 'mat' | 'smat';
  run?: (c: FxCtx, s: Tex) => Tex; mat?: (c: FxCtx) => M3 | { m: M3; mirror?: boolean } | null; /** 아무 일도 하지 않는 설정이면 참 */ off?: (c: FxCtx) => boolean; /** 마스크를 효과가 직접 계산에 쓴다 */ selfMask?: boolean;
}
export interface TransDef extends Base { cat: string; run(c: TransCtx, a: Tex, b: Tex, p: number): Tex; /** 소리 처리 방식 */ aud?: 'cross' | 'dip' | 'cut' }
export interface MaskDef extends Base { run(c: MaskCtx): Tex }
/** 글자·도형 등 스스로 그리는 클립 */
export interface GenDef extends Base { cat: string; kind: 'text' | 'shape' | 'gen'; run(c: GenCtx): Tex }
export const GN = new Map<string, GenDef>();
export const gen = (id: string, tech: string | string[], name: string, cat: string, kind: GenDef['kind'], p: Param[], run: GenDef['run'], o: Partial<GenDef> = {}): void => { if (GN.has(id)) throw new Error(`생성기 이름 중복 ${id}`); GN.set(id, { id, tech: [tech].flat(), name, cat, kind, p, run, ...o }); };
export const text = (k: string, n: string, d: string): Param => ({ k, n, t: 'text', d });
export const FX = new Map<string, FxDef>(), TR = new Map<string, TransDef>(), MK = new Map<string, MaskDef>();
export const num = (k: string, n: string, d: number, min: number, max: number, step = 0.01, u = ''): Param => ({ k, n, t: 'num', d, min, max, step, u });
export const pct = (k: string, n: string, d: number, max = 1, min = 0): Param => ({ k, n, t: 'pct', d, min, max, step: 0.01, u: '%' });
export const px = (k: string, n: string, d: number, min: number, max: number, step = 1): Param => ({ k, n, t: 'px', d, min, max, step, u: 'px' });
export const deg = (k: string, n: string, d = 0, min = -180, max = 180): Param => ({ k, n, t: 'deg', d, min, max, step: 0.5, u: '°' });
export const msec = (k: string, n: string, d: number, min: number, max: number): Param => ({ k, n, t: 'ms', d, min, max, step: 10, u: 'ms' });
export const color = (k: string, n: string, d: string): Param => ({ k, n, t: 'color', d });
export const bool = (k: string, n: string, d = false): Param => ({ k, n, t: 'bool', d, still: true });
export const sel = (k: string, n: string, d: string, o: Param['o']): Param => ({ k, n, t: 'enum', d, o: o!, still: true });
export const pt = (k: string, n: string, d: [number, number] = [0.5, 0.5]): Param => ({ k, n, t: 'point', d });
export const data = (k: string, n: string, kind: string): Param => ({ k, n, t: 'data', d: null, kind, still: true });
export const seed = (d = 1): Param => ({ k: 'seed', n: '무늬 번호', t: 'seed', d, min: 0, max: 9999, step: 1, still: true });
export const any = (k: string, n: string, t: PType, d: any): Param => ({ k, n, t, d });
export const fx = (id: string, tech: string | string[], name: string, cat: string, stage: FxDef['stage'], p: Param[], run: NonNullable<FxDef['run']>, o: Partial<FxDef> = {}): void => { if (FX.has(id)) throw new Error(`효과 이름 중복 ${id}`); FX.set(id, { id, tech: [tech].flat(), name, cat, stage, p, run, ...o }); };
/** 배치 행렬형 효과 */
export const mx = (id: string, tech: string | string[], name: string, cat: string, stage: 'mat' | 'smat', p: Param[], mat: NonNullable<FxDef['mat']>, o: Partial<FxDef> = {}): void => { if (FX.has(id)) throw new Error(`효과 이름 중복 ${id}`); FX.set(id, { id, tech: [tech].flat(), name, cat, stage, p, mat, ...o }); };
export const trans = (id: string, tech: string | string[], name: string, cat: string, p: Param[], run: TransDef['run'], o: Partial<TransDef> = {}): void => { TR.set(id, { id, tech: [tech].flat(), name, cat, p, run, ...o }); };
export const maskT = (id: string, tech: string | string[], name: string, p: Param[], run: MaskDef['run'], o: Partial<MaskDef> = {}): void => { MK.set(id, { id, tech: [tech].flat(), name, p, run, ...o }); };
