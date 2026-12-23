/** 재생·되돌리기·지우기처럼 말로 시킬 때 필요한 기본 동작과, 시킨 구간만 골라내기 */
import { S } from '../studio.ts'; import { type Clip, durOf, endOf, findClip, marker } from '../../core/model.ts'; import { type Tick, sec } from '../../core/time.ts'; import * as O from '../../core/ops.ts'; import { act, grid, need, now, prog, snap, total, video } from './base.ts'; import { recipeOf } from '../../tech/recipes.ts'; import type { Range } from '../../director/say.ts'; import { beatOf, timeOf } from '../../core/tempo.ts';
act('play.go', '재생', ({ from }) => { if (from !== undefined) S.seek(sec(from)); if (!S.playing.peek()) S.toggle(); return true; });
act('play.stop', '멈춤', () => { if (S.playing.peek()) S.toggle(); return true; });
act('play.to', '그 자리로 가기', async ({ at, s, sec: name }) => { if (name) { const r = await within({ sec: name }); S.seek(r[0]!.a); } else S.seek(at === 'end' ? Math.max(0, total() - 1) : at === 'start' ? 0 : sec(s ?? 0)); return true; });
act('hist.undo', '되돌리기', () => { if (!S.canUndo.peek()) return need('되돌릴 일이 없습니다'); S.undo(); return true; });
act('hist.redo', '다시 하기', () => { if (!S.canRedo.peek()) return need('다시 할 일이 없습니다'); S.redo(); return true; });
act('hist.save', '판으로 남기기', ({ name }) => { const n = name ?? `${S.hist.versions.length + 1}번째 판`; S.hist.tag(n); void S.save(); S.say(`‘${n}’으로 남겼습니다. 검토에서 언제든 돌아갈 수 있습니다`, 'ok'); return true; });
act('edit.del', '고른 클립 지우기', () => { const s = S.sel.peek(), ids = s.length ? s : [video().id]; return S.edit('지우기', x => O.remove(x, ids, ids.some(i => findClip(x, i)?.track.role === 'program'))); });
act('edit.dup', '클립 복제', () => { const c = S.target()?.clip ?? video(); return S.edit('복제', x => O.duplicate(x, c.id).seq); });
/** 시각 a–b를 모든 줄에서 걷어 내고 당긴다. 음악은 이어지도록 그대로 두고 메인과 그 위의 것만 당긴다. */
const lift = (l: { a: Tick; b: Tick }[]): boolean => S.edit('구간 지우기', x => { const id = x.tracks.find(t => t.role === 'program')!.id; for (const r of [...l].sort((m, n) => n.a - m.a)) x = O.cutOut(x, id, r.a, r.b); return x; });
act('edit.range', '구간 지우고 당기기', async ({ at }) => lift(await within(at ?? { from: 'here', s: 1 })));
act('edit.keep', '구간만 남기기', async ({ at }) => { const l = (await within(at)).sort((a, b) => a.a - b.a), end = endOf(prog().clips.at(-1) ?? need('영상이 없습니다')), rest: { a: Tick; b: Tick }[] = []; let p = 0; for (const r of l) { if (r.a > p) rest.push({ a: p, b: r.a }); p = Math.max(p, r.b); } if (p < end) rest.push({ a: p, b: end }); return rest.length ? lift(rest) : need('이미 그 구간만 있습니다'); });
act('edit.trim', '여기서 앞이나 뒤 지우기', ({ side = 'tail' }) => { const T = now(), t = prog(), c = t.clips.find(k => k.start < T && T < endOf(k)); if (!c) return need('재생선을 클립 안에 두세요'); return S.edit(side === 'head' ? '앞을 지우기' : '뒤를 지우기', x => O.cutOut(x, t.id, side === 'head' ? c.start : T, side === 'head' ? T : endOf(c))); });
act('auto.recipe', '표현 한 번에 완성', async ({ id }) => { const r = recipeOf(id); if (!r) throw new Error(`없는 표현 ${id}`); const { runRecipe } = await import('../recipe.ts'); return (await runRecipe(r)).done.length > 0; });
/** 말로 시킨 구간을 시각으로 바꾼다. 곡의 구간 이름이면 그 이름의 구간을 모두 낸다. */
export async function within(r: Range): Promise<{ a: Tick; b: Tick }[]> {
  const E = total(), cl = (a: number, b: number) => { const x = { a: snap(Math.max(0, a)), b: snap(Math.min(E, b)) }; return x.b > x.a ? [x] : need('그 구간에는 아무것도 없습니다'); };
  if (r.sec) { const g = await grid(), l = g.sections ?? [], z = l.flatMap((s, i) => (s.name.startsWith(r.sec!) || (r.sec === '후렴' && /코러스|드롭|훅/.test(s.name) && !/프리/.test(s.name)) ? [{ a: g.beats[s.beat] ?? 0, b: i + 1 < l.length ? g.beats[l[i + 1]!.beat] ?? E : E }] : [])).filter(x => x.a < E); return z.length ? z.flatMap(x => cl(x.a, x.b)) : need(`이 곡에서 ‘${r.sec}’ 부분을 찾지 못했습니다. 박자 판에서 이름을 붙일 수 있습니다`); }
  if (r.a !== undefined) return cl(sec(r.a), r.b === undefined ? E : sec(r.b)); if (r.from === 'start') return cl(0, sec(r.s ?? 1)); if (r.from === 'end') return cl(E - sec(r.s ?? 1), E); const T = now(); if (r.beats) { const g = await grid(); return cl(T, timeOf(g, beatOf(g, T) + r.beats)); } return cl(T, r.s ? T + sec(r.s) : E);
}
/** 구간의 경계에서 메인 영상을 나누고 그 안의 클립을 고른다. 이어서 하는 일이 그 구간에만 걸린다. */
export async function choose(r: Range): Promise<Clip[]> { const l = await within(r), id = prog().id; S.edit('구간 나누기', x => { for (const t of l.flatMap(z => [z.a, z.b])) { const c = x.tracks.find(k => k.id === id)!.clips.find(k => k.start < t && t < endOf(k)); if (c) x = O.split(x, c.id, t).seq; } return x; }); const cs = prog().clips.filter(c => l.some(z => c.start >= z.a && c.start < z.b && durOf(c) > 0)); if (!cs.length) return need('그 구간에는 영상이 없습니다'); S.sel.value = cs.map(c => c.id); S.seek(Math.max(l[0]!.a, 0)); return cs; }
/** 메모 달기 */ act('mark.here', '여기에 표시', ({ text = '표시' }) => S.edit('표시', x => ({ ...x, markers: [...x.markers, marker(now(), text)].sort((a, b) => a.t - b.t) })));
