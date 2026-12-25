import { test } from 'node:test'; import assert from 'node:assert/strict';
import * as M from '../../src/core/model.ts'; import * as O from '../../src/core/ops.ts'; import { TPS, rate, sec } from '../../src/core/time.ts'; import { srcAt } from '../../src/core/speed.ts'; import { oneEar, wearSong } from '../../src/audio/ops.ts';
/** 함께 찍은 카메라 셋. 켠 때가 서로 다르다(가: 0초, 나: 0.4초 늦게, 다: 1.1초 일찍) */
const show = (dur: Record<string, number> = {}) => {
  M.seedIds('e'); const cam = (id: string) => ({ id, kind: 'video', name: id, dur: sec(dur[id] ?? 60), w: 1280, h: 720, rate: rate(30), audio: true }) as unknown as M.Asset, A = cam('a'), B = cam('b'), C = cam('c'), q0 = M.newSeq('시험', 1920, 1080, rate(30));
  const set = { id: 'set', name: '세 대', ref: 'a', members: [{ asset: 'a', name: 'a', s0: 0, p0: 0, ratio: 1 }, { asset: 'b', name: 'b', s0: 0, p0: sec(0.4), ratio: 1 }, { asset: 'c', name: 'c', s0: 0, p0: -sec(1.1), ratio: 1 }] } as unknown as M.SyncSet;
  const c = { ...M.mediaClip(A, 0, sec(2), sec(12)), set: 'set' } as M.Clip, q: M.Seq = { ...q0, tracks: [M.newTrack('video', '화면', 'program', [{ ...c, aud: { ...M.AUD, on: true, gain: -2, fi: sec(0.1), fo: sec(0.3) } }])] }; return { p: { ...M.newProject('시험'), assets: [A, B, C], sets: [set], seqs: [q] } as M.Project, q };
};
const prog = (q: M.Seq) => q.tracks.find(t => t.role === 'program')!.clips, live = (q: M.Seq) => q.tracks.filter(t => t.role === 'live').flatMap(t => t.clips), cutTo = (p: M.Project, q: M.Seq, a: number, id: string, b?: number) => O.switchAngle(p, q, q.tracks[0]!.id, sec(a), id, b === undefined ? undefined : sec(b));
test('[N70] 카메라를 바꿔도 소리는 전에 들리던 카메라의 것으로 끊기지 않는다', () => {
  const { p, q } = show(), x = cutTo(p, q, 4, 'b', 8), r = oneEar(p, q, x)!; assert.ok(r); assert.equal(r.of, 'a'); assert.equal(prog(x).length, 3); assert.deepEqual(prog(r.q).map(c => c.asset), ['a', 'b', 'a']); assert.ok(prog(r.q).every(c => !c.aud!.on), '화면 클립의 소리는 꺼진다');
  const l = live(r.q); assert.equal(l.length, 1); assert.equal(l[0]!.start, 0); assert.equal(M.durOf(l[0]!), sec(12)); assert.equal(l[0]!.aud!.on, true); assert.equal(l[0]!.aud!.gain, -2); assert.equal(l[0]!.aud!.fi, sec(0.1)); assert.equal(l[0]!.aud!.fo, sec(0.3));
  for (const t of [0, 3, 5, 11]) assert.ok(Math.abs(srcAt(l[0]!.map, sec(t)).t - sec(2 + t)) < TPS / 1000, `${t}초의 소리는 a의 ${2 + t}초`); assert.equal(oneEar(p, x, r.q), null, '두 번 하지 않는다');
});
test('[N70] 전에 들리던 카메라가 끝까지 담지 못했으면 통째로 담은 카메라의 소리를 쓴다', () => {
  const { p, q } = show(); const p1 = { ...p, assets: p.assets.map(a => (a.id === 'a' ? { ...a, dur: sec(14) } : a.id === 'b' ? { ...a, dur: sec(9) } : a)) }, x = cutTo(p1, q, 5, 'c'); const r = oneEar(p1, q, x)!; assert.equal(r.of, 'a'); /* a는 딱 14초까지 */
  const p2 = { ...p1, assets: p1.assets.map(a => (a.id === 'a' ? { ...a, dur: sec(9) } : a)) }, q2 = { ...x }, z = oneEar(p2, q, q2)!; assert.equal(z.of, 'c'); const l = live(z.q)[0]!; assert.ok(Math.abs(srcAt(l.map, 0).t - sec(3.1)) < TPS / 1000, 'c는 1.1초 먼저 켰다');
});
test('[N70] 느리게 도는 장면도 같은 빠르기의 소리로 잇고, 원본 빠르기가 다른 카메라도 맞춘다', () => {
  const { p, q } = show(); const p1 = { ...p, sets: p.sets.map(s => ({ ...s, members: s.members.map(m => (m.asset === 'b' ? { ...m, ratio: 1.001 } : m)) })) } as M.Project, q1 = O.setSpeed(q, prog(q)[0]!.id, 0.5, true), x = cutTo(p1, q1, 6, 'b', 12), r = oneEar(p1, q1, x)!; assert.ok(r); const l = live(r.q)[0]!; assert.equal(l.map.length, 1); assert.ok(Math.abs(l.map[0]!.v0 - 0.5) < 1e-6); assert.ok(Math.abs(srcAt(l.map, sec(9)).t - sec(6.5)) < TPS / 1000);
});
test('[N70] 일부러 앞뒤로 늘인 소리, 카메라를 바꾸지 않은 편집, 소리를 끈 영상은 그대로 둔다', () => {
  const { p, q } = show(), x = cutTo(p, q, 4, 'b', 8), j = O.jl(x, prog(x)[1]!.id, sec(0.3), 0); assert.equal(oneEar(p, q, j), null); assert.equal(oneEar(p, q, O.splitAll(q, sec(5))), null); const off = { ...q, tracks: q.tracks.map(t => ({ ...t, clips: t.clips.map(c => ({ ...c, aud: { ...c.aud!, on: false } })) })) }; assert.equal(oneEar(p, off, cutTo(p, off, 4, 'b', 8)), null);
  /* 카메라마다 소리를 따로 쓰기로 해 둔 작품에서 다른 것을 고쳐도 건드리지 않는다 */ assert.equal(oneEar(p, x, { ...x, tracks: x.tracks.map(t => ({ ...t, clips: t.clips.map(c => ({ ...c, fx: [M.newFx('glow', {})] })) })) }), null);
});
test('[D12-05][N43] 춤이 조금 지나서 시작해도 새 노래의 앞이 조용해지지 않는다', () => {
  const song = (n: number, at = 0) => { const beats = Array.from({ length: n }, (_, i) => sec(at + (i * 60) / 128)), bar = beats.map((_, i) => i); return { beats, bars: bar.filter(i => i % 4 === 0), phrases: bar.filter(i => i % 8 === 0) } as unknown as M.Grid; }, g = { ...song(33), phrases: [4, 12, 20, 28] } as M.Grid;
  const w = wearSong(g, song(34), sec(16.5), sec(15))!; assert.equal(w.start, 0); assert.equal(w.j0, 4, '구절이 안 되면 마디 첫머리에서'); assert.ok(!w.short); const long = wearSong(g, song(200), sec(100), sec(15))!; assert.equal(long.start, 0); assert.equal(long.j0 % 8, 0, '넉넉하면 구절 첫머리에서');
});
import { seqGrid, tempoOf } from '../../src/core/tempo.ts';
test('[D01-01][N70] 컷이 박에서 몇 밀리초 비껴 나도 그 자리의 박과 마디가 사라지지 않는다', () => {
  M.seedIds('g'); const beats = Array.from({ length: 33 }, (_, i) => sec(0.5 + i * 0.46875)), g = { beats, bars: beats.flatMap((_, i) => (i % 4 === 3 ? [i] : [])), phrases: beats.flatMap((_, i) => (i % 8 === 3 ? [i] : [])), sections: [{ beat: 0, name: '벌스' }, { beat: 19, name: '후렴' }], bpm: 128 } as unknown as M.Grid;
  const song = { id: 's', kind: 'audio', name: 's', dur: sec(16), audio: true, grid: g } as unknown as M.Asset, q0 = M.newSeq('시험', 1920, 1080, rate(30)), whole = { ...q0, tracks: [M.newTrack('audio', '음악', 'music', [M.mediaClip(song, 0, sec(0.5), sec(15))])] } as M.Seq, p = { ...M.newProject('시험'), assets: [song], seqs: [whole] } as M.Project, full = seqGrid(p, whole)!; assert.equal(full.beats.length, 32);
  /* 네 박 뒤, 여덟 박 뒤, 열한 박 뒤에서 네 박씩 덜어 낸다. 자르는 자리는 프레임에 맞춘다 */ for (const at of [4, 7, 8, 11, 15, 16]) { const f = (t: number) => Math.round((t / TPS) * 30) * (TPS / 30), a = f(full.beats[at]!), b = f(full.beats[at + 4]!);
    const [l, r] = [O.sliceClip(whole.tracks[0]!.clips[0]!, 0, a), O.sliceClip(whole.tracks[0]!.clips[0]!, b, sec(15), true)], y = { ...whole, tracks: [{ ...whole.tracks[0]!, clips: [l, { ...r, start: a }] }] } as M.Seq, z = seqGrid(p, y)!, d = z.beats.slice(1).map((t, i) => (t - z.beats[i]!) / TPS); assert.equal(z.beats.length, 28, `${at}박에서`); assert.ok(d.every(v => Math.abs(v - 0.46875) < 0.035), `${at}박에서 ${d.map(v => v.toFixed(3))}`);
    assert.deepEqual(z.bars, z.beats.flatMap((_, i) => (i % 4 === 3 ? [i] : [])), `마디 ${at}`); assert.ok(Math.abs(tempoOf(z) - 128) < 0.6, `${tempoOf(z)}`); assert.equal(z.sections!.at(-1)!.name, '후렴'); }
});
test('[D01-01] 마디가 어긋나는 자리에서 이으면 뒤에 이어지는 노래의 마디를 따른다', () => {
  M.seedIds('h'); const beats = Array.from({ length: 33 }, (_, i) => sec(i * 0.5)), song = { id: 's', kind: 'audio', name: 's', dur: sec(16.5), audio: true, grid: { beats, bars: beats.flatMap((_, i) => (i % 4 ? [] : [i])), bpm: 120 } } as unknown as M.Asset, q0 = M.newSeq('시험', 1920, 1080, rate(30)), a = M.mediaClip(song, 0, 0, sec(3)), b = M.mediaClip(song, sec(3), sec(4), sec(8)), q = { ...q0, tracks: [M.newTrack('audio', '음악', 'music', [a, b])] } as M.Seq, p = { ...M.newProject('시험'), assets: [song], seqs: [q] } as M.Project, g = seqGrid(p, q)!;
  assert.equal(g.beats.length, 22); assert.deepEqual(g.bars, [0, 4, 6, 10, 14, 18]);
});
