/** 소리 편집 연산 (D12·D14 일부) */
import { type Asset, type Clip, type Id, type Marker, type Project, type Seq, type Track, durOf, endOf, genClip, mediaClip, newTrack, seg, uid } from '../core/model.ts';
import { EditError, place } from '../core/ops.ts';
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
/** 효과음을 표시에 맞춘다. 소리의 정점이 표시 시각에 온다. */
export function placeSfx(q: Seq, a: Asset, at: Tick, hit: Tick, link?: Id, gain = 0): { seq: Seq; id: Id } { const start = Math.max(0, at - hit), inn = Math.max(0, hit - at); const [q1, t] = freeTrack(q, 'fx', '효과음', start, start + a.dur); const c = { ...mediaClip(a, start, inn), ...(link ? { link } : {}) }; if (c.aud) c.aud = { ...c.aud, gain }; return { seq: place(q1, t.id, c, 'over', false), id: c.id }; }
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
/** 목표 음량까지 필요한 변화(dB). 최고값 여유가 모자라면 함께 알린다. */
export function matchLoud(lufs: number, tp: number, target: number, ceil = -1): { gain: number; over: number } { const gain = target - lufs; return { gain, over: Math.max(0, tp + gain - ceil) }; }
/** 음악 길이 맞추기: 닮은 박끼리 이어 붙이거나 반복해 원하는 길이에 가장 가깝게 만든다(N43). */
export function fitMusic(g: Grid, total: Tick, want: Tick, near: (a: number, b: number) => number, o: { intro?: number; outro?: number; penalty?: number } = {}): { cuts: [number, number][]; dur: Tick } {
  // 온마디에서만 건너뛴다. 경로: 처음 박 → … → 끝 박, 건너뜀 (i → j)의 비용은 소리 차이 + 길이 오차
  const n = g.beats.length, bars = g.bars.length ? g.bars.filter(b => b < n) : g.beats.map((_, i) => i).filter(i => i % 4 === 0); const t = (i: number) => (i >= n ? total : g.beats[i]!); const intro = o.intro ?? 1, pen = o.penalty ?? 0.25; const nb = bars.length; if (nb < 4) return { cuts: [[0, n]], dur: total }; const need = want - total; if (Math.abs(need) < TPS * 0.02) return { cuts: [[0, n]], dur: total };
  let best: { c: [number, number][]; e: number; d: Tick } | null = null; const tryIt = (c: [number, number][], cost: number, d: Tick) => { const e = cost + (Math.abs(d - want) / TPS) * 0.6; if (!best || e < best.e) best = { c, e, d }; };
  const J: { a: number; b: number; d: Tick; s: number }[] = []; for (let i = intro; i < nb; i++) for (let j = intro; j < nb; j++) if (i !== j) { const s = near(bars[i]!, bars[j]!); if (s < 0.75) J.push({ a: bars[i]!, b: bars[j]!, d: t(bars[j]!) - t(bars[i]!), s: s + pen }); }
  // 건너뜀 (a → b)는 재생 시간을 t(b) − t(a)만큼 줄인다.
  tryIt([[0, n]], 0, total); const shrink = J.filter(x => x.d > 0), grow = J.filter(x => x.d < 0); for (const x of J) tryIt([[0, x.a], [x.b, n]], x.s, total - x.d); if (need < 0) { for (const x of shrink) for (const y of shrink) if (y.a > x.b) tryIt([[0, x.a], [x.b, y.a], [y.b, n]], x.s + y.s, total - x.d - y.d); } else for (const x of grow) { const rep = Math.max(1, Math.floor(need / -x.d)); for (const k of [rep, rep + 1]) { const c: [number, number][] = [[0, x.a]]; for (let i = 0; i < k - 1; i++) c.push([x.b, x.a]); c.push([x.b, n]); tryIt(c, x.s * (1 + 0.15 * (k - 1)), total - x.d * k); } }
  const r = best as unknown as { c: [number, number][]; e: number; d: Tick }; return { cuts: r.c, dur: r.d };
}
/** 박 번호 구간들을 이어 붙인 음악 클립들 */
export function cutMusic(a: Asset, g: Grid, start: Tick, cuts: [number, number][]): Clip[] { const n = g.beats.length, t = (i: number) => (i <= 0 ? 0 : i >= n ? a.dur : g.beats[i]!); let s = start; return cuts.filter(([x, y]) => t(y) > t(x)).map(([x, y], i) => { const d = t(y) - t(x), c = mediaClip(a, s, t(x), d); if (i > 0) c.tin = { type: 'cut', dur: Math.round(TPS * 0.03), align: 'center', p: { acurve: 'pow' } }; s += d; return c; }); }
/** 박자표를 새 빠르기에 맞춘다(음높이는 그대로). */
export function setTempo(c: Clip, from: number, to: number, r?: (t: Tick) => Tick): Clip { const v = to / from, m = extendMap(c.map, 0, durOf(c)).map(s => { const d = Math.round((s.d * from) / to); return { d: r ? r(d) : d, s: s.s, v0: s.v0 * v, v1: s.v1 * v }; }); return { ...c, map: m }; }
/** 표시마다 효과음 넣기 */
export function sfxAtMarkers(q: Seq, a: Asset, hit: Tick, ms: readonly Marker[], gain = 0): Seq { let r = q; for (const m of ms) r = placeSfx(r, a, m.t, hit, m.id, gain).seq; return r; }
export const sampleOf = (t: Tick): number => Math.round(t / TS); void uid; void fromSample; void beatOf; void timeOf;
export type { Project };
