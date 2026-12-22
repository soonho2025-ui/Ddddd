import { test } from 'node:test';
import assert from 'node:assert/strict';
import { RATES, frameAt, frameLen, frameStart, ms, rate, sec, toSec, toSample, parseTimecode } from '../../src/core/time.ts';
import * as M from '../../src/core/model.ts';
import * as O from '../../src/core/ops.ts';
import * as T from '../../src/core/tempo.ts';
import { cfrFrames, pickFrame, srcAt, mapDur } from '../../src/core/speed.ts';

M.seedIds('t');
const R30 = RATES['30'], F = (n: number, r = R30) => frameStart(n, r);
const asset = (name: string, d: number, r = R30, extra: Partial<M.Asset> = {}): M.Asset => ({ id: name, kind: 'video', name, dur: d, w: 1920, h: 1080, rate: r, audio: { sr: 48000, ch: 2 }, src: {}, ...extra });
function setup(assets: M.Asset[], clips: M.Clip[], r = R30) { const q = M.newSeq('q', 1920, 1080, r); q.tracks[0]!.clips = clips; const p = M.newProject('p', q); p.assets = assets; return { p, q, t: q.tracks[0]!.id }; }
/** 출력 n번 프레임에 보이는 [원본, 원본 프레임] */
const see = (p: M.Project, q: M.Seq, n: number, track = 0, r = q.rate): string => { const t = F(n, r), c = M.clipAt(q.tracks[track]!, t); if (!c) return '-'; const a = M.assetOf(p, c.asset)!; const s = srcAt(c.map, t - c.start); return `${a.name}${pickFrame(cfrFrames(Math.round(toSec(a.dur) * (a.rate!.num / a.rate!.den)), a.rate!), s.t, s.rev)}`; };
const starts = (q: M.Seq, k = 0) => q.tracks[k]!.clips.map(c => toSec(c.start));
const lens = (q: M.Seq, k = 0) => q.tracks[k]!.clips.map(c => frameAt(M.durOf(c), q.rate));

test('[D01-01] 1.020초 탭, 지연 20ms → 48000번 표본', () => assert.equal(toSample(T.gridFromTaps([sec(1.02)], ms(20)).beats[0]!), 48000));
test('[D01-03] 120 BPM 4박 뒤 60 BPM: 5번째 박 2초, 6번째 박 3초', () => { const g = T.gridFromTempo([{ beats: 4, bpm: 120 }, { beats: 99, bpm: 60 }], 0, sec(10)); assert.deepEqual([toSec(g.beats[4]!), toSec(g.beats[5]!)], [2, 3]); });
test('[D01-04] 31번 프레임 컷이 1초 박(허용 50ms)에 맞춰 30번이 된다', () => { assert.equal(frameAt(T.snapCut(F(31), [0, sec(1)], ms(50), R30), R30), 30); assert.equal(frameAt(T.snapCut(F(33), [0, sec(1)], ms(50), R30), R30), 33); });
test('[D01-05] 박 0·0.5·1.5초의 ½박 컷은 60fps 15·60번', () => assert.deepEqual(T.offbeatCuts([0, sec(0.5), sec(1.5)], 0.5, RATES['60']).map(t => frameAt(t, RATES['60'])), [15, 60]));
test('[D01-06] 3번째 박이 첫 온마디면 두 번째 마디는 7번째 박', () => assert.equal(T.gridFromTempo([{ beats: 16, bpm: 120 }], 0, sec(8), 4, 2).bars[1]! + 1, 7));
test('[D01-07] 8·8·4카운트의 내부 전환은 9·17번째 박', () => assert.deepEqual(T.phraseBreaks([8, 8, 4]).map(b => b + 1), [9, 17]));
test('[D01-08] 100ms 차이 −6·−12dBFS 중 −6만 남는다', () => assert.deepEqual(T.pickAccents([{ t: sec(1), db: -6 }, { t: sec(1.1), db: -12 }, { t: sec(3), db: -20 }], -15, ms(150)).map(x => x.db), [-6]));
test('[D01-09] 단어 2초에 동작 2.2초를 연결', () => { const a = asset('A', sec(10)); let { p, q } = setup([a], [M.mediaClip(a, 0, 0, sec(5))]); q = O.slip(p, q, q.tracks[0]!.clips[0]!.id, sec(2.2) - sec(2)); assert.equal(srcAt(q.tracks[0]!.clips[0]!.map, sec(2)).t, sec(2.2)); assert.equal(see(p, q, 60), 'A66'); });
test('[D01-10] 25fps 4초 강박 200ms 선행 → 95번', () => assert.equal(frameAt(T.leadCut(sec(4), ms(200), RATES['25']), RATES['25']), 95));
test('[D01-11] 2·1박 두 번 → 1, 1.5, 2.5, 3초', () => { const g = T.gridFromTempo([{ beats: 99, bpm: 120 }], 0, sec(9)); assert.deepEqual(T.patternCuts(g, 0, [2, 1], 2, R30).map(toSec), [1, 1.5, 2.5, 3]); });
test('[D01-12] 6초에 끝나는 4·2·1박 → 2.5, 4.5, 5.5초', () => { const g = T.gridFromTempo([{ beats: 99, bpm: 120 }], 0, sec(9)); assert.deepEqual(T.tighteningCuts(g, sec(6), [4, 2, 1], R30).map(toSec), [2.5, 4.5, 5.5]); });
test('[D01-13] 2~6초 고정 뒤 1초 컷: 3·4·5초에 경계 없음', () => { const a = asset('A', sec(8)); let { q } = setup([a], [M.mediaClip(a, 0)]); const cuts = T.cleanCuts([1, 2, 3, 4, 5, 6, 7].map(sec), [{ a: sec(2), b: sec(6) }], 0, R30); q = O.splitMany(q, q.tracks[0]!.clips[0]!.id, cuts); assert.deepEqual(starts(q), [0, 1, 2, 6, 7]); });

