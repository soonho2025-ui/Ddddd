/** 순수 편집 연산. 입력 문서를 바꾸지 않고 새 시퀀스를 돌려준다. 잠긴 트랙·클립을 건드리면 오류를 던진다. */
import { type Rate, type Tick, ceilFrame, floorFrame, frameLen, frameStart, sameRate, sec } from './time.ts';
import { type Asset, type Clip, type Id, type Project, type Seg, type Seq, type SyncSet, type Track, AUD, assetOf, durOf, endOf, findClip, mediaClip, seg, sortClips, uid, withClip, withTrack } from './model.ts';
import { extendMap, freezeMap, frameDur, loopMap, mapDur, pickFrame, pingpongMap, reverseMap, segSpan, shiftMap, sliceMap, speedMap, srcAt, srcRange, stutterMap, type Frames } from './speed.ts';
import { isCurve, shiftAll } from './anim.ts';

export class EditError extends Error {}
const need = <T>(v: T | undefined | null, m: string): T => { if (v === undefined || v === null) throw new EditError(m); return v; };
export function get(q: Seq, id: Id) { const f = need(findClip(q, id), '클립을 찾지 못했습니다'); if (f.track.lock || f.clip.lock) throw new EditError('잠긴 클립입니다'); return f; }
const track = (q: Seq, id: Id): Track => { const t = need(q.tracks.find(x => x.id === id), '트랙을 찾지 못했습니다'); if (t.lock) throw new EditError('잠긴 트랙입니다'); return t; };

