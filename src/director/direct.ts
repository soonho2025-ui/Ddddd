/**
 * 자동 감독: 박 단위로 자른 곡 위에서, 규칙을 어기지 않는 컷 조합 가운데 점수가 가장 높은 것을 동적 계획법으로 찾는다.
 * 규칙(어기면 고르지 않음): 최소·최대 길이, 같은 화면 연속 금지, 비슷한 자리 연속 금지, 축 넘기 금지, 고정한 구간 안 자르기 금지.
 */
export interface View { id: string; name: string; /** 0 아주 넓게 … 5 아주 좁게 */ size: number; /** 보는 방향(도) */ deg: number; /** 축의 어느 쪽인가: 왼쪽 −1, 정면·축 위 0, 오른쪽 1 */ side: number; /** 담는 사람(없으면 모두). 사람이 다르면 비슷한 자리여도 튀지 않는다 */ who?: string }
export interface Song { /** 박 수 */ n: number; /** 온마디 첫 박 */ bar: Uint8Array; /** 구절 첫 박 */ phrase: Uint8Array; /** 박마다의 힘 0..1 */ energy: Float32Array; /** 박 경계에서 자르기 좋은 정도 −1..1 (동작 정점 직후 +, 동작 한가운데 −) */ cut: Float32Array; /** 자르면 안 되는 박 경계 */ lock: Uint8Array; /** 박마다 바라는 크기(0..5), 없으면 −1 */ want?: Float32Array }
export interface Rules { min: number; max: number; /** 좁은 화면을 몇 번까지 이어 쓰는가 */ tightRun?: number; /** 비슷한 자리로 보는 각도 */ near?: number; axis?: boolean; /** 넓은 화면으로 시작 */ openWide?: boolean }
/** see(박, 화면): 그 박에 그 화면이 얼마나 좋은가 0..1, 못 쓰면 −1 */
export type See = (beat: number, view: number) => number;
export interface Pick { view: number; a: number; b: number }
export interface Plan { shots: Pick[]; score: number }
const WIDE = 2;
/** 두 화면의 보는 방향이 벌어진 각도(0~180) */ const apart = (a: number, b: number): number => Math.abs((((b - a) % 360) + 540) % 360 - 180);
/** 이어 붙여도 되는가 */
export function allowed(a: View, b: View, r: Rules): boolean { if (a.id === b.id) return false; const d = apart(a.deg, b.deg); if (d < (r.near ?? 30) && Math.abs(a.size - b.size) < 2 && (a.who ?? '') === (b.who ?? '')) return false; if (r.axis !== false && a.side * b.side < 0) return false; return true; }
/** 한 컷의 점수(박 a부터 b까지) */
export function shotScore(s: Song, v: View, see: (beat: number) => number, a: number, b: number, r: Rules): number {
  let q = 0, w = 0, e = 0; for (let i = a; i < b; i++) { const x = see(i); if (x < 0) return -Infinity; q += x; e += s.energy[i]!; const t = s.want?.[i] ?? -1; w += t < 0 ? 0 : 1 - Math.min(1, Math.abs(t - v.size) / 3); } const n = b - a; q /= n; e /= n; w /= n; const ideal = r.min + (Math.min(r.max, Math.max(r.min, 8)) - r.min) * (1 - e) ** 1.3 + (v.size < WIDE ? 1 : 0); const len = -(((n - ideal) / Math.max(2, ideal)) ** 2) * 0.5; return n * (q * 1.1 + w * 0.5) * 0.25 + len;
}
/** 박 경계에서 자를 때의 점수 */
export function cutScore(s: Song, a: View, b: View, at: number): number { return s.cut[at]! * 0.8 + (s.phrase[at] ? 0.9 : s.bar[at] ? 0.35 : -0.25) + Math.min(3, Math.abs(a.size - b.size)) * 0.12 - (Math.abs(a.size - b.size) > 3 ? 0.35 : 0) + /* 보는 방향이 바뀌면 컷에 까닭이 생긴다 */ Math.min(1, apart(a.deg, b.deg) / 45) * 0.2; }
/** 고정한 구간 안의 박은 최대 길이에서 빼 준다(길게 보여 주기로 정한 곳이 길이 제한에 걸리지 않게). */
const len = (s: Song, a: number, b: number): number => { let n = b - a; for (let i = a + 1; i < b; i++) if (s.lock[i]) n--; return n; };
/** 점수가 가장 높은 컷 목록 */
export function direct(s: Song, vs: readonly View[], see: See, r: Rules): Plan | null {
  const N = s.n, K = vs.length, T = Math.max(1, r.tightRun ?? 3); if (!N || !K) return null; const ok = vs.map(a => vs.map(b => allowed(a, b, r)));
  /* 상태: 끝나는 박 e, 화면 k, 좁은 화면이 이어진 수 t */ const S = K * (T + 1), best = new Float64Array((N + 1) * S).fill(-Infinity), from = new Int32Array((N + 1) * S).fill(-1), beg = new Int32Array((N + 1) * S); const run = (k: number, t: number) => (vs[k]!.size > WIDE ? t + 1 : 0);
  const min = Math.min(r.min, N); for (let e = min; e <= N; e++) for (let k = 0; k < K; k++) for (let a = e - min; a >= 0 && len(s, a, e) <= r.max; a--) { if (a && (s.lock[a] || (N - e > 0 && N - e < min && e !== N))) continue; if (e < N && N - e < min) continue; const q = shotScore(s, vs[k]!, i => see(i, k), a, e, r); if (q === -Infinity) continue; if (!a) { const t = run(k, 0), z = e * S + k * (T + 1) + t; if (t > T) continue; const v = q + (r.openWide && vs[k]!.size > WIDE ? -2 : 0); if (v > best[z]!) { best[z] = v; from[z] = -2; beg[z] = 0; } continue; }
    for (let j = 0; j < K; j++) { if (!ok[j]![k]) continue; const c = cutScore(s, vs[j]!, vs[k]!, a); for (let t0 = 0; t0 <= T; t0++) { const p = best[a * S + j * (T + 1) + t0]!; if (p === -Infinity) continue; const t = run(k, t0); if (t > T) continue; const z = e * S + k * (T + 1) + t, v = p + q + c; if (v > best[z]!) { best[z] = v; from[z] = a * S + j * (T + 1) + t0; beg[z] = a; } } } }
  let z = -1, v = -Infinity; for (let i = 0; i < S; i++) if (best[N * S + i]! > v) { v = best[N * S + i]!; z = N * S + i; } if (z < 0) return null; const shots: Pick[] = []; while (z >= 0) { const e = Math.floor(z / S), k = Math.floor((z % S) / (T + 1)); shots.unshift({ view: k, a: beg[z]!, b: e }); z = from[z]!; } return { shots, score: v };
}
/** 이미 짠 컷의 점수 */
export function scoreOf(p: Plan, s: Song, vs: readonly View[], see: See, r: Rules): number { return p.shots.reduce((q, x, i) => q + shotScore(s, vs[x.view]!, b => see(b, x.view), x.a, x.b, r) + (i ? cutScore(s, vs[p.shots[i - 1]!.view]!, vs[x.view]!, x.a) : r.openWide && vs[x.view]!.size > WIDE ? -2 : 0), 0); }
/**
 * 여러 대로 찍은 공연에서 쓸 만한 카메라를 골고루 쓴다. 점수만 좇으면 가장 잘 찍힌 한 대만 남기 때문이다.
 * 몫이 모자란 카메라의 점수를 조금씩 올려 다시 고르므로 컷 규칙은 언제나 지켜진다. 짧은 구간에서는 들어갈 수 있는 만큼만 바란다.
 */
