/** 작업자 무리가 맡는 부호화 작업 */
import { TASKS } from '../vision/tasks.ts'; import { out } from '../core/kernel.ts';
TASKS.prores = (k, x) => { const cap = x.w * x.h * 4 + 65536, o = new Uint8Array(cap); const n = k.call('prores_enc', x.y, x.u, x.v, x.w, x.h, 0, x.c[0], x.c[1], x.c[2], x.bpm, out(o), cap); if (n < 0) throw new Error('ProRes 부호화에 실패했습니다'); const r = o.slice(0, n); return { out: r, move: [r.buffer] }; };
