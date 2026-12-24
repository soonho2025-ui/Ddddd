/** 두 사람이 따로 고친 편집 합치기.
 *  갈라지기 전의 판(base)을 찾아 항목 단위로 합친다. 저쪽이 새로 넣은 자막·클립·표시는 이쪽에서 앞부분을 줄이거나 늘린 만큼 함께 옮겨 같은 장면에 놓고,
 *  합친 뒤 겹치는 클립은 이쪽 자리를 지키거나 빈 트랙으로 옮긴다. 서로 다르게 고친 곳은 이쪽을 따르되 목록으로 돌려주어 하나씩 고를 수 있게 한다. */
import { type Asset, type Clip, type Id, type Marker, type Project, type Seq, type Track, durOf, endOf, newTrack, sortClips } from './model.ts';
import { type Conflict, merge3 } from './history.ts';
import { type Tick, clock } from './time.ts';

const same = (a: unknown, b: unknown): boolean => a === b || JSON.stringify(a) === JSON.stringify(b);
/** 두 사람의 판 목록에서 갈라지기 직전의 판을 찾는다. mine은 오래된 것부터. */
export function ancestor(mine: readonly { doc: Project; name?: string }[], theirs: readonly Project[]): Project | null {
  const T = new Set(theirs.map(d => JSON.stringify(d))); const look = (l: readonly { doc: Project }[]): Project | null => { for (let i = l.length - 1; i >= 0; i--) if (T.has(JSON.stringify(l[i]!.doc))) return l[i]!.doc; return null; };
  return look(mine.filter(n => n.name)) ?? look(mine.filter(n => !n.name).slice(-60));
}
/** 같은 파일을 두 사람이 따로 넣었으면 하나로 본다. */
function unify(base: Project | null, a: Project, b: Project): Project {
  const old = new Set(base?.assets.map(x => x.id)), swap: [Id, Id][] = []; for (const y of b.assets) { if (old.has(y.id) || !y.hash || a.assets.some(x => x.id === y.id)) continue; const x = a.assets.find(z => z.hash === y.hash && z.size === y.size); if (x) swap.push([y.id, x.id]); }
  if (!swap.length) return b; let s = JSON.stringify({ ...b, assets: b.assets.filter(y => !swap.some(w => w[0] === y.id)) }); for (const [p, q] of swap) s = s.split(JSON.stringify(p)).join(JSON.stringify(q)); return JSON.parse(s) as Project;
}
/** 저쪽 화면의 시각 t에 있던 장면이 이쪽에서는 얼마나 옮겨 갔는가. */
function drift(o: Seq | undefined, a: Seq, b: Seq): (t: Tick) => Tick {
  const prog = (q: Seq | undefined): Track | undefined => q?.tracks.find(t => t.role === 'program'), A = new Map(prog(a)?.clips.map(c => [c.id, c])), O = new Map(prog(o)?.clips.map(c => [c.id, c])), l = (prog(b)?.clips ?? []).filter(c => A.has(c.id) && O.has(c.id));
  return t => { let k: Clip | undefined; for (const c of l) if (c.start <= t) k = c; if (!k) return 0; const x = A.get(k.id)!, u = t - k.start; /* 같은 원본 자리를 찾는다: 앞을 자른 클립이면 그만큼 뺀다 */ const cut = x.map[0]!.s - k.map[0]!.s, v = Math.abs(k.map[0]!.v0) || 1, head = k.map.length === 1 && x.map.length === 1 && k.map[0]!.v0 > 0 && x.map[0]!.v0 > 0 ? Math.round(cut / v) : 0; return x.start - k.start - (u < durOf(k) ? Math.min(head, u) : durOf(k) - durOf(x)); };
}
export interface Merged { doc: Project; /** 서로 다르게 고친 곳. 지금은 이쪽(a)을 따랐다 */ conflicts: Conflict[]; /** 자리를 옮겨 넣은 저쪽 항목 수 */ moved: number; /** 저쪽에서 새로 들어온 클립·표시 수 */ added: number }
export function mergeDocs(base: Project | null, a: Project, b0: Project): Merged {
  let b = unify(base, a, b0), moved = 0, added = 0; const O = new Map(base?.seqs.map(q => [q.id, q]));
  /* 저쪽에서 새로 넣은 것을 이쪽 시각으로 옮긴다 */ b = { ...b, seqs: b.seqs.map(q => { const o = O.get(q.id), m = a.seqs.find(x => x.id === q.id); if (!m) return q; const f = o ? drift(o, m, q) : () => 0, was = new Set([...(o?.tracks.flatMap(t => t.clips.map(c => c.id)) ?? []), ...(o?.markers.map(k => k.id) ?? [])]), mineIds = new Set([...m.tracks.flatMap(t => t.clips.map(c => c.id)), ...m.markers.map(k => k.id)]); const go = <T extends Clip | Marker>(x: T, at: Tick, set: (t: Tick) => T): T => { if (was.has(x.id) || mineIds.has(x.id)) return x; added++; const d = f(at); if (!d) return x; moved++; return set(Math.max(0, at + d)); }; return { ...q, tracks: q.tracks.map(t => ({ ...t, clips: sortClips(t.clips.map(c => go(c, c.start, s => ({ ...c, start: s })))) })), markers: q.markers.map(k => go(k, k.t, s => ({ ...k, t: s }))).sort((x, y) => x.t - y.t) }; }) };
  const r = merge3<Project>((base ?? { seqs: [], assets: [], sets: [], data: {} }) as Project, a, b), conflicts = r.conflicts;
  const doc: Project = { ...r.doc, active: a.active, seqs: r.doc.seqs.map(q => { const m = a.seqs.find(x => x.id === q.id); if (!m) return q;
    const home = new Map(m.tracks.flatMap(t => t.clips.map(c => [c.id, t.id] as const))), mine = new Map(m.tracks.flatMap(t => t.clips.map(c => [c.id, c] as const))), seen = new Set<Id>();
    /* 한쪽은 고치고 한쪽은 다른 트랙으로 옮긴 클립은 두 곳에 남는다 → 이쪽 자리만 남긴다 */ const twice = new Set<Id>(); for (const t of q.tracks) for (const c of t.clips) (seen.has(c.id) ? twice : seen).add(c.id); let tracks = q.tracks.map(t => (t.clips.some(c => twice.has(c.id)) ? { ...t, clips: t.clips.filter(c => !twice.has(c.id) || home.get(c.id) === t.id) } : t));
    const spare: { c: Clip; t: Track }[] = []; tracks = tracks.map(t => { let cs = sortClips(t.clips); const hit = (l: Clip[]): number => l.findIndex((c, i) => i > 0 && c.start < endOf(l[i - 1]!)); if (hit(cs) < 0) return t; /* 겹치면: 이쪽에도 있는 클립은 이쪽 자리와 길이로 되돌리고, 저쪽에서 새로 온 클립은 빈 자리로 옮긴다 */ for (let n = 0; n < 4000; n++) { const i = hit(cs); if (i < 0) break; const [p, c] = [cs[i - 1]!, cs[i]!], back = (x: Clip): Clip | null => { const y = mine.get(x.id); if (!y || home.get(x.id) !== t.id || (y.start === x.start && same(y.map, x.map))) return null; conflicts.push({ path: `/seqs/${q.id}/tracks/${t.id}/clips/${x.id}/place`, base: null, a: { start: y.start, map: y.map }, b: { start: x.start, map: x.map } }); return { ...x, start: y.start, map: y.map }; }; const c1 = back(c), p1 = back(p); if (c1 || p1) { cs = sortClips(cs.map(x => (x === c && c1 ? c1 : x === p && p1 ? p1 : x))); continue; } const out = !mine.has(c.id) ? c : p; spare.push({ c: out, t }); cs = cs.filter(x => x !== out); } return { ...t, clips: cs }; });
    for (const { c, t } of spare) { const free = tracks.find(x => x.id !== t.id && x.kind === t.kind && !x.lock && (t.kind === 'audio' ? x.role !== 'music' : x.role === 'overlay' || x.role === 'text') && tracks.indexOf(x) > tracks.findIndex(y => y.id === t.id) && !x.clips.some(k => k.start < endOf(c) && endOf(k) > c.start)); moved++; if (free) tracks = tracks.map(x => (x.id === free.id ? { ...x, clips: sortClips([...x.clips, c]) } : x)); else { const n = newTrack(t.kind, `${t.name} (합친 것)`, t.kind === 'audio' ? 'fx' : 'overlay', [c]), i = tracks.findIndex(x => x.id === t.id); tracks = [...tracks.slice(0, i + 1), n, ...tracks.slice(i + 1)]; } }
    return { ...q, tracks }; }) };
  /* 이쪽에서 뺀 원본을 저쪽 클립이 쓰고 있으면 원본을 되살린다 */ const need = new Set(doc.seqs.flatMap(q => q.tracks.flatMap(t => t.clips.flatMap(c => (c.asset ? [c.asset] : []))))), have = new Set(doc.assets.map(x => x.id)); const back: Asset[] = []; for (const id of need) if (!have.has(id)) { const x = a.assets.find(y => y.id === id) ?? b.assets.find(y => y.id === id) ?? base?.assets.find(y => y.id === id); if (x) back.push(x); }
  return { doc: back.length ? { ...doc, assets: [...doc.assets, ...back] } : doc, conflicts, moved, added };
}

