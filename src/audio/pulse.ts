/** 소리에 되풀이되는 박자가 정말 있는지, 있다면 어디부터 어디까지인지 잰다. 박자 찾기는 말소리나 바람 소리에서도 고른 간격의 박을 만들어 내므로, 그 박이 실제 소리와 맞는지 따로 본다. */
const R = 200, W = 8 * R, H = W / 2;
/** 박자가 있다고 보는 가장 낮은 값 */
export const CLEAR = 0.17;
/** 창 하나: v = 되풀이되는 정도(0–1), per = 그 창에서 찾은 한 박의 길이(초) */
export interface Win { v: number; per: number }
/** 8초 창(4초씩 옮김)마다, 타격의 세기가 한 박·두 박·네 박 뒤에도 되풀이되는 정도. feat는 5ms마다 4개씩인 박자 특징, beats는 찾은 박(초) */
export function pulses(feat: Float32Array, t: number, beats: ArrayLike<number>): Win[] {
  const o: Win[] = []; if (t < 3 * R || beats.length < 4) return o; const s = new Float32Array(t), e = (i: number) => (i < 0 || i >= t ? 0 : feat[i * 4]! + 0.8 * feat[i * 4 + 1]!); for (let i = 0; i < t; i++) s[i] = e(i) + 0.5 * (e(i - 1) + e(i + 1)) + 0.15 * (e(i - 2) + e(i + 2));
  const gaps = Array.from({ length: beats.length - 1 }, (_, i) => beats[i + 1]! - beats[i]!), all = mid(gaps);
  for (let a = 0; a === 0 || a + W * 0.75 <= t; a += H) { const b = Math.min(t, a + W), m = b - a, here = gaps.filter((_, i) => beats[i]! >= a / R && beats[i + 1]! <= b / R), per = here.length > 3 ? mid(here) : all, L = per * R; let mu = 0, v0 = 0; for (let i = a; i < b; i++) mu += s[i]!; mu /= m; for (let i = a; i < b; i++) v0 += (s[i]! - mu) ** 2; v0 /= m; if (v0 < 1e-9) { o.push({ v: 0, per }); continue; }
    let sum = 0, n = 0; for (const k of [1, 2, 4]) { const l = k * L; if (l + 2 > m * 0.75) break; let best = -1; for (let q = Math.floor(l) - 2; q <= Math.ceil(l) + 2; q++) { let v = 0; for (let i = a; i + q < b; i++) v += (s[i]! - mu) * (s[i + q]! - mu); best = Math.max(best, v / (m - q) / v0); } sum += best; n++; } o.push({ v: n ? sum / n : 0, per }); }
  return o;
}
const mid = (l: number[]): number => [...l].sort((a, b) => a - b)[l.length >> 1]!;
/** 창들 가운데 박자가 가장 뚜렷한 3분의 1(적어도 두 창)의 평균. 말하다가 음악을 튼 영상에서도 음악이 나오는 곳을 보고, 말소리 한 토막이 우연히 고르게 들린 것에는 속지 않는다. */
export function clearness(l: Win[]): number { const s = l.map(w => w.v).sort((a, b) => b - a), n = Math.min(l.length, Math.max(2, Math.ceil(l.length / 3))); return l.length ? s.slice(0, n).reduce((a, b) => a + b, 0) / n : 0; }
/** 영상에 녹음된 소리에서 음악이 나오는 곳(초). 앞이나 뒤에 음악 없는 자리가 길 때만 좁히고, 그럴 필요가 없으면 null. 약해도 빠르기가 같으면 같은 음악으로 본다. */
export function musical(l: Win[], dur: number): [number, number] | null {
  const least = Math.max(CLEAR, clearness(l) * 0.4), on = l.map((w, i) => w.v >= least && Math.max(l[i - 1]?.v ?? 0, l[i + 1]?.v ?? 0) >= least / 2); let a = on.indexOf(true), b = on.lastIndexOf(true); if (a < 0) return null; const per = mid(l.filter((_, i) => on[i]).map(w => w.per)), same = (w: Win | undefined): boolean => !!w && w.v > 0.09 && [0.5, 1, 2].some(k => Math.abs(w.per / per / k - 1) < 0.02); while (same(l[a - 1])) a--; while (same(l[b + 1])) b++;
  const from = a > 1 ? (a * H) / R : 0, to = b < l.length - 2 ? (b * H + W) / R : dur; return to - from >= 8 && (from > 0 || to < dur) ? [from, to] : null;
}