/** 출력 상대 [a,b)만 남긴 클립. 키프레임은 화면상 같은 시각을 유지한다. */
export function sliceClip(c: Clip, a: Tick, b: Tick, fresh = false): Clip {
  const D = durOf(c); const r: Clip = { ...c, id: fresh ? uid('c') : c.id, start: c.start + a, map: a < 0 || b > D ? extendMap(c.map, a, b) : sliceMap(c.map, a, b) };
  if (a) { r.tf = shiftAll(c.tf, -a); r.fx = c.fx.map(f => ({ ...f, p: shiftAll(f.p, -a), ...(f.mix !== undefined ? { mix: shiftAll(f.mix, -a) } : {}) })); if (c.masks) r.masks = c.masks.map(m => shiftAll(m, -a)); if (c.aud) r.aud = { ...c.aud, gain: shiftAll(c.aud.gain, -a), pan: shiftAll(c.aud.pan, -a) }; if (c.gen) r.gen = { ...c.gen, p: shiftAll(c.gen.p, -a) }; }
  if (a > 0) { delete r.tin; if (r.aud) r.aud = { ...r.aud, fi: 0, lead: 0 }; }
  if (b < D) { delete r.tout; if (r.aud) r.aud = { ...r.aud, fo: 0, tail: 0 }; }
  if (fresh) { r.fx = r.fx.map(f => ({ ...f, id: uid('f') })); if (r.masks) r.masks = r.masks.map(m => ({ ...m, id: uid('m') })); }
  return r;
}
/** 트랙의 [a,b)를 비운다. 걸친 클립은 잘라 남긴다. */
export function clearRange(t: Track, a: Tick, b: Tick): Track {
  const o: Clip[] = []; for (const c of t.clips) { const s = c.start, e = endOf(c); if (e <= a || s >= b) { o.push(c); continue; } if (c.lock) throw new EditError('잠긴 클립과 겹칩니다'); if (s < a) o.push(sliceClip(c, 0, a - s)); if (e > b) o.push(sliceClip(c, b - s, e - s, s < a)); }
  return { ...t, clips: sortClips(o) };
}
export type Place = 'over' | 'insert';
export function place(q: Seq, trackId: Id, c: Clip, mode: Place = 'over', follow = true): Seq {
  const t = track(q, trackId); if (c.start < 0) throw new EditError('0초보다 앞에는 놓을 수 없습니다');
  if (mode === 'insert') { q = splitAll(q, c.start, [trackId]); q = ripple(q, trackId, c.start, durOf(c), follow); return withTrack(q, { ...track(q, trackId), clips: sortClips([...track(q, trackId).clips, c]) }); }
  const u = clearRange(t, c.start, endOf(c)); return withTrack(q, { ...u, clips: sortClips([...u.clips, c]) });
}
/** t 이후 클립을 d만큼 민다. follow면 음악을 뺀 잠기지 않은 다른 트랙과 그 트랙의 딸린 마커도 함께 움직인다. */
export function ripple(q: Seq, trackId: Id, t: Tick, d: Tick, follow = true): Seq {
  if (!d) return q;
  const mv = (x: Track): Track => ({ ...x, clips: x.clips.map(c => (c.start >= t && !c.lock ? { ...c, start: c.start + d } : c)) });
  return { ...q, tracks: q.tracks.map(x => (x.id === trackId || (follow && !x.lock && x.role !== 'music' && x.role !== 'program') ? mv(x) : x)), markers: q.markers.map(m => (follow && (m.kind === 'action' || m.kind === 'chapter') && m.t >= t ? { ...m, t: m.t + d } : m)) };
}
export function split(q: Seq, id: Id, at: Tick): { seq: Seq; left: Id; right: Id } {
  const { track: t, clip: c } = get(q, id); if (at <= c.start || at >= endOf(c)) throw new EditError('클립 안쪽에서만 나눌 수 있습니다');
  const L = sliceClip(c, 0, at - c.start), R = sliceClip(c, at - c.start, durOf(c), true);
  return { seq: withTrack(q, { ...t, clips: sortClips(t.clips.flatMap(x => (x.id === id ? [L, R] : [x]))) }), left: L.id, right: R.id };
}
export function splitAll(q: Seq, at: Tick, trackIds?: Id[]): Seq {
  for (const t of q.tracks) if (!t.lock && (!trackIds || trackIds.includes(t.id))) for (const c of t.clips) if (!c.lock && c.start < at && at < endOf(c)) q = split(q, c.id, at).seq; return q;
}
/** 여러 컷 위치에서 한 클립을 나눈다. */
export function splitMany(q: Seq, id: Id, cuts: Tick[]): Seq { let cur = id; for (const t of [...cuts].sort((a, b) => a - b)) { const c = findClip(q, cur)!.clip; if (t > c.start && t < endOf(c)) { const r = split(q, cur, t); q = r.seq; cur = r.right; } } return q; }
export function remove(q: Seq, ids: Id[], close = false, follow = true): Seq {
  for (const id of ids) { const { track: t, clip: c } = get(q, id); q = withTrack(q, { ...t, clips: t.clips.filter(x => x.id !== id) }); if (close) q = ripple(q, t.id, endOf(c), -durOf(c), follow); } return q;
}
export function move(q: Seq, id: Id, start: Tick, trackId?: Id): Seq {
  const { track: t, clip: c } = get(q, id); if (start < 0) start = 0; const dst = trackId ?? t.id; const d = start - c.start;
  const g = c.group ? q.tracks.flatMap(x => x.clips.filter(y => y.group === c.group && y.id !== id).map(y => ({ x, y }))) : [];
  q = withTrack(q, { ...t, clips: t.clips.filter(x => x.id !== id) }); q = place(q, dst, { ...c, start });
  for (const { x, y } of g) { q = withTrack(q, { ...track(q, x.id), clips: track(q, x.id).clips.filter(k => k.id !== y.id) }); q = place(q, x.id, { ...y, start: Math.max(0, y.start + d) }); }
  return q;
}
const limit = (p: Project | null, c: Clip): [number, number] => { const a = p && assetOf(p, c.asset); return a && a.kind !== 'image' && a.kind !== 'gen' ? [0, a.dur] : [-Infinity, Infinity]; };
/** 원본 길이를 넘지 않게 앞(-)뒤(+) 확장량을 제한한다. */
function room(p: Project | null, c: Clip, side: 'head' | 'tail', want: Tick): Tick {
  const [lo, hi] = limit(p, c); if (want <= 0 || lo === -Infinity) return want; const s = side === 'head' ? c.map[0]! : c.map[c.map.length - 1]!; const v = side === 'head' ? s.v0 : s.v1;
  if (v === 0) return want; const edge = side === 'head' ? s.s : s.s + segSpan(s); const free = (side === 'head') === v > 0 ? edge - lo : hi - edge; return Math.min(want, Math.max(0, Math.floor(free / Math.abs(v))));
}
/** 가장자리 자르기. d>0이면 시작/끝을 뒤로 옮긴다. ripple이면 빈틈을 당기거나 민다. */
export function trim(p: Project | null, q: Seq, id: Id, side: 'head' | 'tail', d: Tick, rip = false, follow = true): Seq {
  const { track: t, clip: c, ci } = get(q, id), D = durOf(c);
  if (side === 'head') {
    if (d >= D) throw new EditError('클립보다 길게 자를 수 없습니다'); if (d < 0) d = -room(p, c, 'head', -d);
    if (!rip) { const prev = t.clips[ci - 1]; if (d < 0) d = Math.max(d, (prev ? endOf(prev) : 0) - c.start); return withClip(q, sliceClip(c, d, D)); }
    const n = { ...sliceClip(c, d, D), start: c.start }; return withClip(ripple(q, t.id, endOf(c), -d, follow), n);
  }
  if (-d >= D) throw new EditError('클립보다 길게 자를 수 없습니다'); if (d > 0) d = room(p, c, 'tail', d);
  if (!rip) { const nx = t.clips[ci + 1]; if (d > 0 && nx) d = Math.min(d, nx.start - endOf(c)); return withClip(q, sliceClip(c, 0, D + d)); }
  return withClip(ripple(q, t.id, endOf(c), d, follow), sliceClip(c, 0, D + d));
}
/** 롤: 맞닿은 두 클립의 경계만 옮긴다. 합계 길이는 그대로다. */
export function roll(p: Project | null, q: Seq, leftId: Id, d: Tick): Seq {
  const { track: t, clip: L, ci } = get(q, leftId); const R = need(t.clips[ci + 1], '뒤에 맞닿은 클립이 없습니다'); if (R.start !== endOf(L)) throw new EditError('두 클립이 맞닿아 있지 않습니다'); if (R.lock) throw new EditError('잠긴 클립입니다');
  if (d > 0) { d = Math.min(room(p, L, 'tail', d), durOf(R) - 1); } else d = -Math.min(room(p, R, 'head', -d), durOf(L) - 1);
  return { ...withTrack(q, { ...t, clips: t.clips.map(c => (c.id === L.id ? sliceClip(L, 0, durOf(L) + d) : c.id === R.id ? sliceClip(R, d, durOf(R)) : c)) }) };
}
export function slip(p: Project | null, q: Seq, id: Id, d: Tick): Seq {
  const { clip: c } = get(q, id); const [lo, hi] = limit(p, c); const [a, b] = srcRange(c.map); d = Math.max(lo - a, Math.min(hi - b, d)); return withClip(q, { ...c, map: shiftMap(c.map, d) });
}
export function slide(p: Project | null, q: Seq, id: Id, d: Tick): Seq {
  const { track: t, clip: c, ci } = get(q, id); const L = need(t.clips[ci - 1], '앞에 맞닿은 클립이 없습니다'), R = need(t.clips[ci + 1], '뒤에 맞닿은 클립이 없습니다');
  if (endOf(L) !== c.start || endOf(c) !== R.start) throw new EditError('양쪽 클립이 맞닿아 있어야 합니다');
  if (d > 0) d = Math.min(room(p, L, 'tail', d), durOf(R) - 1); else d = -Math.min(room(p, R, 'head', -d), durOf(L) - 1);
  return withTrack(q, { ...t, clips: t.clips.map(x => (x.id === L.id ? sliceClip(L, 0, durOf(L) + d) : x.id === c.id ? { ...c, start: c.start + d } : x.id === R.id ? sliceClip(R, d, durOf(R)) : x)) });
}
/** 3점 편집: 원본 시작점과 타임라인 구간으로 채운다. 구간 밖은 그대로다. */
export function threePoint(q: Seq, trackId: Id, a: Asset, srcIn: Tick, t0: Tick, t1: Tick, extra: Partial<Clip> = {}): Seq {
  const d = t1 - t0; if (d <= 0) throw new EditError('타임라인 끝점은 시작점보다 뒤여야 합니다'); if (a.kind === 'video' && srcIn + d > a.dur) throw new EditError(`원본이 ${((srcIn + d - a.dur) / 254016e6).toFixed(2)}초 모자랍니다`);
  return place(q, trackId, mediaClip(a, t0, srcIn, d, extra));
}
/** 지도만 바꾸고 길이가 달라지면 뒤를 당기거나 민다. */
export function setMap(q: Seq, id: Id, m: Seg[], rip = true, follow = true): Seq {
  const { track: t, clip: c } = get(q, id), d = mapDur(m) - durOf(c); if (!m.length || mapDur(m) <= 0) throw new EditError('길이가 0인 클립은 만들 수 없습니다');
  if (rip) return withClip(ripple(q, t.id, endOf(c), d, follow), { ...c, map: m });
  const nx = t.clips.find(x => x.start >= endOf(c)); if (d > 0 && nx && c.start + mapDur(m) > nx.start) m = sliceMap(m, 0, nx.start - c.start); return withClip(q, { ...c, map: m });
}
export const setSpeed = (q: Seq, id: Id, f: number, rip = true): Seq => { const { clip: c } = get(q, id); return setMap(q, id, speedMap(c.map, f, t => snapLen(t, q.rate)), rip); };
export const snapLen = (t: Tick, r: Rate): Tick => { const L = frameLen(r); return Math.max(1, Math.round(t / L)) >= 1 ? frameStart(Math.max(1, Math.round(t / L)), r) : t; };
export const reverse = (q: Seq, id: Id): Seq => { const { clip: c } = get(q, id); return withClip(q, { ...c, map: reverseMap(c.map) }); };
export const freeze = (q: Seq, id: Id, at: Tick, d: Tick, rip = true, fr?: Frames): Seq => { const { clip: c } = get(q, id); const u = at - c.start; if (u < 0 || u >= durOf(c)) throw new EditError('재생 위치가 클립 밖입니다'); const p = srcAt(c.map, u); return setMap(q, id, freezeMap(c.map, u, d, fr ? fr.pts[pickFrame(fr, p.t, p.rev)] : undefined), rip); };
/** 순간 정지 + 길이 보상: 멈춘 만큼 뒤 구간을 빠르게 해 다음 강박 위치를 지킨다. */
export function hitStop(q: Seq, id: Id, at: Tick, d: Tick, recover: Tick, fr?: Frames): Seq {
  const { clip: c } = get(q, id), D = durOf(c), u = at - c.start; if (u < 0 || u >= D) throw new EditError('재생 위치가 클립 밖입니다'); if (!recover) return freeze(q, id, at, d, true, fr);
  const end = Math.min(D, u + d + recover), body = end - u - d; if (body <= 0) throw new EditError('회복 구간이 너무 짧습니다'); const p = srcAt(c.map, u); const mid = sliceMap(c.map, u, end);
  return withClip(q, { ...c, map: [...(u ? sliceMap(c.map, 0, u) : []), seg(d, fr ? fr.pts[pickFrame(fr, p.t, p.rev)]! : p.rev ? p.t - 1 : p.t, 0), ...speedMap(mid, (end - u) / body), ...(end < D ? sliceMap(c.map, end, D) : [])] });
}
export const loop = (q: Seq, id: Id, n: number, rip = true): Seq => setMap(q, id, loopMap(get(q, id).clip.map, n), rip);
export const pingpong = (q: Seq, id: Id, n: number, rip = true): Seq => setMap(q, id, pingpongMap(get(q, id).clip.map, n, frameLen(q.rate)), rip);
export const stutter = (q: Seq, id: Id, a: Tick, b: Tick, n: number, rip = true): Seq => { const { clip: c } = get(q, id); return setMap(q, id, stutterMap(c.map, a - c.start, b - c.start, n), rip); };