/** 경로가 가리키는 곳에 값을 넣는다. 목록은 식별자로 찾는다. */
export function put(doc: any, path: string, v: unknown): any {
  const go = (x: any, p: string[]): any => { if (!p.length) return v; const [k, ...rest] = p; if (Array.isArray(x)) { const i = x.findIndex(y => y?.id === k); if (i < 0) return rest.length || v == null ? x : [...x, v]; if (!rest.length && v == null) return x.filter((_, j) => j !== i); return x.map((y, j) => (j === i ? go(y, rest) : y)); } const n = go(x?.[k!], rest), o = { ...(x ?? {}) }; if (n === undefined) delete o[k!]; else o[k!] = n; return o; };
  return go(doc, path.split('/').filter(Boolean));
}
/** 서로 다르게 고친 곳 하나에서 어느 쪽을 쓸지 고른다. */
export function choose(doc: Project, c: Conflict, side: 'a' | 'b'): Project {
  const v = c[side]; if (/\/place$/.test(c.path)) { const p = c.path.replace(/\/place$/, ''), q = put(doc, `${p}/start`, v.start); return order(put(q, `${p}/map`, v.map)); }
  return order(put(doc, c.path, v ?? undefined));
}
const order = (p: Project): Project => ({ ...p, seqs: p.seqs.map(q => ({ ...q, tracks: q.tracks.map(t => (t.clips.every((c, i) => !i || c.start >= t.clips[i - 1]!.start) ? t : { ...t, clips: sortClips(t.clips) })) })) });

