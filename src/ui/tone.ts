/** 소리 효과를 걸 자리의 소리를 듣고 첫 값을 정한다. 고른 클립, 트랙, 전체 가운데 어디에 걸든 그 자리에 지금 흐르는 소리를 잰다. */
import type { Studio } from './studio.ts'; import { type Clip, type Id, type Seq, endOf, findClip } from '../core/model.ts'; import { SR, TICKS_PER_SAMPLE as TS, sec } from '../core/time.ts'; import type { St } from '../audio/fx.ts'; import { type First, HEARS, type Kind, firstAx, hear } from '../audio/tone.ts';
/** 클립들 · 트랙 · 전체 */ export type Place = { clips: Id[] } | { track: Id } | 'all';
const sound = (c: Clip): boolean => !!c.aud && c.on !== false && (!!c.asset || c.kind === 'seq');
/** 그 자리의 효과가 받는 소리만 남긴 편집본과, 들어 볼 구간 */
function only(q: Seq, at: Place): { q: Seq; l: Clip[]; kind: Kind } | null {
  if (at === 'all') { const l = q.tracks.flatMap(t => (t.on ? t.clips.filter(c => sound(c) && c.aud!.on) : [])); return { q, l, kind: 'song' }; }
  if ('track' in at) { const t = q.tracks.find(x => x.id === at.track); return t ? { q: { ...q, afx: [], tracks: [{ ...t, on: true, gain: 0, pan: 0 }] }, l: t.clips.filter(c => sound(c) && c.aud!.on), kind: t.role === 'voice' ? 'voice' : 'song' } : null; }
  const ids = new Set(at.clips), ts = q.tracks.filter(t => t.clips.some(c => ids.has(c.id))), l = ts.flatMap(t => t.clips.filter(c => ids.has(c.id) && sound(c))); if (!l.length) return null; /* 클립의 효과는 그 클립의 크기·좌우보다 먼저 지난다 */ const raw = (c: Clip): Clip => { const { tin: _a, tout: _b, ...r } = c; return { ...r, aud: { ...c.aud!, on: true, gain: 0, pan: 0, lead: 0, tail: 0, fi: 0, fo: 0 } } as Clip; };
  return { q: { ...q, afx: [], tracks: ts.map(t => ({ ...t, on: true, gain: 0, pan: 0, afx: [], clips: t.clips.filter(c => ids.has(c.id) && sound(c)).map(raw) })) }, l, kind: ts.some(t => t.role === 'voice') || l.some(c => (c.aud!.clean?.voice ?? 0) > 0.3) ? 'voice' : 'song' };
}
/** 들어 본다. 길면 앞·가운데·뒤에서 6초씩 */
export async function listen(s: Studio, at: Place): Promise<{ x: St; kind: Kind } | null> {
  const z = only(s.seq.peek(), at); if (!z || !z.l.length) return null; const a = Math.min(...z.l.map(c => c.start)), b = Math.max(...z.l.map(endOf)), D = b - a, W = sec(6), w = D <= W * 3 ? [[a, D]] : [0.15, 0.5, 0.82].map(f => [a + Math.floor((D - W) * f), W]);
  const l: St[] = []; for (const [t, d] of w) l.push(await s.player.mix(s.doc.peek(), z.q, Math.floor(t! / TS), Math.max(1, Math.floor(d! / TS)), false)); const n = l.reduce((k, x) => k + x[0].length, 0), x: St = [new Float32Array(n), new Float32Array(n)]; let k = 0; for (const y of l) { x[0].set(y[0], k); x[1].set(y[1], k); k += y[0].length; } return { x, kind: z.kind };
}
export async function startAx(s: Studio, type: string, at: Place, given: Record<string, any> = {}): Promise<First | null> {
  if (type === 'duck') { const key = given.key ?? 'voice', q = s.seq.peek(), own = at === 'all' ? [] : q.tracks.filter(t => ('track' in at ? t.id === at.track : t.clips.some(c => at.clips.includes(c.id)))); if (own.length && own.every(t => t.role === key || t.id === key)) return { p: {}, say: '이 소리가 바로 기준이라 스스로를 낮추지는 않습니다. 작아져야 할 음악에 거세요' }; const has = s.seq.peek().tracks.some(t => (t.role === key || t.id === key) && t.on && t.clips.some(c => c.aud?.on && c.on !== false)); return has ? null : { p: {}, say: `${key === 'voice' ? '목소리' : '기준으로 고른'} 트랙에 아직 소리가 없어 낮출 때가 없습니다. 목소리를 녹음하거나 ‘기준 소리’를 다른 트랙으로 바꾸세요` }; }
  if (!HEARS.has(type)) return null; const r = await listen(s, at); return r ? firstAx(type, hear(r.x), r.kind, given) : { p: {}, say: '이 자리에는 아직 들리는 소리가 없습니다' };
}
/** 고른 클립들이 있는 트랙에서, 소리 나는 클립을 모두 골랐는지. 여러 토막이면 효과를 트랙에 한 번만 건다(울림이 이음매에서 끊기지 않고 조절도 한 곳에서 한다). */
export function wholeTrack(s: Studio, ids: readonly Id[]): Id | null { const q = s.seq.peek(), t = findClip(q, ids[0]!)?.track; if (!t || ids.length < 2) return null; const l = t.clips.filter(sound); return l.length === ids.length && l.every(c => ids.includes(c.id)) ? t.id : null; }
void SR;