export function duplicate(q: Seq, id: Id): { seq: Seq; id: Id } { const { track: t, clip: c } = get(q, id); const n = { ...sliceClip(c, 0, durOf(c), true), start: endOf(c) }; return { seq: place(q, t.id, n, 'insert'), id: n.id }; }
export const group = (q: Seq, ids: Id[], g = uid('g')): Seq => ({ ...q, tracks: q.tracks.map(t => ({ ...t, clips: t.clips.map(c => (ids.includes(c.id) ? { ...c, group: g } : c)) })) });
export const ungroup = (q: Seq, g: Id): Seq => ({ ...q, tracks: q.tracks.map(t => ({ ...t, clips: t.clips.map(c => { if (c.group !== g) return c; const { group: _, ...r } = c; return r; }) })) });
export const editClip = (q: Seq, id: Id, f: (c: Clip) => Clip): Seq => withClip(q, f(get(q, id).clip));

/** 점프 컷: 출력 상대가 아니라 타임라인 [a,b)를 덜어 내고 붙인다. */
export function cutOut(q: Seq, trackId: Id, a: Tick, b: Tick, follow = true): Seq { const t = clearRange(track(q, trackId), a, b); return ripple(withTrack(q, t), trackId, b, a - b, follow); }

/** 작품의 a–b만 남기고 맨 앞으로 당긴다. 그림·소리·음악·글자를 모든 줄에서 같은 자리에서 자르므로 춤과 음악의 어긋남이 생기지 않는다. */
export function crop(q: Seq, a: Tick, b: Tick): Seq {
  if (b <= a) throw new EditError('남길 구간이 없습니다'); const out = q.tracks.find(t => (t.lock || t.clips.some(c => c.lock)) && t.clips.some(c => (t.lock || c.lock) && (a > 0 || endOf(c) > b))); if (out) throw new EditError(`‘${out.name}’ 줄이 잠겨 있습니다. 잠금을 푼 뒤에 다시 해 주세요`);
  const mv = (t: Tick) => t - a, E = Number.MAX_SAFE_INTEGER; const o: Seq = { ...q, tracks: q.tracks.map(t => { const x = clearRange(clearRange(t, b, E), 0, a); return { ...x, clips: x.clips.map(c => ({ ...c, start: c.start - a })), gain: shiftAll(x.gain, -a), pan: shiftAll(x.pan, -a), fx: shiftAll(x.fx, -a), ...(x.afx ? { afx: shiftAll(x.afx, -a) } : {}) }; }), markers: q.markers.filter(m => m.t >= a && m.t <= b).map(m => ({ ...m, t: mv(m.t) })), holds: q.holds.flatMap(h => (h.b > a && h.a < b ? [{ ...h, a: Math.max(0, mv(h.a)), b: Math.min(b, h.b) - a }] : [])), ...(q.afx ? { afx: shiftAll(q.afx, -a) } : {}), ...(q.gain !== undefined ? { gain: shiftAll(q.gain, -a) } : {}) };
  if (q.grid && a) o.grid = { ...q.grid, beats: q.grid.beats.map(mv) }; return o;
}
/** 그림이 끝나는 곳. 소리만 더 길면 그 뒤는 검은 화면이 된다. */
export const picEnd = (q: Seq): Tick => q.tracks.reduce((m, t) => (t.kind === 'video' && t.on && t.role !== 'fx' ? t.clips.reduce((n, c) => (c.kind === 'adjust' ? n : Math.max(n, endOf(c))), m) : m), 0);

