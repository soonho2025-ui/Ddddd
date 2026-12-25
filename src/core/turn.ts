/** 옆으로 누워 찍힌 원본을 바로 세운다: 저장된 각도와 보이는 크기를 고치고, 누운 화면에서 잰 자료와 거기에 기대던 것을 걷고, 화면 모양도 따라 바꾼다. */
import { type Asset, type Clip, type Id, type Project, type Seq, assetOf } from './model.ts';
import { reshape } from './deliver.ts';
export type Quarter = 0 | 90 | 180 | 270;
export const quarter = (deg: number): Quarter => ((((Math.round(deg / 90) * 90) % 360) + 360) % 360) as Quarter;
/** 원본의 기록을 시계 방향으로 돌린다. turn은 사람이 더 돌린 각도로, 파일을 다시 이어도 남는다. */
export function turnAsset(a: Asset, deg: number): Asset { const d = quarter(deg); if (!d) return a; const { turn, ...r } = a, t = quarter((turn ?? 0) + d); return { ...r, rot: quarter((a.rot ?? 0) + d), ...(d !== 180 && a.w && a.h ? { w: a.h, h: a.w } : {}), ...(t ? { turn: t } : {}) }; }
/** 잘라 낸 네모(왼쪽·위·폭·높이, 비율)도 그림과 함께 돈다 */
export function turnBox(b: readonly number[], deg: number): [number, number, number, number] { const [x, y, w, h] = b as [number, number, number, number], d = quarter(deg); return d === 90 ? [1 - y - h, x, h, w] : d === 180 ? [1 - x - w, 1 - y - h, w, h] : d === 270 ? [y, 1 - x - w, h, w] : [x, y, w, h]; }
/** 화면의 자리를 잰 자료. 밝기의 흐름이나 색표는 돌려도 그대로다 */ const SEEN = /^(matte|plate|depth|face|pose|point|mat|camera)$/;
const near = (a: number, b: number): boolean => Math.abs(a / b - 1) < 0.02;
/** 이 원본으로만 짠 편집본이면(다른 것도 모두 새 모양이면) 화면도 함께 눕히거나 세운다 */
function stand(q: Seq, p: Project, was: Asset, a: Asset): Seq { if (!was.w || !was.h || !near(q.w / q.h, was.w / was.h)) return q; const l = q.tracks.filter(t => t.role === 'program').flatMap(t => t.clips).filter(c => c.kind === 'media' && c.asset); if (!l.length || !l.every(c => { const x = assetOf(p, c.asset); return !!x?.w && !!x.h && near(x.w / x.h, a.w! / a.h!); })) return q; const fit = new Map(q.tracks.flatMap(t => t.clips.map(c => [c.id, c.tf?.fit] as const))), y = reshape(q, q.h, q.w, 'contain'); return { ...y, tracks: y.tracks.map(t => ({ ...t, clips: t.clips.map(c => (c.tf && fit.get(c.id) ? { ...c, tf: { ...c.tf, fit: fit.get(c.id)! } } : c)) })) }; }
export interface Turned { p: Project; /** 걷어 낸 효과와 얹은 것의 수 */ lost: number; /** 화면 모양도 바뀐 편집본 */ stood: Id[] }
/** loose: 사라진 자료를 쓰던 것을 떼어 낸 클립과 뗀 수를 돌려준다. 클립이 통째로 그 자료이면 null */
export function turnVideo(p: Project, id: Id, deg: number, loose: (c: Clip, gone: ReadonlySet<Id>) => { c: Clip | null; n: number }): Turned {
  const was = assetOf(p, id), d = quarter(deg); if (!was || !d) return { p, lost: 0, stood: [] }; const a = turnAsset(was, d), gone = new Set(Object.entries(p.data).filter(([, x]) => x.asset === id && SEEN.test(x.kind)).map(([k]) => k)); let lost = 0; const stood: Id[] = [];
  const next: Project = { ...p, assets: p.assets.map(x => (x.id === id ? a : x)), data: Object.fromEntries(Object.entries(p.data).filter(([k]) => !gone.has(k))) };
  const seqs = p.seqs.map(q => { let same = true; const tracks = q.tracks.map(t => { let ch = false; const clips = t.clips.flatMap(c => { const r = gone.size ? loose(c, gone) : { c, n: 0 }; let k = r.c; lost += r.n; if (k?.asset === id && k.tf?.crop) k = { ...k, tf: { ...k.tf, crop: turnBox(k.tf.crop, d) } }; if (k !== c) ch = true; return k ? [k] : []; }); if (ch) same = false; return ch ? { ...t, clips } : t; }); const y = same ? q : { ...q, tracks }, z = d === 180 ? y : stand(y, next, was, a); if (z !== y) stood.push(q.id); return z; });
  return { p: { ...next, seqs }, lost, stood };
}
/** 네 방향(0·90·180·270도 더 돌렸을 때)으로 사람을 찾아본 점수 가운데 바로 선 쪽. 뚜렷하지 않으면 null */
export function uprightOf(score: readonly number[], of: readonly Quarter[] = [0, 90, 180, 270], least = 0.45): Quarter | null { const l = of.map(d => ({ d, s: score[d / 90] ?? 0 })).sort((a, b) => b.s - a.s), top = l[0]; return top && top.s >= least && top.s >= (l[1]?.s ?? 0) * 1.25 ? top.d : null; }
/** 찾은 몸이 바로 서 있을수록 1에 가깝다: 코에서 골반으로 가는 길이 아래를 향하는 정도에 확신을 곱한다 */
export function standing(j: Float32Array, aspect: number, score: number): number { const x = ((j[23 * 4]! + j[24 * 4]!) / 2 - j[0]!) * aspect, y = (j[23 * 4 + 1]! + j[24 * 4 + 1]!) / 2 - j[1]!, l = Math.hypot(x, y); return l > 1e-6 ? Math.max(0, y / l) * score : 0; }