export function fair(s: Song, vs: readonly View[], see: See, r: Rules, of: (view: number) => number, least = 0.15): Plan | null {
  const first = direct(s, vs, see, r), cams = [...new Set(vs.map((_, i) => of(i)))]; if (!first || cams.length < 2) return first;
  const able = cams.filter(c => { const l = vs.map((_, i) => i).filter(i => of(i) === c); let k = 0; for (let b = 0; b < s.n; b++) if (l.some(i => see(b, i) >= 0)) k++; return k >= Math.max(r.min, s.n * 0.5); }), room = Math.floor(s.n / Math.max(1, r.min * 2)), goal = Math.min(able.length, Math.max(1, room)); if (goal < 2) return first;
  const share = (p: Plan, c: number) => p.shots.reduce((n, x) => n + (of(x.view) === c ? x.b - x.a : 0), 0) / s.n, want = Math.min(least, 0.6 / goal), met = (p: Plan) => able.filter(c => share(p, c) >= want).length, up = new Map(able.map(c => [c, 0]));
  let best = first, ok = met(first), last = first; for (let i = 0; i < 10 && ok < goal; i++) { for (const c of able) if (share(last, c) < want) up.set(c, up.get(c)! + 0.1); const p = direct(s, vs, (b, v) => { const x = see(b, v); return x < 0 ? x : x + (up.get(of(v)) ?? 0); }, r); if (!p) break; last = p; const n = met(p); if (n > ok) { ok = n; best = p; } }
  return best === first ? first : { shots: best.shots, score: scoreOf(best, s, vs, see, r) };
}
/** 모든 경우를 다 따져 본다(시험용, 작은 문제만). */
export function exhaustive(s: Song, vs: readonly View[], see: See, r: Rules): Plan | null { let best: Plan | null = null; const T = Math.max(1, r.tightRun ?? 3), min = Math.min(r.min, s.n); const go = (a: number, shots: Pick[], sc: number, t: number): void => { if (a === s.n) { if (!best || sc > best.score) best = { shots: [...shots], score: sc }; return; } for (let k = 0; k < vs.length; k++) { const last = shots[shots.length - 1]; if (last && !allowed(vs[last.view]!, vs[k]!, r)) continue; const t1 = vs[k]!.size > WIDE ? t + 1 : 0; if (t1 > T) continue; for (let b = a + min; b <= s.n && len(s, a, b) <= r.max; b++) { if (b < s.n && (s.lock[b] || s.n - b < min)) continue; const q = shotScore(s, vs[k]!, i => see(i, k), a, b, r); if (q === -Infinity) continue; const c = last ? cutScore(s, vs[last.view]!, vs[k]!, a) : r.openWide && vs[k]!.size > WIDE ? -2 : 0; shots.push({ view: k, a, b }); go(b, shots, sc + q + c, t1); shots.pop(); } } }; go(0, [], 0, 0); return best; }
/** 규칙을 어긴 곳을 모두 찾는다. */
export function faults(p: Plan, s: Song, vs: readonly View[], see: See, r: Rules): string[] { const o: string[] = [], min = Math.min(r.min, s.n); let t = 0, at = 0; p.shots.forEach((x, i) => { const n = x.b - x.a, v = vs[x.view]!; if (x.a !== at) o.push(`빈틈 ${at}~${x.a}`); at = x.b; if (n < min || len(s, x.a, x.b) > r.max) o.push(`길이 ${n}박`); if (i && s.lock[x.a]) o.push(`고정 구간에서 자름 ${x.a}`); if (i && !allowed(vs[p.shots[i - 1]!.view]!, v, r)) o.push(`이을 수 없는 화면 ${x.a}`); t = v.size > WIDE ? t + 1 : 0; if (t > (r.tightRun ?? 3)) o.push(`좁은 화면 ${t}번`); for (let k = x.a; k < x.b; k++) if (see(k, x.view) < 0) { o.push(`못 쓰는 화면 ${k}`); break; } }); if (at !== s.n) o.push('끝까지 채우지 않음'); return o; }
