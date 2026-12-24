import { bt, once, ok, eq, near, rd } from './harness.ts';
import engine from '../../src/wasm/engine.wasm';
import { Kernel } from '../../src/core/kernel.ts'; import { openMedia } from '../../src/media/open.ts'; import { FrameStore } from '../../src/media/store.ts'; import { PcmBank } from '../../src/media/pcm.ts'; import { pickFrame } from '../../src/core/speed.ts'; import { frameStart, SR, TPS } from '../../src/core/time.ts';
const K = Kernel.openSync(engine as unknown as Uint8Array<ArrayBuffer>);
const load = async (c: any, n: string) => openMedia(new Blob([await c.file(`/build/media/${n}`)], { type: n.endsWith('wav') ? 'audio/wav' : 'video/mp4' }), n, K);
/** 프레임 위쪽 16칸에 새긴 번호 읽기 */
const code = async (g: any, t: any): Promise<number> => { const i = await rd(g, t); let v = 0; for (let k = 0; k < 16; k++) if (i.at(Math.floor((k + 0.5) * i.w / 16), Math.floor(i.h / 12))[1]! > 0.25) v |= 1 << k; return v; };

bt('[N04][G02] 프레임 번호가 새겨진 영상 5종: 무작위·순방향·역방향 요청에서 불일치 0', async c => {
  let n = 0, seeks = 0; for (const f of ['cfr30.mp4', 'ntsc.mp4', 'vfr.mp4', 'web.webm', 'dup.mp4']) {
    const o = await load(c, f), st = new FrameStore(c.g, { budget: 4e7 }); st.add(o.asset, { reader: o.reader! }); const N = o.reader!.count; const seq: number[] = [0, N - 1, 1, 47, 48, 49]; let last = -1, prev = -1; let r = 12345; for (let i = 0; i < 12; i++) { r = (r * 1103515245 + 12345) & 0x7fffffff; seq.push(r % N); } for (let i = 0; i < 24; i++) seq.push(60 + i); for (let i = 0; i < 12; i++) seq.push(100 - i);
    for (const i of seq) { if (i >= N) continue; await st.ensure([[o.asset.id, i]]); const got = await code(c.g, st.get(o.asset.id, i)!); if (f === 'dup.mp4') { ok(got >= last || i < prev, '겹친 시각에서도 순서 유지'); last = got; prev = i; } else eq(got, i, `${f} ${i}번`); n++; }
    // 시각으로 물어도 경계에서 한 장 앞이 나오지 않는다
    if (o.reader!.rate) for (const i of [1, 2, 3, 29, 30, 31, 59]) eq(pickFrame(o.reader!.frames, frameStart(i, o.reader!.rate!)), i, `${f} 경계`); seeks += o.reader!.seeks; st.clear(); o.dispose();
  } c.note.frames = n; c.note.seeks = seeks; c.log(`확인 ${n}장, 새로 찾기 ${seeks}회`);
});
bt('[N08] 프레임 보관소: 용량 한도 안에서 오래된 것부터 비우고 고정한 것은 남긴다', async c => {
  const o = await load(c, 'cfr30.mp4'), one = 320 * 180 * 4, st = new FrameStore(c.g, { budget: one * 12 }); st.add(o.asset, { reader: o.reader! }); st.pin([[o.asset.id, 0]]); for (let i = 0; i < 60; i++) { await st.ensure([[o.asset.id, i]]); ok(st.bytes <= one * 13, '한도 초과'); } ok(st.peek(o.asset.id, 0), '고정 프레임'); ok(!st.peek(o.asset.id, 1)); ok(st.evicted >= 48); eq(o.reader!.seeks, 1, '이어 읽기'); st.clear(); o.dispose();
});
once('[N04] 그림 장치가 바쁠 때 4K를 쉬지 않고 풀어도 장마다 제 그림이 들어 있다', async c => {
  /* 하드웨어 해독기의 그림판 돌려쓰기: 끝을 기다리지 않으면 몇 장이 어긋나는지도 함께 적어 둔다 */ const G = c.g.gpu as any, wait = G.finish.bind(G), num = (i: any): number => { let v = 0; for (let k = 0; k < 16; k++) if (i.at(Math.floor((k + 0.5) * i.w / 16), Math.floor(i.h / 12))[1] > 0.25) v |= 1 << k; return v; };
  const big = c.g.gpu.make(1280, 720, 'rgba16f'), bak = c.g.gpu.make(1280, 720, 'rgba16f'), go = async (loose: boolean): Promise<{ bad: number[]; fmt: string }> => { const o = await load(c, 'uhd.mp4'), st = new FrameStore(c.g, { maxSide: 480, budget: 2e8 }), id = o.asset.id, n = Math.min(o.reader!.count, 60), bad: number[] = []; let fmt = '?'; st.add(o.asset, { reader: o.reader! }); const f0 = o.reader!.onFrame; o.reader!.onFrame = (i, f) => { fmt = String(f.format); /* 앱에서 푼 장(I420)은 그림판을 돌려쓰지 않으니 가볍게 지나간다 */ for (let k = fmt === 'I420' ? 5 : 0; k < 6; k++) { c.g.gpu.run('copy', big, [bak], { k: 1 }); c.g.gpu.run('copy', bak, [big], { k: 1 }); } return f0(i, f); }; if (loose) G.finish = async () => {}; try { await Promise.all(Array.from({ length: n }, (_, i) => st.ensure([[id, i]], true))); } finally { G.finish = wait; } for (let i = 0; i < n; i++) { const v = num(await rd(c.g, st.get(id, i)!)); if (v !== i) bad.push(i * 1000 + v); } st.clear(); o.dispose(); return { bad, fmt }; };
  const b = await go(false), a = b.fmt === 'I420' ? { bad: [] } : await go(true); c.note.fmt = b.fmt; c.note.loose = a.bad.length; c.note.held = b.bad.length; c.log(`형식 ${b.fmt} · 기다리지 않으면 어긋난 장 ${a.bad.length}개 ${a.bad.slice(0, 6)} · 기다리면 ${b.bad.length}개`); eq(b.bad, [], '어긋난 장'); c.g.gpu.free(big); c.g.gpu.free(bak);
});
bt('회전 정보·601 표시 색·10비트 HDR을 올바르게 읽는다', async c => {
  const r = await load(c, 'rot90.mp4'); eq([r.asset.w, r.asset.h, r.asset.rot], [180, 320, 90], '회전'); const st = new FrameStore(c.g); st.add(r.asset, { reader: r.reader! }); await st.ensure([[r.asset.id, 5]]); const i = await rd(c.g, st.get(r.asset.id, 5)!); let v = 0; for (let k = 0; k < 16; k++) if (i.at(180 - 15, Math.floor((k + 0.5) * 20))[1]! > 0.25) v |= 1 << k; eq(v, 5, '회전 뒤 번호 칸이 오른쪽에'); r.dispose();
  const t = await load(c, 'tag601.mp4'), s2 = new FrameStore(c.g, { precise: true }); s2.add(t.asset, { reader: t.reader! }); await s2.ensure([[t.asset.id, 0]]); const j = await rd(c.g, s2.get(t.asset.id, 0)!), px = j.at(20, 90), enc = (x: number) => (x <= 0.0031308 ? x * 12.92 : 1.055 * x ** (1 / 2.4) - 0.055) * 255; c.log(t.asset.color, px.map(enc)); near(enc(px[0]!), 250, 4, '601 R'); near(enc(px[1]!), 200, 4, '601 G'); near(enc(px[2]!), 60, 5, '601 B'); t.dispose();
  const h = await load(c, 'hdr10.mp4'); eq(h.asset.color!.bits, 10); ok(/2084|pq/.test(h.asset.color!.trc)); const s3 = new FrameStore(c.g); s3.add(h.asset, { reader: h.reader! }); await s3.ensure([[h.asset.id, 3]]); const q = await rd(c.g, s3.get(h.asset.id, 3)!); c.log('HDR 흰 칸', q.at(10, 15)); ok(q.at(10, 15)[1]! > 5, 'PQ 하이라이트가 1을 넘는다'); st.clear(); s2.clear(); s3.clear(); h.dispose();
});
once('음원: 44.1kHz도 48kHz 표본으로 이어지고 클릭 위치가 정확하다', async c => {
  for (const f of ['click.wav', 'click441.wav', 'cfr30.mp4', 'web.webm']) { const o = await load(c, f); const b = new PcmBank(); b.add('a', o.pcm!); const d = await b.whole('a'); let bad = 0, worst = 0; for (let t = 1; t < Math.min(7, d[0].length / SR - 0.2); t++) { const s = t * SR; let pk = 0; for (let i = s - 240; i < s + 480; i++) pk = Math.max(pk, Math.abs(d[0][i]!)); let at = s - 240; while (Math.abs(d[0][at]!) < pk * 0.25) at++; const e = (at - s) / 48; worst = Math.max(worst, Math.abs(e)); if (Math.abs(e) > 1.2) bad++; } c.log(f, '최대 편차 ms', worst.toFixed(3), '길이', (d[0].length / SR).toFixed(3)); eq(bad, 0, f); o.dispose(); }
  // 덩어리 경계(5초·10초)에서도 정현파가 이어진다
  const o = await load(c, 'sine441.wav'), b = new PcmBank(); b.add('s', o.pcm!); const d = (await b.whole('s'))[0]; const w = 2 * Math.PI * 997 / SR, A = 20000 / 32768; let e = 0; for (const x of [SR * 5, SR * 10]) for (let i = x - 300; i < x + 300; i++) e = Math.max(e, Math.abs(d[i]! - A * Math.sin(w * i))); c.log('경계 부근 최대 오차', e.toExponential(2)); ok(e < 1e-3, `경계 오차 ${e}`); o.dispose();
});
void TPS;
