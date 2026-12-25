/** 카메라를 바꾼 컷에 이미 걸려 있던 효과·마스크·구도·이름표를, 새 카메라의 자료와 그 카메라에서의 같은 사람으로 다시 잇는다. 옛 카메라에서 잰 자리를 그대로 쓰면 배경 흐림이나 얼굴 가리기가 엉뚱한 곳에 걸린다. */
import { S } from './studio.ts'; import { type Clip, type Id, type Mask, type Project, type Seq, activeSeq, assetOf, endOf, findClip } from '../core/model.ts'; import type { Tick } from '../core/time.ts'; import { isCurve, mapAnim, valueAt } from '../core/anim.ts'; import * as O from '../core/ops.ts'; import { FX, GN, MK, TR } from '../render/types.ts'; import type { Param } from '../core/params.ts'; import { bare, personOf } from '../render/bank.ts'; import { analyzeFor, usedRange } from './analyze.ts'; import { ahead, known, needPose } from './people.ts'; import { across, linked } from './who.ts'; import { follow } from './auto.ts'; import type { ViewKind } from '../dance/view.ts'; import { jo } from '../core/josa.ts'; import { oneEar } from '../audio/ops.ts';
/** 화면의 자리나 사람을 잰 자료. 소리나 색표는 카메라와 상관없다 */ const TIED = /^(matte|plate|depth|face|pose|point|mat|bright)$/;
const from = (p: Project, c: Clip, v: unknown): Project['data'][string] | null => { if (typeof v !== 'string') return null; const d = p.data[bare(v)]; return d?.asset && d.asset !== c.asset && TIED.test(d.kind) ? d : null; };
const datas = (l: readonly Param[] | undefined, p: Record<string, any>): Param[] => (l ?? []).filter(x => x.t === 'data' && typeof p[x.k] === 'string');
/** 다른 영상에 붙여 둔 효과(host가 따로 있는 것)는 그 영상의 자료를 쓰는 것이 맞다 */ const own = (p: Record<string, any>): boolean => !p.host;
/** 이 컷이 쓰는 다른 카메라의 자료들 */
const alien = (p: Project, c: Clip): Project['data'][string][] => (c.kind !== 'media' || !c.asset ? [] : [...c.fx.map(f => [FX.get(f.type)?.p, f.p] as const), ...(c.masks ?? []).map(m => [MK.get(m.type)?.p, m.p] as const)].flatMap(([l, v]) => (own(v) ? datas(l, v).map(x => from(p, c, v[x.k])) : [])).filter((d): d is Project['data'][string] => !!d));
/** 다른 카메라에서 맞춘 구도인가 */ const turned = (c: Clip): boolean => c.kind === 'media' && c.aim?.k === 'view' && c.aim.asset !== c.asset;
export const astray = (p: Project, c: Clip): boolean => turned(c) || alien(p, c).length > 0;
/** 얹은 것이 따라가는 영상: 이름표처럼 잰 자리를 적어 둔 것이거나, 자세 자료로 그리는 것 */
const rides = (p: Project, c: Clip): Id | null => { if (c.aim && c.aim.k !== 'view') return c.aim.asset; const v = c.gen?.p.track; const d = c.gen && typeof v === 'string' && datas(GN.get(c.gen.type)?.p, c.gen.p).some(x => x.k === 'track') ? p.data[bare(v)] : undefined; return d?.asset && TIED.test(d.kind) ? d.asset : null; };
const program = (q: Seq): Clip[] => (q.tracks.find(t => t.role === 'program')?.clips ?? []).filter(c => c.kind === 'media' && !!c.asset);
/** 같은 화면을 오려 겹친 것(사람 앞 조각, 분신)과 뒤에 깐 흐린 화면: 밑의 화면과 같은 카메라여야 한다 */
const copy = (c: Clip): boolean => c.kind === 'media' && !!c.asset && (c.tag === 'backdrop' || (c.masks ?? []).some(m => m.on && m.use !== 'fx'));
const lap = (a: Clip, b: Clip): boolean => a.start < endOf(b) && endOf(a) > b.start;
/** o: 얹은 것, h: 그 밑의 새 컷, k: 겹쳐 놓은 화면이 원래 기대던 컷(이름표처럼 따라가는 것이면 없다) */ interface Piece { o: Clip; h: Clip; k?: Clip }
/** 다른 카메라가 깔린 자리로 삐져나온 얹은 것들 */
function strays(p: Project, was: Seq, q: Seq): Piece[] {
  const pr = program(q), old = program(was); return q.tracks.filter(t => t.role !== 'program' && t.kind === 'video' && !t.lock).flatMap(t => t.clips.flatMap(o => { const a = rides(p, o); if (a) return pr.filter(h => h.asset !== a && lap(h, o) && linked(p, h, { ...h, asset: a })).map(h => ({ o, h })); if (!copy(o)) return []; return pr.filter(h => h.asset !== o.asset && lap(h, o)).flatMap(h => { /* 전에는 같은 카메라 위에 있었다 */ const k = old.find(k => k.asset === o.asset && k.start < Math.min(endOf(h), endOf(o)) && endOf(k) > Math.max(h.start, o.start)); return k ? [{ o, h, k }] : []; }); }));
}
/** 같은 순간을 옛 카메라로 보는 가짜 클립 */
const twin = (p: Project, c: Clip, old: Id): Clip => { const set = p.sets.find(s => s.members.some(m => m.asset === old) && s.members.some(m => m.asset === c.asset)), a = set?.members.find(m => m.asset === old), b = set?.members.find(m => m.asset === c.asset), D = assetOf(p, old)?.dur ?? 0, o: Clip = { ...c, id: `${c.id}~`, asset: old, fx: [], masks: [] }; if (!a || !b) return { ...o, map: [{ d: D, s: 0, v0: 1, v1: 1 }] }; const k = b.ratio / a.ratio; return { ...o, map: c.map.map(s => ({ ...s, s: Math.max(0, Math.min(D - 1, O.toSrc(a, O.toPerf(b, s.s)))), v0: s.v0 * k, v1: s.v1 * k })) }; };
class Linker {
  c: Clip; p: Project; private ids = new Map<string, Id | null>(); private who = new Map<string, number | null>(); constructor(c: Clip) { this.c = c; this.p = S.doc.peek(); }
  /** 이 카메라의 같은 갈래 자료. 없으면 찾는다 */
  async data(kind: string): Promise<Id | null> { if (this.ids.has(kind)) return this.ids.get(kind)!; let id = kind === 'point' ? null : known(S.doc.peek(), this.c.asset!, kind, usedRange(S, this.c, 0)); if (!id && kind !== 'point') { for (const [k, d] of Object.entries(S.doc.peek().data)) if (d.kind === kind && d.asset === this.c.asset && d.info?.from === undefined) id = k; id ??= await analyzeFor(S, kind, this.c).catch(() => null); } if (id) await S.player.host.bank.ensure(id).catch(() => null); this.ids.set(kind, id); return id; }
  /** 옛 카메라에서 k번이던 사람이 여기서는 몇 번인지 */
  async person(k: number, old: Id): Promise<number | null> { const key = `${old}#${k}`; if (!this.who.has(key)) this.who.set(key, (await across(S, twin(this.p, this.c, old), k, [this.c]).catch(() => new Map<Id, number | null>())).get(this.c.id) ?? null); return this.who.get(key)!; }
  async ref(v: string, d: Project['data'][string]): Promise<string | null> { const w = personOf(v), id = await this.data(d.kind); if (!id || !w) return id; const k = await this.person(Math.abs(w), d.asset!); return k ? `${id}#${w < 0 ? -k : k}` : w < 0 ? id : null; }
  /** 값 묶음 하나를 옮긴다. 옮길 수 없으면 null */
  async params(l: readonly Param[] | undefined, p: Record<string, any>): Promise<Record<string, any> | null> {
    let o = p, old: Id | null = null; if (!own(p)) return p; for (const x of datas(l, p)) { const d = from(this.p, this.c, p[x.k]); if (!d) continue; const v = await this.ref(p[x.k], d); if (v === null && !x.opt) return null; o = { ...o, [x.k]: v }; if (/^(pose|face|matte|depth)$/.test(d.kind)) old = d.asset!; }
    if (old && Number(p.person) > 0) { const k = await this.person(Number(p.person), old); if (k) o = { ...o, person: k }; else if (p.rest) o = { ...o, person: 0, rest: false }; else return null; } return o;
  }
}
/** 사라진 마스크를 가리키던 값은 비운다. 꼭 있어야 하는 값이면 null */
const free = (dead: ReadonlySet<Id>, l: readonly Param[] | undefined, p: Record<string, any> | null): Record<string, any> | null => { let o = p; for (const x of l ?? []) if (o && x.t === 'mask' && dead.has(String(o[x.k] ?? '').replace('!', ''))) o = x.opt || x.d === null ? { ...o, [x.k]: null } : null; return o; };
/** 원본(id)에서 잰 자료가 없어졌을 때, 거기에 기대던 효과·마스크·구도·얹은 것을 떼어 낸다. 통째로 그 자료이던 클립은 null */
export function loosen(c: Clip, gone: ReadonlySet<Id>, id: Id, main: boolean): { c: Clip | null; n: number } {
  const cut = (l: readonly Param[] | undefined, p: Record<string, any>): Record<string, any> | null => { const m = datas(l, p).filter(x => gone.has(bare(p[x.k]))); return !m.length ? p : m.some(x => !x.opt) ? null : { ...p, ...Object.fromEntries(m.map(x => [x.k, null])) }; };
  if (c.aim && c.aim.k !== 'view' && c.aim.asset === id) return { c: null, n: 1 }; if (c.gen) { const p = cut(GN.get(c.gen.type)?.p, c.gen.p); if (p === null) return { c: null, n: 1 }; if (p !== c.gen.p) c = { ...c, gen: { ...c.gen, p } }; }
  let n = 0; const dead = new Set<Id>(), masks: Mask[] = []; for (const m of c.masks ?? []) { const p = cut(MK.get(m.type)?.p, m.p); if (p) masks.push(p === m.p ? m : { ...m, p }); else { dead.add(m.id); if (m.use !== 'fx') { n++; /* 사람을 오려 겹친 조각은 오려 낸 자리가 없으면 화면을 통째로 덮는다 */ if (!main) return { c: null, n }; } } }
  const fx: Clip['fx'] = []; for (const f of c.fx) { const d = FX.get(f.type), p = f.mask && dead.has(f.mask.replace('!', '')) ? null : free(dead, d?.p, cut(d?.p, f.p)); if (p) fx.push(p === f.p ? f : { ...f, p }); else n++; }
  let o = c; if (dead.size || fx.length !== c.fx.length || fx.some((f, i) => f !== c.fx[i])) { const { masks: _m, ...rest } = c; o = { ...rest, fx, ...(masks.length ? { masks } : {}) }; for (const k of ['tin', 'tout'] as const) { const t = o[k], p = t && free(dead, TR.get(t.type)?.p, t.p); if (t && !p) { const { [k]: _t, ...z } = o; o = z as Clip; n++; } else if (t && p !== t.p) o = { ...o, [k]: { ...t, p: p! } }; } }
  if (o.aim?.k === 'view' && o.aim.asset === id) { const { aim: _, ...z } = o; o = { ...z, tf: { ...z.tf, x: 0, y: 0, sx: 1, sy: 1, rot: 0 } }; n++; } return { c: o, n };
}
/** 컷 하나를 새 카메라에 맞게 고친다 */
async function mend(c: Clip): Promise<{ c: Clip; lost: string[] }> {
  const L = new Linker(c), lost: string[] = [], dead = new Set<Id>(), masks: Mask[] = []; for (const m of c.masks ?? []) { const p = await L.params(MK.get(m.type)?.p, m.p); if (p) masks.push(p === m.p ? m : { ...m, p }); else { dead.add(m.id); if (m.use !== 'fx') lost.push('오려낸 자리'); } }
  const fx: Clip['fx'] = []; for (const f of c.fx) { const d = FX.get(f.type), p = f.mask && dead.has(f.mask.replace('!', '')) ? null : free(dead, d?.p, await L.params(d?.p, f.p)); if (p) fx.push(p === f.p ? f : { ...f, p }); else lost.push(d?.name ?? f.type); }
  const { masks: _m, ...rest } = c; let n: Clip = { ...rest, fx, ...(masks.length ? { masks } : {}) }; for (const k of ['tin', 'tout'] as const) { const t = n[k], p = t && free(dead, TR.get(t.type)?.p, t.p); if (t && p && p !== t.p) n = { ...n, [k]: { ...t, p } }; }
  if (turned(c)) { const a = c.aim!, { aim: _, ...z } = n, plain = !isCurve(c.tf.x) && !isCurve(c.tf.y) && !isCurve(c.tf.sx) && c.tf.sx === 1 && c.tf.x === 0; /* 그 뒤에 구도를 되돌렸으면 따라가지 않는다 */ if (plain) n = z; else { const d = await needPose(S, c), q = S.seq.peek(), who: number[] = []; for (const w of a.who) { const k = await L.person(w, a.asset); if (k) who.push(k); } const all = a.who.length > 0 && !who.length, box = n.tf.pane as unknown as number[] | undefined, r = d && follow(S, c, d, (all && d.people.length > 1 ? 'group' : a.kind ?? 'group') as ViewKind, who, box?.[2] ?? q.w, box?.[3] ?? q.h, q.rate, a.opt ?? {}); if (r) n = { ...n, tf: { ...n.tf, ...r.tf }, aim: all ? { ...a, asset: c.asset!, who: [] } : { ...a, asset: c.asset!, who } }; else { n = { ...z, tf: { ...n.tf, x: 0, y: 0, sx: 1, sy: 1, rot: 0 } }; lost.push('따라가기'); } } }
  return { c: n, lost };
}
/** 얹은 것의 한 토막을 밑의 카메라에 맞게 고친다. 그 사람이 없으면 null */
async function rehang(o: Clip, h: Clip, k?: Clip): Promise<Clip | null> {
  if (k) { const set = S.doc.peek().sets.find(s => s.members.some(m => m.asset === o.asset) && s.members.some(m => m.asset === h.asset)); if (!set) return null; const { aim: _, ...b } = o; if (o.tag === 'backdrop') return { ...b, asset: h.asset!, map: O.angleMap(set, o, h.asset!) }; /* 밑의 컷에서 벗어나 있던 만큼만 벗어나게 */ const r = await mend({ ...b, asset: h.asset!, map: O.angleMap(set, o, h.asset!) }), at = (c: Clip, key: 'x' | 'y' | 'sx'): number => valueAt(c.tf[key] as any, Math.max(0, o.start - c.start)) as number, put = (key: 'x' | 'y'): any => { const d = at(o, key) - at(k, key); return Math.abs(d) < 0.5 ? h.tf[key] : mapAnim(h.tf[key] as any, (v: number) => v + d); }; return (r.c.masks ?? []).some(m => m.use !== 'fx') ? { ...r.c, tf: { ...h.tf, op: o.tf.op, x: put('x'), y: put('y') }, ...(h.aim ? { aim: h.aim } : {}) } : null; }
  const L = new Linker(h); if (o.aim) { const a = o.aim, k = a.who.length ? await L.person(a.who[0]!, a.asset) : null, d = k ? await needPose(S, h) : null; if (!k || !d) return null; const { retag } = await import('./acts/people.ts'); return retag(o, h, d, k); }
  const p = await L.params(GN.get(o.gen!.type)?.p, o.gen!.p); return p ? { ...o, gen: { ...o.gen!, p } } : null;
}
const after = (id: number): boolean => { let i = S.hist.cur; if (i === id) return false; for (let k = 0; k < 500 && i >= 0; k++) { const n = S.hist.nodes.find(z => z.id === i); if (!n) return false; if (n.parent === id) return true; i = n.parent; } return false; };
/** 방금 refit이 덧붙인 말 */ export const refitted = { text: '' }; let busy = false;
/** from 다음에 한 편집이 카메라를 바꿨으면, 걸려 있던 것들을 다시 잇는다. 되돌리기는 그대로 한 번이다. */
export async function refit(id: number, o: { alone?: boolean } = {}): Promise<void> {
  refitted.text = ''; if (busy || !after(id)) return; const was = S.hist.node(id).doc.seqs.find(z => z.id === S.seq.peek().id); if (!was || was.tracks === S.seq.peek().tracks) return; /* 카메라가 바뀌어도 소리는 한 카메라의 것으로 이어진다 */ const ear = S.live ? null : oneEar(S.doc.peek(), was, S.seq.peek()), told = S.toast.peek()?.text; if (ear) { const l = S.hist.node().label; if (S.edit(l, () => ear.q)) { S.hist.squash(id, l); S.look(); S.say(`${told && !o.alone ? `${told}. ` : ''}소리는 ‘${assetOf(S.doc.peek(), ear.of)?.name ?? '한 카메라'}’의 것으로 끊기지 않게 이었습니다`, 'ok'); } }
  const p = S.doc.peek(), x = S.seq.peek(), cs = x.tracks.filter(t => t.kind === 'video' && !t.lock).flatMap(t => t.clips.filter(c => astray(p, c))), hung = strays(p, was, x); if (!cs.length && !hung.length) return; busy = true;
  try {
    const label = S.hist.node().label, said = S.toast.peek()?.text, next = new Map<Id, Clip>(), lost = new Map<string, number>(), gone = (s: string): void => { lost.set(s, (lost.get(s) ?? 0) + 1); }; let n = 0;
    /* 분석이 필요한 컷들은 한꺼번에 */ const cut = cs.filter(c => alien(p, c).some(d => /^(matte|plate|depth)$/.test(d.kind))), body = [...cs, ...hung.map(z => z.h)]; await ahead(S, 'matte', cut); await ahead(S, 'pose', body.filter((c, i) => body.findIndex(k => k.id === c.id) === i));
    for (const c of cs) { const r = await mend(c); next.set(c.id, r.c); if (r.c.fx.length || r.c.masks?.length || r.c.aim) n++; r.lost.forEach(gone); } const cuts = new Map<Id, { a: Tick; b: Tick; to: Clip | null }[]>(); for (const { o: ov, h, k } of hung) { const a = Math.max(ov.start, h.start), b = Math.min(endOf(ov), endOf(h)), to = await rehang(O.sliceClip(ov, a - ov.start, b - ov.start, true), next.get(h.id) ?? h, k); if (to) n++; else gone(String(ov.name || '얹은 것')); cuts.set(ov.id, [...(cuts.get(ov.id) ?? []), { a, b, to }]); }
    /* 그사이 다른 편집을 했으면 그 결과를 덮지 않는다 */ if (S.live || activeSeq(S.hist.doc).id !== x.id) return; const now = new Map(S.seq.peek().tracks.flatMap(t => t.clips.map(c => [c.id, c] as const))); for (const c of [...cs, ...hung.map(z => z.o)]) if (now.get(c.id) !== c) return;
    const ok = S.edit(label, y => ({ ...y, tracks: y.tracks.map(t => (t.clips.some(c => next.has(c.id) || cuts.has(c.id)) ? { ...t, clips: t.clips.flatMap(c => { const z = next.get(c.id); if (z) return [z]; const l = cuts.get(c.id); if (!l) return [c]; const out: Clip[] = []; let at = c.start, first = true; const keep = (a: Tick, b: Tick): void => { if (b > a) { out.push(O.sliceClip(c, a - c.start, b - c.start, !first)); first = false; } }; for (const s of l.sort((m, k) => m.a - k.a)) { keep(at, s.a); if (s.to) out.push(s.to); at = s.b; } keep(at, endOf(c)); return out; }) } : t)).filter((t, i) => t.clips.length || !y.tracks[i]!.clips.length || t.role === 'program') })); if (!ok) return; S.hist.squash(id, label); S.look();
    const say = [...[...lost].map(([k, v]) => `${jo(`‘${k}’`, '은/는')} 이 카메라에서 그 사람을 찾지 못해 ${v > 1 ? `${v}곳에서 ` : ''}뺐습니다`), n && !lost.size ? '걸어 둔 효과와 글자도 새 화면에 맞췄습니다' : ''].filter(Boolean).join('. '); refitted.text = say; if (say) S.say(said && !o.alone ? `${said}. ${say}` : say, lost.size ? 'info' : 'ok'); S.sel.value = S.sel.peek().filter(i => findClip(S.seq.peek(), i));
  } finally { busy = false; }
}
/** 손으로 바꾼 것도 같은 규칙으로. 재생하면서 카메라를 고르는 동안에는 기다렸다가 멈추면 한꺼번에 한다. */
let wait: ReturnType<typeof setTimeout> | null = null, base = -1;
export function refitSoon(id: number, ms = 400): void { if (base < 0 || !after(base)) base = id; if (wait) clearTimeout(wait); const go = (): void => { if (S.live || S.acting || S.settling || busy || S.playing.peek()) { wait = setTimeout(go, 250); return; } const b = base; wait = null; base = -1; void refit(b, { alone: true }); }; wait = setTimeout(go, ms); }
S.turn = refitSoon;
