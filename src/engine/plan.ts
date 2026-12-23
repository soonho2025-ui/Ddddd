/** 프레임 계획과 비트레이트 계산 */
import { type Rate, type Tick, frameStart, toMicros } from '../core/time.ts';
/** [from, to)에 들어가는 출력 프레임 수 */
export function frameCount(from: Tick, to: Tick, r: Rate): number { const d = to - from; let n = Math.max(1, Math.floor((d / (frameStart(1000, r) / 1000)))); while (frameStart(n, r) < d) n++; while (n > 1 && frameStart(n - 1, r) >= d) n--; return n; }
/** 출력 프레임 번호와 시각의 계획표 */
export const planFrames = (from: Tick, to: Tick, r: Rate): { n: number; at: (i: number) => Tick; us: (i: number) => number } => ({ n: frameCount(from, to, r), at: i => from + frameStart(i, r), us: i => toMicros(frameStart(i, r)) });
/** 임의의 1초 구간에 담긴 최대 비트 수 */
export function peakRate(pk: readonly { t: number; n: number }[], win = 1): number { let b = 0, s = 0, m = 0; for (let a = 0; a < pk.length; a++) { s += pk[a]!.n; while (pk[a]!.t - pk[b]!.t >= win - 1e-9) s -= pk[b++]!.n; m = Math.max(m, s); } return (m * 8) / win; }
export const avgRate = (bytes: number, seconds: number): number => (bytes * 8) / seconds;
