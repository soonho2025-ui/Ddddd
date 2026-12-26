// 소리로 두 영상을 맞추는 계산 (D03-04, D12-01): 되풀이되는 음악, 잡음, 다른 노래, 성한 데 없는 소리. 계산이 멈춰도 다시 일하는지도 본다.
import { test } from 'node:test'; import assert from 'node:assert/strict'; import { readFileSync } from 'node:fs';
import { Kernel } from '../../src/core/kernel.ts'; import '../../src/audio/tasks.ts'; import { InlineLab, serve } from '../../src/vision/lab.ts'; import { TASKS } from '../../src/vision/tasks.ts'; import { song } from '../../src/audio/synth.ts'; import { dice, phone } from '../media/phone.ts';
const SR = 48000, wasm = readFileSync(new URL('../../src/wasm/engine.wasm', import.meta.url)), lab = new InlineLab(Kernel.openSync(wasm)); const made = (style: any, seed = 3, bars = 8): Float32Array => { const [l, r] = song({ style, seed, parts: [{ name: '벌스', bars, on: 'dbcl' }], tail: 1 }).pcm; return l.map((v, i) => (v + r[i]!) / 2); };
const sync = (a: Float32Array, b: Float32Array, o: { at?: number; reach?: number } = {}): Promise<Float64Array> => lab.run('sync', { a, b, ...o }) as any;
test('[D03-04] 같은 마디가 되풀이되는 음악에서도 휴대폰 녹음 8초를 제 마디에 맞춘다', async () => {
  for (const [i, style] of (['hiphop', 'house', 'kpop', 'trap'] as const).entries()) { const r = dice(20 + i), x = made(style), from = SR * (3 + 2 * i) + 1234, piece = phone(x.slice(from, from + SR * 8), 0.1, r), o = await sync(x, piece); assert.ok(Math.abs(o[0]! - from) < SR * 0.02, `${style}: ${((o[0]! - from) / SR * 1000).toFixed(1)}ms 어긋남, 믿음 ${o[2]!.toFixed(2)}`); assert.ok(o[2]! > 0.3, `${style} 믿음 ${o[2]}`); }
});
test('[D03-04] 놓인 자리를 알려 주면 그 둘레에서만 찾고, 다른 노래는 같다고 하지 않는다', async () => {
  const r = dice(5), x = made('popping'), from = SR * 6, piece = phone(x.slice(from, from + SR * 4), 0.1, r), o = await sync(x, piece, { at: from + SR * 0.2, reach: SR * 0.45 }); assert.ok(Math.abs(o[0]! - from) < SR * 0.02, `${o[0]! - from}`); const z = await sync(made('ballad', 9), phone(made('salsa', 4).slice(0, SR * 12), 0.1, r)); assert.ok(z[2]! < 0.2, `다른 노래의 믿음 ${z[2]}`);
});
test('[D03-04] 소리에 숫자가 아닌 값이 섞여 있어도 계산이 멈추지 않고 제자리를 찾는다', async () => {
  const x = made('locking'), from = SR * 4, b = x.slice(from, from + SR * 8); for (const [i, v] of [[100, NaN], [SR * 3 + 7, Infinity], [SR * 5, -Infinity]] as const) b[i] = v; x[SR * 6] = NaN; const o = await sync(x, b); assert.ok(Math.abs(o[0]! - from) < 24, `${o[0]! - from}`); for (const e of [new Float32Array(SR * 4).fill(NaN), new Float32Array(SR * 4), new Float32Array(0)]) { const z = await sync(x, e); assert.ok([...z].every(Number.isFinite), `${z}`); assert.ok(z[2]! < 0.1); }
});
test('[D03-04] 계산하는 엔진이 도중에 멈춰도 다음 일부터는 새 엔진으로 제대로 한다', async () => {
  const out: any[] = [], wait: ((v: any) => void)[] = [], me: any = { postMessage: (m: any) => { const w = wait.shift(); if (w) w(m); else out.push(m); }, onmessage: null }; serve(me); const ask = (task: string, input: any) => new Promise<any>(z => { wait.push(z); void me.onmessage({ data: { task, input } }); }); void me.onmessage({ data: { init: new WebAssembly.Module(wasm) } });
  const x = made('kpop', 3, 4), b = x.slice(SR, SR * 6), a0 = await ask('sync', { a: x, b }); assert.ok(Math.abs(a0.out[0] - SR) < 1); TASKS.boom = (() => { throw new WebAssembly.RuntimeError('unreachable'); }) as any; try { const e = await ask('boom', {}); assert.match(e.err, /멈췄습니다/); const a1 = await ask('sync', { a: x, b }); assert.deepEqual([...a1.out], [...a0.out], '멈춘 뒤에도 같은 답'); } finally { delete TASKS.boom; }
});
