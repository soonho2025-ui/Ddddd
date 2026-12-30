/** 컷을 잇는 규칙: 동작·모양·시선·방향·축을 맞추고, 어긋나면 알려 준다. */
import { type Asset, type Clip, type Id, type Project, type Seq, type SyncSet, assetOf, durOf, endOf, findClip, withClip, withTrack } from '../core/model.ts';
import { type Rate, type Tick, TPS, frameStart, frameAt, floorFrame } from '../core/time.ts'; import { srcAt } from '../core/speed.ts'; import * as O from '../core/ops.ts';
const nearF = (t: Tick, r: Rate): Tick => frameStart(Math.max(0, Math.round(t / frameStart(1, r))), r);
/** 원본의 어떤 시각이 클립의 어디(출력 길이 기준)에 보이는가. 없으면 null */
export function whereIs(c: Clip, src: Tick, r: Rate): Tick | null { const n = frameAt(durOf(c), r); let best = -1, d = Infinity; for (let i = 0; i <= n; i++) { const u = frameStart(i, r), e = Math.abs(srcAt(c.map, Math.min(u, durOf(c) - 1)).t + (i === n ? 1 : 0) - src); if (e < d) { d = e; best = i; } } return best >= 0 && d <= frameStart(1, r) * 0.75 ? frameStart(best, r) : null; }
/** 앞 클립은 동작 직전까지, 뒤 클립은 같은 동작부터 보이게 잇는다. srcA·srcB: 원본에서 같은 동작이 일어나는 시각 */
export function matchAction(p: Project, q: Seq, idA: Id, idB: Id, srcA: Tick, srcB: Tick): Seq { const a = O.get(q, idA), b = O.get(q, idB); if (a.track.id !== b.track.id) throw new O.EditError('같은 트랙의 두 클립을 골라 주세요'); const ua = whereIs(a.clip, srcA, q.rate); if (ua === null || ua <= 0) throw new O.EditError('앞 클립에서 그 동작을 찾지 못했습니다'); let x = O.trim(p, q, idA, 'tail', a.clip.start + ua - endOf(a.clip), true); const nb = findClip(x, idB)!.clip, ub = whereIs(nb, srcB, q.rate); if (ub === null) throw new O.EditError('뒤 클립에서 그 동작을 찾지 못했습니다'); if (ub > 0) x = O.trim(p, x, idB, 'head', ub, true); return x; }
/** 접촉·정점 시각에서 몇 장 앞뒤로 다음 화면을 시작한다. */
export const cutAtPeak = (p: Project, q: Seq, trackId: Id, t: Tick, off: number, asset: Id): Seq => O.switchAngle(p, q, trackId, frameStart(Math.max(0, frameAt(t + 1, q.rate) + off), q.rate), asset);
export type Circle = readonly [x: number, y: number, r: number];
/** 두 원이 겹치는 넓이의 비율(%) */
export function overlap(a: Circle, b: Circle): number { const d = Math.hypot(a[0] - b[0], a[1] - b[1]), R = a[2], r = b[2]; if (d >= R + r) return 0; const A = Math.PI * R * R, B = Math.PI * r * r; let i: number; if (d <= Math.abs(R - r)) i = Math.min(A, B); else { const x = Math.acos((d * d + R * R - r * r) / (2 * d * R)), y = Math.acos((d * d + r * r - R * R) / (2 * d * r)); i = R * R * (x - Math.sin(2 * x) / 2) + r * r * (y - Math.sin(2 * y) / 2); } return (i / (A + B - i)) * 100; }
/** 뒤 화면의 원을 앞 화면의 원에 겹치는 배치(출력 화소) */
/** 배치된 그림(l,t,r,b 화소)을 p를 중심으로 몇 배 키워야 화면 w×h가 빈틈없이 덮이는가. 이미 덮고 있으면 1, 한쪽이 아예 비어 덮을 수 없으면 무한대 */
export const coverFrom = (b: { l: number; t: number; r: number; b: number }, p: readonly [number, number], w: number, h: number): number => { const f = (need: number, have: number): number => (need <= 0.5 ? 1 : have <= 0.5 ? Infinity : need / have); return Math.max(1, f(p[0], p[0] - b.l), f(w - p[0], b.r - p[0]), f(p[1], p[1] - b.t), f(h - p[1], b.b - p[1])); };
export const fitCircle = (a: Circle, b: Circle, w: number, h: number): { x: number; y: number; sx: number; sy: number } => { const s = a[2] / b[2]; return { x: a[0] - w / 2 - (b[0] - w / 2) * s, y: a[1] - h / 2 - (b[1] - h / 2) * s, sx: s, sy: s }; };
export type Dir = 'left' | 'right' | 'front'; /** 화면에서의 쪽을 이르는 말 */ export const WAY: Record<Dir, string> = { left: '왼쪽', right: '오른쪽', front: '앞' };
/** 시선이 향한 쪽에 놓인 화면을 먼저 보여 준다. */
export const byGaze = <T extends { dir?: Dir }>(gaze: Dir, list: readonly T[]): T[] => [...list].sort((a, b) => +(b.dir === gaze) - +(a.dir === gaze));
/** 앞뒤 화면에서 몸이 옮겨 간 양(화면 폭의 비율, +는 오른쪽)이 뒤집혔는가 */
export const flips = (a: number, b: number, thr = 0.05): boolean => Math.abs(a) >= thr && Math.abs(b) >= thr && Math.sign(a) !== Math.sign(b);
type Pt = readonly [number, number];
/** 두 점을 잇는 선에서 카메라가 떨어진 거리. 부호는 선의 어느 쪽인가를 말한다 */
export const sideOf = (p: Pt, q: Pt, c: Pt): number => ((q[0] - p[0]) * (c[1] - p[1]) - (q[1] - p[1]) * (c[0] - p[0])) / (Math.hypot(q[0] - p[0], q[1] - p[1]) || 1);
/** 두 거리가 선의 서로 다른 쪽인가. tol 안이면 선 위에 선 것으로 보아 말하지 않는다 */
export const across = (a: number, b: number, tol = 0.1): boolean => Math.abs(a) > tol && Math.abs(b) > tol && Math.sign(a) !== Math.sign(b);
/** 카메라가 두 사람을 잇는 선의 반대편으로 넘어갔는가. p·q: 축을 이루는 두 점, tol: 축으로 보는 폭(m) */
export const crosses = (p: Pt, q: Pt, a: Pt, b: Pt, tol = 0.1): boolean => across(sideOf(p, q, a), sideOf(p, q, b), tol);
/** 두 시점이 벌어진 각도(0..180) */
export const turnBy = (a: number, b: number): number => { const d = (((b - a) % 360) + 540) % 360 - 180; return Math.abs(d); };
/** 같은 사람을 비슷한 자리에서 이어 찍으면 튀어 보인다: 30도 미만이면서 화면에서의 키(h)도 1.3배 안쪽으로 비슷하면 경고 */
export const tooClose = (a: { deg: number; h?: number }, b: { deg: number; h?: number }, min = 30): boolean => turnBy(a.deg, b.deg) < min - 1e-9 && Math.abs(Math.log2((b.h ?? 1) / (a.h ?? 1))) < 0.378;
/** 한 구간만 다른 크기로 보여 주고 되돌아온다(뒤의 시각은 그대로). */
export function insertView(q: Seq, id: Id, a: Tick, b: Tick, tf: Partial<Clip['tf']>): Seq { let x = q, cur = id; const c = O.get(q, id).clip; if (b <= a || a < c.start || b > endOf(c)) throw new O.EditError('구간이 클립 밖입니다'); if (a > c.start) { const s = O.split(x, cur, a); x = s.seq; cur = s.right; } if (b < endOf(findClip(x, cur)!.clip)) x = O.split(x, cur, b).seq; return withClip(x, { ...findClip(x, cur)!.clip, tf: { ...findClip(x, cur)!.clip.tf, ...tf } }); }
export interface Shot { t: Tick; d: Tick; wide: boolean }
/** 좁은 화면이 n번 이어졌으면 다음 구절 첫머리에 전체를 보여 줄 자리를 준다. */
export function needWide(shots: readonly Shot[], phrases: readonly Tick[], n: number, len: Tick): { a: Tick; b: Tick }[] { const o: { a: Tick; b: Tick }[] = []; let run = 0; for (const s of [...shots].sort((a, b) => a.t - b.t)) { if (s.wide) { run = 0; continue; } if (++run < n) continue; const at = phrases.find(p => p >= s.t + s.d - 1 || (p > s.t && p < s.t + s.d)); if (at !== undefined && !o.some(x => x.a === at) && !shots.some(x => x.wide && x.t < at + len && x.t + x.d > at)) { o.push({ a: at, b: at + len }); run = 0; } } return o; }
export interface Pose { /** 지지하는 발 */ foot?: 'L' | 'R' | 'both' | 'air'; /** 관절 각도(도) */ ang?: Record<string, number>; /** 몸이 향한 쪽 */ face?: Dir; prop?: string }
/** 컷 앞뒤의 자세에서 달라진 것만 알려 준다. */
export function poseDiff(a: Pose, b: Pose, thr = 20): { what: string; from: string; to: string }[] { const F: Record<string, string> = { L: '왼발', R: '오른발', both: '두 발', air: '공중' }, o: { what: string; from: string; to: string }[] = []; if (a.foot && b.foot && a.foot !== b.foot) o.push({ what: '지지하는 발', from: F[a.foot]!, to: F[b.foot]! }); for (const k of Object.keys(a.ang ?? {})) { const x = a.ang![k]!, y = b.ang?.[k]; if (y !== undefined && Math.abs(x - y) > thr) o.push({ what: k, from: `${Math.round(x)}°`, to: `${Math.round(y)}°` }); } if (a.face && b.face && a.face !== b.face) o.push({ what: '몸 방향', from: WAY[a.face], to: WAY[b.face] }); if ((a.prop ?? '') !== (b.prop ?? '')) o.push({ what: '소품·옷', from: a.prop ?? '없음', to: b.prop ?? '없음' }); return o; }
/** 같은 동작이 든 두 구간을 차례로 놓는다: 동작 앞뒤로 pre·post만큼 */
export function inTurn(a: { asset: Asset; t: Tick }, b: { asset: Asset; t: Tick }, pre: Tick, post: Tick, start: Tick, mk: (a: Asset, start: Tick, src: Tick, dur: Tick) => Clip): Clip[] { const A = mk(a.asset, start, Math.max(0, a.t - pre), pre + post); return [A, mk(b.asset, endOf(A), Math.max(0, b.t - pre), pre + post)]; }
/** 멈춰 있다가 갑자기 움직이는 자리를 먼저 보여 준다. 값은 움직임 크기(0..1) */
export const smash = <T extends { before: number; after: number }>(l: readonly T[]): (T & { gap: number })[] => l.map(x => ({ ...x, gap: x.after - x.before - x.before * 0.5 })).sort((a, b) => b.gap - a.gap);
export interface Take { asset: Id; a: Tick; b: Tick; section: string; rate: number }
/** 구간 이름으로 거르고 평점 높은 순으로 */
export const takes = (l: readonly Take[], section?: string): Take[] => l.filter(t => !section || t.section === section).sort((a, b) => b.rate - a.rate || a.a - b.a);
/** 대표 화면을 두고 한 구간만 다른 카메라로 */
export const visit = (p: Project, q: Seq, trackId: Id, a: Tick, b: Tick, asset: Id): Seq => O.switchAngle(p, q, trackId, a, asset, b);
/** 재생하면서 누른 순간을 그때 보이던 장으로 되돌려 자른다. lag: 누른 뒤 신호가 온 시간 */
export const liveCut = (p: Project, q: Seq, trackId: Id, t: Tick, lag: Tick, asset: Id): Seq => O.switchAngle(p, q, trackId, floorFrame(Math.max(0, t - lag), q.rate), asset);
/** 여러 원본의 같은 신호(박수·불빛)를 한 시각에 맞춘다. */
export function alignAt(q: Seq, items: readonly { id: Id; t: Tick }[], at: Tick): Seq { let x = q; for (const { id, t } of items) { const f = findClip(x, id); if (!f) continue; const u = whereIs(f.clip, t, q.rate); if (u === null) throw new O.EditError('클립 안에서 신호를 찾지 못했습니다'); const s = nearF(at - u, q.rate); if (s < 0) throw new O.EditError('시작보다 앞으로는 옮길 수 없습니다'); x = withTrack(x, { ...findClip(x, id)!.track, clips: findClip(x, id)!.track.clips.map(c => (c.id === id ? { ...c, start: s } : c)).sort((a, b) => a.start - b.start) }); } return x; }
/** 여러 시점에서 같은 순간을 차례로 돌려 멈춘 듯 보이게 한다. each: 시점마다의 장수 */
export function bullet(p: Project, set: SyncSet, order: readonly Id[], perf: Tick, each: number, start: Tick, r: Rate, step = 0): Clip[] { let i = 0; return order.map((asset, k) => { const n = each, a = assetOf(p, asset); if (!a) throw new O.EditError('묶음에 없는 시점입니다'); const s = start + frameStart(i, r), d = frameStart(i + n, r) - frameStart(i, r); i += n; const m = set.members.find(x => x.asset === asset); if (!m) throw new O.EditError('묶음에 없는 시점입니다'); const c = O.angleClip(p, set, asset, perf, d, s); return { ...c, map: [{ d, s: O.toSrc(m, perf + frameStart(k * step, r)), v0: 0, v1: 0 }] }; }); }
/** 방금 장면을 느리게 다시 보여 준다. */
export function replay(q: Seq, id: Id, from: Tick, d: Tick, speed: number): Seq { const c = O.get(q, id).clip, r = q.rate; if (from < c.start || from + d > endOf(c)) throw new O.EditError('다시 볼 구간이 클립 밖입니다'); const at = from + d; let x = q; if (at < endOf(c)) x = O.split(q, id, at).seq; const s = srcAt(c.map, from - c.start).t, D = nearF(Math.round(d / speed), r); const piece: Clip = { ...O.sliceClip(c, from - c.start, from - c.start + d, true), start: at, map: [{ d: D, s, v0: speed, v1: speed }], name: '다시 보기' }; const t = findClip(x, id)!.track.id; return O.place(x, t, piece, 'insert'); }
export const secs = (t: Tick): number => t / TPS;
