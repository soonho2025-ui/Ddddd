/** 박자표: 박 위치 목록을 기준으로 하며 템포가 변하거나 흔들려도 같은 함수로 다룬다. */
import { type Rate, type Tick, TICKS_PER_SAMPLE, TPS, frameAt, frameStart, sec, snapFrame } from './time.ts';
import { type Clip, type Grid, type Hold, type Id, type Project, type Seq, assetOf, durOf, endOf } from './model.ts';
import { outsAt, srcAt, srcRange } from './speed.ts';

export interface TempoSeg { beats: number; bpm: number }
/** 템포 구간 목록 → 박 위치. 마지막 구간은 until까지 이어진다. */
export function gridFromTempo(segs: TempoSeg[], start: Tick, until: Tick, meter = 4, firstBar = 0, phrase = 0): Grid {
  const beats: Tick[] = []; let t = start;
  segs.forEach((s, i) => {
    if (!(s.bpm > 0)) throw new RangeError('BPM은 0보다 커야 합니다');
    const L = (TPS * 60) / s.bpm, base = t, last = i === segs.length - 1;
    for (let k = 0; last ? t <= until && k < 1e5 : k < s.beats; k++) { beats.push(Math.round(base + k * L)); t = Math.round(base + (k + 1) * L); }
  });
  return withMeter({ beats, bars: [], bpm: segs[0]?.bpm, source: 'map' }, meter, firstBar, phrase);
}
export function withMeter(g: Grid, meter: number, firstBar = 0, phrase = 0): Grid {
  const bars: number[] = []; for (let i = firstBar; i < g.beats.length; i += meter) bars.push(i);
  const phrases: number[] = []; if (phrase > 0) for (let i = firstBar; i < g.beats.length; i += phrase) phrases.push(i);
  return { ...g, bars, ...(phrase > 0 ? { phrases } : {}) };
}
/** 두드린 순간에 들리던 시각에서 누름이 알려지기까지 늦은 만큼을 빼고 표본에 맞춘다(D01-01) */
export const tapAt = (heard: Tick, late: Tick): Tick => Math.max(0, Math.round((heard - late) / TICKS_PER_SAMPLE)) * TICKS_PER_SAMPLE;

