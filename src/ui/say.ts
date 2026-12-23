/** 말로 시킨 일을 실행한다. 여러 일을 시켜도 되돌리기는 한 번이고, 무엇으로 알아들었는지와 다른 뜻의 후보를 함께 보여 준다. */
import { signal } from '@preact/signals'; import { S } from './studio.ts'; import { doAct, q, video } from './acts/base.ts'; import { choose, within } from './acts/basic.ts'; import { type Cmd, type Who, parse, suggest } from '../director/say.ts'; import { needPose } from './people.ts'; import { leftToRight } from '../dance/view.ts'; import { endOf, findClip } from '../core/model.ts'; import { TPS } from '../core/time.ts'; import { frameAtU } from './acts/cut.ts';
export interface Told { text: string; did: string[]; miss: { n: string; why: string }[]; alt: Cmd[]; at: number } export const told = signal<Told | null>(null);
/** 고른 여러 클립을 스스로 다루는 동작. 나머지는 구간의 클립마다 하나씩 한다. */ const MANY = /^(cut\.(beat|pattern|tight|accent|multi)|beat\.|color\.|fx\.(beat|hit|all|off)|tr\.|sound\.|sfx\.|text\.|fix\.|cam\.follow|people\.behind|layout\.|out\.|prac\.|edit\.)/;
/** 왼쪽·가운데·오른쪽·몇 번째 사람인지 지금 장면에서 찾는다. */
export async function whoIs(w: Who): Promise<number> { const c = video(), d = await needPose(S, c); if (!d) throw new Error('사람을 찾지 못했습니다'); const T = Math.max(c.start, Math.min(S.T.peek(), endOf(c) - 1)), f = Math.max(0, Math.min(d.n - 1, frameAtU(c, T - c.start))); let l = leftToRight(d, f); if (!l.length) l = [...d.people].sort((a, b) => b.b - b.a - (a.b - a.a)).map(p => p.id); if (!l.length) throw new Error('이 장면에서 사람을 찾지 못했습니다'); return w === 'left' ? l[0]! : w === 'right' ? l[l.length - 1]! : w === 'center' ? l[Math.floor((l.length - 1) / 2)]! : l[w - 1] ?? l[l.length - 1]!; }
/** 동작 하나 */
async function one(c: Cmd): Promise<boolean> {
  const a: Record<string, unknown> = { ...c.args }; if (a.who !== undefined && a.who !== 0) { try { a.who = await whoIs(a.who as Who); } catch (e) { S.say((e as Error).message, 'bad'); return false; } } if (!c.range) return doAct(c.act, a, false); if (c.act === 'edit.range' || c.act === 'edit.keep') return doAct(c.act, { ...a, at: c.range }, false);
  let ids: string[] = []; try { if (/^(text|people\.name|gn:)/.test(c.act)) { const r = await within(c.range); let ok = false; for (const x of r) { S.seek(x.a); ok = (await doAct(c.act, { len: (x.b - x.a) / TPS, ...a }, false)) || ok; } return ok; } ids = (await choose(c.range)).map(k => k.id); } catch (e) { S.say((e as Error).message, 'bad'); return false; }
  if (MANY.test(c.act)) return doAct(c.act, a, false); let ok = false; for (const id of ids.slice(0, 60)) { const f = findClip(q(), id); if (!f) continue; S.sel.value = [id]; S.seek(f.clip.start); ok = (await doAct(c.act, { ...a }, false)) || ok; } S.sel.value = ids.filter(i => findClip(q(), i)); return ok;
}
/** 알아들은 일들을 차례로 한다. */
export async function carry(text: string, cs: Cmd[], alt: Cmd[] = []): Promise<Told> {
  const o: Told = { text, did: [], miss: [], alt, at: S.hist.cur }, T = S.T.peek(); const all = async () => { for (const c of cs) { S.toast.value = null; const ok = await one(c); if (ok) o.did.push(c.n); else o.miss.push({ n: c.n, why: S.toast.peek()?.text ?? '바꿀 것이 없습니다' }); } };
  if (cs.some(c => /^(hist|play)\./.test(c.act))) await all(); else { await S.group(cs.length > 1 ? text.slice(0, 24) : cs[0]?.n ?? text, all); if (T <= S.player.end && !S.playing.peek()) S.seek(T); }
  told.value = o; const undo = o.did.length && S.hist.cur !== o.at ? { name: '되돌리기', run: () => S.undo() } : undefined; if (o.did.length) S.say(o.did.join(' · '), 'ok', undo); else if (o.miss.length) S.say(o.miss[0]!.why, 'bad'); return o;
}
export async function tell(text: string): Promise<Told> { const cs = parse(text), alt = suggest(text); if (cs.length) return carry(text, cs, alt); const o: Told = { text, did: [], miss: [], alt, at: S.hist.cur }; told.value = o; S.say(alt.length ? '이 가운데 있나요?' : '아직 모르는 말입니다. 보기처럼 말해 보세요', 'info'); return o; }
/** 잘못 알아들었을 때: 방금 한 일을 되돌리고 고른 뜻으로 다시 한다. */
export async function instead(c: Cmd): Promise<Told> { const o = told.peek(); if (o && o.did.length && S.hist.cur !== o.at) S.goto(o.at); return carry(o?.text ?? c.n, [c], (o?.alt ?? []).filter(x => x !== c)); }
