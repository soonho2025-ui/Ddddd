/** 분석 결과 보관함. 모든 자료는 원본의 프레임 번호로 색인하고 좌표는 0..1로 정규화한다. */
import { unpack8 } from './rle.ts'; import type { Id } from '../core/model.ts';
import type { Tex } from '../gpu/gpu.ts';
import type { Gfx } from '../gpu/gfx.ts';
export interface PointTrack { kind: 'point'; n: number; pts: Float32Array; ok: Uint8Array; /** 손으로 고정한 프레임 */ lock?: Record<number, [number, number]> }
export interface PoseTrack { kind: 'pose'; n: number; /** 사람마다 프레임 × 33관절 × (x, y, z, 신뢰도) */ people: { id: number; name?: string; a: number; b: number; j: Float32Array }[] }
export interface MatTrack { kind: 'mat'; n: number; /** 프레임마다 3×3(정규화 좌표) */ m: Float64Array; info?: Record<string, any> }
/** 프레임은 w×h 바이트 그대로이거나 줄여 담은 것(rle.ts). 이름 뒤에 #번호를 붙이면 그 사람만(예: d12#2) */
export interface Matte { kind: 'matte'; n: number; w: number; h: number; ch: 1; frames: (Uint8Array | null)[]; /** 화소마다 사람 번호 */ who?: (Uint8Array | null)[]; /** 분석한 간격(프레임). 사이 프레임은 가까운 것을 쓴다 */ step?: number }
/** 0 가까움 … 255 멂(near~far 미터를 고르게). 무대와 사람을 나눠 담으면 frames 대신 base·cut·who·z를 쓴다. */
export interface DepthMap { kind: 'depth'; n: number; w: number; h: number; frames: (Uint8Array | null)[]; /** 거리값 0과 255가 뜻하는 거리(m) */ near?: number; far?: number; /** 초점거리(화면 높이 단위) */ focal?: number; base?: Uint8Array; cut?: (Uint8Array | null)[]; who?: (Uint8Array | null)[]; /** 사람 번호 → 프레임마다의 거리값 0..255 */ z?: Record<number, Uint8Array>; step?: number; /** 사람 영역(cut·who)을 빌려 온 인물 자료. 저장할 때는 겹쳐 담지 않는다. */ of?: string }
export interface Series { kind: 'series'; n: number; dim: number; v: Float32Array; /** 초당 표본(프레임 기준이면 0) */ rate: number }
export interface Plate { kind: 'plate'; w: number; h: number; px: Uint8Array }
export interface Lut { kind: 'lut'; size: number; dim: 1 | 3; rgb: Float32Array; min: number[]; max: number[]; name?: string }
export interface FaceTrack { kind: 'face'; n: number; people: { id: number; box: Float32Array }[] }
export interface Camera { kind: 'camera'; n: number; /** 초점거리(화면 폭 = 1) */ f: number; /** 프레임마다 R(9)·t(3): 카메라 좌표 = R·세계 + t (오른쪽, 아래, 앞) */ rt: Float64Array; /** 고정된 점들의 세계 자리 xyz */ pts: Float32Array; /** 제자리에서 돌리기만 한 카메라(깊이를 모른다) */ rot?: boolean; info?: { rms: number; used: number } }
export type Datum = PointTrack | PoseTrack | MatTrack | Matte | DepthMap | Series | Plate | Lut | FaceTrack | Camera;
export interface Spill { load(id: Id): Promise<Datum | null>; save(id: Id, d: Datum): Promise<void> }