/** 찍은 화면(영상·사진·묶음)이 끝나는 자리. 글자나 도형만 남은 뒤쪽은 세지 않는다. */
export const shotEnd = (q: Seq): Tick => q.tracks.reduce((m, t) => (t.kind === 'video' && t.on ? t.clips.reduce((n, c) => (c.kind === 'media' || c.kind === 'seq' ? Math.max(n, endOf(c)) : n), m) : m), 0);
/** 글자처럼 얹는 것은 화면이 끝난 뒤까지 삐져나와 검은 꼬리를 만들지 않게 줄이고, 끝에서 near도 모자라지 않으면 끝까지 채운다(마지막 몇 장만 비지 않게). 화면이 least도 남지 않은 자리에 놓으면(끝난 뒤의 자막 화면) 그대로 둔다. */
export const within = (q: Seq, T: Tick, D: Tick, least = sec(0.7), near = sec(0.2)): Tick => { const E = floorFrame(shotEnd(q), q.rate); return E - T >= least && T + D > E - near ? E - T : D; };

/** 소리 선행·잔류(J/L 컷): 뒤 클립의 소리를 lead만큼 먼저, 앞 클립의 소리를 tail만큼 늦게 끝낸다. */
export function jl(q: Seq, id: Id, lead?: Tick, tail?: Tick): Seq { return editClip(q, id, c => ({ ...c, aud: { ...(c.aud ?? AUD), ...(lead !== undefined ? { lead } : {}), ...(tail !== undefined ? { tail } : {}) } })); }

