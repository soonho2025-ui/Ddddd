/** 두 파일에 같은 소리가 담겼는지, 담겼으면 시각이 어떻게 맞물리는지 듣는다. 카메라 맞추기, 싱크 맞추기, 원곡 바꾸기, 컷 잇기, 따라 추기가 함께 쓴다. */
import { S } from './studio.ts'; import { type Id, assetOf } from '../core/model.ts'; import { SR, TICKS_PER_SAMPLE as TS, TPS, type Tick } from '../core/time.ts';
export interface Heard { /** b의 0초가 a의 어느 때인지: a의 시각 = at + b의 시각 · ratio */ at: Tick; ratio: number; /** 같은 소리라는 확신 0–1 */ sure: number; /** 다른 자리보다 앞선 정도 0–1. 똑같이 되풀이되는 음악이면 0에 가깝다 */ lead: number }
/** 파일의 from부터 dur만큼을 한 줄로 합친 소리(길어도 15분) */
export async function mono(id: Id, from: Tick, dur: Tick): Promise<Float32Array> { const n = Math.min(Math.max(0, Math.round(dur / TS)), SR * 900), x = await S.player.pcm(id, Math.round(from / TS), n), o = new Float32Array(n); for (let i = 0; i < n; i++) o[i] = (x[0][i]! + x[1][i]!) / 2; return o; }
/** a와 b는 그 구간만 듣는다(파일 밖이면 안으로 자른다). near는 b의 0초가 a의 이쯤이리라 보는 때로, 엇비슷한 자리가 여럿이면 그 가까이를 고른다. reach를 주면 거기에서 이만큼 안만 찾는다. 소리가 없거나 너무 조용하면 null */
export async function hear(a: Id, b: Id, o: { a?: [Tick, Tick]; b?: [Tick, Tick]; near?: Tick; reach?: Tick } = {}): Promise<Heard | null> {
  const p = S.doc.peek(), A = assetOf(p, a), B = assetOf(p, b); if (!A || !B || [A, B].some(z => !z.audio && z.kind !== 'audio')) return null; const cut = (r: [Tick, Tick] | undefined, d: Tick): [Tick, Tick] => { const s = Math.round(Math.max(0, r?.[0] ?? 0) / TS) * TS; return [s, Math.max(s, Math.min(d, r?.[1] ?? d))]; }, [a0, a1] = cut(o.a, A.dur), [b0, b1] = cut(o.b, B.dur); if (a1 - a0 < TPS / 2 || b1 - b0 < TPS / 2) return null;
  const x = await mono(a, a0, a1 - a0), y = await mono(b, b0, b1 - b0), low = (z: Float32Array): boolean => { let e = 0; for (let i = 0; i < z.length; i += 5) e += z[i]! * z[i]!; return e / (z.length / 5) < 1e-7; }; if (low(x) || low(y)) return null;
  const r = await S.lab.run<number[]>('sync', { a: x, b: y, ...(o.near !== undefined ? { at: (o.near + b0 - a0) / TS } : {}), ...(o.reach !== undefined ? { reach: o.reach / TS } : {}) }, [x.buffer, y.buffer]), ratio = Math.abs(r[1]! - 1) < 0.002 ? r[1]! : 1; return { at: Math.round(a0 + r[0]! * TS - b0 * ratio), ratio, sure: r[2]!, lead: r[8]! };
}