/** 빠르기가 고른 조각. off는 이 조각에서 잰 박 흔들림(ms) */
export interface TempoPart { i: number; n: number; bpm: number; t0: number; per: number; off: number }
/** 잰 박 목록을 빠르기가 고른 조각들로 나눈다. 조각마다 곧은 선을 대고, 조각이 늘어날수록 벌점을 주어 가장 알맞은 나눔을 고른다. */
export function tempoParts(beats: readonly Tick[], min = 6): TempoPart[] {
  const n = beats.length; if (n < 3) return []; const t = beats.map(b => b / TPS), d2: number[] = []; for (let i = 2; i < n; i++) d2.push(Math.abs(t[i]! - 2 * t[i - 1]! + t[i - 2]!)); d2.sort((a, b) => a - b); const sg = Math.max(0.004, d2[d2.length >> 1]! / 0.6745 / Math.sqrt(6)), m = Math.min(min, n);
  const A = new Float64Array(n + 1), B = new Float64Array(n + 1), C = new Float64Array(n + 1); for (let i = 0; i < n; i++) { A[i + 1] = A[i]! + t[i]!; B[i + 1] = B[i]! + i * t[i]!; C[i + 1] = C[i]! + t[i]! * t[i]!; }
  const fit = (a: number, b: number): [t0: number, per: number, sse: number] => { const k = b - a, st = A[b]! - A[a]!, sk = (k * (k - 1)) / 2, skk = ((k - 1) * k * (2 * k - 1)) / 6, skt = B[b]! - B[a]! - a * st, stt = C[b]! - C[a]!, D = k * skk - sk * sk, per = D ? (k * skt - sk * st) / D : 0, t0 = (st - per * sk) / k; return [t0, per, Math.max(0, stt - t0 * st - per * skt)]; };
  const pen = 4.5 * Math.log(n) + 6, best = new Float64Array(n + 1).fill(Infinity), from = new Int32Array(n + 1); best[0] = 0; for (let j = m; j <= n; j++) for (let i = 0; i + m <= j; i++) { if (best[i] === Infinity) continue; const c = best[i]! + fit(i, j)[2] / (sg * sg) + pen; if (c < best[j]!) { best[j] = c; from[j] = i; } }
  const o: TempoPart[] = []; for (let j = n; j > 0; ) { const i = from[j]!, [t0, per, e] = fit(i, j); o.unshift({ i, n: j - i, bpm: 60 / per, t0, per, off: Math.sqrt(e / (j - i)) * 1000 }); j = i; }
  /* 이웃한 조각의 빠르기가 사실상 같으면(0.6% 안) 합친다 */ for (let k = 1; k < o.length; ) { const a = o[k - 1]!, b = o[k]!; if (Math.abs(a.per / b.per - 1) < 0.006) { const [t0, per, e] = fit(a.i, b.i + b.n); if (Math.sqrt(e / (a.n + b.n)) < Math.max(0.012, sg * 2.5)) { o.splice(k - 1, 2, { i: a.i, n: a.n + b.n, bpm: 60 / per, t0, per, off: Math.sqrt(e / (a.n + b.n)) * 1000 }); continue; } } k++; } return o;
}
/** 조각대로 고르게 펴 놓은 박 위치 */ export const evenBeats = (l: readonly TempoPart[]): Tick[] => l.flatMap(p => Array.from({ length: p.n }, (_, k) => Math.max(0, Math.round((p.t0 + p.per * k) * TPS)))).filter((t, i, a) => !i || t > a[i - 1]!);
const lower = (a: number[], t: number): number => { let lo = 0, hi = a.length; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m]! <= t) lo = m + 1; else hi = m; } return lo - 1; };
/** 시각 → 소수 박 번호(처음=0). 바깥은 가장자리 간격으로 이어 간다. */
export function beatOf(g: Grid, t: Tick): number {
  const b = g.beats, n = b.length; if (n < 2) return n ? (t - b[0]!) / sec(0.5) : t / sec(0.5);
  if (t < b[0]!) return (t - b[0]!) / (b[1]! - b[0]!); if (t >= b[n - 1]!) return n - 1 + (t - b[n - 1]!) / (b[n - 1]! - b[n - 2]!);
  const i = lower(b, t); return i + (t - b[i]!) / (b[i + 1]! - b[i]!);
}
export function timeOf(g: Grid, x: number): Tick {
  const b = g.beats, n = b.length; if (n < 2) return Math.round((b[0] ?? 0) + x * sec(0.5));
  const i = Math.min(n - 2, Math.max(0, Math.floor(x))); return Math.round(b[i]! + (x - i) * (b[i + 1]! - b[i]!));
}
export const bpmAt = (g: Grid, t: Tick): number => { const i = Math.floor(beatOf(g, t)); return (60 * TPS) / (timeOf(g, i + 1) - timeOf(g, i)); };
export function nearestBeat(g: Grid, t: Tick, div = 1): { t: Tick; beat: number; d: Tick } {
  const x = Math.round(beatOf(g, t) * div) / div; const u = timeOf(g, x); return { t: u, beat: x, d: t - u };
}
/** 구절(8카운트) 안의 위치. phrase가 없으면 첫 온마디부터 per박씩 센다. */
export function countAt(g: Grid, t: Tick, per = 8, sub = 1): { count: number; sub: number; bar: number; phrase: number; frac: number; beat: number } {
  const x = beatOf(g, t) + 1e-9, i = Math.floor(x), f = x - i; let o = g.bars[0] ?? 0;
  if (g.phrases?.length) { const k = lower(g.phrases, i); if (k >= 0) o = g.phrases[k]!; }
  const r = i - o, m = ((r % per) + per) % per; const bar = lower(g.bars, i);
  return { count: m + 1, sub: Math.floor(f * sub), bar, phrase: g.phrases?.length ? lower(g.phrases, i) : Math.floor(r / per), frac: f, beat: i };
}
/** 입으로 세는 말: 정박은 숫자, 반 박은 &, 네 등분은 e·&·a (D14-03) */
export const spoken = (n: { count: number; frac: number }, div: 1 | 2 | 4 = 2): string => { const s = Math.floor(n.frac * div); return !s ? String(n.count) : div === 2 ? '&' : ['e', '&', 'a'][s - 1]!; };
/** 박 번호 a..b 사이의 시각들(간격 step박). */
export function beatTimes(g: Grid, from: Tick, to: Tick, step = 1, phase = 0): Tick[] {
  const o: Tick[] = []; for (let x = Math.ceil((beatOf(g, from) - phase) / step - 1e-9) * step + phase; ; x += step) { const t = timeOf(g, x); if (t >= to) break; if (t >= from) o.push(t); } return o;
}

