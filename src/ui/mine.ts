/** 내가 만든 것들(N69): 효과 글과 레시피를 이 기기에 담고 파일로 주고받는다. */
import { signal } from '@preact/signals'; import { S } from './studio.ts'; import { uid } from '../core/model.ts'; import { coded, startOf } from '../fx/code.ts'; import { headOf } from '../sdk/lang.ts'; import { type Mine, type MyRecipe, readRecipe, recipeText } from '../sdk/recipe.ts'; import { type Cmd, parse } from '../director/say.ts'; import type { Step } from '../tech/recipes.ts'; import { carry } from './say.ts'; import { runRecipe } from './recipe.ts'; import { save } from './kit.tsx'; import { ACTS, acted } from './acts/base.ts'; import { FX, GN, MK, TR } from '../render/types.ts'; import { AX } from '../audio/fx.ts';
export type { Mine, MyRecipe } from '../sdk/recipe.ts';
export const nameOf = (src: string): string => coded(src).made?.name ?? (headOf(src).name || '나만의 효과');
/** 같은 이름이면 고쳐 담고, 아니면 새로 담는다. */
export function keepFx(src: string): 'new' | 'old' { const l = S.prefs.peek().mine ?? [], n = nameOf(src), at = l.findIndex(m => nameOf(m.src) === n); S.setPref('mine', at >= 0 ? l.map((m, i) => (i === at ? { ...m, src } : m)) : [{ id: uid('e'), src }, ...l].slice(0, 200)); return at >= 0 ? 'old' : 'new'; }
export const dropFx = (id: string): void => S.setPref('mine', (S.prefs.peek().mine ?? []).filter(m => m.id !== id));
/** 효과를 고른 클립에 건다. 사람 자리를 읽는 효과면 사람부터 떼어 낸다. */
export async function addCode(src: string): Promise<string | null> { const c = S.one.peek() ?? S.target()?.clip; if (!c) { S.say('효과를 걸 클립을 먼저 골라 주세요'); return null; } const p = startOf(src); if (coded(src).made?.uses.body) { const { analyzeFor } = await import('./analyze.ts'); const m = await analyzeFor(S, 'matte', c); if (m) p.matte = m; } return S.addFx('code', p, c.id); }
const file = (n: string): string => n.replace(/[\\/:*?"<>|\n]+/g, ' ').trim().slice(0, 40) || '이름 없음';
export const sendFx = (src: string): Promise<'ok' | 'no'> => save(new Blob([src], { type: 'text/plain' }), `${file(nameOf(src))}.8효과.txt`);
export const sendRecipe = (r: MyRecipe): Promise<'ok' | 'no'> => save(new Blob([recipeText(r)], { type: r.steps ? 'application/json' : 'text/plain' }), `${file(r.name)}.8레시피.${r.steps ? 'json' : 'txt'}`);
export const recipes = (): MyRecipe[] => S.prefs.peek().recipes ?? [];
export function keepRecipe(r: MyRecipe): void { const l = recipes(); S.setPref('recipes', l.some(x => x.id === r.id) ? l.map(x => (x.id === r.id ? r : x)) : [r, ...l].slice(0, 200)); }
export const dropRecipe = (id: string): void => S.setPref('recipes', recipes().filter(r => r.id !== id));
/** 이 앱이 할 줄 아는 동작인가 */ export const known = (ref: string): boolean => { const [k, t] = ref.includes(':') ? ref.split(':') as [string, string] : ['', ref]; return k === 'fx' ? FX.has(t) : k === 'tr' ? TR.has(t) : k === 'gn' ? GN.has(t) : k === 'mk' ? MK.has(t) : k === 'ax' ? AX.has(t) : ACTS.has(ref); };
export async function openRecipe(f: File): Promise<MyRecipe | null> { try { const r = readRecipe(await f.text(), f.name.replace(/(\.8레시피)?\.(txt|json)$/i, '')); if (r.steps) { const no = r.steps.filter(s => !known(s.do)); if (no.length) S.say(`모르는 동작 ${no.length}개는 건너뜁니다: ${no.map(s => s.do).join(', ').slice(0, 60)}`); r.steps = r.steps.filter(s => known(s.do)); } if (!r.steps?.length && !r.lines?.length) throw new Error('할 일이 적혀 있지 않습니다'); keepRecipe(r); return r; } catch (e) { S.say((e as Error).message, 'bad'); return null; } }
/** 줄마다 알아듣는 일. 모르는 줄은 비어 있다. */
export const readLines = (l: readonly string[]): { line: string; cs: Cmd[] }[] => l.map(line => ({ line, cs: parse(line) }));
export async function runMine(r: MyRecipe): Promise<boolean> { if (r.steps) { const m = await runRecipe({ id: r.id, name: r.name, kind: '편집 표현', say: '', steps: r.steps, check: '', words: '' }); return m.done.length > 0; } const l = readLines(r.lines ?? []), no = l.filter(x => !x.cs.length); const cs = l.flatMap(x => x.cs); if (!cs.length) { S.say('알아들을 수 있는 줄이 없습니다', 'bad'); return false; } const o = await carry(r.name, cs); if (no.length) o.miss.push(...no.map(x => ({ n: x.line, why: '모르는 말이라 건너뛰었습니다' }))); return o.did.length > 0; }
/** 방금 한 일들로 레시피를 만든다. 이 편집본에만 있는 번호는 뺀다. */
export function fromActs(): Step[] { const own = (v: unknown): boolean => typeof v === 'string' && /^[a-z]{1,3}_[0-9a-z]{6,}$/.test(v); return acted.peek().map(a => { const args = Object.fromEntries(Object.entries(a.args).filter(([, v]) => !own(v) && v !== undefined)); return { t: '', do: a.do, n: a.n, ...(Object.keys(args).length ? { args } : {}) }; }); }
export const editing = signal<{ id?: string; name: string; txt: string } | null>(null);
