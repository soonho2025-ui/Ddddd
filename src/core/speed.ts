/** 시간 매핑(속도·정지·역재생·반복). 모든 길이는 정수 눈금이며 조각을 잘라도 누적 오차가 생기지 않는다. */
import { type Rate, type Tick, TPS, floorFrame, frameLen, frameStart, mulDiv } from './time.ts';
import { type Seg, seg } from './model.ts';

export const mapDur = (m: Seg[]): Tick => m.reduce((a, s) => a + s.d, 0);
export const isRev = (s: Seg): boolean => s.v0 + s.v1 < 0;
export const isFreeze = (s: Seg): boolean => s.v0 === 0 && s.v1 === 0;
/** 표시되는 원본 길이(부호 있음) */
export const segSpan = (s: Seg): number => adv(s, s.d);

/** 조각 안에서 u만큼 진행한 원본 이동량 */
function adv(s: Seg, u: number): number {
  if (s.v0 === s.v1) return s.v0 === 1 ? u : s.v0 === 0 ? 0 : scale(u, s.v0);
  return Math.round(s.v0 * u + ((s.v1 - s.v0) * u * (u / s.d)) / 2);
}
/** u·v를 반올림. 0.1·1/3 같은 속도도 백만분율 분수로 바꿔 긴 구간에서 누적 오차가 없다. */
function scale(u: number, v: number): number {
  const r = v * u; if (Number.isInteger(v)) return r;
  const n = Math.round(v * 720720); // 1..16의 배수를 모두 품는 분모
  return Math.abs(n / 720720 - v) < 1e-15 * Math.abs(v) + 1e-17 ? mulDiv(Math.round(u), n, 720720) : Math.round(r);
}

