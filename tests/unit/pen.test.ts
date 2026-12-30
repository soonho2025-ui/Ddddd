import test from 'node:test'; import assert from 'node:assert/strict';
import { type PenPt, bend, dropPoint, insertPoint, isRound, nearLine, onPath, roundAll, roundPoint } from '../../src/core/pen.ts';
const sq: PenPt[] = [[0.2, 0.2, 0, 0, 0, 0], [0.8, 0.2, 0, 0, 0, 0], [0.8, 0.8, 0, 0, 0, 0], [0.2, 0.8, 0, 0, 0, 0]];
/** 곡선까지 잘게 나눈 넓이(화면 1000×1000) */
const area = (p: readonly PenPt[]): number => { const o: [number, number][] = []; for (let i = 0; i < p.length; i++) { const a = p[i]!, b = p[(i + 1) % p.length]!; for (let k = 0; k < 400; k++) { const t = k / 400, u = 1 - t, w = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t]; o.push([1000 * (w[0]! * a[0] + w[1]! * (a[0] + a[4]) + w[2]! * (b[0] + b[2]) + w[3]! * b[0]), 1000 * (w[0]! * a[1] + w[1]! * (a[1] + a[5]) + w[2]! * (b[1] + b[3]) + w[3]! * b[1])]); } } let s = 0; o.forEach((z, i) => { const n = o[(i + 1) % o.length]!; s += z[0] * n[1] - n[0] * z[1]; }); return Math.abs(s) / 2; };
test('[D06-09] 선 위에 점을 하나 더해도 넓이가 그대로다: 곧은 선, 둥근 선, 시각마다 다른 모양', () => {
  assert.ok(Math.abs(area(sq) - 360000) < 1e-6); for (let i = 0; i < 4; i++) for (const t of [0.1, 0.5, 0.83]) { const z = insertPoint(sq, i, t); assert.equal(z.length, 5); assert.ok(Math.abs(area(z) - area(sq)) < 1e-6); assert.ok(!isRound(z[i + 1])); }
  const o = roundAll(sq, true); assert.ok(o.every(isRound) && Math.abs(area(o) - area(sq)) > 1000); for (let i = 0; i < 4; i++) for (const t of [0.2, 0.5, 0.71]) assert.ok(Math.abs(area(insertPoint(o, i, t)) - area(o)) <= 1);
  const two = { k: [{ t: 0, v: sq }, { t: 100, v: o }] }, more = onPath(two, p => insertPoint(p, 1, 0.4)); assert.deepEqual(more.k.map((k: any) => [k.t, k.v.length]), [[0, 5], [100, 5]]); assert.deepEqual(two.k.map(k => k.v.length), [4, 4]); assert.deepEqual(onPath(undefined, p => p), []);
});
test('[D06-09] 점 빼기, 둥글게와 각지게, 손잡이 굽히기', () => {
  assert.deepEqual(dropPoint(sq, 1).map(z => [z[0], z[1]]), [[0.2, 0.2], [0.8, 0.8], [0.2, 0.8]]); assert.equal(dropPoint(dropPoint(sq, 0), 0).length, 3);
  const r = roundPoint(sq, 0, true); assert.ok(isRound(r[0]) && !r.slice(1).some(isRound)); const [, , ix, iy, ox, oy] = r[0]!; assert.ok(ix === -ox && iy === -oy); assert.deepEqual(roundPoint(r, 0, false), sq);
  /* 나가는 손잡이를 옮기면 들어오는 쪽은 길이를 지키고 반대로 돈다. 화면이 16:9여도 보이는 각이 이어진다 */ const L = Math.hypot(ix * (16 / 9), iy), b = bend(r, 0, 'o', 0.1, 0, 16 / 9)[0]!; assert.deepEqual([b[4], b[5]], [0.1, 0]); assert.ok(Math.abs(b[3]) < 1e-12 && Math.abs(-b[2] * (16 / 9) - L) < 1e-9); const c = bend(r, 0, 'i', 0, 0.2)[0]!; assert.deepEqual([c[2], c[3]], [0, 0.2]); assert.ok(c[5] < 0);
});
test('[D06-09] 손가락에서 가장 가까운 선 위의 자리를 찾는다', () => {
  const to = (x: number, y: number) => [x * 640, y * 360] as const; for (const [q, i, t] of [[[320, 74], 0, 0.5], [[515, 180], 1, 0.5], [[200, 290], 2, 0.8125]] as const) { const z = nearLine(sq, q, to)!; assert.equal(z.i, i); assert.ok(Math.abs(z.t - t) < 1e-3 || i === 2, `${z.t}`); assert.ok(z.d < 4); } assert.equal(nearLine([], [0, 0]), null); assert.equal(nearLine(sq, [0.2, 0.5], undefined, false)!.i !== 3, true); assert.equal(nearLine(sq, [0.2, 0.5])!.i, 3);
});
