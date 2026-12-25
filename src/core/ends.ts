/** 춤추지 않는 앞뒤와 늘어지는 대목을 어디서 자를지, 컷이 바뀌는 때를 어디로 옮길지 정한다(N21). 화면은 보지 않는다. */
import { type Grid, type Id, type Project, type Seq, endOf } from './model.ts'; import { type Tick, TPS } from './time.ts'; import { beatOf, timeOf } from './tempo.ts'; import { EditError, roll } from './ops.ts';
const s = (x: number): Tick => Math.round(x * TPS), has = (g: Grid | null): g is Grid => !!g && g.beats.length > 1;
/** l 가운데 want에 가장 가까운 것. lo와 hi 사이에서만 찾는다 */ const near = (l: readonly Tick[], want: Tick, lo: Tick, hi: Tick): Tick | undefined => { let b: Tick | undefined; for (const t of l) if (t >= lo && t <= hi && (b === undefined || Math.abs(t - want) < Math.abs(b - want))) b = t; return b; };
const downs = (g: Grid): Tick[] => g.bars.map(i => g.beats[i]).filter((t): t is Tick => t !== undefined);
/** 한 마디의 박 수 */ export const barOf = (g: Grid): number => { const d = g.bars.slice(1).map((b, i) => b - g.bars[i]!).filter(x => x > 0).sort((a, b) => a - b); return d[d.length >> 1] ?? 4; };
/** 춤이 a에서 시작해 b에서 끝나는 작품(길이 E)에서 남길 구간. 앞은 춤이 시작하기 바로 전 마디의 첫 박(없으면 반 초 앞), 뒤는 마지막 자세를 1초쯤 보여 준 박까지. 잘라 낼 것이 0.4초가 안 되면 그대로 둔다. pad는 앞뒤에 두는 여유의 배수 */
export function idleEnds(E: Tick, a: Tick, b: Tick, g: Grid | null, pad = 1): [Tick, Tick] {
  let A = a - s(0.5 * pad), B = b + s(pad); if (has(g)) { const bar = pad >= 1 ? downs(g).filter(t => t >= a - s(2.2 * pad) && t <= a - s(0.3)).at(-1) : undefined; A = bar ?? near(g.beats, A, a - s(1.2 * pad), a - s(0.15)) ?? A; B = near(g.beats, B, b + s(0.7 * pad), b + s(1.4 * pad)) ?? B; }
  return [A < s(0.4) ? 0 : A, E - B < s(0.4) ? E : B];
}
/** 대목 [a, b)를 k배쯤으로 줄일 때 덜어 낼 자리. 박자표가 있으면 온 마디만큼 덜어 앞뒤의 박자가 이어진다(두 마디가 안 되는 대목은 박 단위로). side는 덜어 낼 쪽, edge면 그쪽이 작품의 처음이나 끝이라 이음매가 없다. 너무 짧아 덜어 낼 것이 없으면 null */
export function shorten(a: Tick, b: Tick, k: number, g: Grid | null, side: 'head' | 'mid' | 'tail', edge = false): { a: Tick; b: Tick } | null {
  const D = b - a, x = D * (1 - k); if (D < s(1) || x < s(0.2)) return null; if (!has(g)) { const p = side === 'head' ? a : side === 'tail' ? b - x : a + (D - x) / 2; return { a: Math.round(p), b: Math.round(p + x) }; }
  const i = beatOf(g, a), j = beatOf(g, b), n = j - i, per = barOf(g); let m = n < per * 2 ? Math.max(1, Math.round(n * (1 - k))) : Math.min(Math.floor((n - per + 0.01) / per) * per, Math.max(per, Math.round((n * (1 - k)) / per) * per)); if (n - m < 0.9) return null; const bars = g.bars.length ? g.bars : g.beats.map((_, q) => q).filter(q => q % per === 0), down = (v: number, lo: number, hi: number): number => bars.filter(q => q >= lo && q <= hi).sort((p, q) => Math.abs(p - v) - Math.abs(q - v))[0] ?? Math.round(v);
  if (side !== 'mid' && edge) { const v = side === 'head' ? i + m : j - m, c = timeOf(g, n < per * 2 ? Math.round(v) : down(v, i + 1, j - 1)); return side === 'head' ? { a, b: c } : { a: c, b }; }
  const p = side === 'head' ? i : side === 'tail' ? j - m : n < per * 2 ? Math.round(i + (n - m) / 2) : down(i + (n - m) / 2, i, j - m); return { a: p === i ? a : timeOf(g, p), b: Math.abs(p + m - j) < 1e-6 ? b : timeOf(g, p + m) };
}
/** 컷이 바뀌는 자리들을 옮긴다. to는 새 자리. 작품의 길이와 춤의 흐름은 그대로다. 찍힌 것이 모자라거나 옆 컷이 least보다 짧아져서 말한 만큼 옮기지 못한 것은 stuck으로 센다 */
export function shiftCuts(p: Project | null, q0: Seq, trackId: Id, to: (t: Tick) => Tick, least: Tick, inn: (t: Tick) => boolean = () => true): { q: Seq; n: number; stuck: number } {
  const of = (q: Seq) => q.tracks.find(t => t.id === trackId)!.clips, l = of(q0), J = l.slice(1).flatMap((c, i) => { const L = l[i]!; return endOf(L) === c.start && inn(c.start) ? [{ id: L.id, d: to(c.start) - c.start }] : []; }); let q = q0, n = 0, stuck = 0;
  /* 앞당길 때는 앞에서부터, 늦출 때는 뒤에서부터 옮겨야 옆 컷이 자리를 내준 뒤다 */ for (const x of [...J.filter(z => z.d < 0), ...J.filter(z => z.d > 0).reverse()]) { const m = of(q), i = m.findIndex(c => c.id === x.id), A = m[i]!, B = m[i + 1]!, end = endOf(A), room = x.d < 0 ? -(end - A.start - least) : endOf(B) - B.start - least, d = x.d < 0 ? Math.max(x.d, Math.min(0, room)) : Math.min(x.d, Math.max(0, room)); try { const r = d ? roll(p, q, x.id, d) : q, got = endOf(of(r)[i]!) - end; if (got) { q = r; n++; } if (Math.abs(got - x.d) > 1) stuck++; } catch (e) { if (!(e instanceof EditError)) throw e; stuck++; } }
  return { q, n, stuck };
}
