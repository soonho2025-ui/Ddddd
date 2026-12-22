import { bt, eq, img, near, nearAll, ok, rd } from './harness.ts';
import { Tri } from '../../src/gpu/gfx.ts';
import { halfTable, toHalf } from '../../src/gpu/gpu.ts';

bt('[N02] 업로드·복사·읽기의 위아래와 값이 그대로', async ({ g, gpu, note }) => {
  note.gpu = gpu.name; const t = img(g, 5, 3, (x, y) => [x / 5, y / 3, 0.25, 1]); const r = await rd(g, g.copy(t)); for (let y = 0; y < 3; y++) for (let x = 0; x < 5; x++) nearAll(r.at(x, y), [x / 5, y / 3, 0.25, 1], 3e-4, `${x},${y}`);
  const T = halfTable(); for (const v of [0, 1, 0.5, 0.18, -2, 65504, 6e-8, 1e-4]) near(T[toHalf(v)]!, v, Math.abs(v) * 6e-4 + 6e-8);
});
bt('[N02] 삼각형 좌표는 왼쪽 위가 원점', async ({ g }) => {
  const o = g.tmp(16, 8); const t = new Tri(16, 8); t.quad(3, 1.5, 2, 0.5, 0, [1, 0, 0, 1]); g.tri('solid', o, t); const r = await rd(g, o); let n = 0; for (let y = 0; y < 8; y++) for (let x = 0; x < 16; x++) if (r.at(x, y)[0]! > 0.5) { n++; ok(y === 1 && x >= 1 && x < 5, `${x},${y}`); } eq(n, 4);
});
bt('가우시안은 균일한 면을 보존하고 중심 대칭', async ({ g }) => {
  const a = await rd(g, g.blur(img(g, 64, 40, () => [0.4, 0.4, 0.4, 1]), 9)); near(a.at(3, 3)[0]!, 0.4, 5e-4); near(a.at(60, 38)[0]!, 0.4, 5e-4);
  const b = await rd(g, g.blur(img(g, 65, 65, (x, y) => (x === 32 && y === 32 ? [100, 100, 100, 1] : [0, 0, 0, 1])), 3)); near(b.at(35, 32)[0]!, b.at(29, 32)[0]!, 2e-3); near(b.at(32, 35)[0]! / b.at(32, 32)[0]!, Math.exp(-0.5), 0.02);
});
bt('부분 영역 그리기와 섞기', async ({ g }) => {
  const o = g.fill(8, 8, [0, 0, 1, 1]); g.into('fill', o, [], { color: [1, 0, 0, 1] }, { rect: [2, 1, 3, 2] }); const r = await rd(g, o); nearAll(r.at(2, 1), [1, 0, 0, 1], 1e-3); nearAll(r.at(4, 2), [1, 0, 0, 1], 1e-3); nearAll(r.at(5, 2), [0, 0, 1, 1], 1e-3); nearAll(r.at(2, 3), [0, 0, 1, 1], 1e-3);
  const t = new Tri(8, 8); t.quad(4, 4, 4, 4, 0, [0.25, 0, 0, 0.5]); g.tri('solid', o, t, { k: 1 }, { keep: true, blend: 'over' }); const s = await rd(g, o); nearAll(s.at(6, 6), [0.25, 0, 0.5, 1], 1e-3);
});
