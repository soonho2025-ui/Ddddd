/** 조절값 정의. 화면·효과·소리가 함께 쓰며 그래픽 코드에 기대지 않는다. */
export type PType = 'num' | 'pct' | 'px' | 'deg' | 'ms' | 'beat' | 'color' | 'bool' | 'enum' | 'point' | 'points' | 'path' | 'curve' | 'lut' | 'data' | 'mask' | 'clip' | 'text' | 'seed' | 'rect' | 'strokes' | 'bands' | 'key' | 'asset' | 'steps';
export interface Param { k: string; n: string; t: PType; d: any; min?: number; max?: number; step?: number; u?: string; o?: readonly (readonly [string, string])[]; still?: boolean; tip?: string; kind?: string; /** 여러 사람을 함께 고를 수 있다: 고른 사람들은 track 자료 이름에 적힌다(‘자료#1,3’) */ many?: boolean; /** 없어도 되는 자료(있으면 쓴다) */ opt?: boolean; /** 다른 조절을 켜야 뜻이 생기는 것: 그때만 화면에 보인다. v는 다른 조절의 지금 값을, kind는 고른 자료의 종류를 돌려준다 */ when?: When }
export type When = (v: (k: string) => any, kind: (k: string) => string | null) => boolean;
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
/** 목록에 있는 다른 조절이 켜져 있을 때만 보이게 한다. on(['stroke'], scol 조절) */
export const on = (keys: string | readonly string[] | When, ...ps: Param[]): Param[] => { const f: When = typeof keys === 'function' ? keys : v => [keys].flat().some(k => lit(v(k))); return ps.map(p => ({ ...p, when: p.when ? (v, t) => p.when!(v, t) && f(v, t) : f })); };
/** 꺼진 값(0, 없음, 빈 글)이 아닌가 */ export const lit = (x: any): boolean => !!x && x !== 'none' && !(Array.isArray(x) && !x.length);
/** 지금 값에서 뜻이 있는 조절들. 움직이는 값은 한 번이라도 켜지면 켜진 것으로 본다 */
export function shown(list: readonly Param[], p: Record<string, any>, kindOf: (id: string) => string | undefined = () => 'pose'): Param[] { const v = (k: string): any => { const x = p[k]; return x === undefined ? list.find(q => q.k === k)?.d : x && typeof x === 'object' && Array.isArray(x.k) ? (x.k.find((z: any) => lit(z.v)) ?? x.k[0])?.v : x; }; const kind = (k: string): string | null => { const id = v(k); return typeof id === 'string' && id ? (kindOf(id) ?? null) : null; }; return list.filter(q => !q.when || q.when(v, kind)); }
/** 정의에 없는 조절 이름, 없는 선택지, 꼴이 다른 값. 그리는 쪽은 이런 값을 만나면 멈추거나 조용히 버려서 '걸었는데 그대로'가 된다. 만드는 곳마다 시험에서 걸러 낸다 */
export function odd(list: readonly Param[], p: Record<string, any> | null | undefined): string[] {
  const r: string[] = [], NUM = new Set<PType>(['num', 'pct', 'px', 'deg', 'ms', 'beat', 'seed']); for (const [k, x] of Object.entries(p ?? {})) { if (x === undefined || x === null) continue; const d = list.find(q => q.k === k); if (!d) { r.push(`${k}: 없는 조절`); continue; } const vs: any[] = typeof x === 'object' && !Array.isArray(x) && Array.isArray(x.k) ? x.k.map((z: any) => z.v) : [x];
    for (const v of vs) { const bad = d.t === 'enum' ? !d.o?.some(o => o[0] === v) : NUM.has(d.t) && !(d.t === 'num' && d.d === null) ? typeof v !== 'number' || !Number.isFinite(v) : d.t === 'color' ? typeof v !== 'string' || !(v === '' || /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(v)) : d.t === 'point' ? !Array.isArray(v) || v.length !== 2 || v.some(z => typeof z !== 'number' || !Number.isFinite(z) || Math.abs(z) > 8) : d.t === 'text' ? typeof v !== 'string' : false; if (bad) { r.push(`${k}=${JSON.stringify(v)?.slice(0, 60)}`); break; } } }
  return r; }
