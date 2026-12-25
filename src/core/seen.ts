/** 시킨 일이 지금 보는 곳이 아닌 데서 이루어졌으면 재생 위치를 그리로 옮긴다. 바뀐 곳이 보여야 시킨 대로 되었는지 안다. */
import { type Clip, type Seq, endOf, seqEnd } from './model.ts'; import { outsAt, srcAt, srcRange } from './speed.ts'; import { type Tick, sec } from './time.ts';
const bare = (v: any): any => (Array.isArray(v) ? v.map(bare) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).filter(([k, x]) => k !== 'id' && x !== undefined).map(([k, x]) => [k, bare(x)])) : v);
const eq = (a: unknown, b: unknown): boolean => a === b || JSON.stringify(bare(a ?? null)) === JSON.stringify(bare(b ?? null));
const LOOK = ['kind', 'on', 'fx', 'masks', 'tf', 'gen', 'matte', 'color', 'blend', 'seq'] as const, look = (a: Clip, b: Clip): boolean => LOOK.every(k => eq(a[k], b[k]));
type Span = [Tick, Tick]; const pics = (q: Seq): Clip[] => q.tracks.filter(t => t.kind === 'video').flatMap(t => t.clips);
/** 두 클립이 함께 쓰는 원본의 길이 */ const shared = (a: Clip, b: Clip): Tick => { if (!a.asset || a.asset !== b.asset) return 0; const [p, q] = srcRange(a.map), [r, s] = srcRange(b.map); return Math.max(0, Math.min(q, s) - Math.max(p, r)); };
/** 나뉘거나 새로 놓인 클립이 전에 무엇이었나: 번호가 같은 것, 아니면 같은 원본의 같은 대목이던 것(모습이 같은 것부터) */
const origin = (c: Clip, old: readonly Clip[]): Clip | undefined => old.find(o => o.id === c.id) ?? (c.asset ? old.filter(o => shared(c, o) > 0).sort((a, b) => Number(look(c, b)) - Number(look(c, a)) || shared(c, b) - shared(c, a))[0] : old.find(o => o.kind === c.kind && look(c, o)));
/** 화면이 달라진 구간들(고친 뒤의 시각). 자리만 옮겨 간 클립은 치지 않는다 */
export function changed(was: Seq, now: Seq): Span[] {
  const old = pics(was), ref = new Set(old), cur = pics(now), o: Span[] = []; for (const c of cur) {
    if (ref.has(c)) continue; const p = origin(c, old); if (!p || !look(c, p)) { o.push([c.start, endOf(c)]); continue; }
    if (!eq(c.tin, p.tin) && c.tin?.type !== 'cut') { const d = Math.max(c.tin?.dur ?? 0, p.tin?.dur ?? 0); o.push([c.start - d / 2, c.start + d]); } if (!eq(c.tout, p.tout)) { const d = Math.max(c.tout?.dur ?? 0, p.tout?.dur ?? 0); o.push([endOf(c) - d, endOf(c)]); }
    /* 빠르기: 같은 원본 자리를 전과 다르게 지나는 토막 */ if (!eq(c.map, p.map)) { let u = 0; for (const s of c.map) { const m = s.s + ((s.v0 + s.v1) / 2) * s.d * 0.5; let v = 0, w = 0, t = NaN; for (const z of p.map) { const e = z.s + ((z.v0 + z.v1) / 2) * z.d; if (m >= Math.min(z.s, e) - 1 && m <= Math.max(z.s, e) + 1) { t = Math.abs(m - (z.s + e) / 2); v = z.v0; w = z.v1; break; } } if (!Number.isNaN(t) && (Math.abs(v - s.v0) > 1e-6 || Math.abs(w - s.v1) > 1e-6)) o.push([c.start + u, c.start + u + s.d]); u += s.d; } }
  }
  /* 글자나 겹친 화면이 사라진 자리. 바탕의 춤까지 달라졌으면(잘라 냈으면) 자리를 알 수 없다 */ const prog = (q: Seq): unknown => q.tracks.filter(t => t.kind === 'video' && t.role === 'program').map(t => t.clips.map(c => [c.start, c.map])); if (eq(prog(was), prog(now))) for (const p of old) if (!cur.some(c => c.id === p.id) && !cur.some(c => origin(c, [p]))) o.push([p.start, endOf(p)]);
  const E = seqEnd(now); return o.map(([a, b]) => [Math.max(0, Math.round(a)), Math.min(E, Math.round(b))] as Span).filter(([a, b]) => b > a);
}
/** 고치기 전에 보던 장면이 지금 어디에 있나. 없으면 그 자리(작품이 짧아졌으면 끝 가까이) */
export function follow(was: Seq, now: Seq, T: Tick): Tick {
  const at = (q: Seq): Clip[] => q.tracks.filter(t => t.kind === 'video' && t.role === 'program').flatMap(t => t.clips), c = at(was).find(k => T >= k.start && T < endOf(k)), E = Math.max(0, seqEnd(now) - 1), stay = Math.min(T, E); if (!c?.asset) return stay; const s = srcAt(c.map, T - c.start).t, l = at(now).filter(k => k.asset === c.asset).flatMap(k => outsAt(k.map, s).map(u => k.start + u).filter(t => t >= k.start && t < endOf(k)));
  return l.length ? Math.min(E, l.reduce((a, b) => (Math.abs(b - T) < Math.abs(a - T) ? b : a))) : stay;
}
/** 고친 뒤의 재생 위치 */
export function lookTo(was: Seq, now: Seq, T: Tick): Tick {
  const E = seqEnd(now); if (was === now || E <= 0) return T; const R = changed(was, now), has = (t: Tick): boolean => t < E && R.some(([a, b]) => t >= a && t < b); if (has(T)) return T; const t = follow(was, now, T); if (!R.length || has(t)) return t;
  const far = ([a, b]: Span): number => (t < a ? a - t : t - b + 1), [a, b] = R.reduce((p, r) => (far(r) < far(p) ? r : p)); return a + Math.min(sec(0.6), Math.floor((b - a) / 2));
}