export interface Pos { t: Tick; rev: boolean; v: number; i: number }
/** 출력 상대 시각 u의 원본 위치. 범위를 벗어나면 첫·끝 조각의 속도로 이어 간다(전환용 여유분). */
export function srcAt(m: Seg[], u: Tick): Pos {
  let i = 0, base = 0;
  while (i < m.length - 1 && u >= base + m[i]!.d) base += m[i++]!.d;
  const s = m[i]!, x = u - base;
  if (x < 0) return { t: s.s + scale(x, s.v0), rev: isRev(s), v: s.v0, i };
  if (x > s.d) return { t: s.s + adv(s, s.d) + scale(x - s.d, s.v1), rev: isRev(s), v: s.v1, i };
  return { t: s.s + adv(s, x), rev: isRev(s), v: s.v0 === s.v1 ? s.v0 : s.v0 + ((s.v1 - s.v0) * x) / s.d, i };
}
export function sliceMap(m: Seg[], a: Tick, b: Tick): Seg[] {
  const out: Seg[] = []; let base = 0;
  for (const s of m) {
    const x = Math.max(a, base) - base, y = Math.min(b, base + s.d) - base;
    if (y > x) {
      const vat = (u: number) => (s.v0 === s.v1 ? s.v0 : s.v0 + ((s.v1 - s.v0) * u) / s.d);
      out.push(x === 0 && y === s.d ? s : { ...s, d: y - x, s: s.s + adv(s, x), v0: vat(x), v1: vat(y) });
    }
    base += s.d;
  }
  return merge(out);
}
/** 이어지는 같은 속도 조각을 합친다. */
export function merge(m: Seg[]): Seg[] {
  const o: Seg[] = [];
  for (const s of m) {
    if (s.d <= 0) continue; const p = o[o.length - 1];
    if (p && p.q === s.q && p.v0 === p.v1 && s.v0 === s.v1 && p.v0 === s.v0 && p.s + adv(p, p.d) === s.s) o[o.length - 1] = { ...p, d: p.d + s.d };
    else o.push(s);
  }
  return o;
}
/** 앞뒤로 범위를 늘리거나 줄인다. a<0, b>전체 길이면 여유분으로 확장한다. */
export function extendMap(m: Seg[], a: Tick, b: Tick): Seg[] {
  const D = mapDur(m); let r = sliceMap(m, Math.max(0, a), Math.min(D, b));
  if (a < 0) { const f = m[0]!; r = merge([seg(-a, f.s + scale(a, f.v0), f.v0), ...r]); }
  if (b > D) { const l = m[m.length - 1]!; r = merge([...r, seg(b - D, l.s + adv(l, l.d), l.v1)]); }
  return r;
}
/** 같은 때를 담은 다른 원본의 시간 길. m이 보여 주는 순간마다, 0초가 m의 원본 at에 놓이고 ratio배로 흐르는 원본에서 같은 순간을 보여 준다. 그 원본에 없는 순간은 처음이나 마지막 장면으로 멈춰 둔다(real: 실제로 담긴 길이) */
export function sameMoment(m: readonly Seg[], at: Tick, ratio: number, len: Tick): { map: Seg[]; real: Tick } {
  const o: Seg[] = [], hold = (d: Tick, s: Tick): void => { if (d > 0) o.push({ d, s, v0: 0, v1: 0 }); }; let real = 0;
  for (const g of m) {
    const s = (g.s - at) / ratio, a = g.v0 / ratio, e = s + segSpan(g) / ratio;
    if (g.v0 === g.v1 && a !== 0) { const f = a > 0 ? 0 : len - 1, l = a > 0 ? len - 1 : 0, u0 = ((a > 0 ? 0 : len) - s) / a, u1 = ((a > 0 ? len : 0) - s) / a, x = Math.max(0, Math.min(g.d, Math.ceil(u0 - 0.5))), y = Math.max(x, Math.min(g.d, Math.floor(u1 + 0.5))); hold(x, f); if (y > x) { o.push({ ...g, d: y - x, s: Math.max(0, Math.min(len, Math.round(s + a * x))), v0: a, v1: a }); real += y - x; } hold(g.d - y, l); }
    else if (Math.min(s, e) >= 0 && Math.max(s, e) <= len) { o.push({ ...g, s: Math.round(s), v0: a, v1: g.v1 / ratio }); real += g.d; } else hold(g.d, Math.max(0, Math.min(len - 1, Math.round(s))));
  }
  return { map: merge(o), real };
}
/** 길이를 D로 맞춘다. 길면 뒤를 덜고, 짧으면 원본에 남은 부분으로 늘리며, 그래도 모자라면 마지막 장면을 멈춰 둔다 */
export function toLength(m: Seg[], D: Tick, len: Tick): Seg[] { const d = mapDur(m); if (d >= D) return sliceMap(m, 0, D); const l = m[m.length - 1]!, e = l.s + segSpan(l), v = l.v1, room = v > 0 ? Math.floor((len - e) / v) : v < 0 ? Math.floor(e / -v) : Infinity, x = Math.max(0, Math.min(D - d, room)); return merge([...m, ...(x > 0 ? [{ d: x, s: e, v0: v, v1: v }] : []), ...(D - d > x ? [{ d: D - d - x, s: v < 0 ? 0 : Math.max(0, len - 1), v0: 0, v1: 0 }] : [])]); }
export const shiftMap = (m: Seg[], d: Tick): Seg[] => m.map(s => ({ ...s, s: s.s + d }));
/** 원본 구간 [lo,hi) */
export function srcRange(m: Seg[]): [Tick, Tick] {
  let lo = Infinity, hi = -Infinity;
  for (const s of m) for (const u of [0, s.d, ...(s.v0 * s.v1 < 0 ? [(s.d * s.v0) / (s.v0 - s.v1)] : [])]) { const p = s.s + adv(s, u); lo = Math.min(lo, p); hi = Math.max(hi, p); if (isFreeze(s)) hi = Math.max(hi, p + 1); }
  return [Math.round(lo), Math.round(hi)];
}
/** 원본 시각 → 출력 상대 시각(여러 번 지나가면 모두) */
export function outsAt(m: Seg[], src: Tick): Tick[] {
  const r: Tick[] = []; let base = 0;
  for (const s of m) {
    const x = src - s.s;
    if (isFreeze(s)) { if (x === 0) r.push(base); }
    else if (s.v0 === s.v1) { const u = Math.round(x / s.v0); if (u >= 0 && u < s.d) r.push(base + u); }
    else {
      const a = (s.v1 - s.v0) / (2 * s.d), b = s.v0, D = b * b + 4 * a * x;
      if (D >= 0) for (const u of [...new Set([(-b + Math.sqrt(D)) / (2 * a), (-b - Math.sqrt(D)) / (2 * a)].map(Math.round))].sort((p, q) => p - q)) if (u >= 0 && u < s.d) r.push(base + u);
    }
    base += s.d;
  }
  return r.filter((v, i) => i === 0 || v !== r[i - 1]);
}