/** 꼬리표(#사람, 그 사람만 빼려면 #-사람)를 떼고 자료 번호만 */
export const bare = (id: Id): Id => { const k = id.indexOf('#'); return k < 0 ? id : id.slice(0, k); };
export const personOf = (id: string): number => { const k = id.indexOf('#'); return k < 0 ? 0 : Number(id.slice(k + 1)) || 0; };
const nearest = (f: (Uint8Array | null)[], i: number, n: number, step = 1): number => { i = Math.max(0, Math.min(n - 1, i)); for (let d = 0; d <= Math.max(1, step); d++) { if (f[i - d]) return i - d; if (f[i + d]) return i + d; } return -1; };
/** 자료의 i번째 그림(w×h 바이트)과 실제로 쓴 프레임 번호. 없으면 null */
export function mapAt(d: Matte | DepthMap, i: number, who = 0): { k: number; px: () => Uint8Array } | null {
  const N = d.w * d.h, raw = (f: Uint8Array): Uint8Array => (f.length === N ? f : unpack8(f, N)); if (d.kind === 'depth' && d.base) { const k = nearest(d.cut ?? [], i, d.n, d.step); return { k, px: () => { const o = d.base!.slice(); if (k < 0) return o; const a = raw(d.cut![k]!), w = d.who?.[k] ? raw(d.who[k]!) : null; for (let q = 0; q < N; q++) { const v = a[q]!; if (v < 24) continue; const z = d.z?.[w ? w[q]! : 0]?.[k]; if (z !== undefined) o[q] = v > 110 ? z : o[q]; } return o; } }; }
  const k = nearest(d.frames, i, d.n, d.step); if (k < 0) return null; return { k, px: () => { const a = raw(d.frames[k]!); if (!who || d.kind !== 'matte' || !d.who?.[k]) return a; const w = raw(d.who[k]!), o = new Uint8Array(N); for (let q = 0; q < N; q++) if (who > 0 ? w[q] === who : w[q] !== -who) o[q] = a[q]!; return o; } };
}
export class Bank {
  private m = new Map<Id, Datum>(); private tex = new Map<string, { t: Tex; use: number }>(); private tick = 0; spill: Spill | null = null; dry = false;
  readonly g: Gfx; constructor(g: Gfx) { this.g = g; }
  set(id: Id, d: Datum): void { this.m.set(id, d); this.drop(id); }
  get<T extends Datum = Datum>(id: Id | null | undefined): T | null { return id ? ((this.m.get(bare(id)) as T) ?? null) : null; }
  has(id: Id): boolean { return this.m.has(bare(id)); }
  remove(id: Id): void { this.m.delete(id); this.drop(id); }
  private drop(id: Id): void { for (const [k, v] of this.tex) if (k.startsWith(id + '|') || k.startsWith(id + '#')) { this.tex.delete(k); this.g.gpu.free(v.t); } }
  clear(): void { for (const v of this.tex.values()) this.g.gpu.free(v.t); this.tex.clear(); this.m.clear(); }
  async ensure(id: Id): Promise<void> { id = bare(id); if (this.m.has(id)) return; const d = await this.spill?.load(id); if (d) this.m.set(id, d); else throw new Error('분석 자료를 찾지 못했습니다. 다시 분석해 주세요'); }
  /** 자료 일부를 텍스처로 올려 재사용한다. make가 만든 텍스처는 보관함이 갖는다. */
  texture(key: string, make: () => Tex, max = 48): Tex { if (this.dry) return make(); const e = this.tex.get(key); this.tick++; if (e) { e.use = this.tick; return e.t; } const t = this.g.detach(make()); this.tex.set(key, { t, use: this.tick }); if (this.tex.size > max) { let old = '', u = Infinity; for (const [k, v] of this.tex) if (v.use < u && v.use < this.tick - 24) { u = v.use; old = k; } if (old) { this.g.gpu.free(this.tex.get(old)!.t); this.tex.delete(old); } } return t; }
}
/** 원본 프레임 위치(소수 가능)에서 점 자료 읽기 */
const LOCK = new WeakMap<object, { f: number; x: number; y: number }[]>();
/** 고정한 프레임에서의 어긋남을 그 사이 프레임에 고르게 나눠 준다. */
function pull(d: PointTrack, k: number): [number, number] { let l = LOCK.get(d); if (!l) { l = Object.keys(d.lock!).map(Number).sort((a, b) => a - b).map(f => ({ f, x: d.lock![f]![0] - d.pts[f * 2]!, y: d.lock![f]![1] - d.pts[f * 2 + 1]! })); if (l.length && l[0]!.f > 0) l.unshift({ f: 0, x: 0, y: 0 }); LOCK.set(d, l); } let i = 0; while (i < l.length - 1 && l[i + 1]!.f <= k) i++; const a = l[i]!, b = l[Math.min(l.length - 1, i + 1)]!, w = b.f > a.f ? Math.max(0, Math.min(1, (k - a.f) / (b.f - a.f))) : 0; return [d.pts[k * 2]! + a.x + (b.x - a.x) * w, d.pts[k * 2 + 1]! + a.y + (b.y - a.y) * w]; }
export function pointAt(d: PointTrack, i: number): [number, number, number] { const n = d.n, a = Math.max(0, Math.min(n - 1, Math.floor(i))), b = Math.min(n - 1, a + 1), w = Math.min(1, Math.max(0, i - a)); const g = (k: number): [number, number] => (d.lock ? d.lock[k] ?? pull(d, k) : [d.pts[k * 2]!, d.pts[k * 2 + 1]!]); const p = g(a), q = g(b); return [p[0] + (q[0] - p[0]) * w, p[1] + (q[1] - p[1]) * w, d.ok[a]! && d.ok[b]! ? 1 : 0]; }
export function jointAt(d: PoseTrack, person: number, joint: number, i: number): [number, number, number, number] | null { const p = d.people.find(x => x.id === person) ?? d.people[0]; if (!p) return null; const a = Math.max(p.a, Math.min(p.b, Math.floor(i))), b = Math.min(p.b, a + 1), w = Math.min(1, Math.max(0, i - a)); const r: number[] = []; for (let k = 0; k < 4; k++) { const x = p.j[((a - p.a) * 33 + joint) * 4 + k]!, y = p.j[((b - p.a) * 33 + joint) * 4 + k]!; r.push(x + (y - x) * w); } return r as [number, number, number, number]; }
export function matAt(d: MatTrack, i: number): number[] { const a = Math.max(0, Math.min(d.n - 1, Math.floor(i))), b = Math.min(d.n - 1, a + 1), w = Math.min(1, Math.max(0, i - a)); const r = new Array(9); for (let k = 0; k < 9; k++) r[k] = d.m[a * 9 + k]! * (1 - w) + d.m[b * 9 + k]! * w; return r; }
export const seriesAt = (d: Series, i: number, c = 0): number => { const a = Math.max(0, Math.min(d.n - 1, Math.floor(i))), b = Math.min(d.n - 1, a + 1), w = Math.min(1, Math.max(0, i - a)); return d.v[a * d.dim + c]! * (1 - w) + d.v[b * d.dim + c]! * w; };
