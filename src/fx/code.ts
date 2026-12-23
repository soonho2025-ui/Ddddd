/** 나만의 효과(N69): 짧은 글로 쓴 효과를 효과 목록의 하나로 돌린다. */
import { any, color, data, fx, pct } from '../render/types.ts'; import { SHADERS } from '../gpu/shaders.gen.ts'; import { srgbEnc } from '../gpu/color.ts'; import { type CodeError, type Made, compile } from '../sdk/lang.ts'; import { SAMPLES } from '../sdk/samples.ts'; import { countAt } from '../core/tempo.ts'; import { TPS } from '../core/time.ts'; import { matteOf } from './comp.ts';
export interface Coded { id: string; made?: Made; err?: CodeError }
const memo = new Map<string, Coded>(); let seq = 0;
/** 글을 한 번만 읽어 셰이더 표에 올린다. */
export function coded(src: string): Coded { let k = memo.get(src); if (k) return k; const id = `x_${++seq}`; try { const made = compile(src); SHADERS[id] = made.def; k = { id, made }; } catch (e) { k = { id, err: e as CodeError }; } if (memo.size > 400) memo.delete(memo.keys().next().value!); memo.set(src, k); return k; }
fx('code', 'N69', '나만의 효과', 'mine', 'canvas', [any('src', '효과 글', 'text', SAMPLES[0]!.src), pct('p1', '조절 1', 0.5), pct('p2', '조절 2', 0.5), pct('p3', '조절 3', 0.5), pct('p4', '조절 4', 0.5), color('c1', '색 1', '#ff8468'), data('matte', '사람 분리 자료', 'matte')], (c, s) => {
  const k = coded(String(c.val('src') ?? '')); if (!k.made) return s; const m = k.made, tex = [s]; if (m.uses.old) tex.push(c.prev(-Math.min(c.u, Math.round(m.back * TPS)))); if (m.uses.body) tex.push(matteOf(c) ?? c.g.fill(4, 4, [1, 1, 1, 1]));
  const g = m.uses.beat ? c.r.gridOf(c.v) : null, at = g && g.beats.length > 1 ? countAt(g, c.v.T, 8) : null, b = c.beat, f = at ? at.frac : b - Math.floor(b), q = c.v.q; return c.g.pass(k.id, tex, { c1: c.col('c1').slice(0, 3).map(srgbEnc), t: c.u / TPS, size: [q.w, q.h], beat: f, count: at ? at.count : (((Math.floor(b) % 8) + 8) % 8) + 1, hit: (1 - f) ** 3, p1: c.num('p1'), p2: c.num('p2'), p3: c.num('p3'), p4: c.num('p4') });
}, { tip: '짧은 글로 화면을 바꾸는 나만의 효과입니다. 본보기를 고쳐 쓰는 것이 가장 쉽습니다.' });
/** 글 머리에 적은 처음 값 */
export const startOf = (src: string): Record<string, any> => { const m = coded(src).made; return { src, ...Object.fromEntries((m?.knobs ?? []).map(k => [k.k, k.d])) }; };