// ── 멀티캠 ────────────────────────────────────────────────────
export const setOf = (p: Project, id?: Id): SyncSet | undefined => p.sets.find(s => s.id === id);
export const toPerf = (m: { s0: Tick; p0: Tick; ratio: number }, s: Tick): Tick => Math.round(m.p0 + (s - m.s0) * m.ratio);
export const toSrc = (m: { s0: Tick; p0: Tick; ratio: number }, t: Tick): Tick => Math.round(m.s0 + (t - m.p0) / m.ratio);
/** 클립이 공연 시각 [t0,t1)을 보여 주도록 앵글 원본을 지정한다. 소리는 바꾸지 않는다. */
export function angleClip(p: Project, set: SyncSet, asset: Id, t0: Tick, d: Tick, start: Tick, base?: Clip): Clip {
  const m = need(set.members.find(x => x.asset === asset), '묶음에 없는 앵글입니다'), a = need(assetOf(p, asset), '원본이 없습니다'); const s = toSrc(m, t0);
  const c = mediaClip(a, start, 0, d, { set: set.id }); /* 옛 카메라의 그림에서 잰 자리로 미는 움직임은 새 카메라에서는 엉뚱한 곳을 비춘다. 무엇을 따라가던 것인지 적혀 있으면(aim) 화면 쪽에서 다시 재고, 적혀 있지 않으면 가운데에 둔다 */ const tf = base && base.asset !== asset && !base.aim && (isCurve(base.tf.x) || isCurve(base.tf.y)) ? { ...base.tf, x: 0, y: 0 } : base?.tf;
  return { ...(base ? { ...base, id: uid('c'), asset, name: m.name || a.name, tf: tf! } : { ...c, name: m.name || a.name }), start, map: [seg(d, s, 1 / m.ratio)], set: set.id };
}
/** 같은 순간들을 다른 카메라로 보는 시간 길. 느리게 하거나 멈춘 것도 그대로 이어진다 */
export function angleMap(set: SyncSet, base: Clip, asset: Id): Seg[] { const a = need(set.members.find(x => x.asset === base.asset), '묶음에 없는 앵글입니다'), b = need(set.members.find(x => x.asset === asset), '묶음에 없는 앵글입니다'), k = a.ratio / b.ratio; return base.asset === asset ? base.map : base.map.map(g => ({ ...g, s: toSrc(b, toPerf(a, g.s)), v0: g.v0 * k, v1: g.v1 * k })); }
export const perfAt = (set: SyncSet, c: Clip, at: Tick): Tick => { const m = need(set.members.find(x => x.asset === c.asset), '묶음에 없는 앵글입니다'); return toPerf(m, srcAt(c.map, at - c.start).t); };
/** at부터(또는 [at,to)만) 다른 앵글로 바꾼다. 같은 공연 시각을 이어 보여 준다. */
export function switchAngle(p: Project, q: Seq, trackId: Id, at: Tick, asset: Id, to?: Tick): Seq {
  const t = track(q, trackId); const c = need(t.clips.find(x => x.start <= at && at < endOf(x)), '재생 위치에 클립이 없습니다'); const set = need(setOf(p, c.set), '여러 카메라 묶음이 아닙니다'); if (c.asset === asset && to === undefined) return q;
  /* 그 카메라가 찍지 않은 시각은 지금 화면을 그대로 둔다 */ const m = need(set.members.find(x => x.asset === asset), '묶음에 없는 앵글입니다'), len = assetOf(p, asset)?.dur, e = frameLen(q.rate); let end = Math.min(to ?? endOf(c), endOf(c)); if (len) { /* 느리게 한 컷도 있으므로 한 장씩 짚어 본다 */ const map = angleMap(set, c, asset), ok = (T: Tick): boolean => { const s = srcAt(map, T - c.start).t; return s >= -e / 2 && s <= len + e / 2; }; let a = at; while (a < end && !ok(a)) a = floorFrame(a, q.rate) + e; let b = a; while (b < end && ok(Math.min(end, b + e))) b += e; at = a === at ? at : ceilFrame(a, q.rate); end = b >= end ? end : floorFrame(b + e / 4, q.rate); if (end - at < e / 2) throw new EditError(`이 시각에는 ${m.name || '그 카메라'}의 영상이 없습니다`); } if (c.asset === asset && end === endOf(c) && at === c.start) return q; const base = sliceClip(c, at - c.start, end - c.start, true), n: Clip = { ...angleClip(p, set, asset, perfAt(set, c, at), end - at, at, base), map: angleMap(set, base, asset) }; if (c.aud) n.aud = c.aud; const u = clearRange(t, at, end); return mergeAngles(withTrack(q, { ...u, clips: sortClips([...u.clips, n]) }), trackId);
}
/** 같은 원본이 이어지면 하나로 합친다. */
export function mergeAngles(q: Seq, trackId: Id, /** 이 사이의 이음매만 합친다 */ a = -Infinity, b = Infinity): Seq {
  const t = q.tracks.find(x => x.id === trackId)!; const o: Clip[] = [];
  for (const c of t.clips) { const p = o[o.length - 1]; if (p && c.start > a && c.start < b && p.asset === c.asset && p.set === c.set && endOf(p) === c.start && !c.tin && !p.tout && p.map.length === 1 && c.map.length === 1 && p.map[0]!.v0 === c.map[0]!.v0 && Math.abs(srcAt(p.map, durOf(p)).t - c.map[0]!.s) <= 2 && JSON.stringify([p.fx, p.tf]) === JSON.stringify([c.fx, c.tf])) o[o.length - 1] = { ...p, map: [seg(durOf(p) + durOf(c), p.map[0]!.s, p.map[0]!.v0)] }; else o.push(c); }
  return withTrack(q, { ...t, clips: o });
}

/** 원본 프레임이 한 번씩 순서대로 나오게 프레임 속도를 다시 해석한다. */
export function reinterpret(frames: Frames, to: Rate): { frames: Frames; dur: Tick } { const n = frames.pts.length; return { frames: { pts: Float64Array.from({ length: n }, (_, i) => frameStart(i, to)), end: frameStart(n, to), tol: 0 }, dur: frameStart(n, to) }; }
export const frameList = (c: Clip, f: Frames, r: Rate): number[] => { const D = durOf(c), o: number[] = []; for (let i = 0, s = 0; ; i++) { s = frameStart(i, r); if (s >= D) break; const p = srcAt(c.map, s); o.push(pickFrame(f, p.t, p.rev)); } return o; };
export { frameDur, floorFrame, sameRate };
