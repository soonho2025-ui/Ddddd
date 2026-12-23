/** 파일 없이 정해진 값으로 만들어 내는 음원 */
import { type Asset, uid } from '../core/model.ts';
import { SR, TICKS_PER_SAMPLE as TS, sec } from '../core/time.ts';
import { MemPcm } from '../media/pcm.ts';
import { SFX, sfx, song, type Song, type SongSpec } from './synth.ts';
const songs = new Map<string, Song>();
export const songOf = (p: SongSpec): Song => { const k = JSON.stringify(p); let s = songs.get(k); if (!s) { s = song(p); songs.set(k, s); while (songs.size > 3) songs.delete(songs.keys().next().value!); } return s; };
export function genPcm(a: Asset): MemPcm | null { const p = (a.src.p ?? {}) as any; if (a.src.gen === 'sfx') { const s = sfx(p.id, p); return new MemPcm(s[0], s[1]); } if (a.src.gen === 'song') { const s = songOf(p).pcm; return new MemPcm(s[0], s[1]); } if (a.src.gen === 'silence') return new MemPcm(new Float32Array(Math.round((p.dur ?? 1) * SR))); return null; }
export function sfxAsset(id: string, p: Record<string, number> = {}): Asset { const s = SFX.find(x => x.id === id)!, n = sfx(id, p)[0].length; return { id: uid('a'), kind: 'audio', name: s.name, dur: n * TS, audio: { sr: SR, ch: 2 }, src: { gen: 'sfx', p: { id, ...p } }, tags: ['효과음'] }; }
export function songAsset(p: SongSpec, name = '만든 음악'): Asset { const s = songOf(p); return { id: uid('a'), kind: 'audio', name, dur: s.pcm[0].length * TS, audio: { sr: SR, ch: 2 }, src: { gen: 'song', p: p as any }, grid: { beats: s.beats.map(sec), bars: s.beats.map((_, i) => i).filter(i => i % 4 === 0), phrases: s.beats.map((_, i) => i).filter(i => i % 8 === 0), sections: s.sections.map(x => ({ beat: x.beat, name: x.name })), bpm: s.bpm, conf: 1, source: 'map' }, tags: ['음악'] }; }
