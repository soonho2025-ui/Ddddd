/** 분석 결과 보관함. 모든 자료는 원본의 프레임 번호로 색인하고 좌표는 0..1로 정규화한다. */
import { unpack8 } from './rle.ts'; import type { Id } from '../core/model.ts';
import type { Tex } from '../gpu/gpu.ts';
import type { Gfx } from '../gpu/gfx.ts';
export interface PointTrack { kind: 'point'; n: number; pts: Float32Array; ok: Uint8Array; /** 손으로 고정한 프레임 */ lock?: Record<number, [number, number]> }
export interface PoseTrack { kind: 'pose'; n: number; /** 사람마다 프레임 × 33관절 × (x, y, z, 신뢰도) */ people: { id: number; name?: string; a: number; b: number; j: Float32Array; /** 신발 둘레 화소의 움직임(dance/feet.ts) */ mo?: Uint8Array; /** 옷 빛깔(dance/track.ts의 lookOf) */ look?: Float32Array }[] }
export interface MatTrack { kind: 'mat'; n: number; /** 프레임마다 3×3(정규화 좌표) */ m: Float64Array; info?: Record<string, any> }
/** 프레임은 w×h 바이트 그대로이거나 줄여 담은 것(rle.ts). 이름 뒤에 #번호를 붙이면 그 사람만(예: d12#2) */
export interface Matte { kind: 'matte'; n: number; w: number; h: number; ch: 1; frames: (Uint8Array | null)[]; /** 화소마다 사람 번호 */ who?: (Uint8Array | null)[]; /** 분석한 간격(프레임). 사이 프레임은 가까운 것을 쓴다 */ step?: number }
/** 0 가까움 … 255 멂(near~far 미터를 고르게). 무대와 사람을 나눠 담으면 frames 대신 base·cut·who·z를 쓴다. */
export interface DepthMap { kind: 'depth'; n: number; w: number; h: number; frames: (Uint8Array | null)[]; /** 거리값 0과 255가 뜻하는 거리(m) */ near?: number; far?: number; /** 초점거리(화면 높이 단위) */ focal?: number; base?: Uint8Array; cut?: (Uint8Array | null)[]; who?: (Uint8Array | null)[]; /** 사람 번호 → 프레임마다의 거리값 0..255 */ z?: Record<number, Uint8Array>; step?: number; /** 사람 영역(cut·who)을 빌려 온 인물 자료. 저장할 때는 겹쳐 담지 않는다. */ of?: string }
export interface Series { kind: 'series'; n: number; dim: number; v: Float32Array; /** 초당 표본(프레임 기준이면 0) */ rate: number }
export interface Plate { kind: 'plate'; w: number; h: number; px: Uint8Array }
/** 지운 자리를 메운 그림(N71). 알파 255는 메운 곳, 128은 그대로인 둘레, 0은 그때 사람이 가려 모르는 곳. box는 원본에서의 자리(비율), at은 그린 원본 장 */
export interface Patch { kind: 'patch'; w: number; h: number; px: Uint8Array; box: [x0: number, y0: number, x1: number, y1: number]; at?: number; /** 같은 네모의 본래 모습(지우기 전, 사람 없이). 앞에 선 사람을 가려내는 데 쓴다. 알파 0은 모르는 곳 */ was?: Uint8Array }
export interface Lut { kind: 'lut'; size: number; dim: 1 | 3; rgb: Float32Array; min: number[]; max: number[]; name?: string }
export interface FaceTrack { kind: 'face'; n: number; people: { id: number; box: Float32Array }[] }
export interface Camera { kind: 'camera'; n: number; /** 초점거리(화면 폭 = 1) */ f: number; /** 프레임마다 R(9)·t(3): 카메라 좌표 = R·세계 + t (오른쪽, 아래, 앞) */ rt: Float64Array; /** 고정된 점들의 세계 자리 xyz */ pts: Float32Array; /** 제자리에서 돌리기만 한 카메라(깊이를 모른다) */ rot?: boolean; info?: { rms: number; used: number } }
export type Datum = PointTrack | PoseTrack | MatTrack | Matte | DepthMap | Series | Plate | Patch | Lut | FaceTrack | Camera;
export interface Spill { load(id: Id): Promise<Datum | null>; save(id: Id, d: Datum): Promise<void> }

