// 가상 무대에서 모델이 본 후보(테이프)와 정답을 작은 시험 자료로 줄인다. node tests/data/make.mjs
import { readFileSync, writeFileSync } from 'node:fs'; import { gzipSync } from 'node:zlib'; import { join, dirname } from 'node:path'; import { fileURLToPath } from 'node:url'; import { pack, unpack } from '../browser/tape.ts'; import { planted } from '../../src/dance/pose.ts';
const here = dirname(fileURLToPath(import.meta.url)), root = join(here, '../..');
for (const n of process.argv.length > 2 ? process.argv.slice(2) : ['stage_front', 'stage_left', 'stage_close', 'cross_cam', 'pair_cam', 'solo_cam']) {
  const t = unpack(readFileSync(join(root, `build/out/tape_${n}.bin`))), d = JSON.parse(readFileSync(join(root, `build/stage/${n}.json`), 'utf8')), J = d.joints, id = x => J.indexOf(x) * 3; const [L, R, S, T] = ['LeftUpLeg', 'RightUpLeg', 'LeftArm', 'RightArm'].map(id); const P = d.who.length; const r1 = v => Math.round(v * 10) / 10, r3 = v => Math.round(v * 1000) / 1000;
  const hub = t.gt.j.map(g => g.map(p => [r1((p[L] + p[R] + p[S] + p[T]) / 4), r1((p[L + 1] + p[R + 1] + p[S + 1] + p[T + 1]) / 4), r1(Math.hypot(p[L] - p[S], p[L + 1] - p[S + 1]))])); const head = t.gt.j.map(g => g.map(p => [r1(p[id('Head')]), r1(p[id('Head') + 1])])); const at = q => t.from + q * t.step;
  const foot = []; for (let g = 0; g < P; g++) { const w = d.frames.map(f => f.p[g].w); foot.push(['Left', 'Right'].map(s => { const c = planted(w, [`${s}Foot`, `${s}ToeBase`].map(id), d.fps); return Array.from({ length: t.n }, (_, q) => c[at(q)]).join(''); })); }
  const floor = Array.from({ length: t.n }, (_, q) => d.frames[at(q)].p.map(p => [r3((p.w[id('LeftFoot')] + p.w[id('RightFoot')]) / 2), r3((p.w[id('LeftFoot') + 2] + p.w[id('RightFoot') + 2]) / 2)]));
  const z = gzipSync(pack({ ...t, gt: { hub, head, foot, floor, cam: d.frames[0].cam.slice(0, 3), beat: d.beat, t0: d.t0 } }), { level: 9 }); writeFileSync(join(here, `${n}.tape.gz`), z); console.log(n, t.n, `${(z.length / 1024).toFixed(0)}KB`);
}
