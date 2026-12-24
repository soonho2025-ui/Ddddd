/** 조절값 정의. 화면·효과·소리가 함께 쓰며 그래픽 코드에 기대지 않는다. */
export type PType = 'num' | 'pct' | 'px' | 'deg' | 'ms' | 'beat' | 'color' | 'bool' | 'enum' | 'point' | 'points' | 'path' | 'curve' | 'lut' | 'data' | 'mask' | 'clip' | 'text' | 'seed' | 'rect' | 'strokes' | 'bands' | 'key' | 'asset' | 'steps';
export interface Param { k: string; n: string; t: PType; d: any; min?: number; max?: number; step?: number; u?: string; o?: readonly (readonly [string, string])[]; still?: boolean; tip?: string; kind?: string; /** 없어도 되는 자료(있으면 쓴다) */ opt?: boolean }
export interface Base { id: string; tech: string[]; name: string; p: Param[]; tip?: string }
export const text = (k: string, n: string, d: string): Param => ({ k, n, t: 'text', d });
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