/** 꼬리표(#사람, 그 사람만 빼려면 #-사람)를 떼고 자료 번호만 */
export const bare = (id: Id): Id => { const k = id.indexOf('#'); return k < 0 ? id : id.slice(0, k); };
/** 자료 이름에 적힌 사람들: ‘자료#1,3’은 [1, 3], 그들만 뺀 ‘자료#-1,3’은 [-1, -3], 적지 않았으면 [](모두) */
export const crewOn = (id: string): number[] => { const m = /#(-?)(\d+(?:,\d+)*)$/.exec(id); return m ? m[2]!.split(',').map(x => (m[1] ? -x : +x)).filter(x => x !== 0) : []; };
export const personOf = (id: string): number => crewOn(id)[0] ?? 0;
/** 이 사람들(음수면 그들만 빼고)을 적은 자료 이름. 비면 모두 */
export const crewId = (id: Id, l: readonly number[]): Id => { const n = [...new Set(l.map(Math.abs))].filter(Boolean).sort((a, b) => a - b); return n.length ? `${bare(id)}#${l[0]! < 0 ? '-' : ''}${n.join(',')}` : bare(id); };
/** 고른 사람 목록에서 하나를 넣거나 뺀다. 빈 목록은 모두, 음수 목록은 ‘그들만 빼고’다 */
export const toggled = (l: readonly number[], id: number): number[] => { const x = l.length && l[0]! < 0 ? -id : id; return l.includes(x) ? l.filter(k => k !== x) : [...l, x]; };
/** 고른 사람인지 가리는 식: 자료 이름에 적힌 사람들, 적지 않았으면 person(0이면 모두) */
export const picked = (id: string, person = 0): ((who: number) => boolean) => { const l = crewOn(id); return l.length ? (l[0]! > 0 ? w => l.includes(w) : w => !l.includes(-w)) : w => !person || w === person; };
const nearest = (f: (Uint8Array | null)[], i: number, n: number, step = 1): number => { i = Math.max(0, Math.min(n - 1, i)); for (let d = 0; d <= Math.max(1, step); d++) { if (f[i - d]) return i - d; if (f[i + d]) return i + d; } return -1; };
/** 자료의 i번째 그림(w×h 바이트)과 실제로 쓴 프레임 번호. 없으면 null */
export function mapAt(d: Matte | DepthMap, i: number, who: number | readonly number[] = 0): { k: number; px: () => Uint8Array } | null {
  const N = d.w * d.h, raw = (f: Uint8Array): Uint8Array => (f.length === N ? f : unpack8(f, N)); if (d.kind === 'depth' && d.base) { const k = nearest(d.cut ?? [], i, d.n, d.step); return { k, px: () => { const o = d.base!.slice(); if (k < 0) return o; const a = raw(d.cut![k]!), w = d.who?.[k] ? raw(d.who[k]!) : null; for (let q = 0; q < N; q++) { const v = a[q]!; if (v < 24) continue; const z = d.z?.[w ? w[q]! : 0]?.[k]; if (z !== undefined) o[q] = v > 110 ? z : o[q]; } return o; } }; }
  const k = nearest(d.frames, i, d.n, d.step); if (k < 0) return null; return { k, px: () => { const a = raw(d.frames[k]!), l = typeof who === 'number' ? (who ? [who] : []) : who; if (!l.length || d.kind !== 'matte' || !d.who?.[k]) return a; const only = l[0]! > 0 ? 1 : 0, on = new Uint8Array(256).fill(1 - only); for (const x of l) on[Math.abs(x)] = only; const w = raw(d.who[k]!), o = new Uint8Array(N); for (let q = 0; q < N; q++) if (on[w[q]!]) o[q] = a[q]!; return o; } };
}
/** 분석하지 않은 사이 장이면 반대쪽의 가장 가까운 분석 장. 분석한 장이면 −1 */
export function twin(f: readonly unknown[], i: number, n: number, step?: number): number { const k = nearest(f as any, i, n, step); if (k < 0 || k === i) return -1; const j = 2 * i - k; return j >= 0 && j < n && f[j] ? j : -1; }
const BOX = new WeakMap<DepthMap, Map<string, number[][]>>();
/** 깊이 자료의 한 장을 사람 층으로 나눈다. 화소마다 [층+1, 그 뒤에 가려진 층+1, 가려진 층의 가장 가까운 화소까지 dx+128, dy+128]. 층은 먼 사람부터이고 z는 층의 거리(m). 사람이 층보다 많으면 거리가 가까운 사람끼리 묶는다. */
export function layersOf(d: DepthMap, i: number, slots = 8, out = 3, under = 7): { k: string; z: number[]; px: () => Uint8Array; /** 층마다 놓인 상자 [x0, y0, x1, y1](비율). px를 만든 뒤에 정확해진다 */ box: () => number[][] } | null {
  const N = d.w * d.h, k = nearest(d.cut ?? [], i, d.n, d.step), k2 = twin(d.cut ?? [], i, d.n, d.step); if (k < 0 || !d.z) return null; const near = d.near ?? 0, far = d.far ?? 1, m = (v: number) => near + (v / 255) * (far - near); let gr = Object.entries(d.z).map(([id, v]) => ({ ids: [Number(id)], z: m(v[k] ?? 0) })).sort((a, b) => b.z - a.z);
  while (gr.length > slots) { let b = 1; for (let j = 2; j < gr.length; j++) if (gr[j - 1]!.z - gr[j]!.z < gr[b - 1]!.z - gr[b]!.z) b = j; const p = gr[b - 1]!, q = gr[b]!, n = p.ids.length + q.ids.length; gr.splice(b - 1, 2, { ids: [...p.ids, ...q.ids], z: (p.z * p.ids.length + q.z * q.ids.length) / n }); }
  const key = `${k}|${k2}`; return { k: key, z: gr.map(g => g.z), box: () => BOX.get(d)?.get(key) ?? gr.map(() => [0, 0, 1, 1]), px: () => { const W = d.w, H = d.h, raw = (f: Uint8Array): Uint8Array => (f.length === N ? f : unpack8(f, N)), a = raw(d.cut![k]!), w = d.who?.[k] ? raw(d.who[k]!) : null, slot = new Map<number, number>(); gr.forEach((g, j) => g.ids.forEach(id => slot.set(id, j + 1))); const o = new Uint8Array(N * 4), at = new Uint8Array(N); for (let q = 0; q < N; q++) { o[q * 4 + 2] = o[q * 4 + 3] = 128; if (a[q]! >= 24) at[q] = slot.get(w ? w[q]! : 0) ?? 0; } if (k2 >= 0) { /* 분석하지 않은 사이 장: 다음 분석 장에서 새로 덮이는 곳도 그 사람의 층으로 */ const b = raw(d.cut![k2]!), v = d.who?.[k2] ? raw(d.who[k2]!) : null; for (let q = 0; q < N; q++) if (!at[q] && b[q]! >= 24) at[q] = slot.get(v ? v[q]! : 0) ?? 0; }
    /* 가려진 쪽: 앞사람 안쪽으로 under 화소까지 뒷사람의 가장 가까운 화소를 이어 준다 */ let run: number[] = []; const near4 = (q: number, f: (r: number, dx: number, dy: number) => void) => { const x = q % W, y = (q - x) / W; if (x) f(q - 1, -1, 0); if (x < W - 1) f(q + 1, 1, 0); if (y) f(q - W, 0, -1); if (y < H - 1) f(q + W, 0, 1); }; for (let q = 0; q < N; q++) { const me = at[q]!; if (!me) continue; near4(q, (r, dx, dy) => { const b = at[r]!; if (b && b < me && !o[q * 4 + 1]) { o[q * 4 + 1] = b; o[q * 4 + 2] = 128 + dx; o[q * 4 + 3] = 128 + dy; run.push(q); } }); }
    for (let s = 1; s < under && run.length; s++) { const next: number[] = []; for (const q of run) near4(q, (r, dx, dy) => { if (o[r * 4 + 1] || at[r] !== at[q]) return; o[r * 4 + 1] = o[q * 4 + 1]!; o[r * 4 + 2] = o[q * 4 + 2]! - dx; o[r * 4 + 3] = o[q * 4 + 3]! - dy; next.push(r); }); run = next; }
    /* 바깥쪽: 다듬은 윤곽이 이름표 밖으로 나가도 제 층에 남게 넓힌다 */ run = []; for (let q = 0; q < N; q++) if (at[q]) { let e = false; near4(q, r => { if (!at[r]) e = true; }); if (e) run.push(q); } for (let s = 0; s < out && run.length; s++) { const next: number[] = []; for (const q of run) near4(q, r => { if (!at[r]) { at[r] = at[q]!; next.push(r); } }); run = next; } const bx = gr.map(() => [W, H, -1, -1]); for (let q = 0; q < N; q++) { const g = at[q]!; o[q * 4] = g; for (const v of [g, o[q * 4 + 1]!]) if (v) { const b = bx[v - 1]!, x = q % W, y = (q - x) / W; if (x < b[0]!) b[0] = x; if (y < b[1]!) b[1] = y; if (x > b[2]!) b[2] = x; if (y > b[3]!) b[3] = y; } } if (!BOX.has(d)) BOX.set(d, new Map()); BOX.get(d)!.set(key, bx.map(b => (b[2]! < 0 ? [9, 9, 9, 9] : [(b[0]! - 1) / W, (b[1]! - 1) / H, (b[2]! + 2) / W, (b[3]! + 2) / H]))); return o; } };
}
export class Bank {
  private m = new Map<Id, Datum>(); private tex = new Map<string, { t: Tex; use: number }>(); private tick = 0; spill: Spill | null = null; dry = false;
  readonly g: Gfx; constructor(g: Gfx) { this.g = g; }
  set(id: Id, d: Datum): void { this.m.set(id, d); this.drop(id); }
  /** 끊긴 그림 장치를 쓰던 보관함에서 자료를 넘겨받는다. */ adopt(o: Bank): void { this.m = o.m; this.spill = o.spill; }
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
