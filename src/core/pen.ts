/** 펜 경로의 셈: 선 위에 점 더하기, 점 빼기, 둥글게와 각지게, 손가락에서 가장 가까운 선 (D06-09) */
import { isCurve } from './anim.ts';
/** 점의 자리, 들어오는 손잡이, 나가는 손잡이(점에서 잰 값). 모두 원본 비율 */ export type PenPt = [x: number, y: number, ix: number, iy: number, ox: number, oy: number];
type Pt = readonly [number, number];
/** 시각마다 모양이 다른 경로면 그 모양 모두에 똑같이 한다. 점의 수가 어긋나면 사이가 이어지지 않는다 */
export const onPath = (v: any, f: (p: PenPt[]) => PenPt[]): any => (isCurve(v) ? { ...v, k: (v.k as any[]).map(k => ({ ...k, v: f(k.v as PenPt[]) })) } : f((v ?? []) as PenPt[]));
/** 모양을 바꾸지 않고 경로 i번째 선분의 t 위치에 점을 넣는다(드카스텔조 분할). */
export function insertPoint(p: readonly PenPt[], i: number, t: number): PenPt[] { const a = p[i]!, b = p[(i + 1) % p.length]!; const L = (x: number[], y: number[]) => x.map((v, k) => v + (y[k]! - v) * t); const p0 = [a[0], a[1]], p1 = [a[0] + a[4], a[1] + a[5]], p2 = [b[0] + b[2], b[1] + b[3]], p3 = [b[0], b[1]]; const q0 = L(p0, p1), q1 = L(p1, p2), q2 = L(p2, p3), r0 = L(q0, q1), r1 = L(q1, q2), s = L(r0, r1); const o = p.map(x => [...x] as PenPt); /* 곧은 선이면 새 점에도 손잡이를 달지 않는다 */ if (![a[4], a[5], b[2], b[3]].some(v => v)) { o.splice(i + 1, 0, [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, 0, 0, 0, 0]); return o; } o[i]![4] = q0[0]! - a[0]; o[i]![5] = q0[1]! - a[1]; const j = (i + 1) % p.length; o[j]![2] = q2[0]! - b[0]; o[j]![3] = q2[1]! - b[1]; o.splice(i + 1, 0, [s[0]!, s[1]!, r0[0]! - s[0]!, r0[1]! - s[1]!, r1[0]! - s[0]!, r1[1]! - s[1]!]); return o; }
/** 점 하나를 뺀다. 셋은 있어야 모양이 된다 */ export const dropPoint = (p: readonly PenPt[], i: number): PenPt[] => (p.length > 3 ? p.filter((_, k) => k !== i) : [...p]);
export const isRound = (z: PenPt | undefined): boolean => !!z && [z[2], z[3], z[4], z[5]].some(v => Math.abs(v) > 1e-6);
/** 점 하나를 둥글게(양옆 점을 잇는 방향으로 손잡이를 단다) 또는 각지게 */
export function roundPoint(p: readonly PenPt[], i: number, on: boolean): PenPt[] { const n = p.length; return p.map((z, k) => { if (k !== i) return [...z] as PenPt; if (!on) return [z[0], z[1], 0, 0, 0, 0]; const a = p[(k + n - 1) % n]!, b = p[(k + 1) % n]!, x = (b[0] - a[0]) / 6, y = (b[1] - a[1]) / 6; return [z[0], z[1], -x, -y, x, y]; }); }
export const roundAll = (p: readonly PenPt[], on: boolean): PenPt[] => p.map((_, i) => roundPoint(p, i, on)[i]!);
/** 손잡이 하나를 옮긴다. 반대쪽은 길이를 지킨 채 한 줄로 놓여 매끄러움이 이어진다. asp는 가로/세로 */
export function bend(p: readonly PenPt[], i: number, side: 'i' | 'o', x: number, y: number, asp = 1): PenPt[] { return p.map((z, k) => { if (k !== i) return [...z] as PenPt; const other = side === 'o' ? [z[2], z[3]] : [z[4], z[5]], L = Math.hypot(other[0]! * asp, other[1]!), l = Math.hypot(x * asp, y), u = l < 1e-6 ? other : [((-x * asp) / l) * (L / asp), (-y / l) * L]; return side === 'o' ? [z[0], z[1], u[0]!, u[1]!, x, y] : [z[0], z[1], x, y, u[0]!, u[1]!]; }); }
/** q에서 가장 가까운 선 위의 자리: 몇 번째 선분의 어디쯤(t)이고 얼마나 떨어졌는가. to는 원본 비율을 재려는 화면으로 옮기는 법 */
export function nearLine(p: readonly PenPt[], q: Pt, to: (x: number, y: number) => Pt = (x, y) => [x, y], closed = true): { i: number; t: number; d: number } | null {
  let best: { i: number; t: number; d: number } | null = null; for (let i = 0; i < p.length - (closed ? 0 : 1); i++) { const a = p[i]!, b = p[(i + 1) % p.length]!, far = (t: number): number => { const u = 1 - t, w = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t], z = to(w[0]! * a[0] + w[1]! * (a[0] + a[4]) + w[2]! * (b[0] + b[2]) + w[3]! * b[0], w[0]! * a[1] + w[1]! * (a[1] + a[5]) + w[2]! * (b[1] + b[3]) + w[3]! * b[1]); return Math.hypot(z[0] - q[0], z[1] - q[1]); };
    let k = 0, d = Infinity; for (let j = 0; j <= 24; j++) { const e = far(j / 24); if (e < d) { d = e; k = j / 24; } } let lo = Math.max(0, k - 1 / 24), hi = Math.min(1, k + 1 / 24); for (let j = 0; j < 24; j++) { const m = lo + (hi - lo) / 3, n = hi - (hi - lo) / 3; if (far(m) < far(n)) hi = n; else lo = m; } const t = (lo + hi) / 2, e = far(t); if (!best || e < best.d) best = { i, t, d: e }; } return best;
}
