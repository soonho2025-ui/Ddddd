/** 예전 판에서 컷을 나누면 뒤쪽 조각의 마스크에 새 번호가 붙고 효과는 옛 번호를 그대로 가리켜, 한 사람만 컬러·얼굴 가리기·사람 지우기가 말없이 풀렸다.
 *  그렇게 저장된 작품을 열 때 마스크에 제 번호를 돌려준다. 멀쩡한 작품이면 받은 것을 그대로 돌려준다. */
import type { Clip, Fx, Id, Mask, Project } from './model.ts';
const plain = (v: string): Id => v.replace(/^!/, '');
/** 같은 마스크를 나눈 것인가 */ const kin = (a: Mask, b: Mask): boolean => a.type === b.type && (a.use ?? 'cut') === (b.use ?? 'cut') && a.op === b.op && !!a.inv === !!b.inv;
const same = (a: Mask, b: Mask): boolean => kin(a, b) && JSON.stringify(a.p) === JSON.stringify(b.p);
/** keys: 그 효과의 조절 가운데 마스크를 고르는 것의 이름 */
export function relink(p: Project, keys: (type: string) => readonly string[]): { p: Project; /** 다시 이은 컷의 수 */ n: number } {
  const refs = (f: Fx): Id[] => [f.mask, ...keys(f.type).map(k => f.p?.[k])].flatMap(v => (typeof v === 'string' && v ? [plain(v)] : []));
  const broken = (c: Clip): Id[] => { if (!c.masks?.length) return []; const own = new Set(c.masks.map(m => m.id)); return [...new Set(c.fx.flatMap(refs))].filter(id => !own.has(id)); };
  const all = p.seqs.flatMap(q => q.tracks.flatMap(t => t.clips)); if (!all.some(c => broken(c).length)) return { p, n: 0 };
  /* 번호마다: 그 번호를 아직 가진 조각에서 몇 번째 마스크였는가 */ const home = new Map<Id, { i: number; m: Mask }>(); for (const c of all) c.masks?.forEach((m, i) => { if (!home.has(m.id)) home.set(m.id, { i, m }); });
  const back = new Map<Id, Id>(); let n = 0;
  const pair = (c: Clip): Map<Id, Id> => { const to = new Map<Id, Id>(), lost = broken(c); if (!lost.length) return to; const held = new Set(c.fx.flatMap(refs)), free = (): Mask[] => c.masks!.filter(m => !held.has(m.id) && !to.has(m.id)), late: Id[] = [];
    for (const id of lost) { const h = home.get(id); if (!h) { late.push(id); continue; } const pool = free(), at = c.masks![h.i], m = at && pool.includes(at) && same(at, h.m) ? at : pool.find(x => same(x, h.m)) ?? (at && pool.includes(at) && kin(at, h.m) ? at : undefined); if (m) to.set(m.id, id); }
    /* 앞 조각이 지워져 물어볼 데가 없으면, 아무도 쓰지 않는 효과용 마스크와 만든 차례대로 짝짓는다(번호의 뒷자리가 만든 차례이고, 마스크는 만든 차례로 쌓인다). 수가 다르거나 차례를 알 수 없으면 넘겨짚지 않는다 */ const rest = free().filter(m => m.use === 'fx'), one = new Set(late.map(id => id.slice(0, 9))).size === 1; if (late.length === rest.length && (one || late.length === 1)) late.sort((a, b) => a.length - b.length || (a < b ? -1 : 1)).forEach((id, i) => to.set(rest[i]!.id, id)); return to; };
  const fixed = p.seqs.map(q => ({ ...q, tracks: q.tracks.map(t => ({ ...t, clips: t.clips.map(c => { const to = pair(c); if (!to.size) return c; n++; for (const [a, b] of to) back.set(a, b); return { ...c, masks: c.masks!.map(m => ({ ...m, id: to.get(m.id) ?? m.id, ...(m.with ? { with: to.get(m.with) ?? m.with } : {}) })) }; }) })) }));
  if (!n) return { p, n: 0 }; /* 사람 뒤로 보낸 글자도 마스크를 번호로 찾는다 */ const seqs = fixed.map(q => ({ ...q, tracks: q.tracks.map(t => ({ ...t, clips: t.clips.map(c => (c.matte?.mask && back.has(c.matte.mask) ? { ...c, matte: { ...c.matte, mask: back.get(c.matte.mask)! } } : c)) })) }));
  return { p: { ...p, seqs }, n };
}
