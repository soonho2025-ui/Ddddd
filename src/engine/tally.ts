/** 카운트 소리: 재생하는 동안 박마다 한 번씩 세어 준다. 듣기만 하는 소리라 내보내는 영상과 소리 크기를 재는 눈금에는 들어가지 않는다. */
import type { Grid } from '../core/model.ts'; import { countAt } from '../core/tempo.ts'; import { SR, TICKS_PER_SAMPLE as TS } from '../core/time.ts'; import { sfx } from '../audio/synth.ts'; import type { St } from '../audio/fx.ts';
/** 박 하나: 재생하는 빠르기로 센 표본 번호와, 첫 박인지 */ export type Count = readonly [n: number, one: boolean];
export const counts = (g: Grid | null, per: number, v: number): Count[] => (g ? g.beats.map(t => [Math.round(t / TS / v), countAt(g, t + 1, per).count === 1] as const) : []);
/** 세는 소리가 나는 동안 그 크기만큼 음악을 눌러 둔다. 그래서 둘을 더해도 넘치지 않는다. 2ms 먼저 줄이고, 10ms 동안 두었다가, 70ms에 걸쳐 되돌린다 */ const PRE = 96, HOLD = 480, BACK = 3360;
const dip = (t: number): number => (t < -PRE ? 0 : t < 0 ? (t + PRE) / PRE : t < HOLD ? 1 : t < HOLD + BACK ? 1 - (t - HOLD) / BACK : 0);
type Loop = readonly [number, number] | null;
export class Tally {
  private l: readonly Count[]; private w: readonly [Float32Array, Float32Array]; private long: number; private near: number; private loud: number;
  /** v: 재생하는 빠르기, loud: 세는 소리의 크기(0~1) */ constructor(l: readonly Count[], v = 1, loud = 0.5) { this.l = l; this.loud = loud; this.w = [sfx('click')[0], sfx('clickhi')[0]]; this.long = Math.max(HOLD + BACK, this.w[0].length, this.w[1].length); this.near = Math.round((SR * 0.05) / v); }
  /** 자리 n부터 처음 나오는 박의 차례 */ private first(n: number): number { let a = 0, b = this.l.length; while (a < b) { const m = (a + b) >> 1; if (this.l[m]![0] < n) a = m + 1; else b = m; } return a; }
  /** 번호 [a, b) 안에서 세기 시작하는 곳들. org는 틀기 시작한 번호다.
      되풀이하는 구간의 끝은 그림 한 장 단위로 잘려 박과 몇 ms 어긋날 수 있다. 앞끝에 박이 하나 걸리면 바퀴마다 꼭 한 번만 센다: 앞끝 바로 앞으로 밀려난 박은 앞끝에서 세고, 뒤끝에 다시 걸린 같은 박은 세지 않는다. */
  starts(a: number, b: number, org: number, L: Loop): [n: number, one: boolean][] {
    const o: [number, boolean][] = [], D = L ? L[1] - L[0] : 0, near = L ? Math.min(this.near, D >> 3) : 0, i0 = L ? this.first(L[0]) : 0, on = L ? this.l[i0] : undefined, head = on && on[0] < L![0] + near ? on : null, was = L && !head ? this.l[i0 - 1] : undefined, late = was && was[0] >= L![0] - near ? was : null;
    for (let x = Math.max(a, org); x < b; ) {
      const f = L && x >= L[1] ? L[0] + ((x - L[0]) % D) : x, m = Math.min(b - x, L ? L[1] - f : Infinity); if (late && f <= L![0] && L![0] < f + m && (x > f || org > late[0])) o.push([x + L![0] - f, late[1]]);
      for (let i = this.first(f); i < this.l.length && this.l[i]![0] < f + m; i++) { const [n, one] = this.l[i]!; if ((head || late) && n >= L![1] - near) break; o.push([x + n - f, one]); } x += m;
    }
    return o;
  }
  /** 번호 n부터인 덩어리에 얹는다. 앞 덩어리에서 시작한 소리의 꼬리도 이어서 얹으므로 어디서 끊어 불러도 같다 */
  mix(d: St, n: number, org: number, L: Loop): void {
    const N = d[0].length; for (const [at, one] of this.starts(n - this.long, n + N + PRE, org, L)) { const w = this.w[one ? 1 : 0]; for (let j = Math.max(0, at - PRE - n); j < N && n + j - at < this.long; j++) { const t = n + j - at, g = 1 - this.loud * dip(t), y = t >= 0 && t < w.length ? w[t]! * this.loud : 0; d[0][j] = d[0][j]! * g + y; d[1][j] = d[1][j]! * g + y; } }
  }
}
