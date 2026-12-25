/** 소리 효과를 막 걸었을 때의 값. 같은 ‘문턱 −20dB’라도 작게 녹음된 소리에서는 아무 일도 하지 않으므로, 걸 자리의 소리를 재어 정한다. 들릴 것이 없으면 까닭을 말한다. */
import { SR } from '../core/time.ts'; import { type Band, type St, Biquad, EQ0, biqMag, biquad, compGain, gdb } from './fx.ts';
/** 재는 옥타브의 가운데(Hz) */ export const OCT = [63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000] as const;
export interface Heard { /** 옥타브마다의 크기(dB) */ oct: number[]; /** 0.05초마다의 최고값에서 작은 쪽 10%, 가운데, 큰 쪽 10% 자리(dB) */ lo: number; mid: number; hi: number; /** 가장 큰 순간(dB) */ peak: number; /** 가운데 소리에 견준 좌우 차이(dB) */ side: number; /** 6.5kHz 위에서 큰 순간의 크기(dB) */ ess: number; /** 0.05초마다의 최고값 */ pk: number[] }
const BL = Math.round(SR * 0.05), at = (s: readonly number[], q: number): number => (s.length ? s[Math.min(s.length - 1, Math.floor(s.length * q))]! : -120);
const blocks = (x: St): number[] => { const o: number[] = [], n = x[0].length; for (let i = 0; i + BL <= n; i += BL) { let m = 0; for (let j = i; j < i + BL; j++) { const a = Math.abs(x[0][j]!), b = Math.abs(x[1][j]!); if (a > m) m = a; if (b > m) m = b; } o.push(gdb(m)); } return o; };
const power = (x: Float32Array): number => { let e = 0; for (let i = 0; i < x.length; i++) e += x[i]! * x[i]!; return 10 * Math.log10(e / Math.max(1, x.length) + 1e-12); };
export function hear(x: St): Heard {
  const n = x[0].length, mid = new Float32Array(n), sd = new Float32Array(n); for (let i = 0; i < n; i++) { mid[i] = (x[0][i]! + x[1][i]!) / 2; sd[i] = (x[0][i]! - x[1][i]!) / 2; }
  /* 편집에서 비워 둔 곳(완전한 정적)은 잡음이 아니므로 뺀다 */ const pk = blocks(x).filter(v => v > -96), s = [...pk].sort((a, b) => a - b);
  const oct = OCT.map(f => { const y: St = [mid.slice(), sd.slice()], b = new Biquad(); b.b = biquad('bp', f, 1.41, 0); b.run(y); return 10 * Math.log10(10 ** (power(y[0]) / 10) + 10 ** (power(y[1]) / 10)); });
  const h: St = [x[0].slice(), x[1].slice()], hp = new Biquad(); hp.b = biquad('hp', 6500, 0.71, 0); hp.run(h); const e = blocks(h).sort((a, b) => a - b);
  return { oct, lo: at(s, 0.1), mid: at(s, 0.5), hi: at(s, 0.9), peak: s.length ? s[s.length - 1]! : -120, side: power(sd) - power(mid), ess: at(e, 0.95), pk };
}
/** 고르게 들리는 소리의 옥타브별 크기. 노래는 흔한 대중음악처럼 위로 갈수록 완만하게 낮아지는 곡선, 말소리는 사람 목소리의 평균에서 알아듣기 좋은 2~8kHz를 조금 올린 곡선 */
const SONG = [-2, 0, -2, -4, -6.5, -8.5, -11, -15, -22], VOICE = [-30, -5, -2, 0, -6.5, -9.5, -13, -16, -21];
/** 바라는 모양(옥타브마다 dB)에 가장 가까운 다섯 대역의 이득. 대역끼리 겹치는 만큼을 함께 푼다. */
export function fitEq(want: readonly number[], w: readonly number[], lim = 6): number[] {
  const use = [1, 2, 3, 4, 5], A = OCT.map(f => use.map(i => biqMag(biquad(EQ0[i]!.t, EQ0[i]!.f, EQ0[i]!.q, 6), f) / 6)), n = use.length, M = Array.from({ length: n }, (_, i) => Array.from({ length: n + 1 }, (_z, j) => OCT.reduce((s, _f, k) => s + w[k]! * A[k]![i]! * (j < n ? A[k]![j]! : want[k]!), i === j ? 0.12 : 0)));
  for (let i = 0; i < n; i++) { let p = i; for (let r = i + 1; r < n; r++) if (Math.abs(M[r]![i]!) > Math.abs(M[p]![i]!)) p = r; [M[i], M[p]] = [M[p]!, M[i]!]; for (let r = 0; r < n; r++) if (r !== i) { const f = M[r]![i]! / M[i]![i]!; for (let j = i; j <= n; j++) M[r]![j]! -= f * M[i]![j]!; } }
  return M.map((r, i) => Math.max(-lim, Math.min(lim, Math.round((r[n]! / r[i]!) * 2) / 2)));
}
/** 이퀄라이저의 다섯 대역에 이득을 더한다 */ export const withGains = (bands: readonly Band[], g: readonly number[]): Band[] => bands.map((b, i) => (i >= 1 && i <= 5 ? { ...b, g: Math.max(-15, Math.min(15, b.g + (g[i - 1] ?? 0))) } : b));
/** 저음·가운데·고음을 몇 dB씩 바꾸는 대역 이득 */ export const tilt = (low = 0, mid = 0, high = 0): number[] => [low, low * 0.25 + mid * 0.6, mid, mid * 0.35 + high * 0.6, high];
const sg = (v: number): string => `${v > 0 ? '+' : ''}${v}`; export type Kind = 'voice' | 'song'; export type First = { p: Record<string, any>; say: string };
/** 재지 않고도 들리는 효과는 null */ export const HEARS = new Set(['eq', 'comp', 'gate', 'limiter', 'width', 'deess', 'gain']);
export function firstAx(type: string, h: Heard, kind: Kind = 'song', given: Record<string, any> = {}): First | null {
  const own = (...k: string[]) => k.some(x => given[x] !== undefined); if (h.peak < -90 && HEARS.has(type)) return { p: {}, say: '이 자리에는 아직 들리는 소리가 없습니다' };
  switch (type) {
    case 'eq': { if (own('bands')) return null; const T = kind === 'voice' ? VOICE : SONG, top = Math.max(...h.oct), w: number[] = OCT.map((_f, i) => (h.oct[i]! < top - 48 ? 0 : i === 0 ? (kind === 'voice' ? 0 : 0.4) : i === 8 ? 0.3 : 1)), W = w.reduce((a, b) => a + b, 0) || 1, d = T.map((t, i) => t - h.oct[i]!), m = d.reduce((a, v, i) => a + v * w[i]!, 0) / W, g = fitEq(d.map(v => Math.max(-10, Math.min(10, v - m)) * 0.6), w), rum = kind === 'voice' && h.oct[0]! > top - 32, bands = withGains(EQ0, g).map((b, i) => (i === 0 && rum ? { ...b, f: 80, on: true } : b)); if (g.every(v => Math.abs(v) < 1) && !rum) return { p: { bands: EQ0 }, say: '이미 고르게 들리는 소리입니다. 점을 끌어 저음과 고음을 바꿔 보세요' }; const lo = g[0]!, mi = Math.round((g[1]! + g[2]!) * 1) / 2, hi = Math.round((g[3]! + g[4]!) * 1) / 2; return { p: { bands }, say: `소리를 재어 저음 ${sg(lo)} · 가운데 ${sg(mi)} · 고음 ${sg(hi)}dB로 시작합니다${rum ? '. 말소리가 없는 80Hz 아래의 웅웅거림도 덜었습니다' : ''}` }; }
    case 'comp': { if (own('thr', 'ratio')) return null; const thr = Math.max(-55, Math.min(-4, Math.round(h.hi - 10))), loud = h.pk.filter(v => v >= h.mid), cut = loud.reduce((a, v) => a - compGain(v, thr, 4, 6), 0) / Math.max(1, loud.length); return { p: { thr, knee: 6, makeup: Math.round(cut * 8) / 10 }, say: `큰 소리를 평균 ${cut.toFixed(1)}dB 눌러 작은 소리와 가깝게 했습니다` }; }
    case 'gate': { if (own('thr')) return null; if (h.hi - h.lo < 14) return { p: {}, say: '조용해지는 틈이 없는 소리라 닫힐 곳이 없습니다. 말 사이에 잡음이 들리는 녹음에 쓰세요' }; const thr = Math.round(Math.min(h.lo + 7, h.hi - 14)); return { p: { thr }, say: `조용할 때의 잡음(${Math.round(h.lo)}dB)보다 조금 위에서 닫히게 했습니다` }; }
    case 'limiter': { if (own('in', 'ceil')) return null; return h.peak < -1.2 ? { p: {}, say: `지금 가장 큰 소리가 ${h.peak.toFixed(1)}dB라 막을 곳이 없습니다. ‘들어오는 크기’를 올리면 찌그러지지 않고 커집니다` } : { p: {}, say: '가장 큰 순간이 넘치지 않게 막았습니다' }; }
    case 'width': { if (own('w', 'swap', 'mono')) return null; return h.side < -45 ? { p: { w: 1.5 }, say: '왼쪽과 오른쪽이 똑같은 녹음이라 폭을 넓혀도 그대로입니다. ‘코러스’나 ‘리버브’를 쓰면 넓게 들립니다' } : { p: { w: 1.5 }, say: '' }; }
    case 'deess': { if (own('thr')) return null; return h.ess < -58 ? { p: {}, say: '치찰음이 거의 없는 소리라 그대로 들립니다' } : { p: { thr: Math.max(-58, Math.round(h.ess - 9)) }, say: '‘스’, ‘츠’ 소리가 커질 때만 누르게 했습니다' }; }
    case 'gain': return own('db') ? null : { p: {}, say: '0dB에서 시작합니다. 올리거나 내려 크기를 정하세요' };
    default: return null;
  }
}
