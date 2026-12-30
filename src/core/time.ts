/**
 * 정수 시간축. 1초 = 254,016,000,000 눈금.
 * 44.1/48/96 kHz 표본, 1 µs, 24·25·30·50·60·120·240 fps와 1000/1001 계열 프레임 길이가 모두 정수로 떨어진다.
 * JS 안전 정수(2^53-1) 안에서 약 9.85시간까지 정확하다.
 */
export type Tick = number;
export interface Rate { readonly num: number; readonly den: number }

export const TPS = 254_016_000_000;
export const SR = 48_000;
export const TICKS_PER_SAMPLE = TPS / SR; // 5,292,000
export const MAX_TICK = Number.MAX_SAFE_INTEGER;

const gcd = (a: number, b: number): number => { while (b) [a, b] = [b, a % b]; return a; };

export function rate(num: number, den = 1): Rate {
  if (!(num > 0) || !(den > 0)) throw new RangeError('프레임 속도는 0보다 커야 합니다');
  const g = gcd(num, den);
  return { num: num / g, den: den / g };
}
export const RATES = {
  '23.976': rate(24000, 1001), '24': rate(24), '25': rate(25), '29.97': rate(30000, 1001), '30': rate(30),
  '50': rate(50), '59.94': rate(60000, 1001), '60': rate(60), '119.88': rate(120000, 1001), '120': rate(120), '240': rate(240),
} as const;
export const fps = (r: Rate): number => r.num / r.den;
export const sameRate = (a: Rate, b: Rate): boolean => a.num * b.den === b.num * a.den;

/** 측정한 fps를 표준 분수 값으로 되돌린다(허용 오차 0.02%). 표준과 다르면 1/1000 단위 분수로 둔다. */
export function snapRate(f: number): Rate {
  for (const r of Object.values(RATES)) if (Math.abs(fps(r) - f) / f < 2e-4) return r;
  for (const n of [10, 12, 15, 48, 72, 90, 100, 144, 180, 200, 480, 960]) if (Math.abs(n - f) / f < 2e-4) return rate(n);
  return rate(Math.max(1, Math.round(f * 1000)), 1000);
}

/** 장 간격이 들쭉날쭉한 영상의 시각표(눈금)가 원래 몇 장짜리 시계에서 나왔는지. 장이 군데군데 빠진 영상은 평균을 내면 엉뚱한 값(30장에서 여섯째마다 빠지면 25)이 나오고, 그 간격으로 펴면 움직임이 덜컥거린다. 그래서 간격마다 '한 장의 몇 배인가'가 정수에 가까운 가장 성긴 표준을 고르고, 맞는 것이 없으면 가운데 간격으로 정한다. */
export function clockRate(pts: ArrayLike<number>): Rate {
  const d: number[] = []; for (let i = 1; i < pts.length; i++) { const x = (pts[i]! - pts[i - 1]!) / TPS; if (x > 1e-4 && x < 1) d.push(x); } if (!d.length) return rate(30); const near = (f: number, l: readonly Rate[]): Rate => l.reduce((a, b) => (Math.abs(fps(b) - f) < Math.abs(fps(a) - f) ? b : a)), twin: Record<number, Rate[]> = { 24: [rate(24), rate(24000, 1001)], 25: [rate(25)], 30: [rate(30), rate(30000, 1001)], 50: [rate(50)], 60: [rate(60), rate(60000, 1001)] };
  for (const f of [24, 25, 30, 50, 60]) { let ok = 0, sum = 0, n = 0; for (const x of d) { const m = Math.round(x * f); if (m < 1 || Math.abs(x * f - m) > 0.1 + 0.02 * m) continue; ok++; sum += x; n += m; } if (ok >= d.length * 0.9 && Math.abs(n / sum / f - 1) < 0.015) return near(n / sum, twin[f]!); }
  d.sort((a, b) => a - b); return near(1 / d[d.length >> 1]!, Object.values(twin).flat());
}

/** 한 프레임 길이(눈금). 정수가 아닐 수 있는 비표준 속도까지 frameStart가 처리한다. */
export const frameLen = (r: Rate): number => (TPS * r.den) / r.num;

/** n번째 프레임의 시작 눈금. 비표준 속도는 가까운 정수로 올림해 프레임 번호 역산과 항상 맞는다. */
export function frameStart(n: number, r: Rate): Tick {
  const len = frameLen(r);
  if (Number.isInteger(len)) return n * len;
  // n·TPS·den / num 을 BigInt로 정확히 계산하고 올림한다.
  const a = BigInt(n) * BigInt(TPS) * BigInt(r.den), b = BigInt(r.num);
  const q = a / b;
  return Number(q * b === a || a < 0n ? q : q + 1n);
}

/** 시각 t가 속한 프레임 번호. 경계는 뒤 프레임에 속하며 반올림 때문에 한 장 이르게 나오지 않는다. */
export function frameAt(t: Tick, r: Rate): number {
  const len = frameLen(r);
  let n = Math.floor(t / len);
  if (frameStart(n, r) > t) n--;
  else if (frameStart(n + 1, r) <= t) n++;
  return n;
}
/** 가장 가까운 프레임 경계(동률이면 뒤쪽). */
export function snapFrame(t: Tick, r: Rate): Tick {
  const n = frameAt(t, r), a = frameStart(n, r), b = frameStart(n + 1, r);
  return t - a < b - t ? a : b;
}
export const floorFrame = (t: Tick, r: Rate): Tick => frameStart(frameAt(t, r), r);
export function ceilFrame(t: Tick, r: Rate): Tick { const n = frameAt(t, r), a = frameStart(n, r); return a === t ? a : frameStart(n + 1, r); }

