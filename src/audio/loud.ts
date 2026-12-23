/** 흘러가는 소리의 음량(ITU-R BS.1770)을 잰다. 화면 계기와 내보내기 측정이 함께 쓴다. */
import { SR } from '../core/time.ts'; import type { St } from './fx.ts';
const A = [1.53512485958697, -2.69169618940638, 1.19839281085285, -1.69065929318241, 0.73248077421585] as const, B = [1, -2, 1, -1.99004745483398, 0.99007225036621] as const;
const L = (p: number) => (p > 0 ? -0.691 + 10 * Math.log10(p) : -120); const HOP = SR / 10;
export class Loud {
  private z = new Float64Array(8); private e = 0; private n = 0; readonly bins: number[] = []; peak = 0;
  push(x: St): void { const z = this.z, m = x[0].length; for (let i = 0; i < m; i++) { for (let c = 0; c < 2; c++) { const v = x[c as 0 | 1][i]!, o = c * 4; const a = v < 0 ? -v : v; if (a > this.peak) this.peak = a; const y = A[0] * v + z[o]!; z[o] = A[1] * v - A[3] * y + z[o + 1]!; z[o + 1] = A[2] * v - A[4] * y; const w = B[0] * y + z[o + 2]!; z[o + 2] = B[1] * y - B[3] * w + z[o + 3]!; z[o + 3] = B[2] * y - B[4] * w; this.e += w * w; } if (++this.n === HOP) { this.bins.push(this.e / HOP); this.e = 0; this.n = 0; } } }
  private win(k: number): number[] { const o: number[] = []; let s = 0; for (let i = 0; i < this.bins.length; i++) { s += this.bins[i]!; if (i >= k) s -= this.bins[i - k]!; if (i >= k - 1) o.push(s / k); } return o; }
  /** 전체 음량. 0.4초보다 짧으면 있는 만큼만 쓴다. */
  get lufs(): number { let w = this.win(4); if (!w.length && this.bins.length) w = [this.bins.reduce((a, b) => a + b, 0) / this.bins.length]; const mean = (v: number[]) => v.reduce((a, b) => a + b, 0) / v.length; const a = w.filter(p => L(p) > -70); if (!a.length) return -120; const g = L(mean(a)) - 10, b = a.filter(p => L(p) > g); return b.length ? L(mean(b)) : -120; }
  get momentary(): number { const n = this.bins.length; return n ? L(this.bins.slice(-4).reduce((a, b) => a + b, 0) / Math.min(4, n)) : -120; }
  get short(): number { const n = this.bins.length; return n ? L(this.bins.slice(-30).reduce((a, b) => a + b, 0) / Math.min(30, n)) : -120; }
}
