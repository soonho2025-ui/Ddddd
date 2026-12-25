/** 시킨 일이 이루어진 곳을 보여 준다: 재생 위치를 바뀐 자리로 옮기는 규칙 */
import { test } from 'node:test'; import assert from 'node:assert/strict';
import * as M from '../../src/core/model.ts'; import * as O from '../../src/core/ops.ts'; import { changed, follow, lookTo } from '../../src/core/seen.ts'; import { TPS, rate, sec } from '../../src/core/time.ts';
const F = (n: number): number => Math.round((n * TPS) / 30), s2 = (l: [number, number][]): number[][] => l.map(([a, b]) => [Math.round((a / TPS) * 100) / 100, Math.round((b / TPS) * 100) / 100]);
/** 카메라 둘을 엮은 여섯 컷(2초씩)과 앞부분의 제목 */
const show = () => {
  M.seedIds('s'); const cam = (id: string) => ({ id, kind: 'video', name: id, dur: sec(60), w: 1280, h: 720, rate: rate(30), audio: true }) as unknown as M.Asset, A = cam('a'), B = cam('b');
  const clips = [0, 1, 2, 3, 4, 5].map(i => M.mediaClip(i % 2 ? B : A, sec(i * 2), sec(i * 2 + 1), sec(2))), text = { ...M.genClip('text', 0, sec(3), { type: 'title', p: { text: '제목' } }), tag: '제목' } as M.Clip;
  const q0 = M.newSeq('시험', 1920, 1080, rate(30)), q: M.Seq = { ...q0, tracks: [M.newTrack('video', '화면', 'program', clips), M.newTrack('video', '글자', 'text', [text])] }; return { q, id: clips.map(c => c.id), p: { ...M.newProject('시험'), assets: [A, B], seqs: [q] } as M.Project };
};
const fx = (type: string) => M.newFx(type, {});
test('[N21] 다른 컷만 바뀌면 그 컷으로 간다', () => {
  const { q, id } = show(), n = O.editClip(q, id[5]!, c => ({ ...c, fx: [fx('bw')] })); assert.deepEqual(s2(changed(q, n)), [[10, 12]]); const T = lookTo(q, n, sec(5)); assert.ok(T >= sec(10) && T < sec(12), String(T / TPS)); assert.equal(lookTo(q, n, sec(11)), sec(11), '이미 보고 있으면 그대로');
});
test('[N21] 한 클립의 앞부분만 바뀌면 나뉜 앞쪽으로 간다', () => {
  const { q, id } = show(), r = O.split(q, id[2]!, sec(5)), n = O.editClip(r.seq, r.left, c => ({ ...c, fx: [fx('bw')] })); assert.deepEqual(s2(changed(q, n)), [[4, 5]]); const T = lookTo(q, n, sec(5.5)); assert.ok(T >= sec(4) && T < sec(5));
  /* 나누기만 한 것은 바뀐 것이 아니다 */ assert.deepEqual(changed(q, r.seq), []); assert.equal(lookTo(q, r.seq, sec(5.5)), sec(5.5));
});
test('[N21] 앞의 컷을 지우면 보던 장면을 따라간다', () => {
  const { q, id } = show(), n = O.remove(q, [id[0]!], true); assert.deepEqual(changed(q, n), []); assert.equal(lookTo(q, n, sec(5)), sec(3)); /* 보던 컷을 지우면 그 자리에 머문다 */ const m = O.remove(q, [id[2]!], true); assert.equal(lookTo(q, m, sec(5)), sec(5));
  /* 끝을 잘라 보던 장면이 없어지면 작품 안에 머문다 */ const e = O.crop(q, 0, sec(3)); assert.ok(lookTo(q, e, sec(11)) < sec(3)); assert.ok(follow(q, e, sec(11)) >= sec(3) - F(1));
});
test('[N21] 글자를 넣거나 지우거나 다른 데로 옮기면 그 자리를 보여 준다', () => {
  const { q } = show(), t = q.tracks[1]!, one = { ...t.clips[0]!, id: 'new', start: sec(8), gen: { type: 'title', p: { text: '새 글자' } } } as M.Clip, n = { ...q, tracks: [q.tracks[0]!, { ...t, clips: [...t.clips, one] }] }; assert.deepEqual(s2(changed(q, n)), [[8, 11]]); assert.ok(lookTo(q, n, sec(5)) >= sec(8)); const gone = { ...q, tracks: [q.tracks[0]!, { ...t, clips: [] }] }; assert.deepEqual(s2(changed(q, gone)), [[0, 3]]); assert.ok(lookTo(q, gone, sec(5)) < sec(3));
});
test('[N21] 빠르기와 전환은 달라진 토막만 친다', () => {
  const { q, id, p } = show(), slow = O.setSpeed(q, id[4]!, 0.5, true); assert.deepEqual(s2(changed(q, slow)), [[8, 12]]); const tr = O.editClip(q, id[3]!, c => ({ ...c, tin: { type: 'dissolve', dur: sec(0.4), align: 'center', p: {} } })); assert.deepEqual(s2(changed(q, tr)), [[5.8, 6.4]]); const T = lookTo(q, tr, sec(1)); assert.ok(T >= sec(5.8) && T <= sec(6.4)); void p;
});
test('[N21] 짧은 옆 컷에 막히지 않고 바라는 길이로 넓힌다', () => {
  const { q, id, p } = show(), D = (x: M.Seq, i: string): number => M.durOf(M.findClip(x, i)!.clip) / TPS, all = (x: M.Seq): number => M.seqEnd(x) / TPS, least = sec(0.4);
  const a = O.cover(p, q, id[5]!, 'head', sec(1), least); assert.equal(D(a.q, id[5]!), 3); assert.equal(D(a.q, id[4]!), 1); assert.equal(a.n, 0); assert.equal(all(a.q), 12);
  /* 0.2초만 남을 바에는 통째로 덮는다 */ const b = O.cover(p, q, id[5]!, 'head', sec(1.9), least); assert.equal(D(b.q, id[5]!), 4); assert.equal(b.n, 1); assert.equal(M.findClip(b.q, id[4]!), undefined); assert.equal(all(b.q), 12); /* 0.35초 남을 때는 0.4초를 남기는 쪽이 가깝다 */ const c = O.cover(p, q, id[5]!, 'head', sec(1.65), least); assert.ok(Math.abs(D(c.q, id[5]!) - 3.6) < 1e-6); assert.equal(c.n, 0);
  /* 여러 컷을 덮고, 원본이 모자라면 거기까지 */ const e = O.cover(p, q, id[0]!, 'tail', sec(5), least); assert.equal(D(e.q, id[0]!), 7); assert.equal(e.n, 2); assert.equal(all(e.q), 12); const h = O.cover(p, q, id[1]!, 'head', sec(9), least); assert.equal(D(h.q, id[1]!), 4); assert.equal(h.n, 1);
  /* 덮은 뒤에도 남은 컷은 같은 때에 같은 장면을 보여 준다 */ const k = M.findClip(e.q, id[3]!)!.clip; assert.equal(k.start, sec(7)); assert.equal(k.map[0]!.s, sec(8));
});