/** a·b/c 를 정확히 계산해 반올림(0.5는 +∞ 쪽)한다. 안전 정수를 넘는 중간 곱도 정확하다. */
export function mulDiv(a: number, b: number, c: number): number {
  const p = a * b;
  if (Number.isSafeInteger(p) && Number.isSafeInteger(c) && Number.isInteger(a) && Number.isInteger(b)) {
    const q = Math.floor(p / c); const r = p - q * c;
    return 2 * r >= c ? q + 1 : q;
  }
  const P = BigInt(Math.round(a)) * BigInt(Math.round(b)), C = BigInt(Math.round(c));
  let q = P / C, r = P - q * C;
  if (r < 0n) { q -= 1n; r += C; }
  return Number(2n * r >= C ? q + 1n : q);
}

export const sec = (s: number): Tick => Math.round(s * TPS);
export const toSec = (t: Tick): number => t / TPS;
export const ms = (v: number): Tick => Math.round(v * (TPS / 1000));
export const toMs = (t: Tick): number => t / (TPS / 1000);
export const micros = (us: number): Tick => us * (TPS / 1e6);
export const toMicros = (t: Tick): number => Math.round(t / (TPS / 1e6));
/** 48 kHz 표본 번호. */
export const toSample = (t: Tick, sr = SR): number => (sr === SR ? Math.round(t / TICKS_PER_SAMPLE) : mulDiv(t, sr, TPS));
export const fromSample = (n: number, sr = SR): Tick => (TPS % sr === 0 ? n * (TPS / sr) : mulDiv(n, TPS, sr));
/** 컨테이너 시각(정수 단위 / 초당 단위 수) → 눈금. */
export const fromTimescale = (v: number, scale: number): Tick => mulDiv(v, TPS, scale);

/** SMPTE 타임코드. dropFrame은 29.97/59.94에서만 쓴다. */
export function timecode(t: Tick, r: Rate, drop = false): string {
  const neg = t < 0; let f = frameAt(Math.abs(t), r); const base = Math.round(fps(r));
  if (drop && (base === 30 || base === 60) && r.den === 1001) {
    const d = base === 30 ? 2 : 4, per10 = base * 600 - 9 * d, per1 = base * 60 - d;
    const tens = Math.floor(f / per10), rest = f % per10;
    f += 9 * d * tens + (rest > d ? d * Math.floor((rest - d) / per1) : 0);
  } else drop = false;
  const p = (n: number, w = 2) => String(n).padStart(w, '0');
  return `${neg ? '-' : ''}${p(Math.floor(f / (base * 3600)))}:${p(Math.floor(f / (base * 60)) % 60)}:${p(Math.floor(f / base) % 60)}${drop ? ';' : ':'}${p(f % base, base > 99 ? 3 : 2)}`;
}
export function parseTimecode(s: string, r: Rate): Tick {
  const m = /^(-?)(\d+):(\d{1,2}):(\d{1,2})([:;.])(\d{1,3})$/.exec(s.trim());
  if (!m) throw new Error(`타임코드 형식이 아닙니다: ${s}`);
  const base = Math.round(fps(r)), [h, mi, se, f] = [+m[2]!, +m[3]!, +m[4]!, +m[6]!];
  if (mi > 59 || se > 59 || f >= base) throw new Error(`타임코드 범위를 벗어났습니다: ${s}`);
  let n = (h * 3600 + mi * 60 + se) * base + f;
  if (m[5] === ';') { const d = base === 60 ? 4 : 2, total = h * 60 + mi; n -= d * (total - Math.floor(total / 10)); }
  return (m[1] ? -1 : 1) * frameStart(n, r);
}
/** 시작 타임코드가 적힌 파일들이 가장 이른 것보다 얼마나 늦게 시작하는지. 하루의 시각을 그대로 눈금으로 바꾸면 9.85시간 뒤부터 정수가 넘쳐 이웃한 장을 고를 수 있으므로, 모두에게서 같은 시(時)를 먼저 뺀다. 12시간 넘게 벌어진 것은 자정을 넘겨 찍은 것으로 본다. */
export function tcOffsets(l: readonly { tc: string; rate: Rate }[]): Tick[] {
  const h = l.map(x => parseInt(x.tc, 10)), hi = Math.max(...h), day = h.map(v => (hi - v > 12 ? v + 24 : v)), lo = Math.min(...day);
  const t = l.map((x, i) => parseTimecode(x.tc.trim().replace(/^\d+/, String(day[i]! - lo)), x.rate)), t0 = Math.min(...t); return t.map(v => v - t0);
}
/** 화면용 시각 0:00.00 */
export function clock(t: Tick, digits = 2): string {
  const neg = t < 0, k = 10 ** digits; const u = Math.round((Math.abs(t) / TPS) * k);
  const s = Math.floor(u / k), m = Math.floor(s / 60);
  return `${neg ? '-' : ''}${m}:${String(s % 60).padStart(2, '0')}${digits ? '.' + String(u % k).padStart(digits, '0') : ''}`;
}
export function parseClock(s: string): Tick {
  const parts = s.trim().split(':').map(Number);
  if (!parts.length || parts.some(n => !Number.isFinite(n))) throw new Error('시간을 읽지 못했습니다');
  return sec(parts.reduce((a, b) => a * 60 + b, 0));
}
