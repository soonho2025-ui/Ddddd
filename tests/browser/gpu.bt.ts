import { bt, eq, img, near, nearAll, ok, once, rd } from './harness.ts';
import { Tri } from '../../src/gpu/gfx.ts';
import { GL2, GONE, halfTable, toHalf } from '../../src/gpu/gpu.ts'; import { hollow } from '../../src/engine/export.ts';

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
bt('[N05] 그림 장치에 밀린 일을 센다: 보내는 동안 늘었다가 다 끝나면 0으로 돌아온다', async ({ g, gpu, log }) => {
  await gpu.finish(); const wait = (ms: number) => new Promise(z => setTimeout(z, ms)); let t0 = performance.now(); while (gpu.lag && performance.now() - t0 < 5000) await wait(5); eq(gpu.lag, 0, '쉬고 있을 때'); const a = img(g, 512, 512, (x, y) => [x / 512, y / 512, 0.3, 1]); let most = 0; for (let i = 0; i < 6; i++) { g.blur(a, 30 + i); gpu.mark(); most = Math.max(most, gpu.lag); } ok(most >= 1 && most <= 6, `밀린 일 ${most}`); t0 = performance.now(); while (gpu.lag && performance.now() - t0 < 30000) await wait(5); eq(gpu.lag, 0, '다 끝난 뒤'); log(`가장 많이 밀린 때 ${most}`);
});
once('[N05][N07] 끊긴 그래픽 장치를 브라우저가 되살려도 빈 그림을 성한 그림처럼 넘기지 않는다', async ({ log }) => {
  const wait = (ms: number) => new Promise<void>(z => setTimeout(z, ms)), read = async (g: GL2): Promise<string> => { const a = g.make(8, 8, 'rgba8'), b = g.make(8, 8, 'rgba8'); g.put(a, new Uint8Array(256).fill(200)); g.run('copy', b, [a], { k: 1 }); try { const d = (await g.read(b)) as Uint8Array; return d.every(v => v === 200) ? '성함' : d.every(v => v === 0) ? '빈 그림' : '다른 그림'; } catch (e) { return (e as Error).message; } }; const out: string[] = [];
  for (const revive of [false, true]) { const c = document.createElement('canvas'); c.width = c.height = 16; const g = new GL2(c); eq(await read(g), '성함'); /* 다른 코드가 되살려 달라고 한 것과 같다 */ if (revive) c.addEventListener('webglcontextlost', e => e.preventDefault()); let told = 0; g.onlost = () => told++; const x = g.gl.getExtension('WEBGL_lose_context')!, late = read(g); x.loseContext(); await wait(20); x.restoreContext(); await wait(20); eq(g.gl.isContextLost(), !revive, revive ? '되살아난 장치' : '되살려 달라고 하지 않은 장치'); eq(await late, GONE, '읽던 도중에 끊긴 것'); eq(await read(g), GONE, '끊긴 뒤에 읽은 것'); eq([g.lost, told], [true, 1], '한 번만 알린다'); out.push(revive ? '되살아남' : '그대로 끊김'); g.dispose(); }
  /* 그래도 빈 자료가 왔다면 내보내기가 알아본다 */ eq([hollow(new Uint8Array(64)), hollow(new Uint8Array(64).fill(16, 0, 32), 32), hollow(new Uint8Array(64).fill(128, 63))], [true, true, false]); log(out.join(' · '));
});
