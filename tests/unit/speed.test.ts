import { test } from 'node:test';
import assert from 'node:assert/strict';
import { RATES, TPS, frameLen, frameStart, ms, rate, sec, toSec } from '../../src/core/time.ts';
import { seg, type Seg } from '../../src/core/model.ts';
import * as S from '../../src/core/speed.ts';

const F30 = frameLen(RATES['30']);
/** 출력 30fps로 읽은 원본 프레임 글자열 */
const read = (m: Seg[], f: S.Frames, step = F30, names = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') => {
  let o = ''; for (let u = 0; u < S.mapDur(m); u += step) { const p = S.srcAt(m, u); o += names[S.pickFrame(f, p.t, p.rev)]; } return o;
};
test('[D04-06] 원본 표시 시각 0·40·100ms: 39ms는 0번, 40·99ms는 1번', () => {
  const f: S.Frames = { pts: [0, ms(40), ms(100)], end: ms(160), tol: 0 };
  assert.deepEqual([39, 40, 99, 100].map(v => S.pickFrame(f, ms(v))), [0, 1, 1, 2]);
});
test('[D04-10] 40·60·20ms를 뒤집으면 C20 B60 A40', () => {
  const f: S.Frames = { pts: [0, ms(40), ms(100)], end: ms(120), tol: 0 }; const m = S.reverseMap([seg(ms(120), 0)]);
  const seq = Array.from({ length: 120 }, (_, i) => { const p = S.srcAt(m, ms(i)); return S.pickFrame(f, p.t, p.rev); });
  assert.deepEqual([seq.filter(x => x === 2).length, seq.filter(x => x === 1).length, seq.filter(x => x === 0).length], [20, 60, 40]);
  assert.equal(seq.map(x => 'ABC'[x]).join(''), 'C'.repeat(20) + 'B'.repeat(60) + 'A'.repeat(40));
});
test('[D04-11] 왕복 재생 ABCDCBABCDCB', () => assert.equal(read(S.pingpongMap([seg(4 * F30, 0)], 2, F30), S.cfrFrames(4, RATES['30'])), 'ABCDCBABCDCB'));
test('[D04-13] 스터터 ABCBCBCDE', () => assert.equal(read(S.stutterMap([seg(5 * F30, 0)], F30, 3 * F30, 3), S.cfrFrames(5, RATES['30'])), 'ABCBCBCDE'));
test('[D04-16] 순간 정지 ABBBC', () => assert.equal(read(S.freezeMap([seg(3 * F30, 0)], F30, 2 * F30), S.cfrFrames(3, RATES['30'])), 'ABBBC'));
test('[D04-03] 50→150% 2초 램프의 1초=0.75초, 2초=2초', () => {
  const m = [S.ramp(sec(2), 0, 0.5, 1.5)]; assert.equal(S.srcAt(m, sec(1)).t, sec(0.75)); assert.equal(S.srcAt(m, sec(2)).t, sec(2));
});
test('[D04-04] 리매핑 (0,0)(1,1.5)(2,2)의 1.5초=1.75초', () => assert.equal(S.srcAt(S.remap([[0, 0], [sec(1), sec(1.5)], [sec(2), sec(2)]]), sec(1.5)).t, sec(1.75)));
test('자르고 붙여도 원본 위치가 1눈금도 변하지 않는다', () => {
  let s = 5; const rnd = () => ((s = (s * 48271) % 2147483647) / 2147483647);
  for (const v of [1, 0.5, 2, 1 / 3, 0.75, 1.25, -1, -0.5]) for (let k = 0; k < 200; k++) {
    const d = Math.floor(rnd() * 100) * 720720 * 1000 + 720720000, a = Math.floor(rnd() * d), m = [seg(d, sec(50), v)];
    const u = Math.floor(rnd() * d); const cut = [...S.sliceMap(m, 0, a), ...S.sliceMap(m, a, d)];
    assert.ok(Math.abs(S.srcAt(cut, u).t - S.srcAt(m, u).t) <= 1);
  }
  const m = [seg(sec(10), 0)]; assert.deepEqual(S.merge([...S.sliceMap(m, 0, sec(3)), ...S.sliceMap(m, sec(3), sec(10))]), m);
});
test('[G02] 밀리초로 거칠게 기록된 30000/1001 영상도 정확한 분수 시각으로 복원', () => {
  for (const r of [RATES['29.97'], RATES['59.94'], RATES['23.976'], RATES['60']]) {
    const n = 5000, raw = Array.from({ length: n }, (_, i) => ms(Math.round(toSec(frameStart(i, r)) * 1000)));
    const g = S.regularize(raw, ms(Math.round(toSec(frameStart(n, r)) * 1000)), ms(1), Object.values(RATES));
    assert.ok(g.rate); let bad = 0; for (let i = 0; i < n; i++) if (S.pickFrame(g.frames, frameStart(i, r)) !== i) bad++;
    assert.equal(bad, 0);
  }
  const vfr = [0, 40, 100, 133, 200].map(ms); assert.equal(S.regularize(vfr, ms(240), ms(1), Object.values(RATES)).rate, null);
});
test('원본 시각의 역조회', () => {
  const m = S.remap([[0, 0], [sec(1), sec(1.5)], [sec(2), sec(2)]]); assert.deepEqual(S.outsAt(m, sec(1.75)), [sec(1.5)]);
  assert.equal(S.outsAt([S.ramp(sec(2), 0, 0.5, 1.5)], sec(0.75))[0], sec(1)); assert.deepEqual(S.outsAt(S.loopMap([seg(sec(1), 0)], 3), sec(0.5)), [0.5, 1.5, 2.5].map(sec));
  const c = S.speedCurve([[0, 1], [sec(1), 0.3], [sec(2), 1.6]], sec(4), sec(2)); assert.equal(S.srcAt(c, sec(2)).t, sec(6)); assert.equal(rate(60).num, 60); assert.equal(TPS, sec(1));
});
test('[D08-04] 다른 카메라·다른 영상이 매 순간 같은 때를 보여 준다: 일정한 속도·느려짐·멈춤·거꾸로·담기지 않은 앞뒤', () => {
  const len = sec(20); /* 저 영상의 0초가 이 영상의 3초 자리이고, 저쪽 시계가 0.05% 빠르다 */
  for (const [name, at, ratio] of [['나란히', sec(3), 1], ['시계가 다름', sec(3), 1.0005], ['먼저 켠 카메라', -sec(4), 1], ['나중에 켠 카메라', sec(7), 0.9995]] as [string, number, number][]) for (const [kind, m] of [['그대로', [seg(sec(8), sec(5))]], ['반으로', [seg(sec(8), sec(5), 0.5)]], ['두 배', [seg(sec(4), sec(5), 2)]], ['느려졌다 멈춤', [S.ramp(sec(2), sec(8), 1, 0.25), { d: sec(1), s: sec(9.25), v0: 0, v1: 0 }, seg(sec(2), sec(9.25))]], ['거꾸로', [seg(sec(4), sec(13), -1)]]] as [string, Seg[]][]) {
    const r = S.sameMoment(m, at, ratio, len); assert.equal(S.mapDur(r.map), S.mapDur(m), `${name}/${kind}: 길이가 달라졌다`); let far = 0, inside = 0; for (let i = 0; i < 400; i++) { const u = Math.round((S.mapDur(m) * i) / 400), want = (S.srcAt(m, u).t - at) / ratio, got = S.srcAt(r.map, u).t; if (want >= 0 && want < len) { far = Math.max(far, Math.abs(got - want)); inside++; } else assert.ok(Math.abs(got - (want < 0 ? 0 : len)) <= 2, `${name}/${kind}: 담기지 않은 때에 처음이나 끝 장면이 아니다`); }
    assert.ok(far <= TPS / 1e5, `${name}/${kind}: 같은 때에서 ${((far / TPS) * 1000).toFixed(3)}ms 벗어난다`); assert.ok(Math.abs(r.real / S.mapDur(m) - inside / 400) < 0.01, `${name}/${kind}: 담긴 길이를 ${r.real / S.mapDur(m)}로 잘못 셌다(${inside / 400})`);
  }
});
test('길이 맞추기: 길면 뒤를 덜고, 짧으면 원본에 남은 것으로 늘리고, 모자라면 마지막 장면을 멈춘다', () => {
  const m = [seg(sec(2), sec(1))]; assert.deepEqual(S.toLength(m, sec(1), sec(10)), [seg(sec(1), sec(1))]); assert.deepEqual(S.toLength(m, sec(5), sec(10)), [seg(sec(5), sec(1))]);
  const s = S.toLength(m, sec(5), sec(4)); assert.equal(S.mapDur(s), sec(5)); assert.equal(S.srcAt(s, sec(2.5)).t, sec(3.5)); assert.ok(sec(4) - S.srcAt(s, sec(4)).t <= 1); assert.ok(S.srcAt(s, sec(4.9)).t < sec(4), '원본 끝을 넘어 읽는다');
  const b = S.toLength([seg(sec(1), sec(2), -1)], sec(4), sec(10)); assert.equal(S.mapDur(b), sec(4)); assert.equal(S.srcAt(b, sec(1.5)).t, sec(0.5)); assert.equal(S.srcAt(b, sec(3)).t, 0);
});
