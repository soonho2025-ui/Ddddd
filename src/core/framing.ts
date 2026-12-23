/** 구도 계산: 리프레이밍, 여백, 안내선, 붙이기 (D05) */
import type { Curve, Key, Xform } from './model.ts';
export type Box = [number, number, number, number];
export interface ReframeOpt { sw: number; sh: number; ow: number; oh: number; /** 대상 상하 여백 비율(출력 높이 기준). 없으면 원본 높이를 가득 쓴다 */ padY?: number; /** 진행 방향 앞쪽 여백 비율(출력 폭 기준) */ lead?: number; smooth: number; maxZoom?: number; minZoom?: number; hold?: boolean }
/** 프레임별 대상 범위(원본 화소) → 프레임별 자르기 창 [중심x, 중심y, 폭]. 대상이 늘 창 안에 있도록 부드러움을 제한한다. */
export function reframe(boxes: readonly (Box | null)[], o: ReframeOpt): { win: [number, number, number][]; fail: number[] } {
  const n = boxes.length, asp = o.ow / o.oh; const bs: Box[] = []; let last: Box = [o.sw * 0.4, o.sh * 0.1, o.sw * 0.6, o.sh * 0.9]; const first = boxes.find(b => b); if (first) last = first; for (const b of boxes) { if (b) last = b; bs.push(last); } const full = Math.min(o.sw, o.sh * asp), lo = full / (o.maxZoom ?? 4), fail: number[] = [];
  const need = bs.map(b => { const h = b[3] - b[1], w = b[2] - b[0]; const k = o.padY !== undefined ? ((h * 1.002) / Math.max(0.05, 1 - 2 * o.padY)) * asp : full; const kw = w * 1.04; return Math.min(full, Math.max(lo, k, kw)); });
  const r = Math.max(1, Math.round(o.smooth)); const maxf = (v: number[], k: number) => v.map((_, i) => { let m = -Infinity; for (let j = Math.max(0, i - k); j <= Math.min(n - 1, i + k); j++) m = Math.max(m, v[j]!); return m; }); const gauss = (v: number[], s: number) => (s < 0.3 ? v : v.map((_, i) => { let a = 0, w = 0; const R = Math.ceil(s * 2.5); for (let j = -R; j <= R; j++) { const q = Math.max(0, Math.min(n - 1, i + j)), g = Math.exp((-j * j) / (2 * s * s)); a += v[q]! * g; w += g; } return a / w; }));
  const W = o.hold ? new Array(n).fill(Math.max(...need)) as number[] : gauss(maxf(need, Math.ceil(r * 1.25)), r / 2).map((v, i) => Math.max(v, need[i]!));
  // 위치: 매끈하게 → 허용 범위로 자르기를 번갈아 반복
  const axis = (a: number, size: number, lead: number): number[] => { const min: number[] = [], max: number[] = [], want: number[] = []; for (let i = 0; i < n; i++) { const b = bs[i]!, w = a ? W[i]! / asp : W[i]!; const p = a && o.padY !== undefined ? w * o.padY : w * 0.01; let l = b[a + 2]! + p - w / 2, h = b[a]! - p + w / 2; if (l > h) { fail.push(i); l = h = (b[a]! + b[a + 2]!) / 2; } l = Math.max(w / 2, Math.min(size - w / 2, l)); h = Math.max(w / 2, Math.min(size - w / 2, h)); min.push(l); max.push(h); let c = (b[a]! + b[a + 2]!) / 2; if (lead && !a) { const j0 = Math.max(0, i - r), j1 = Math.min(n - 1, i + r), v = (bs[j1]![0] + bs[j1]![2] - bs[j0]![0] - bs[j0]![2]) / 2 / Math.max(1, j1 - j0), s = Math.max(-1, Math.min(1, v / (w * 0.0015 + 1e-6))); const right = b[2] + lead * w - w / 2, left = b[0] - lead * w + w / 2; c = s >= 0 ? c + (right - c) * s : c + (left - c) * -s; } want.push(Math.max(l, Math.min(h, c))); } let c = want; for (let k = 0; k < 6; k++) c = gauss(c, r / (1 + k * 0.5)).map((v, i) => Math.max(min[i]!, Math.min(max[i]!, v))); return c; };
  const x = axis(0, o.sw, o.lead ?? 0), y = axis(1, o.sh, 0); return { win: W.map((w, i) => [x[i]!, y[i]!, w]), fail: [...new Set(fail)].sort((a, b) => a - b) };
}
/** 자르기 창 → 클립 배치 키프레임(출력 화소). 오차가 tol 화소를 넘지 않는 만큼만 키를 남긴다. */
export function winKeys(win: readonly [number, number, number][], times: readonly number[], o: { sw: number; sh: number; ow: number; oh: number; fit: 'contain' | 'cover' }, tol = 0.4): Pick<Xform, 'x' | 'y' | 'sx' | 'sy'> {
  const f = (o.fit === 'cover' ? Math.max : Math.min)(o.ow / o.sw, o.oh / o.sh); const S = win.map(w => o.ow / w[2] / f), X = win.map((w, i) => (o.sw / 2 - w[0]) * f * S[i]!), Y = win.map((w, i) => (o.sh / 2 - w[1]) * f * S[i]!);
  const keep = new Set<number>([0, win.length - 1]); const go = (a: number, b: number): void => { if (b - a < 2) return; let m = 0, k = -1; for (let i = a + 1; i < b; i++) { const u = (times[i]! - times[a]!) / (times[b]! - times[a]!); const e = Math.max(Math.abs(X[a]! + (X[b]! - X[a]!) * u - X[i]!), Math.abs(Y[a]! + (Y[b]! - Y[a]!) * u - Y[i]!), Math.abs(S[a]! + (S[b]! - S[a]!) * u - S[i]!) * Math.max(o.ow, o.oh) * 0.5); if (e > m) { m = e; k = i; } } if (m > tol) { keep.add(k); go(a, k); go(k, b); } }; go(0, win.length - 1);
  const ks = [...keep].sort((a, b) => a - b), c = (v: number[]): Curve | number => (v.every(q => Math.abs(q - v[0]!) < 1e-6) ? v[0]! : { k: ks.map(i => ({ t: times[i]!, v: v[i]! }) as Key) }); return { x: c(X), y: c(Y), sx: c(S), sy: c(S) };
}
/** 안내선 위치(출력 화소) */
export const GUIDES: Record<string, (w: number, h: number) => { v: number[]; h: number[]; n: string }> = {
  thirds: (w, h) => ({ v: [w / 3, (2 * w) / 3], h: [h / 3, (2 * h) / 3], n: '삼분할' }), center: (w, h) => ({ v: [w / 2], h: [h / 2], n: '무대 중심축' }), golden: (w, h) => ({ v: [w * 0.381966, w * 0.618034], h: [h * 0.381966, h * 0.618034], n: '황금비' }), quarters: (w, h) => ({ v: [w / 4, w / 2, (3 * w) / 4], h: [h / 4, h / 2, (3 * h) / 4], n: '사분할' }),
};
/** 가까운 안내선 교차점이나 선에 붙인다. */
export function snapTo(p: [number, number], g: { v: number[]; h: number[] }, tol: number): { p: [number, number]; x: boolean; y: boolean } { const f = (a: number, l: number[]) => { let b = a, d = tol + 1e-9, s = false; for (const v of l) if (Math.abs(v - a) <= d) { d = Math.abs(v - a); b = v; s = true; } return [b, s] as const; }; const x = f(p[0], g.v), y = f(p[1], g.h); return { p: [x[0], y[0]], x: x[1], y: y[1] }; }
/** 무대 축에서 벗어난 거리(오른쪽 +) */
export const axisOffset = (x: number, w: number, axis = 0.5): number => x - w * axis;
export const signed = (v: number): string => `${v > 0 ? '+' : ''}${Math.round(v * 10) / 10}px`;
/** 선택한 영역이 출력을 가득 채우는 배치 */
export function detailShot(r: { x: number; y: number; w: number; h: number }, sw: number, sh: number, ow: number, oh: number): { x: number; y: number; sx: number; sy: number } { const f = Math.min(ow / sw, oh / sh), s = Math.min(ow / (r.w * f), oh / (r.h * f)); return { x: (sw / 2 - r.x - r.w / 2) * f * s, y: (sh / 2 - r.y - r.h / 2) * f * s, sx: s, sy: s }; }
