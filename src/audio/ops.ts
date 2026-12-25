/** 소리 편집 연산 (D12·D14 일부) */
import { type Asset, type Clip, type Id, type Marker, type Project, type Seq, type Track, durOf, endOf, genClip, mediaClip, newTrack, seg, uid } from '../core/model.ts';
import { EditError, place, shotEnd, sliceClip } from '../core/ops.ts';
import { type Tick, SR, TICKS_PER_SAMPLE as TS, TPS, fromSample } from '../core/time.ts';
import { extendMap, srcAt } from '../core/speed.ts';
import { type Grid } from '../core/model.ts';
import { beatOf, timeOf } from '../core/tempo.ts';
const track = (q: Seq, role: NonNullable<Track['role']>, name: string): [Seq, Track] => { const t = q.tracks.find(x => x.kind === 'audio' && x.role === role && !x.lock); if (t) return [q, t]; const n = newTrack('audio', name, role); return [{ ...q, tracks: [...q.tracks, n] }, n]; };
export const audioTrack = track;
/** 겹치지 않는 소리 트랙을 찾거나 새로 만든다. */
export function freeTrack(q: Seq, role: NonNullable<Track['role']>, name: string, a: Tick, b: Tick): [Seq, Track] { for (const t of q.tracks) if (t.kind === 'audio' && t.role === role && !t.lock && !t.clips.some(c => c.start < b && endOf(c) > a)) return [q, t]; const n = newTrack('audio', `${name} ${q.tracks.filter(t => t.role === role).length + 1}`, role); return [{ ...q, tracks: [...q.tracks, n] }, n]; }
/** 원곡으로 바꾸기: 촬영본에 녹음된 음악과 원곡의 시각 차이(표본)를 받아 원곡을 정확한 자리에 놓고 촬영 소리는 남긴 채 낮춘다. */
export function replaceSong(q: Seq, clipId: Id, song: Asset, /** 원곡 시각 = (촬영본 시각 − 이 값)/비율 */ offset: number, ratio = 1, keep = -60): { seq: Seq; song: Id } {
  let host: Clip | null = null; for (const t of q.tracks) for (const c of t.clips) if (c.id === clipId) host = c; if (!host) throw new EditError('기준 클립을 찾지 못했습니다'); const s0 = srcAt(host.map, 0).t, songAt = Math.round((s0 - offset * TS) / ratio); let start = host.start, inn = songAt, d = durOf(host); if (inn < 0) { start -= inn; d += inn; inn = 0; } d = Math.min(d, song.dur - inn); if (d <= 0) throw new EditError('원곡과 겹치는 구간이 없습니다'); const [q1, t] = freeTrack(q, 'music', '음악', start, start + d); const c = mediaClip(song, start, inn, d); if (Math.abs(ratio - 1) > 1e-7) c.map = [seg(d, inn, 1 / ratio)]; if (c.aud) c.aud = { ...c.aud, pitch: 'shift' }; let r = place(q1, t.id, c, 'over', false); r = { ...r, tracks: r.tracks.map(x => ({ ...x, clips: x.clips.map(y => (y.id === clipId && y.aud ? { ...y, aud: { ...y.aud, gain: keep, on: keep > -60 } } : y)) })) }; return { seq: r, song: c.id };
}
/** 화면이 끝난 뒤까지 울리는 소리의 꼬리를 서서히 줄여 화면과 함께 끝낸다(검은 화면이 붙지 않게). 정점이 화면의 마지막 순간에 놓인 소리는 그대로 둔다. */
export function tidyTail(q: Seq, c: Clip, at: Tick): Clip { const E = shotEnd(q), D = E - c.start; if (!E || at > E - TPS / 25 || endOf(c) <= E || D <= 0) return c; const x = sliceClip(c, 0, D); return x.aud ? { ...x, aud: { ...x.aud, fo: Math.max(x.aud.fo, Math.min(Math.round((E - at) * 0.8), Math.round(TPS * 0.12))) } } : x; }
/** 효과음을 표시에 맞춘다. 소리의 정점이 표시 시각에 온다. */
export function placeSfx(q: Seq, a: Asset, at: Tick, hit: Tick, link?: Id, gain = 0): { seq: Seq; id: Id } { const start = Math.max(0, at - hit), inn = Math.max(0, hit - at); const [q1, t] = freeTrack(q, 'fx', '효과음', start, start + a.dur); let c = { ...mediaClip(a, start, inn), ...(link ? { link } : {}) }; if (c.aud) c.aud = { ...c.aud, gain }; c = tidyTail(q, c, at); return { seq: place(q1, t.id, c, 'over', false), id: c.id }; }
/** 화면을 보며 녹음한 소리의 장치 지연을 뺀다. */
export const foleyStart = (recStart: Tick, latency: Tick): { start: Tick; srcIn: Tick } => ({ start: Math.max(0, recStart - latency), srcIn: Math.max(0, latency - recStart) });
/** 되돌이 클릭 녹음에서 지연(표본)을 잰다. */
export function loopback(rec: Float32Array, click: Float32Array): number { let best = 0, bv = -Infinity; const n = Math.min(rec.length - click.length, SR); for (let l = 0; l < n; l++) { let s = 0; for (let i = 0; i < click.length; i++) s += rec[l + i]! * click[i]!; if (s > bv) { bv = s; best = l; } } return best; }
/** 표시(착지 등)를 옮기면 이어 둔 소리와 무음 구간도 같은 표본 수만큼 옮긴다. */
export function moveLinked(q: Seq, marker: Id, d: Tick): Seq { const s = Math.round(d / TS) * TS; return { ...q, markers: q.markers.map(m => (m.id === marker ? { ...m, t: m.t + s } : m)), tracks: q.tracks.map(t => (t.clips.some(c => c.link === marker) ? { ...t, clips: t.clips.map(c => (c.link === marker ? { ...c, start: Math.max(0, c.start + s) } : c)).sort((a, b) => a.start - b.start) } : t)) }; }
/** 무음 구간: 타격 직전에 음악을 비운다. */
export const hush = (start: Tick, dur: Tick, to = 'music', db = -80): Clip => genClip('gen', start, dur, { type: 'hush', p: { to, db, fi: 6, fo: 6 } }, { name: '무음' });
/** 카운트 인: 본편을 뒤로 밀고 앞에 준비 박을 넣는다. */
export function countIn(q: Seq, click: Asset, hi: Asset, bpm: number, n = 4): { seq: Seq; shift: Tick } { const b = Math.round((60 / bpm) * TPS), shift = b * n; const mv: Seq = { ...q, markers: q.markers.map(m => ({ ...m, t: m.t + shift })), holds: q.holds.map(h => ({ ...h, a: h.a + shift, b: h.b + shift })), tracks: q.tracks.map(t => ({ ...t, clips: t.clips.map(c => ({ ...c, start: c.start + shift })) })) }; const t = newTrack('audio', '카운트 인', 'fx', Array.from({ length: n }, (_, i) => mediaClip(i === 0 ? hi : click, i * b))); return { seq: { ...mv, tracks: [...mv.tracks, t] }, shift }; }
/** 맞붙은 두 소리를 dur 동안 겹쳐 잇는다. 같은 소리를 나눈 이음매는 'lin'이어야 크기가 그대로다(다른 소리끼리는 'pow'). */
export function joinAud(q: Seq, pairs: readonly (readonly [Id, Id])[], dur: Tick, curve: 'lin' | 'pow' = 'lin'): Seq { const h = Math.max(1, Math.round(dur / 2 / TS)) * TS, A = new Set(pairs.map(p => p[0])), B = new Set(pairs.map(p => p[1])); return { ...q, tracks: q.tracks.map(t => (t.clips.some(c => A.has(c.id) || B.has(c.id)) ? { ...t, clips: t.clips.map(c => (c.aud && (A.has(c.id) || B.has(c.id)) ? { ...c, aud: { ...c.aud, curve, ...(A.has(c.id) ? { tail: h, fo: h * 2 } : {}), ...(B.has(c.id) ? { lead: h, fi: h * 2 } : {}) } } : c)) } : t)) }; }
/** 목표 음량까지 필요한 변화(dB). 최고값 여유가 모자라면 함께 알린다. */
export function matchLoud(lufs: number, tp: number, target: number, ceil = -1): { gain: number; over: number } { const gain = target - lufs; return { gain, over: Math.max(0, tp + gain - ceil) }; }
/** 음악 길이 맞추기: 닮은 박끼리 이어 붙이거나 반복해 원하는 길이에 가장 가깝게 만든다(N43). */
export function fitMusic(g: Grid, total: Tick, want: Tick, near: (a: number, b: number) => number, o: { intro?: number; outro?: number; penalty?: number; /** 이보다 짧은 답은 고르지 않는다 */ least?: Tick } = {}): { cuts: [number, number][]; dur: Tick } {
  // 온마디에서만 건너뛴다. 경로: 처음 박 → … → 끝 박, 건너뜀 (i → j)의 비용은 소리 차이 + 길이 오차
  const n = g.beats.length, bars = g.bars.length ? g.bars.filter(b => b < n) : g.beats.map((_, i) => i).filter(i => i % 4 === 0); const t = (i: number) => (i >= n ? total : g.beats[i]!); const intro = o.intro ?? 1, pen = o.penalty ?? 0.25; const nb = bars.length; if (nb < 4) return { cuts: [[0, n]], dur: total }; const need = want - total; if (Math.abs(need) < TPS * 0.02 && total >= (o.least ?? 0)) return { cuts: [[0, n]], dur: total };
  let best: { c: [number, number][]; e: number; d: Tick } | null = null; const tryIt = (c: [number, number][], cost: number, d: Tick) => { const e = cost + (Math.abs(d - want) / TPS) * 0.6 + (d < (o.least ?? 0) ? 1000 : 0); if (!best || e < best.e) best = { c, e, d }; };
  const J: { a: number; b: number; d: Tick; s: number }[] = []; for (let i = intro; i < nb; i++) for (let j = intro; j < nb; j++) if (i !== j) { const s = near(bars[i]!, bars[j]!); if (s < 0.75) J.push({ a: bars[i]!, b: bars[j]!, d: t(bars[j]!) - t(bars[i]!), s: s + pen }); }
  // 건너뜀 (a → b)는 재생 시간을 t(b) − t(a)만큼 줄인다.
  tryIt([[0, n]], 0, total); const shrink = J.filter(x => x.d > 0), grow = J.filter(x => x.d < 0); for (const x of J) tryIt([[0, x.a], [x.b, n]], x.s, total - x.d); if (need < 0) { for (const x of shrink) for (const y of shrink) if (y.a > x.b) tryIt([[0, x.a], [x.b, y.a], [y.b, n]], x.s + y.s, total - x.d - y.d); } else for (const x of grow) { const rep = Math.max(1, Math.floor(need / -x.d)); for (const k of [rep, rep + 1]) { const c: [number, number][] = [[0, x.a]]; for (let i = 0; i < k - 1; i++) c.push([x.b, x.a]); c.push([x.b, n]); tryIt(c, x.s * (1 + 0.15 * (k - 1)), total - x.d * k); } }
  const r = best as unknown as { c: [number, number][]; e: number; d: Tick }; return { cuts: r.c, dur: r.d };
}
/** 이어 붙인 음악을 딱 그 길이에서 끝낸다. 마지막 조각이 너무 짧으면 쓰지 않고 앞 조각을 그만큼 더 이어 간다. */
export function endMusic(l: readonly Clip[], a: Asset, end: Tick, short = Math.round(TPS * 1.5)): Clip[] { const r = l.filter(k => k.start < end).map(k => (endOf(k) > end ? sliceClip(k, 0, end - k.start) : k)), z = r[r.length - 1], y = r[r.length - 2]; if (z && y && durOf(z) < short) { const more = end - endOf(y), last = y.map[y.map.length - 1]!; if (last.s + (last.d + more) * last.v1 <= a.dur) return [...r.slice(0, -2), sliceClip(y, 0, end - y.start)]; } return r; }
/** 음악이 화면과 함께 끝나던 편집은, 화면 길이가 바뀐 뒤에도 함께 끝나게 한다(검은 화면이나 소리 없는 꼬리가 남지 않게). 원래 화면보다 길게 이어지던 소리와 잠근 줄은 건드리지 않는다. 바꿀 것이 없으면 받은 것을 그대로 준다. */
export function endTogether(was: Seq, q: Seq, asset: (id: Id) => Asset | undefined, near = Math.round(TPS / 4)): Seq {
  const e0 = shotEnd(was), e1 = shotEnd(q), z = (t: Track): Tick => t.clips.reduce((m, c) => Math.max(m, endOf(c)), 0); if (!e0 || !e1 || Math.abs(e1 - e0) < TPS / 200) return q; let n = 0;
  const tracks = q.tracks.map(t => { const o = was.tracks.find(k => k.id === t.id); if (t.kind !== 'audio' || t.lock || t.role === 'fx' || !t.clips.length || !o?.clips.length) return t; const z0 = z(o), z1 = z(t); if (z0 > e0 + near) return t; const l = [...t.clips].sort((a, b) => a.start - b.start);
    if (z1 > e1 + TPS / 50) { if (l.some(c => c.lock && endOf(c) > e1)) return t; n++; return { ...t, clips: l.filter(c => c.start < e1 - TPS / 100).map(c => { if (endOf(c) <= e1) return c; const x = sliceClip(c, 0, e1 - c.start), D = durOf(x); return x.aud ? { ...x, aud: { ...x.aud, fo: Math.max(x.aud.fo, Math.min(Math.round(TPS * 0.6), Math.round(D / 2))) } } : x; }) }; }
    const c = l[l.length - 1]!, a = c.asset ? asset(c.asset) : undefined, s = c.map[c.map.length - 1]!; if (t.role !== 'music' || !a || c.lock || z0 < e0 - near || Math.abs(z1 - z0) > TPS / 100 || e1 < z1 + TPS / 50 || !(s.v1 > 0)) return t; const more = Math.min(e1 - z1, Math.floor((a.dur - (s.s + (s.d * (s.v0 + s.v1)) / 2)) / s.v1)); if (more < TPS / 5) return t; n++; return { ...t, clips: [...l.slice(0, -1), sliceClip(c, 0, durOf(c) + more)] }; });
  return n ? { ...q, tracks } : q;
}
/** 박 번호 구간들을 이어 붙인 음악 클립들 */
export function cutMusic(a: Asset, g: Grid, start: Tick, cuts: [number, number][]): Clip[] { const n = g.beats.length, t = (i: number) => (i <= 0 ? 0 : i >= n ? a.dur : g.beats[i]!); let s = start; return cuts.filter(([x, y]) => t(y) > t(x)).map(([x, y], i) => { const d = t(y) - t(x), c = mediaClip(a, s, t(x), d); if (i > 0) c.tin = { type: 'cut', dur: Math.round(TPS * 0.03), align: 'center', p: { acurve: 'pow' } }; s += d; return c; }); }
/** 박자표를 새 빠르기에 맞춘다(음높이는 그대로). */
export function setTempo(c: Clip, from: number, to: number, r?: (t: Tick) => Tick): Clip { const v = to / from, m = extendMap(c.map, 0, durOf(c)).map(s => { const d = Math.round((s.d * from) / to); return { d: r ? r(d) : d, s: s.s, v0: s.v0 * v, v1: s.v1 * v }; }); return { ...c, map: m }; }
/** 표시마다 효과음 넣기 */
export function sfxAtMarkers(q: Seq, a: Asset, hit: Tick, ms: readonly Marker[], gain = 0): Seq { let r = q; for (const m of ms) r = placeSfx(r, a, m.t, hit, m.id, gain).seq; return r; }
export const sampleOf = (t: Tick): number => Math.round(t / TS); void uid; void fromSample; void beatOf; void timeOf;
export type { Project };
/** 춤의 박자표(편집 시각)에 다른 노래(박자표는 그 노래의 시각)를 입히는 방법 */
export interface Worn { /** 새 노래의 빠르기 배율 */ v: number; /** 춤의 한 박이 새 노래의 몇 박인가 */ per: number; /** 맞댄 박 번호: 춤의 i0번 박 = 새 노래의 j0번 박 */ i0: number; j0: number; start: Tick; /** 새 노래의 어디를 어떤 빠르기로 들려주는가 */ map: Clip['map']; /** 모든 박에서 가장 크게 어긋난 정도 */ err: Tick; /** 노래가 end 전에 끝난다 */ short: boolean }
const mid = (a: readonly number[]): number => { const d = a.slice(1).map((x, i) => x - a[i]!).sort((x, y) => x - y); return d[d.length >> 1] ?? 0; };
/** 구절의 첫머리들. 구절을 모르면 여덟 박마다 */ const heads = (g: Grid): number[] => (g.phrases?.length ? g.phrases : g.beats.map((_, i) => i).filter(i => i >= (g.bars[0] ?? 0) && (i - (g.bars[0] ?? 0)) % 8 === 0));
/**
 * 춤은 그대로 두고 노래만 바꾼다: 빠르기를 춤의 박에 맞추고, 춤의 첫 구절에 새 노래의 구절 첫머리를 놓는다.
 * 두 배나 절반 빠르기의 노래는 그대로 겹쳐 쓴다. 빠르기가 흔들리는 노래는 네 박마다 다시 맞춘다.
 * like(j)는 새 노래의 j번 박에서 시작하면 춤의 세기와 얼마나 닮았는가(−1~1). 모르면 가장 앞의 구절부터 쓴다.
 */
