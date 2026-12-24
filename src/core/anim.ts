/** 키프레임·이징·베지어. 시각은 눈금 단위이고 값은 수 또는 수 배열이다. */
import type { Anim, Curve, Ease, Key } from './model.ts';

export const isCurve = (a: any): a is Curve<any> => !!a && typeof a === 'object' && !Array.isArray(a) && Array.isArray(a.k);

/** 3차 베지어 이징(양 끝 0·1 고정). x(s)=t를 뉴턴+이분으로 푼다. */
export function bezierEase(x1: number, y1: number, x2: number, y2: number, t: number): number {
  if (t <= 0) return 0; if (t >= 1) return 1;
  const f = (a: number, b: number, s: number) => ((1 - 3 * b + 3 * a) * s + (3 * b - 6 * a)) * s * s + 3 * a * s;
  let lo = 0, hi = 1, s = t;
  for (let i = 0; i < 40; i++) {
    const x = f(x1, x2, s) - t; if (Math.abs(x) < 1e-9) break;
    if (x > 0) hi = s; else lo = s;
    const d = 3 * (1 - 3 * x2 + 3 * x1) * s * s + 2 * (3 * x2 - 6 * x1) * s + 3 * x1;
    const n = d > 1e-7 ? s - x / d : NaN; s = n > lo && n < hi ? n : (lo + hi) / 2;
  }
  return f(y1, y2, s);
}
export function ease(e: Ease | undefined, t: number): number {
  if (t <= 0) return 0; if (t >= 1) return e === 'hold' ? 1 : 1;
  switch (e) {
    case undefined: case 'linear': return t;
    case 'hold': return 0;
    case 'in': return t * t * t;
    case 'out': return 1 - (1 - t) ** 3;
    case 'inout': case 'smooth': return t * t * (3 - 2 * t);
    case 'snap': return 1 - 2 ** (-10 * t) * (1 - t);
    case 'back': { const c = 1.70158, u = t - 1; return 1 + (c + 1) * u ** 3 + c * u * u; }
    case 'bounce': { const n = 7.5625, d = 2.75; let u = t; if (u < 1 / d) return n * u * u; if (u < 2 / d) return n * (u -= 1.5 / d) * u + 0.75; if (u < 2.5 / d) return n * (u -= 2.25 / d) * u + 0.9375; return n * (u -= 2.625 / d) * u + 0.984375; }
    case 'spring': return 1 - Math.exp(-6 * t) * Math.cos(9 * t) * (1 - t);
    /* 이름을 잘못 적은 옛 파일이라도 값이 사라지지 않게 곧게 움직인다 */ default: return Array.isArray(e) && e.length === 4 ? bezierEase(e[0], e[1], e[2], e[3], t) : t;
  }
}
const mix = (a: any, b: any, u: number): any => (typeof a === 'number' ? a + (b - a) * u : Array.isArray(a) ? a.map((v, i) => mix(v, b[i] ?? v, u)) : u < 1 ? a : b);