/** 원본 음원의 박자표를 클립의 시간 매핑을 거쳐 타임라인으로 옮긴다. 음악을 옮기거나 자르면 박자도 함께 따라간다. */
export function clipGrid(c: Clip, g: Grid): Grid {
  const D = durOf(c), [lo, hi] = srcRange(c.map); const pts: { t: Tick; i: number }[] = [];
  g.beats.forEach((b, i) => { if (b >= lo - 1 && b <= hi + 1) for (const u of outsAt(c.map, b)) if (u < D) pts.push({ t: c.start + u, i }); });
  pts.sort((a, b) => a.t - b.t); const idx = new Set(g.bars), ph = new Set(g.phrases ?? []); const sec_ = new Map((g.sections ?? []).map(s => [s.beat, s.name]));
  return { beats: pts.map(p => p.t), bars: pts.flatMap((p, k) => (idx.has(p.i) ? [k] : [])), phrases: pts.flatMap((p, k) => (ph.has(p.i) ? [k] : [])), sections: pts.flatMap((p, k) => (sec_.has(p.i) ? [{ beat: k, name: sec_.get(p.i)! }] : [])), bpm: g.bpm, conf: g.conf, source: g.source };
}
/** 컷은 프레임에 맞추어 나므로 박이 이음매의 몇 밀리초 바깥에 놓이곤 한다. 바로 앞(pre)과 바로 뒤(post)에 걸친 박을 이음매의 박으로 되살린다. */
const SEAM = Math.round(0.025 * TPS), SAME = Math.round(0.06 * TPS);
function edged(c: Clip, g: Grid, pre: boolean, post: boolean): Grid & { /** 구간 한가운데에서 이어졌으면 그 구간의 이름 */ carry?: string } {
  const r = clipGrid(c, g), D = durOf(c), s0 = srcAt(c.map, 0), s1 = srcAt(c.map, D - 1), near = (s: number, v: number, way: 1 | -1): number => g.beats.findIndex(b => { const u = ((b - s) * way) / (v || 1); return v > 0 && u >= 0 && u <= SEAM; }); let o = r;
  const flag = (l: readonly number[] | undefined, i: number): boolean => !!l?.includes(i), name = (i: number) => g.sections?.find(s => s.beat === i)?.name;
  if (pre && !(o.beats[0]! - c.start < SAME)) { const i = near(s0.t, s0.v, -1); if (i >= 0) o = { ...o, beats: [c.start, ...o.beats], bars: [...(flag(g.bars, i) ? [0] : []), ...o.bars.map(x => x + 1)], phrases: [...(flag(g.phrases, i) ? [0] : []), ...(o.phrases ?? []).map(x => x + 1)], sections: [...(name(i) ? [{ beat: 0, name: name(i)! }] : []), ...(o.sections ?? []).map(x => ({ ...x, beat: x.beat + 1 }))] }; }
  if (post && !(c.start + D - o.beats[o.beats.length - 1]! < SAME)) { const i = near(s1.t, s1.v, 1), k = o.beats.length; if (i >= 0) o = { ...o, beats: [...o.beats, c.start + D], bars: [...o.bars, ...(flag(g.bars, i) ? [k] : [])], phrases: [...(o.phrases ?? []), ...(flag(g.phrases, i) ? [k] : [])], sections: [...(o.sections ?? []), ...(name(i) ? [{ beat: k, name: name(i)! }] : [])] }; }
  /* 구간의 첫머리를 잘라 냈어도 남은 곳은 여전히 그 구간이다 */ const f = o.beats[0]; if (f === undefined || o.sections?.some(s => s.beat === 0)) return o; const at = srcAt(c.map, f - c.start).t + SEAM; let carry: string | undefined; for (const s of g.sections ?? []) if ((g.beats[s.beat] ?? Infinity) <= at) carry = s.name; return carry ? { ...o, carry } : o;
}
/** 이 박자표의 빠르기(분당 박). 컷 자리에서 한두 박이 비거나 겹쳐도 흔들리지 않는다 */
export function tempoOf(g: Grid): number { const d = g.beats.slice(1).map((b, i) => b - g.beats[i]!).sort((a, b) => a - b), m = d[d.length >> 1]; if (!m) return g.bpm ?? 0; const l = d.filter(x => Math.abs(x / m - 1) < 0.12); return (60 * TPS * l.length) / l.reduce((s, x) => s + x, 0); }
/** 이 원본에 담긴 소리의 박자표(그 원본의 시각). 스스로 없으면 같은 공연을 함께 찍은 다른 카메라의 것을 이 카메라의 시각으로 옮긴다. of는 박자를 실제로 가진 원본 */
export function ownGrid(p: Project, id?: Id): { g: Grid; of: Id } | null {
  const a = assetOf(p, id)?.grid; if (!id) return null; if (a && a.beats.length > 1) return { g: a, of: id };
  for (const s of p.sets) { const m = s.members.find(x => x.asset === id); if (m) for (const o of [...s.members].sort((x, y) => +(y.asset === s.ref) - +(x.asset === s.ref))) { const h = assetOf(p, o.asset)?.grid; if (h && h.beats.length > 1) return { g: { ...h, beats: h.beats.map(t => Math.round(m.s0 + (o.p0 + (t - o.s0) * o.ratio - m.p0) / m.ratio)) }, of: o.asset }; } }
  return null;
}
/** 시퀀스의 실제 박자표. 음악 트랙의 클립에서 만든다. 따로 깐 음악이 없으면 떼어 둔 현장음에서, 그것도 없으면 영상에 녹음된 소리에서 만들고, 그래도 없으면 직접 지정한 박자를 쓴다. */
export function seqGrid(p: Project, q: Seq): Grid | null {
  const cuts: { c: Clip; g: Grid }[] = [];
  if (!q.tracks.some(t => t.kind === 'audio' && t.role === 'music' && t.clips.length)) { const from = (l: Clip[]): void => { for (const c of l) { const g = c.on ? ownGrid(p, c.asset) : null; if (g) cuts.push({ c, g: g.g }); } }; from(q.tracks.filter(t => t.kind === 'audio' && t.role === 'live').flatMap(t => t.clips)); const v = q.tracks.filter(t => t.role === 'program').flatMap(t => t.clips.filter(c => c.aud)); if (!cuts.length) from(v.filter(c => c.aud!.on)); if (!cuts.length) from(v); }
  for (const t of q.tracks) if (t.kind === 'audio' && t.on) for (const c of t.clips) { const g = assetOf(p, c.asset)?.grid; if (c.on && g?.beats.length && (t.role === 'music' || c.aud?.role === 'music')) cuts.push({ c, g }); }
  const by = [...cuts].sort((a, b) => a.c.start - b.c.start), touch = (a?: Clip, b?: Clip): boolean => !!a && !!b && Math.abs(endOf(a) - b.start) < SEAM, parts = by.map((x, i) => edged(x.c, x.g, touch(by[i - 1]?.c, x.c), touch(x.c, by[i + 1]?.c)));
  if (!parts.length) return q.grid ?? null; const open = ({ carry, ...g }: (typeof parts)[number]): Grid => (carry ? { ...g, sections: [{ beat: 0, name: carry }, ...(g.sections ?? [])] } : g); if (parts.length === 1) return parts[0]!.beats.length > 1 ? open(parts[0]!) : q.grid ?? null;
  const all = parts.sort((a, b) => (a.beats[0] ?? 0) - (b.beats[0] ?? 0)); const o: Grid = { beats: [], bars: [], phrases: [], sections: [], bpm: all[0]!.bpm, source: all[0]!.source };
  for (const g of all) { /* 이음매의 박은 뒤에 이어지는 쪽의 것이다: 마디 첫 박인지도 그쪽을 따른다 */ const k = o.beats.length - 1; if (k >= 0 && g.beats.length && Math.abs(o.beats[k]! - g.beats[0]!) <= SAME) { o.beats.pop(); for (const l of [o.bars, o.phrases!]) if (l[l.length - 1] === k) l.pop(); if (o.sections![o.sections!.length - 1]?.beat === k) o.sections!.pop(); } const last = o.beats[o.beats.length - 1] ?? -Infinity; const skip = g.beats.findIndex(b => b > last + SAME); if (skip < 0) continue; const off = o.beats.length - skip; o.beats.push(...g.beats.slice(skip)); for (const b of g.bars) if (b >= skip) o.bars.push(b + off); for (const b of g.phrases ?? []) if (b >= skip) o.phrases!.push(b + off); if (g.carry && g.carry !== o.sections![o.sections!.length - 1]?.name) o.sections!.push({ beat: skip + off, name: g.carry }); for (const s of g.sections ?? []) if (s.beat >= skip) o.sections!.push({ beat: s.beat + off, name: s.name }); }
  return o;
}

