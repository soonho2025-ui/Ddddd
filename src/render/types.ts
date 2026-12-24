/** 효과·전환·마스크 정의 형식 */
import { type Tex } from '../gpu/gpu.ts';
import type { M3 } from '../core/mat.ts';
import type { FxCtx, GenCtx, MaskCtx, TransCtx } from './renderer.ts';
import type { Base, Param } from '../core/params.ts';
export * from '../core/params.ts';
export interface FxDef extends Base {
  cat: string;
  /** src: 원본 화면, canvas: 배치 뒤 화면, mat: 배치 행렬, smat: 원본 쪽 행렬 */ stage: 'src' | 'canvas' | 'mat' | 'smat';
  run?: (c: FxCtx, s: Tex) => Tex; mat?: (c: FxCtx) => M3 | { m: M3; mirror?: boolean } | null; /** 아무 일도 하지 않는 설정이면 참 */ off?: (c: FxCtx) => boolean; /** 마스크를 효과가 직접 계산에 쓴다 */ selfMask?: boolean;
}
export interface TransDef extends Base { cat: string; run(c: TransCtx, a: Tex, b: Tex, p: number): Tex; /** 소리 처리 방식 */ aud?: 'cross' | 'dip' | 'cut' }
export interface MaskDef extends Base { run(c: MaskCtx): Tex; /** 아직 아무것도 그리지 않은 마스크인가(펜·붓). 그러면 없는 것으로 본다 */ empty?(p: Record<string, any>): boolean; /** run이 돌려준 그림의 초록·파랑·알파에 '배경과 섞이기 전의 몸 색'이 들어 있는가. 오려 낸 클립은 그 색으로 그려 옛 배경이 가장자리에 묻지 않는다 */ wash?(p: Record<string, any>): boolean }
/** 글자·도형 등 스스로 그리는 클립 */
export interface GenDef extends Base { cat: string; kind: 'text' | 'shape' | 'gen'; run(c: GenCtx): Tex }
export const GN = new Map<string, GenDef>();
export const gen = (id: string, tech: string | string[], name: string, cat: string, kind: GenDef['kind'], p: Param[], run: GenDef['run'], o: Partial<GenDef> = {}): void => { if (GN.has(id)) throw new Error(`생성기 이름 중복 ${id}`); GN.set(id, { id, tech: [tech].flat(), name, cat, kind, p, run, ...o }); };
export const FX = new Map<string, FxDef>(), TR = new Map<string, TransDef>(), MK = new Map<string, MaskDef>();
export const fx = (id: string, tech: string | string[], name: string, cat: string, stage: FxDef['stage'], p: Param[], run: NonNullable<FxDef['run']>, o: Partial<FxDef> = {}): void => { if (FX.has(id)) throw new Error(`효과 이름 중복 ${id}`); FX.set(id, { id, tech: [tech].flat(), name, cat, stage, p, run, ...o }); };
/** 배치 행렬형 효과 */
export const mx = (id: string, tech: string | string[], name: string, cat: string, stage: 'mat' | 'smat', p: Param[], mat: NonNullable<FxDef['mat']>, o: Partial<FxDef> = {}): void => { if (FX.has(id)) throw new Error(`효과 이름 중복 ${id}`); FX.set(id, { id, tech: [tech].flat(), name, cat, stage, p, mat, ...o }); };
export const trans = (id: string, tech: string | string[], name: string, cat: string, p: Param[], run: TransDef['run'], o: Partial<TransDef> = {}): void => { TR.set(id, { id, tech: [tech].flat(), name, cat, p, run, ...o }); };
export const maskT = (id: string, tech: string | string[], name: string, p: Param[], run: MaskDef['run'], o: Partial<MaskDef> = {}): void => { MK.set(id, { id, tech: [tech].flat(), name, p, run, ...o }); };