/** 이어 흐르는 곡선의 기울기. 이웃 키보다 지나치지 않게(단조) 고르고, 흐름이 시작되고 끝나는 키에서는 멈춘다. */
function slope(k: readonly Key<any>[], i: number, d: number): number {
  const a = k[i - 1], b = k[i]!, c = k[i + 1]; if (!a || !c || a.e !== 'smooth' || b.e !== 'smooth') return 0; const g = (z: Key<any>): number => (d < 0 ? z.v : z.v[d]); const h0 = b.t - a.t, h1 = c.t - b.t, s0 = (g(b) - g(a)) / h0, s1 = (g(c) - g(b)) / h1; if (!(s0 * s1 > 0)) return 0; const w0 = 2 * h1 + h0, w1 = h1 + 2 * h0; return (w0 + w1) / (w0 / s0 + w1 / s1);
}
export function valueAt<T>(a: Anim<T>, t: number): T {
  if (!isCurve(a)) return a as T;
  const k = a.k as Key<T>[]; if (!k.length) return 0 as T;
  if (t <= k[0]!.t) return k[0]!.v; const last = k[k.length - 1]!; if (t >= last.t) return last.v;
  let lo = 0, hi = k.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (k[m]!.t <= t) lo = m; else hi = m; }
  const p = k[lo]!, q = k[hi]!;
  if (p.e === 'smooth' && (typeof p.v === 'number' || Array.isArray(p.v))) { const h = q.t - p.t, u = (t - p.t) / h, u2 = u * u, u3 = u2 * u, f = (x: number, y: number, d: number): number => (2 * u3 - 3 * u2 + 1) * x + (u3 - 2 * u2 + u) * h * slope(k, lo, d) + (3 * u2 - 2 * u3) * y + (u3 - u2) * h * slope(k, hi, d); return (typeof p.v === 'number' ? f(p.v, q.v as number, -1) : (p.v as unknown[]).map((v, i) => (typeof v === 'number' ? f(v, (q.v as any)[i] ?? v, i) : v))) as T; }
  return mix(p.v, q.v, ease(p.e, (t - p.t) / (q.t - p.t)));
}
export const curve = <T>(...k: [t: number, v: T, e?: Ease][]): Curve<T> => ({ k: k.map(([t, v, e]) => (e === undefined ? { t, v } : { t, v, e })).sort((a, b) => a.t - b.t) });
export function setKey<T>(a: Anim<T>, t: number, v: T, e?: Ease): Curve<T> {
  const k = isCurve(a) ? (a.k as Key<T>[]).filter(x => x.t !== t) : [];
  const old = isCurve(a) ? (a.k as Key<T>[]).find(x => x.t === t) : undefined;
  const key: Key<T> = { t, v }; const ee = e ?? old?.e; if (ee !== undefined) key.e = ee;
  return { k: [...k, key].sort((x, y) => x.t - y.t) };
}
export const removeKey = <T>(a: Anim<T>, t: number): Anim<T> => (isCurve(a) ? (a.k.length <= 1 ? (a.k[0] as Key<T>).v : { k: (a.k as Key<T>[]).filter(x => x.t !== t) }) : a);
/** 값마다 같은 계산을 한다. 곧은 식(ax+b)이면 키 사이의 움직임도 그대로 따라온다. */
export const mapAnim = <T, R>(a: Anim<T>, f: (v: T) => R): Anim<R> => (isCurve(a) ? { k: (a.k as Key<T>[]).map(x => ({ ...x, v: f(x.v) })) } as Curve<R> : f(a as T));
export const shiftAnim = <T>(a: Anim<T>, d: number): Anim<T> => (isCurve(a) && d ? { k: (a.k as Key<T>[]).map(x => ({ ...x, t: x.t + d })) } : a);
/** 객체 안의 모든 곡선 시각을 d만큼 옮긴다(클립 앞을 잘랐을 때 화면상 위치 유지). */
export function shiftAll<T>(o: T, d: number): T {
  if (!d || !o || typeof o !== 'object') return o;
  if (isCurve(o)) return shiftAnim(o as any, d) as any;
  if (Array.isArray(o)) return o.map(x => shiftAll(x, d)) as any;
  const r: any = {}; for (const [k, v] of Object.entries(o)) r[k] = shiftAll(v, d); return r;
}
/** 공간 베지어 경로: 매개변수 u∈[0,1]의 점. */
export const bezierPoint = (p: number[][], u: number): number[] => p[0]!.map((_, i) => { const v = 1 - u; return v * v * v * p[0]![i]! + 3 * v * v * u * p[1]![i]! + 3 * v * u * u * p[2]![i]! + u * u * u * p[3]![i]!; });
/** 등속 이동용: 경로 길이를 따라 비율 s∈[0,1]인 점. */
export function bezierByLength(p: number[][], s: number, n = 256): number[] {
  const pts = Array.from({ length: n + 1 }, (_, i) => bezierPoint(p, i / n)); const L = [0];
  for (let i = 1; i <= n; i++) L.push(L[i - 1]! + Math.hypot(...pts[i]!.map((v, j) => v - pts[i - 1]![j]!)));
  const want = s * L[n]!; let i = 1; while (i < n && L[i]! < want) i++;
  const f = (want - L[i - 1]!) / (L[i]! - L[i - 1]! || 1); return pts[i - 1]!.map((v, j) => v + (pts[i]![j]! - v) * f);
}
/** 여러 값이 함께 움직이는 표본에서 꼭 필요한 순번만 남긴다. tol은 값마다 허용하는 어긋남 */
export function thin(t: readonly number[], vs: readonly (readonly number[])[], tol: readonly number[]): number[] { const n = t.length; if (n < 3) return [...Array(n).keys()]; const keep = new Set<number>([0, n - 1]), st: [number, number][] = [[0, n - 1]]; while (st.length) { const [a, b] = st.pop()!; if (b - a < 2) continue; let m = 1, k = -1; for (let i = a + 1; i < b; i++) { const u = (t[i]! - t[a]!) / (t[b]! - t[a]!); for (let c = 0; c < vs.length; c++) { const e = Math.abs(vs[c]![a]! + (vs[c]![b]! - vs[c]![a]!) * u - vs[c]![i]!) / tol[c]!; if (e > m) { m = e; k = i; } } } if (k >= 0) { keep.add(k); st.push([a, k], [k, b]); } } return [...keep].sort((a, b) => a - b); }
/** 남긴 순번으로 곡선을 만든다. 변하지 않으면 값 하나로 */
export const keyed = (t: readonly number[], v: readonly number[], idx: readonly number[], round = 100): Anim => { const r = (x: number) => Math.round(x * round) / round; return idx.every(i => Math.abs(v[i]! - v[idx[0]!]!) < 1 / round) ? r(v[idx[0]!]!) : { k: idx.map(i => ({ t: t[i]!, v: r(v[i]!) })) }; };
