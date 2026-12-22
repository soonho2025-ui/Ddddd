import { test } from 'node:test';
import assert from 'node:assert/strict';
import { RATES, TPS, frameAt, frameLen, frameStart, mulDiv, rate, snapFrame, snapRate, timecode, parseTimecode, toSample, fromSample, fps, sec } from '../../src/core/time.ts';

let seed = 1; const rnd = () => ((seed = (seed * 48271) % 2147483647) / 2147483647);

test('[N03] 표준 속도의 프레임 길이는 모두 정수 눈금', () => {
  for (const r of Object.values(RATES)) assert.ok(Number.isInteger(frameLen(r)), JSON.stringify(r));
  for (const sr of [44100, 48000, 96000, 1e6]) assert.equal(TPS % sr, 0);
});
test('[N03] 10만 개 임의 시각의 프레임 번호가 BigInt 정답과 전부 일치', () => {
  const rates = [...Object.values(RATES), rate(29970, 1000), rate(12345, 1000), rate(7, 3)];
  let bad = 0;
  for (let i = 0; i < 100_000; i++) {
    const r = rates[i % rates.length]!;
    const t = Math.floor(rnd() * TPS * 3600 * 9);
    const exact = Number((BigInt(t) * BigInt(r.num)) / (BigInt(TPS) * BigInt(r.den)));
    if (frameAt(t, r) !== exact) bad++;
  }
  assert.equal(bad, 0);
});
test('[G02] 정확한 경계에서 한 장 이르게 나오지 않는다', () => {
  for (const r of [...Object.values(RATES), rate(12345, 1000)]) for (let k = 0; k < 4000; k++) {
    const n = Math.floor(rnd() * fps(r) * 9 * 3600), s = frameStart(n, r); // 지원 범위(9.85시간) 안의 모든 경계
    assert.equal(frameAt(s, r), n); assert.equal(frameAt(s - 1, r), n - 1); assert.equal(snapFrame(s, r), s);
  }
});
test('mulDiv는 안전 정수를 넘는 곱도 정확', () => {
  for (let i = 0; i < 20000; i++) {
    const a = Math.floor(rnd() * 9e15) * (rnd() < 0.5 ? -1 : 1), b = Math.floor(rnd() * 1e6), c = 1 + Math.floor(rnd() * 1e6);
    const num = 2n * BigInt(a) * BigInt(b) + BigInt(c), den = 2n * BigInt(c);
    let q = num / den; if (num % den < 0n) q -= 1n;
    assert.equal(mulDiv(a, b, c), Number(q));
  }
});
test('표본 왕복과 타임코드', () => {
  for (let i = 0; i < 1000; i++) { const n = Math.floor(rnd() * 48000 * 36000); assert.equal(toSample(fromSample(n)), n); }
  assert.equal(timecode(frameStart(17982, RATES['29.97']), RATES['29.97'], true), '00:10:00;00');
  assert.equal(timecode(frameStart(1800, RATES['29.97']), RATES['29.97'], true), '00:01:00;02');
  for (const n of [0, 1799, 1800, 17981, 17982, 107892]) assert.equal(parseTimecode(timecode(frameStart(n, RATES['29.97']), RATES['29.97'], true), RATES['29.97']), frameStart(n, RATES['29.97']));
  assert.equal(timecode(sec(3661), RATES['25']), '01:01:01:00');
  assert.equal(fps(snapRate(29.9698)), 30000 / 1001); assert.equal(fps(snapRate(60.0001)), 60);
});