test('[D02-01] 59번은 빨강만, 60번은 파랑만', () => { const a = asset('R', sec(5)), b = asset('B', sec(5)); const { p, q } = setup([a, b], [M.mediaClip(a, 0, 0, F(60)), M.mediaClip(b, F(60), 0, F(60))]); assert.equal(see(p, q, 59)[0], 'R'); assert.equal(see(p, q, 60)[0], 'B'); });
test('[D02-02] 30~49번을 덜어 내면 29·30번에 원본 29·50번', () => { const a = asset('A', sec(5)); let { p, q, t } = setup([a], [M.mediaClip(a, 0)]); q = O.cutOut(q, t, F(30), F(50)); assert.deepEqual([see(p, q, 29), see(p, q, 30)], ['A29', 'A50']); assert.equal(frameAt(M.seqEnd(q), R30), 130); });
test('[D02-10·D02-11·D02-13] 컷인·컷어웨이·교차 편집은 뒤 시각을 밀지 않는다', () => {
  const f = asset('F', sec(20)), g = asset('G', sec(20)), h = asset('H', sec(20)); let { p, q } = setup([f, g, h], [M.mediaClip(f, 0)]);
  p.sets = [{ id: 'S', name: '무대', ref: 'F', members: ['F', 'G', 'H'].map(asset => ({ asset, name: asset, s0: 0, p0: 0, ratio: 1 })) }]; q = M.mapClips(q, c => ({ ...c, set: 'S' })); const T0 = q.tracks[0]!.id; const music = q.tracks[3]!.clips;
  let a = O.switchAngle(p, q, T0, sec(2), 'G', sec(3)); assert.equal(see(p, a, 75), 'G75'); assert.equal(see(p, a, 90), 'F90'); assert.equal(M.seqEnd(a), sec(20));
  a = O.switchAngle(p, q, T0, sec(2), 'H', sec(4)); assert.equal(see(p, a, 90)[0], 'H'); assert.equal(see(p, a, 120), 'F120'); assert.equal(a.tracks[3]!.clips, music);
  a = O.switchAngle(p, O.switchAngle(p, O.switchAngle(p, q, T0, sec(2), 'G'), T0, sec(4), 'F'), T0, sec(6), 'H'); assert.equal(see(p, a, 120), 'F120'); assert.deepEqual(starts(a), [0, 2, 4, 6]);
});
test('[D03-05] 29.97 DF 00:00:59;29와 00:01:00;02의 간격은 한 프레임', () => { const r = RATES['29.97']; assert.equal(parseTimecode('00:01:00;02', r) - parseTimecode('00:00:59;29', r), frameLen(r)); });
test('[D03-07] 600.6초→600초 보정에서 300.3초는 300초', () => { const m = { s0: 0, p0: 0, ratio: 600 / 600.6 }; assert.equal(O.toPerf(m, sec(300.3)), sec(300)); assert.equal(O.toSrc(m, sec(300)), sec(300.3)); });
test('[D03-08] 셋째 중 둘째 구절만 B로 바꿔도 나머지 참조 보존', () => { const a = asset('A', sec(24)), b = asset('B', sec(24)); let { p, q, t } = setup([a, b], [M.mediaClip(a, 0)]); q = O.threePoint(q, t, b, sec(8), sec(8), sec(16)); assert.equal(see(p, q, 239), 'A239'); assert.equal(see(p, q, 240), 'B240'); assert.equal(see(p, q, 480), 'A480'); });
test('[D03-10] 롤 +5: 100·80 → 105·75, 합 180', () => { const a = asset('A', sec(10)), b = asset('B', sec(10)); let { p, q } = setup([a, b], [M.mediaClip(a, 0, 0, F(100)), M.mediaClip(b, F(100), F(20), F(80))]); q = O.roll(p, q, q.tracks[0]!.clips[0]!.id, F(5)); assert.deepEqual(lens(q), [105, 75]); assert.equal(see(p, q, 105), 'B25'); });
test('[D03-11] 슬립 +4: [10,40)→[14,44), 길이 30', () => { const a = asset('A', sec(5)); let { p, q } = setup([a], [M.mediaClip(a, 0, F(10), F(30))]); q = O.slip(p, q, q.tracks[0]!.clips[0]!.id, F(4)); assert.deepEqual([see(p, q, 0), see(p, q, 29), lens(q)[0]], ['A14', 'A43', 30]); });
test('[D03-12] 슬라이드 +5: 20·30·40 → 25·30·35, 가운데 원본 그대로', () => { const a = asset('A', sec(5)), b = asset('B', sec(5)), c = asset('C', sec(5)); let { p, q } = setup([a, b, c], [M.mediaClip(a, 0, 0, F(20)), M.mediaClip(b, F(20), F(7), F(30)), M.mediaClip(c, F(50), F(9), F(40))]); q = O.slide(p, q, q.tracks[0]!.clips[1]!.id, F(5)); assert.deepEqual(lens(q), [25, 30, 35]); assert.equal(see(p, q, 25), 'B7'); assert.equal(see(p, q, 55), 'C14'); });
test('[D03-13] 앞 숏을 15프레임 줄이면 뒤는 0.5초 당겨지고 음악 마커는 고정', () => { const a = asset('A', sec(5)), b = asset('B', sec(5)); let { p, q } = setup([a, b], [M.mediaClip(a, 0, 0, sec(3)), M.mediaClip(b, sec(3), 0, sec(2))]); q = { ...q, markers: [M.marker(sec(4), '후렴', 'music')] }; const u = O.trim(p, q, q.tracks[0]!.clips[0]!.id, 'tail', -F(15), true); assert.equal(toSec(u.tracks[0]!.clips[1]!.start), 2.5); assert.equal(u.markers[0]!.t, sec(4)); });
test('[D03-14] 원본 7초부터 [2,5)를 채우면 [7,10), 5초 이후 그대로', () => { const a = asset('A', sec(20)), b = asset('B', sec(20)); let { p, q, t } = setup([a, b], [M.mediaClip(a, 0)]); q = O.threePoint(q, t, b, sec(7), sec(2), sec(5)); assert.equal(see(p, q, 60), 'B210'); assert.equal(see(p, q, 149), 'B299'); assert.equal(see(p, q, 150), 'A150'); });
test('[D04-01] 2초를 50%로: 120장, 음악 마커 그대로', () => { const a = asset('A', sec(2)); let { q } = setup([a], [M.mediaClip(a, 0)]); q = { ...q, markers: [M.marker(sec(1), '', 'music')] }; q = O.setSpeed(q, q.tracks[0]!.clips[0]!.id, 0.5); assert.equal(lens(q)[0], 120); assert.equal(q.markers[0]!.t, sec(1)); });
test('[D04-02] 6초를 300%로: 2초, 뒤 클립 4초 앞당김', () => { const a = asset('A', sec(6)), b = asset('B', sec(2)); let { q } = setup([a, b], [M.mediaClip(a, 0), M.mediaClip(b, sec(6))]); q = O.setSpeed(q, q.tracks[0]!.clips[0]!.id, 3); assert.deepEqual([toSec(M.durOf(q.tracks[0]!.clips[0]!)), toSec(q.tracks[0]!.clips[1]!.start)], [2, 2]); });
test('[D04-05] 60fps 120장을 30fps로 해석하면 4초간 한 번씩', () => { const f = O.reinterpret(cfrFrames(120, RATES['60']), R30); assert.equal(toSec(f.dur), 4); const c = { map: [M.seg(f.dur, 0)] } as M.Clip; assert.deepEqual(O.frameList(c, f.frames, R30), Array.from({ length: 120 }, (_, i) => i)); });
test('[D04-09] A와 C 사이 B 12장', () => { const a = asset('A', F(3)); let { p, q } = setup([a], [M.mediaClip(a, 0)]); const id = q.tracks[0]!.clips[0]!.id; q = O.freeze(q, id, F(1), F(11)); assert.deepEqual(Array.from({ length: 14 }, (_, i) => +see(p, q, i).slice(1)), [0, ...Array(12).fill(1), 2]); });
test('[D04-12] 4박 3회 반복: 180장, 각 주기 첫 장 동일', () => { const a = asset('A', sec(9)); let { p, q } = setup([a], [M.mediaClip(a, 0, F(12), sec(2))]); q = O.loop(q, q.tracks[0]!.clips[0]!.id, 3); assert.equal(lens(q)[0], 180); assert.deepEqual([see(p, q, 0), see(p, q, 60), see(p, q, 120)], ['A12', 'A12', 'A12']); });
test('[E09] 순간 정지 길이 보상: 전체 길이와 회복 뒤 위치 유지', () => { const a = asset('A', sec(4)); let { p, q } = setup([a], [M.mediaClip(a, 0)]); const id = q.tracks[0]!.clips[0]!.id; const u = O.hitStop(q, id, sec(1), F(4), sec(0.5)); assert.equal(M.durOf(u.tracks[0]!.clips[0]!), sec(4)); assert.deepEqual([30, 31, 34].map(n => see(p, u, n)), ['A30', 'A30', 'A30']); assert.equal(see(p, u, 60), 'A60'); assert.equal(M.validate({ ...p, seqs: [u] }).length, 0); });
test('무작위 편집 4,000회 뒤에도 문서 불변 조건을 지킨다', () => {
  let s = 11; const rnd = (n: number) => { s = (s * 48271) % 2147483647; return s % n; }; const A = ['A', 'B', 'C'].map(n => asset(n, sec(30))); let { p, q, t } = setup(A, [M.mediaClip(A[0]!, 0), M.mediaClip(A[1]!, sec(30), sec(3), sec(20))]); let ok = 0;
  for (let i = 0; i < 4000; i++) { const cs = q.tracks[0]!.clips; const c = cs[rnd(cs.length || 1)]; const d = F(rnd(60) - 30); let n = q; try {
    switch (c ? rnd(12) : 11) { case 0: n = O.split(q, c!.id, c!.start + F(1 + rnd(Math.max(1, frameAt(M.durOf(c!), R30) - 1)))).seq; break; case 1: n = O.trim(p, q, c!.id, 'head', d, rnd(2) > 0); break; case 2: n = O.trim(p, q, c!.id, 'tail', d, rnd(2) > 0); break; case 3: n = O.roll(p, q, c!.id, d); break; case 4: n = O.slip(p, q, c!.id, d); break; case 5: n = O.slide(p, q, c!.id, d); break; case 6: n = O.setSpeed(q, c!.id, [0.5, 2, 1.5, 0.75][rnd(4)]!); break; case 7: n = O.reverse(q, c!.id); break; case 8: n = cs.length > 3 ? O.remove(q, [c!.id], rnd(2) > 0) : q; break; case 9: n = O.move(q, c!.id, F(rnd(900))); break; case 10: n = O.freeze(q, c!.id, c!.start, F(3)); break; default: n = O.place(q, t, M.mediaClip(A[rnd(3)]!, F(rnd(900)), F(rnd(200)), F(5 + rnd(100))), rnd(2) ? 'insert' : 'over'); } ok++; } catch (e) { if (!(e instanceof O.EditError)) throw e; }
    if (M.seqEnd(n) > sec(600)) continue; q = n; if (i % 20 === 0) assert.deepEqual(M.validate({ ...p, seqs: [q] }), []); }
  assert.ok(ok > 2500, String(ok)); assert.deepEqual(M.validate({ ...p, seqs: [q] }), []);
});
test('비표준 속도와 드리프트 매핑이 정수 눈금으로 유지', () => { const r = rate(24000, 1001); const m = [M.seg(F(48, r), 0, 1.001)]; assert.equal(mapDur(m), F(48, r)); assert.ok(Number.isInteger(srcAt(m, F(7, r)).t)); });
