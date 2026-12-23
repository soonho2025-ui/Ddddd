/** 표현 하나를 한 번에 완성한다. 되돌리기 한 번이면 모두 사라진다. */
import { signal } from '@preact/signals'; import { S } from './studio.ts'; import { doAct } from './acts/index.ts'; import type { Recipe } from '../tech/recipes.ts'; import { techOf } from '../tech/catalog.ts';
export interface Made { id: string; done: string[]; skip: { n: string; why: string }[]; at: number } export const made = signal<Made | null>(null);
export async function runRecipe(r: Recipe, use?: readonly boolean[]): Promise<Made> {
  const o: Made = { id: r.id, done: [], skip: [], at: S.hist.cur }, sel = S.sel.peek(), T = S.T.peek(); await S.group(r.name, async () => { for (const [i, s] of r.steps.entries()) { if (use ? !use[i] : s.off) continue; const n = s.n ?? techOf(s.t)?.name ?? s.do; S.toast.value = null; const alive = sel.filter(id => S.seq.peek().tracks.some(t => t.clips.some(c => c.id === id))); S.sel.value = alive; if (S.T.peek() !== T && T < S.player.end) S.seek(T); const ok = await doAct(s.do, { ...(s.args ?? {}) }, false); if (ok) o.done.push(n); else o.skip.push({ n, why: S.toast.peek()?.text ?? '할 수 없었습니다' }); } }); made.value = o;
  if (o.done.length) S.say(`${r.name}: ${o.done.join(', ')}`, 'ok', { name: '되돌리기', run: () => S.undo() }); else S.say(o.skip[0]?.why ?? '할 일이 없습니다', 'bad'); return o;
}