export function wearSong(g: Grid, b: Grid, dur: Tick, end: Tick, like: (i0: number, j: number, per: number) => number = () => 0): Worn | null {
  const P = mid(g.beats), N = mid(b.beats), G = g.beats, B = b.beats; if (!P || !N || G.length < 4 || B.length < 8) return null;
  const per = ([1, 0.5, 2] as const).reduce((x, y) => (Math.abs(Math.log2((N * y) / P)) < Math.abs(Math.log2((N * x) / P)) - 1e-9 ? y : x)), v0 = (N * per) / P, i0 = heads(g).find(i => G[i]! >= 0) ?? 0;
  /* 남은 길이가 넉넉한 구절 가운데 춤의 세기와 가장 닮은 곳, 비슷하면 앞쪽 */ const need = (end - G[i0]!) * v0, all = heads(b), ok = all.filter(j => B[j]! + need <= dur + TPS * 0.05), short = !ok.length, lead = G[i0]! * v0, score = (j: number, n: number) => like(i0, j, per) - 0.02 * n - (B[j]! + TPS * 0.02 < lead ? 0.15 : 0);
  let j0 = all[0] ?? 0; if (!short) { let m = -Infinity; ok.forEach((j, n) => { const z = score(j, n); if (z > m + 1e-9) { m = z; j0 = j; } }); }
  /* 짝지은 박들에 곧은 선을 맞춘다 */ const xs: number[] = [], ys: number[] = [], ks: number[] = []; for (let k = -i0; i0 + k < G.length; k++) { const j = j0 + k * per; if (j % 1 || j < 0 || j >= B.length || G[i0 + k]! > end) continue; xs.push(G[i0 + k]!); ys.push(B[j]!); ks.push(k); } if (xs.length < 4) return null;
  const n = xs.length, mx = xs.reduce((s, x) => s + x, 0) / n, my = ys.reduce((s, x) => s + x, 0) / n; let sxy = 0, sxx = 0; xs.forEach((x, i) => { sxy += (x - mx) * (ys[i]! - my); sxx += (x - mx) ** 2; }); const v = sxy / sxx, a0 = my - v * mx, off = (x: number, y: number) => Math.abs(y - (a0 + v * x)) / v; let err = 0; xs.forEach((x, i) => (err = Math.max(err, off(x, ys[i]!))));
  const S = (t: number) => Math.round(t / TS) * TS, one = err <= TPS * 0.012; let start = Math.max(0, Math.ceil(-a0 / v / TS) * TS); if (one) { const e = Math.min(end, S((dur - a0) / v) - TS); return e - start < TPS ? null : { v, per, i0, j0, start, map: [{ d: e - start, s: Math.max(0, Math.round(a0 + v * start)), v0: v, v1: v }], err, short }; }
  const at = xs.map((_, i) => i).filter(i => ((ks[i]! % 4) + 4) % 4 === 0 || i === n - 1), X = at.map(i => S(xs[i]!)), Y = at.map(i => ys[i]!); if (X.length < 2) return null; const f = (Y[1]! - Y[0]!) / (X[1]! - X[0]!), l = (Y[Y.length - 1]! - Y[Y.length - 2]!) / (X[X.length - 1]! - X[X.length - 2]!);
  start = Math.max(0, Math.ceil((X[0]! - Y[0]! / f) / TS) * TS); const e = Math.min(end, S(X[X.length - 1]! + (dur - Y[Y.length - 1]!) / l) - TS), T = [...(start < X[0]! ? [start] : []), ...X.filter(x => x >= start && x < e), e], src = (t: number) => { let i = 0; while (i < X.length - 2 && t >= X[i + 1]!) i++; const r = t < X[0]! ? f : t > X[X.length - 1]! ? l : (Y[i + 1]! - Y[i]!) / (X[i + 1]! - X[i]!), o = t > X[X.length - 1]! ? X.length - 1 : i; return Y[o]! + (t - X[o]!) * r; };
  const map = T.slice(1).map((t, i) => { const d = t - T[i]!, q = src(T[i]!), r = (src(t) - q) / d; return { d, s: Math.max(0, Math.round(q)), v0: r, v1: r }; }).filter(m => m.d > 0); err = 0; xs.forEach((x, i) => { if (x >= start && x <= e) err = Math.max(err, Math.abs(src(x) - ys[i]!) / v); }); return { v, per, i0, j0, start, map, err, short };
}