/** 전체 속도 배율 f(>0). 길이는 1/f배가 된다. */
export function speedMap(m: Seg[], f: number, snap: (t: Tick) => Tick = t => t): Seg[] {
  if (!(f > 0)) throw new RangeError('속도는 0보다 커야 합니다');
  const total = snap(Math.round(mapDur(m) / f)); let acc = 0, src = 0; const D = mapDur(m);
  return m.map((s, i) => { src += s.d; const end = i === m.length - 1 ? total : Math.round((total * src) / D); const d = end - acc; acc = end; return isFreeze(s) ? { ...s, d } : { ...s, d, v0: s.v0 * f, v1: s.v1 * f }; }).filter(s => s.d > 0);
}
/** v0→v1로 선형 가감속하는 한 조각. 원본 길이를 주면 출력 길이를, 출력 길이를 주면 원본 길이를 맞춘다. */
export const ramp = (d: Tick, s: Tick, v0: number, v1: number): Seg => ({ d: Math.round(d), s, v0, v1 });
export const rampDur = (srcLen: Tick, v0: number, v1: number): Tick => Math.round((2 * srcLen) / (v0 + v1));
/** (출력, 원본) 점들을 직선으로 잇는다. */
export function remap(points: [out: Tick, src: Tick][]): Seg[] {
  const p = [...points].sort((a, b) => a[0] - b[0]); const o: Seg[] = [];
  for (let i = 1; i < p.length; i++) { const d = p[i]![0] - p[i - 1]![0]; if (d <= 0) throw new Error('출력 시각은 서로 달라야 합니다'); const v = (p[i]![1] - p[i - 1]![1]) / d; o.push(seg(d, p[i - 1]![1], v)); }
  if (!o.length) throw new Error('점이 두 개 이상 필요합니다'); return o;
}
/** 부드러운 속도 곡선: (출력 u, 속도 v) 점 사이를 선형 가속으로 잇고, 총 원본 길이가 len이 되도록 v를 비례 조정한다. */
export function speedCurve(pts: [u: Tick, v: number][], s0: Tick, len?: Tick): Seg[] {
  const p = [...pts].sort((a, b) => a[0] - b[0]); let area = 0;
  for (let i = 1; i < p.length; i++) area += ((p[i]![1] + p[i - 1]![1]) / 2) * (p[i]![0] - p[i - 1]![0]);
  const k = len === undefined ? 1 : len / area; const o: Seg[] = []; let s = s0;
  for (let i = 1; i < p.length; i++) { const q: Seg = { d: p[i]![0] - p[i - 1]![0], s, v0: p[i - 1]![1] * k, v1: p[i]![1] * k }; if (i === p.length - 1 && len !== undefined) { const need = s0 + len - s; const got = segSpan(q); if (got !== need && q.d) { const f = need / got; q.v0 *= f; q.v1 *= f; } } o.push(q); s += segSpan(q); }
  return o.filter(x => x.d > 0);
}
/** 두 고정점 사이만 휜다. 구간 길이와 양 끝의 원본 시각, 구간 바깥은 그대로다. p는 [원본 위치 0..1, 지금 빠르기의 몇 배, 맞춤]이고, 맞춤이 참인 점들의 빠르기를 함께 늘이고 줄여 길이를 맞춘다. */
export function bend(m: Seg[], u0: Tick, u1: Tick, p: readonly (readonly [number, number, boolean?])[]): Seg[] {
  const D = mapDur(m), at = (u: Tick): Tick => { if (u < D) return srcAt(m, u).t; const z = m[m.length - 1]!; return z.s + segSpan(z); }; if (!(u0 >= 0 && u1 <= D && u1 - u0 > 1)) throw new RangeError('구간이 클립 밖입니다'); const a = at(u0), L = at(u1) - a; if (!(L > 0)) throw new RangeError('앞으로 가는 구간에서만 휠 수 있습니다');
  const v = (k: number) => p.map(z => (z[2] ? z[1] * k : z[1])), area = (k: number): number => { const w = v(k); let s = 0; for (let i = 1; i < p.length; i++) s += (2 * (p[i]![0] - p[i - 1]![0])) / (w[i]! + w[i - 1]!); return s; };
  let lo = 0.01, hi = 100; if (!(area(lo) >= 1 && area(hi) <= 1)) throw new RangeError('이 곡선으로는 구간 길이를 지킬 수 없습니다'); for (let i = 0; i < 80; i++) { const k = Math.sqrt(lo * hi); if (area(k) > 1) lo = k; else hi = k; } const w = v(Math.sqrt(lo * hi)), O = u1 - u0, V = L / O; let acc = 0; const q: [Tick, number][] = p.map((z, i) => { if (i) acc += (2 * (z[0] - p[i - 1]![0])) / (w[i]! + w[i - 1]!); return [i === p.length - 1 ? O : Math.round(acc * O), w[i]! * V]; });
  return [...(u0 ? sliceMap(m, 0, u0) : []), ...speedCurve(q, a, L), ...(u1 < D ? sliceMap(m, u1, D) : [])];
}
/** 역재생: 표시 순서와 각 프레임의 표시 길이를 그대로 뒤집는다. */
export const reverseMap = (m: Seg[]): Seg[] => merge([...m].reverse().map(s => (isFreeze(s) ? s : { d: s.d, s: s.s + adv(s, s.d), v0: -s.v1, v1: -s.v0 })));
/** u 위치의 프레임을 d만큼 멈춘 뒤 이어서 재생한다. frame을 주면 그 프레임의 시작 시각에 고정한다. */
export function freezeMap(m: Seg[], u: Tick, d: Tick, frame?: Tick): Seg[] {
  const D = mapDur(m), p = srcAt(m, u); return [...(u > 0 ? sliceMap(m, 0, u) : []), seg(d, frame ?? (p.rev ? p.t - 1 : p.t), 0), ...(u < D ? sliceMap(m, u, D) : [])];
}
export const loopMap = (m: Seg[], n: number): Seg[] => Array.from({ length: n }, () => m).flat();
/** ABCD → ABCDCB…  끝 프레임은 겹치지 않는다. f는 한 프레임의 출력 길이. */
export function pingpongMap(m: Seg[], n: number, f: Tick): Seg[] {
  const D = mapDur(m); const back = D > 2 * f ? sliceMap(reverseMap(m), f, D - f) : []; return Array.from({ length: n }, () => [...m, ...back]).flat();
}
/** [a,b) 구간을 총 n번 보여 준 뒤 이어 간다. */
export const stutterMap = (m: Seg[], a: Tick, b: Tick, n: number): Seg[] => { const D = mapDur(m), x = sliceMap(m, a, b); return merge0([...(a > 0 ? sliceMap(m, 0, a) : []), ...Array.from({ length: n }, () => x).flat(), ...(b < D ? sliceMap(m, b, D) : [])]); };
const merge0 = (m: Seg[]): Seg[] => m.filter(s => s.d > 0);