const NAMES: Record<string, string> = { start: '놓인 자리', map: '자른 곳과 빠르기', place: '놓인 자리와 길이', tf: '위치와 크기', fx: '효과', aud: '소리', gen: '글자와 모양', name: '이름', on: '켜고 끄기', blend: '섞는 방식', masks: '마스크', matte: '비춰 보이는 모양', tin: '들어오는 이음', tout: '나가는 이음', gain: '음량', pan: '좌우', w: '화면 폭', h: '화면 높이', rate: '초당 장수', bg: '바탕색', grid: '박자', t: '표시한 자리', tracks: '트랙', loud: '음량 목표', sample: '사이 장 만들기', p: '값', active: '보고 있던 편집본', rating: '별점', note: '메모', x: '가로 위치', y: '세로 위치', sx: '가로 크기', sy: '세로 크기', rot: '기울기', op: '투명도', crop: '잘라 낸 테두리', text: '글', afx: '소리 효과', mute: '소리 끄기', color: '색' };
const show = (v: unknown, key: string): string => { if (v === null || v === undefined) return '없음'; if (typeof v === 'boolean') return v ? '켬' : '끔'; if (typeof v === 'number') return key === 'start' || key === 't' ? clock(v, 2) : String(Math.round(v * 1000) / 1000); if (typeof v === 'string') return v.length > 24 ? `${v.slice(0, 23)}…` : v; const o = v as any; if (typeof o.start === 'number' && o.map) return `${clock(o.start, 2)}부터 ${clock(durOf(o), 2)}`; if (Array.isArray(o)) return key === 'map' ? clock(durOf({ map: o }), 2) : `${o.length}개`; if (o.k) return `움직임 ${o.k.length}점`; if (o.id && o.map) return '고친 것'; return '바꾼 값'; };
/** 충돌을 사람이 읽을 말로: 어디(언제, 무엇), 이쪽 값, 저쪽 값 */
export function describe(doc: Project, c: Conflict): { where: string; what: string; a: string; b: string; at?: Tick; seq?: Id; clip?: Id } {
  const p = c.path.split('/').filter(Boolean), last = p[p.length - 1]!, out = { where: '프로젝트', what: NAMES[last] ?? '값', a: show(c.a, last), b: show(c.b, last) } as ReturnType<typeof describe>;
  if (p[0] === 'seqs') { const q = doc.seqs.find(x => x.id === p[1]); out.where = q?.name ?? '편집본'; out.seq = p[1]!; const ti = p.indexOf('tracks'), ci = p.indexOf('clips'), k = ci > 0 ? q?.tracks.flatMap(t => t.clips).find(x => x.id === p[ci + 1]) : undefined, mi = p.indexOf('markers'); if (k) { out.where = `${clock(k.start, 1)} ${k.name ?? k.gen?.p?.text ?? ({ text: '글자', shape: '모양', solid: '색판', adjust: '조정 구간', seq: '묶음', gen: '만든 그림', media: '클립' } as Record<string, string>)[k.kind]}`; out.at = k.start; out.clip = k.id; const in_ = p.slice(ci + 2); if (!in_.length) { out.what = '지우기와 고치기'; out.a = c.a ? '남김' : '지움'; out.b = c.b ? '남김' : '지움'; } else out.what = [...new Set(in_.map(x => NAMES[x]).filter(Boolean))].slice(0, 2).join(' · ') || '값'; } else if (mi > 0) { const m = q?.markers.find(x => x.id === p[mi + 1]); if (m) { out.where = `${clock(m.t, 1)} 표시 ${m.name}`; out.at = m.t; } } else if (ti > 0 && ci < 0) { const t = q?.tracks.find(x => x.id === p[ti + 1]); if (t) out.where = `${out.where} · ${t.name}`; } }
  else if (p[0] === 'assets') { const x = doc.assets.find(y => y.id === p[1]); if (x) out.where = `자료 ${x.name}`; }
  return out;
}
