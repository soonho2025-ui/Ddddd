/** 배치 행렬 효과: 고정 추적, 돌리 줌, 화면 교체, 2.5D 카메라 (D05·D08) */
import { type M3, about, homography, mapP, mmul, scaleM, shift } from '../core/mat.ts';
import { type MatTrack, type PoseTrack, matAt } from '../render/bank.ts';
import { PARTS, anchorAt, heightAt } from '../render/anchor.ts';
import type { FxCtx } from '../render/renderer.ts';
import { any, bool, data, mx, num, pct, px, sel, type Param } from '../render/types.ts';
const M = 'move'; export const partSel: Param = sel('part', '기준 부위', 'torso', PARTS.map(p => [p[0], p[1]] as const));
export const who: Param[] = [data('track', '추적 자료', 'track'), { ...num('person', '사람', 0, 0, 99, 1), still: true }, partSel];
/** 부위의 캔버스 위치(배치 전 기본 행렬 기준) */
export function spot(c: FxCtx, i = c.frame): [number, number] | null { const a = anchorAt(c.data('track'), i, Math.round(c.num('person')), c.str('part')); if (!a) return null; const [w, h] = c.r.srcSize(c.v, c.clip); return mapP(c.r.baseMatrix(c.v, c.clip, c.u), a[0] * w, a[1] * h); }
mx('bodylock', 'D05-17', '피사체 고정 추적', M, 'mat', [...who, num('ref', '기준 프레임', 0, 0, 1e7, 1), pct('k', '고정 강도', 1), num('inertia', '관성(장)', 0, 0, 60, 1), sel('axis', '방향', 'both', [['both', '가로·세로'], ['x', '가로만'], ['y', '세로만']]), sel('to', '고정할 자리', 'here', [['here', '기준 장의 자리'], ['mid', '화면 가운데']]), num('zoom', '가장자리 가리기', 1, 1, 3, 0.01, '배')], c => {
  const r = spot(c, c.num('ref')); const n = Math.round(c.num('inertia')); let x = 0, y = 0, w = 0; for (let d = -n * 2; d <= n * 2; d++) { const p = spot(c, c.frame + d); if (!p) continue; const g = n ? Math.exp((-d * d) / (2 * n * n)) : 1; x += p[0] * g; y += p[1] * g; w += g; } const to = r && c.str('to') === 'mid' ? ([c.v.q.w / 2, r[1]] as [number, number]) : r, z = Math.max(1, c.num('zoom')), k = c.num('k'), a = c.str('axis'), about1 = to && z > 1 ? about(to[0], to[1], scaleM(z)) : null; if (!to || !w) return about1; const m = shift(a === 'y' ? 0 : (to[0] - x / w) * k, a === 'x' ? 0 : (to[1] - y / w) * k); return about1 ? mmul(about1, m) : m;
});
/** 돌리 줌 배율: 피사체 높이를 기준 높이로 맞춘다. */
export const dollyScale = (h: number, ref: number, k = 1): number => 1 + (ref / Math.max(1e-6, h) - 1) * k;
mx('dollyzoom', 'D05-18', '돌리 줌', M, 'mat', [data('track', '포즈 자료', 'pose'), { ...num('person', '사람', 0, 0, 99, 1), still: true }, px('h', '맞출 키(0=가장 큰 순간)', 0, 0, 4000), pct('k', '세기', 1), num('win', '부드럽게(장)', 6, 0, 60, 1)], c => {
  const t = c.data<PoseTrack>('track'); if (!t) return null; const id = Math.round(c.num('person')), [, H] = c.r.srcSize(c.v, c.clip), bm = c.r.baseMatrix(c.v, c.clip, c.u), z = Math.hypot(bm[3]!, bm[4]!); const n = Math.round(c.num('win')); let h = 0, w = 0; for (let d = -n; d <= n; d++) { const g = Math.exp((-d * d) / (2 * (n / 2 + 0.3) ** 2)); h += heightAt(t, id, c.frame + d) * H * z * g; w += g; } h /= w; let ref = c.num('h'); if (!ref) { const p = t.people.find(x => x.id === id) ?? t.people[0]; if (p) for (let i = p.a; i <= p.b; i += 3) ref = Math.max(ref, heightAt(t, id, i) * H * z); } if (!ref || h < 4) return null; const f = anchorAt(t, c.frame, id, 'torso'); if (!f) return null; const [W2, H2] = c.r.srcSize(c.v, c.clip), q = mapP(bm, f[0] * W2, f[1] * H2); return about(q[0], q[1], scaleM(dollyScale(h, ref, c.num('k'))));
});
mx('corner', ['D08-09', 'D13-04'], '화면 교체(네 모서리)', M, 'mat', [any('q', '네 모서리(왼위·오른위·오른아래·왼아래)', 'points', [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]), data('track', '평면 추적 자료', 'mat'), num('ref', '모서리를 정한 프레임', 0, 0, 1e7, 1), any('host', '추적한 클립', 'clip', null), { ...bool('src', '모서리를 추적한 영상 기준으로 적음', false), still: true }], c => {
  // 모서리는 캔버스 비율(또는 추적한 영상 비율)로 적고, 추적 자료가 있으면 그 화면의 움직임을 그대로 따라간다.
  const q = c.val<[number, number][]>('q'), { w, h } = c.v.q; let pts = q.map(p => [p[0] * w, p[1] * h] as [number, number]); const m = hostMove(c, c.bool('src')); if (m) pts = (c.bool('src') ? q.map(p => [p[0], p[1]] as [number, number]) : pts).map(p => mapP(m, p[0], p[1])); const [sw, sh] = c.r.srcSize(c.v, c.clip), cr = c.clip.tf.crop ?? [0, 0, 0, 0]; const src: [number, number][] = [[cr[0] * sw, cr[1] * sh], [(1 - cr[2]) * sw, cr[1] * sh], [(1 - cr[2]) * sw, (1 - cr[3]) * sh], [cr[0] * sw, (1 - cr[3]) * sh]]; const B = c.r.baseMatrix(c.v, c.clip, c.u); return homography(src.map(p => mapP(B, p[0], p[1])), pts);
});
/** 다른 클립(host)의 추적 자료에 따른 캔버스 위의 움직임: 기준 프레임 → 지금. src면 기준 프레임의 원본 비율 → 지금 캔버스 */
export function hostMove(c: FxCtx, src = false): M3 | null {
  const t = c.data<MatTrack>('track'); if (!t || t.kind !== 'mat') return null; const id = c.val<string | null>('host'); const o = id ? c.r.liveOf(c.v, id, c.T) : null, host = o ?? c.clip; const u = c.T - host.start; const w = c.r.where(c.v, host, u); if (!w) return null; const [sw, sh] = c.r.srcSize(c.v, host); const n = (i: number): M3 => { const r = matAt(t, i); return mmul(scaleM(sw, sh), [r[0]!, r[3]!, r[6]!, r[1]!, r[4]!, r[7]!, r[2]!, r[5]!, r[8]!], scaleM(1 / sw, 1 / sh)); }; const inv = (m: M3) => c.r.inv(m); const B = c.r.matrix(c.v, host, u).m; return src ? mmul(B, n(w.x), inv(n(c.num('ref'))), scaleM(sw, sh)) : mmul(B, n(w.x), inv(n(c.num('ref'))), inv(B));
}
/** 시차: 초점거리 f(화소), 카메라 이동 d(m), 깊이 z(m) → 화면 이동(화소) */
export const parallaxPx = (f: number, d: number, z: number): number => (f * d) / z;
mx('cam25', 'D08-18', '시차 카메라(층)', M, 'mat', [num('z', '이 층의 깊이(m)', 3, 0.2, 100, 0.1), num('f', '초점거리(화소)', 1000, 100, 5000, 10), num('dx', '카메라 가로 이동(m)', 0, -5, 5, 0.01), num('dy', '카메라 세로 이동(m)', 0, -5, 5, 0.01), num('dz', '카메라 앞 이동(m)', 0, -5, 5, 0.01), num('z0', '크기 기준 깊이(m)', 0, 0, 100, 0.1)], c => { const z = c.num('z'), z1 = Math.max(0.05, z - c.num('dz')), f = c.num('f'), z0 = c.num('z0') || z; void z0; return mmul(shift(parallaxPx(f, c.num('dx'), z1), parallaxPx(f, c.num('dy'), z1)), about(c.v.q.w / 2, c.v.q.h / 2, scaleM(z / z1))); });