/** 원본의 프레임 표. pts는 오름차순 눈금, end는 마지막 프레임이 끝나는 시각, tol은 컨테이너 시각 반올림 허용치. */
export interface Frames { pts: Float64Array | number[]; end: Tick; tol: Tick }
export function pickFrame(f: Frames, t: Tick, rev = false): number {
  const a = f.pts, x = rev ? t - 1 - f.tol : t + f.tol; let lo = 0, hi = a.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (a[m]! <= x) lo = m + 1; else hi = m; }
  return Math.max(0, Math.min(a.length - 1, lo - 1));
}
export const frameDur = (f: Frames, i: number): Tick => (i + 1 < f.pts.length ? f.pts[i + 1]! : f.end) - f.pts[i]!;
/** 두 프레임 사이 비율. {a,b,w}: 값 = a·(1−w)+b·w */
export function between(f: Frames, t: Tick, rev = false): { a: number; b: number; w: number } {
  const a = pickFrame(f, t, rev), b = Math.min(a + 1, f.pts.length - 1); if (a === b) return { a, b, w: 0 };
  const w = (t - f.pts[a]!) / (f.pts[b]! - f.pts[a]!); return { a, b, w: w * (f.pts[b]! - f.pts[a]!) <= f.tol ? 0 : Math.min(1, Math.max(0, w)) };
}
export const cfrFrames = (n: number, r: Rate): Frames => ({ pts: Float64Array.from({ length: n }, (_, i) => frameStart(i, r)), end: frameStart(n, r), tol: 0 });

/**
 * 컨테이너가 준 거친 PTS를 정리한다. 모든 편차가 시각 단위 반올림 안이면 일정 프레임률로 보고 정확한 분수 시각을 되살린다.
 */
export function regularize(pts: Tick[], end: Tick, unit: Tick, candidates: Rate[]): { frames: Frames; rate: Rate | null } {
  const n = pts.length; if (n < 2) return { frames: { pts: Float64Array.from(pts), end, tol: unit / 2 }, rate: null };
  const span = pts[n - 1]! - pts[0]!; const f = ((n - 1) * TPS) / span;
  for (const r of [...candidates].sort((a, b) => Math.abs(a.num / a.den - f) - Math.abs(b.num / b.den - f)).slice(0, 3)) {
    const L = frameLen(r); if (Math.abs((n - 1) * L - span) > unit * 1.01 + 2) continue;
    let ok = true; const p0 = pts[0]!; for (let i = 0; i < n && ok; i++) if (Math.abs(pts[i]! - p0 - frameStart(i, r)) > unit * 1.01 + 2) ok = false;
    if (ok) { const z = Math.abs(p0) <= unit * 1.01 ? 0 : p0; return { frames: { pts: Float64Array.from({ length: n }, (_, i) => z + frameStart(i, r)), end: z + frameStart(n, r), tol: 0 }, rate: r }; }
  }
  return { frames: { pts: Float64Array.from(pts), end, tol: Math.round(unit / 2) }, rate: null };
}
/** 출력 프레임을 k장씩 묶어 멈추는 단계 표현(포스터라이즈 타임): 유지 속도 hold(fps)의 격자 시각으로 내림한다. */
export const holdTime = (u: Tick, hold: Rate): Tick => floorFrame(u, hold);