// ── 컷 위치 계산 ───────────────────────────────────────────────
export const held = (hs: Hold[], t: Tick): boolean => hs.some(h => t > h.a && t < h.b);
const uniq = (a: Tick[]): Tick[] => [...new Set(a)].sort((x, y) => x - y);
/** 정박 컷: 컷이 허용폭 안에 있으면 가까운 박의 프레임으로 맞춘다. */
export function snapCut(cut: Tick, beats: Tick[], tol: Tick, r: Rate): Tick {
  let best = cut, d = tol + 1; for (const b of beats) { const e = Math.abs(b - cut); if (e < d) { d = e; best = b; } } return d <= tol ? snapFrame(best, r) : cut;
}
/** 박 사이 비율 위치(½박 등). 간격이 다른 박 사이에서도 이웃한 두 박을 기준으로 한다. */
export const offbeatCuts = (beats: Tick[], frac: number, r: Rate): Tick[] => beats.slice(0, -1).map((b, i) => snapFrame(Math.round(b + (beats[i + 1]! - b) * frac), r));
/** 박 묶음 패턴(예 [2,1]을 n번)의 경계 시각. */
export function patternCuts(g: Grid, start: Tick, pattern: number[], times: number, r: Rate): Tick[] {
  let x = beatOf(g, start); const o: Tick[] = []; for (let k = 0; k < times; k++) for (const p of pattern) { x += p; o.push(snapFrame(timeOf(g, x), r)); } return o;
}
/** 끝 시각에 맞춰 점점 짧아지는 구간의 시작 시각들. */
export function tighteningCuts(g: Grid, end: Tick, pattern: number[], r: Rate): Tick[] {
  let x = beatOf(g, end); const o: Tick[] = []; for (const p of [...pattern].reverse()) { x -= p; o.unshift(snapFrame(timeOf(g, x), r)); } return o;
}
/** 묶음 길이(카운트) 목록으로 구절 경계를 만든다. 첫 경계와 끝은 뺀 내부 경계의 박 번호. */
export function phraseBreaks(lens: number[], first = 0): number[] { const o: number[] = []; let x = first; for (const l of lens.slice(0, -1)) { x += l; o.push(x); } return o; }
/** 강세 고르기: 문턱 이상이면서 최소 간격 안에서는 더 큰 타격만 남긴다. */
export function pickAccents(on: { t: Tick; db: number }[], thr: number, gap: Tick): { t: Tick; db: number }[] {
  const o: { t: Tick; db: number }[] = []; for (const h of on.filter(x => x.db >= thr).sort((a, b) => b.db - a.db || a.t - b.t)) if (o.every(k => Math.abs(k.t - h.t) >= gap)) o.push(h); return o.sort((a, b) => a.t - b.t);
}
export const leadCut = (beat: Tick, lead: Tick, r: Rate): Tick => frameStart(Math.max(0, Math.round((beat - lead) / (frameStart(1, r) || 1))), r);
/** 자동 컷 후보에서 보호 구간과 너무 짧은 간격을 뺀다. */
export function cleanCuts(cuts: Tick[], hs: Hold[], minGap: Tick, r: Rate): Tick[] {
  const o: Tick[] = []; for (const c of uniq(cuts.map(x => snapFrame(x, r)))) if (!held(hs, c) && (!o.length || c - o[o.length - 1]! >= minGap)) o.push(c); return o;
}
export const gridFrames = (g: Grid, r: Rate): number[] => g.beats.map(b => frameAt(snapFrame(b, r), r));
/** 강조점들이 박(반 박은 절반 무게)에 가장 잘 얹히는 밀림. +면 동작이 늦다. */
export function fitBeats(l: [Tick, number][], beats: readonly Tick[], per: number): Tick { const half: [Tick, number][] = beats.flatMap((b, i) => [[b, 1], [i + 1 < beats.length ? (b + beats[i + 1]!) / 2 : b + per / 2, 0.45]] as [Tick, number][]); const sg = per * 0.07; let best = -1, at = 0; const sc = (d: number) => { let s = 0; for (const [t, p] of l) { let lo = 0, hi = half.length - 1; const x = t - d; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (half[m]![0] <= x) lo = m; else hi = m; } let v = 0; for (const k of [lo, hi]) { const e = (x - half[k]![0]) / sg; v = Math.max(v, half[k]![1] * Math.exp(-0.5 * e * e)); } s += p * v; } return s * (1 - 0.12 * Math.abs(d) / per); }; const st = per / 96; for (let d = -per * 0.48; d <= per * 0.48; d += st) { const v = sc(d); if (v > best) { best = v; at = d; } } return Math.round(at); }
/** 처음·가운데·끝에서 동작이 박보다 늦은 만큼. 강조점이 네 개가 안 되거나 반 박 안에서 자리가 흩어져 있으면 재지 않는다(null). */
export function fitThirds(l: [Tick, number][], beats: readonly Tick[], per: number, a: Tick, b: Tick): (Tick | null)[] { return [0, 1, 2].map(k => { const x = a + ((b - a) * k) / 3, y = a + ((b - a) * (k + 1)) / 3, z = l.filter(m => m[0] >= x && m[0] < y); if (z.length < 4) return null; let c = 0, s = 0, w = 0; for (const [t, p] of z) { const i = Math.max(0, lower(beats as number[], t)), f = ((t - (beats[i] ?? 0)) / per) * 4 * Math.PI; c += p * Math.cos(f); s += p * Math.sin(f); w += p; } return Math.hypot(c, s) / w < 0.55 ? null : fitBeats(z, beats, per); }); }
