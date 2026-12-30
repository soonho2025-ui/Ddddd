/** 편집 문서 모델. 모든 값은 불변 JSON이며 편집 연산은 새 문서를 돌려준다. */
import { type Rate, type Tick, TPS, rate } from './time.ts';

export type Id = string;
export type Vec2 = [number, number];
export type Ease = 'linear' | 'hold' | 'in' | 'out' | 'inout' | /** 키마다 멈추지 않고 이어 흐른다 */ 'smooth' | 'snap' | 'back' | 'bounce' | 'spring' | readonly [number, number, number, number];
export interface Key<T = number> { t: Tick; v: T; e?: Ease }
export interface Curve<T = number> { k: Key<T>[] }
export type Anim<T = number> = T | Curve<T>;

/**
 * 시간 매핑 조각. 출력 길이 d 동안 원본 시각은 s에서 출발해 속도 v0→v1로 선형 변화한다.
 * v<0(역재생)이면 s는 열린 끝(그 시각 바로 앞)이다. v0=v1=0이면 정지 화면이다.
 * q가 있으면 이 조각이 흐르는 동안 녹음된 소리를 내지 않는다(깔린 음악과 어긋나 같은 노래가 겹쳐 들리는 곳).
 */
export interface Seg { d: Tick; s: Tick; v0: number; v1: number; q?: 1 }

export interface Grid {
  /** 음원 시각 기준 박 위치 */ beats: Tick[];
  /** 온마디 첫 박의 beats 번호 */ bars: number[];
  /** 구절(보통 8카운트 배수) 시작의 beats 번호 */ phrases?: number[];
  /** 곡 구조 */ sections?: { beat: number; name: string }[];
  bpm?: number; conf?: number; source?: 'auto' | 'tap' | 'map' | 'manual';
}

export type AssetKind = 'video' | 'audio' | 'image' | 'gen';
export interface Asset {
  id: Id; kind: AssetKind; name: string; dur: Tick;
  w?: number; h?: number; rot?: 0 | 90 | 180 | 270; /** 사람이 더 돌린 각도(rot에 이미 들어 있다). 파일을 다시 이을 때 쓴다 */ turn?: 0 | 90 | 180 | 270; rate?: Rate; vfr?: boolean; frames?: number; tol?: Tick;
  audio?: { sr: number; ch: number; codec?: string };
  color?: { prim: string; trc: string; mat: string; full: boolean; bits?: number; guessed?: boolean };
  codec?: string; bitrate?: number; size?: number; hash?: string; startTc?: string; captured?: string; interlaced?: 'tff' | 'bff' | '';
  grid?: Grid; onsets?: { t: Tick; db: number }[]; words?: Word[]; /** 파일에 적혀 있던 장 */ chapters?: { t: Tick; name: string }[];
  /** 원본 바이트를 찾는 열쇠(보관소 키·데모 경로). 문서에는 원본 자체를 넣지 않는다. */
  src: { store?: string; url?: string; gen?: string; p?: Record<string, unknown> };
  tags?: string[]; rating?: number; note?: string;
}
export interface Word { a: Tick; b: Tick; text: string }

export interface Fx { id: Id; type: string; on: boolean; p: Record<string, any>; mask?: Id | null; mix?: Anim }
export interface Trans { type: string; dur: Tick; align: 'center' | 'start' | 'end'; p: Record<string, any> }

export type Blend = 'normal' | 'add' | 'screen' | 'multiply' | 'overlay' | 'soft' | 'hard' | 'darken' | 'lighten' | 'difference' | 'exclusion' | 'dodge' | 'burn' | 'subtract' | 'luma' | 'color';
export interface Xform { x: Anim; y: Anim; sx: Anim; sy: Anim; rot: Anim; ax: Anim; ay: Anim; op: Anim; fit: 'contain' | 'cover' | 'none' | 'stretch'; crop?: [number, number, number, number]; flip?: boolean; /** 분할 칸: 캔버스 화소 [x, y, 폭, 높이]. 이 칸을 기준으로 맞추고 잘라 낸다. */ pane?: Anim<[number, number, number, number]>; round?: Anim }

export interface ClipAudio { on: boolean; gain: Anim; pan: Anim; lead: Tick; tail: Tick; fi: Tick; fo: Tick; curve: 'lin' | 'pow' | 'exp'; pitch: 'keep' | 'shift'; role?: string; /** 원본 소리를 미리 처리한 갈래: 'drums' 'bass' 'vocals' 'other' 'voice' … */ stem?: string; /** 반음 단위 음높이 이동 */ semi?: number; /** 좌우 배치 방식: bal 스테레오 균형, pow 등전력 */ law?: 'bal' | 'pow'; /** 미리 계산하는 정리 작업 */ clean?: Record<string, any>; fx?: Fx[]; /** 음악과 어긋나는 동안에도 녹음된 소리를 그대로 낸다 */ both?: boolean }
export type ClipKind = 'media' | 'text' | 'shape' | 'solid' | 'adjust' | 'seq' | 'gen';
export interface Clip {
  id: Id; kind: ClipKind; name?: string; start: Tick; map: Seg[]; asset?: Id; seq?: Id;
  on: boolean; lock?: boolean; group?: Id; /** 함께 움직일 표시(마커) */ link?: Id; set?: Id; section?: string; tag?: string; color?: string; /** 이 클립에 한 처리의 기록(몇 장 멈추고 어떻게 따라잡았는지 등) */ note?: string;
  /** 원본 프레임 추출 방식 */ sample?: 'near' | 'blend' | 'flow' | 'neural'; hold?: number;
  tf: Xform; blend: Blend; fx: Fx[]; masks?: Mask[]; matte?: { clip: Id; mode: 'alpha' | 'luma' | 'mask'; mask?: Id; inv?: boolean };
  aud?: ClipAudio; tin?: Trans; tout?: Trans; gen?: { type: string; p: Record<string, any> };
  /** 영상 속의 누구를 따라 만든 구도나 이름표인지. 카메라가 바뀌면 같은 사람을 찾아 다시 만든다 */ aim?: Aim;
  /** 나눈 화면의 칸에 놓기 전의 모습. 나눈 화면을 풀면 이대로 제자리에 돌려놓는다(main: 메인 줄에 있었다) */ lift?: { id: Id; start: Tick; map: Seg[]; tf: Xform; aud?: ClipAudio; main: boolean };
}
/** view: 이 클립의 구도(kind는 얼마나 크게), tag: 사람 위에 붙은 글자, mark: 몸의 한 곳을 가리키는 설명. asset과 who는 재어 만든 영상과 그 영상에서의 번호(비면 모두) */
export interface Aim { k: 'view' | 'tag' | 'mark'; asset: Id; who: number[]; kind?: string; part?: string; opt?: Record<string, any> }
export type MaskOp = 'add' | 'sub' | 'int' | 'max';
export interface Mask { id: Id; type: string; on: boolean; op: MaskOp; inv?: boolean; feather?: Anim; grow?: Anim; op_?: Anim; p: Record<string, any>; /** cut: 클립을 잘라 냄(기본), fx: 효과 범위로만 사용 */ use?: 'cut' | 'fx'; /** 손으로 그린 것이면 그 밑에 있던 영상. 다른 카메라의 화면에는 맞지 않는다 */ of?: Id; /** 그린 것의 이름(간판, 번호판…) */ name?: string; /** 이 마스크와 한 몸으로 쓴다(효과가 그 마스크를 부르면 둘을 합친 영역에 걸린다). 신발 두 짝처럼 따로 움직이는 것들 */ with?: Id; /** 고른 사람이 나오지 않는 이 컷의 영상. 아무도 없는 마스크로 친다. p에는 그 사람이 나오는 카메라에서의 번호가 남아 있어, 나오는 카메라로 바꾸면 다시 이어진다 */ away?: Id }

export type TrackKind = 'video' | 'audio';
export interface Track { id: Id; kind: TrackKind; name: string; clips: Clip[]; on: boolean; lock?: boolean; solo?: boolean; mute?: boolean; gain: Anim; pan: Anim; fx: Fx[]; /** 소리 효과 */ afx?: Fx[]; role?: 'program' | 'overlay' | 'text' | 'music' | 'voice' | 'fx' | 'live' }
export interface Marker { id: Id; t: Tick; name: string; kind: 'mark' | 'beat' | 'action' | 'hit' | 'chapter' | 'section' | 'note' | 'music'; color?: string; d?: Tick; p?: Record<string, any> }
/** 자동 편집이 건드리지 않는 구간 */
export interface Hold { a: Tick; b: Tick; why?: string }

export interface SyncMember { asset: Id; name: string; /** 공연 시각 = p0 + (원본 시각 − s0)·ratio */ s0: Tick; p0: Tick; ratio: number; angle?: number; tag?: string }
export interface SyncSet { id: Id; name: string; members: SyncMember[]; ref: Id; tests?: any }

export interface Seq {
  id: Id; name: string; w: number; h: number; rate: Rate; tracks: Track[]; markers: Marker[]; holds: Hold[];
  /** 음악 클립에 박자가 없을 때 쓰는 직접 지정 박자 */ grid?: Grid;
  bg: string; mode?: string; safe?: { l: number; t: number; r: number; b: number; name: string }; loud?: number; tp?: number; /** 전체 소리에 거는 효과 */ afx?: Fx[]; /** 전체 음량(dB) */ gain?: Anim;
}
export interface Project {
  v: 16; id: Id; name: string; seqs: Seq[]; active: Id; assets: Asset[]; sets: SyncSet[];
  /** 분석 결과 색인. 큰 배열은 보관소에 따로 둔다. */ data: Record<Id, { kind: string; asset?: Id; info?: any }>;
  notes?: string; created?: string; ext?: Record<string, any>;
}

let counter = 0; let salt = '';
/** 충돌 없는 짧은 식별자. seedIds()로 고정하면 시험에서 결정적이다. */
export function uid(prefix = 'x'): Id {
  if (!salt) { const b = new Uint8Array(5); (globalThis.crypto ?? { getRandomValues: (x: Uint8Array) => x.fill(7) }).getRandomValues(b); salt = [...b].map(x => x.toString(36).padStart(2, '0')).join('').slice(0, 7); }
  return `${prefix}_${salt}${(counter++).toString(36)}`;
}
export function seedIds(s = 'test'): void { salt = s; counter = 0; }

export const XF: Xform = { x: 0, y: 0, sx: 1, sy: 1, rot: 0, ax: 0, ay: 0, op: 1, fit: 'contain' };
export const AUD: ClipAudio = { on: true, gain: 0, pan: 0, lead: 0, tail: 0, fi: 0, fo: 0, curve: 'lin', pitch: 'keep' };

export const seg = (d: Tick, s: Tick, v0 = 1, v1 = v0): Seg => ({ d, s, v0, v1 });
export const durOf = (c: { map: Seg[] }): Tick => c.map.reduce((a, s) => a + s.d, 0);
export const endOf = (c: Clip): Tick => c.start + durOf(c);
export const seqEnd = (q: Seq): Tick => q.tracks.reduce((m, t) => t.clips.reduce((n, c) => Math.max(n, endOf(c)), m), 0);

export function mediaClip(a: Asset, start: Tick, srcIn = 0, dur = a.dur - srcIn, extra: Partial<Clip> = {}): Clip {
  return { id: uid('c'), kind: 'media', asset: a.id, name: a.name, start, map: [seg(dur, srcIn)], on: true, tf: { ...XF }, blend: 'normal', fx: [], ...(a.audio || a.kind === 'audio' ? { aud: { ...AUD } } : {}), ...extra };
}
export function genClip(kind: ClipKind, start: Tick, dur: Tick, gen: Clip['gen'], extra: Partial<Clip> = {}): Clip {
  return { id: uid('c'), kind, start, map: [seg(dur, 0)], on: true, tf: { ...XF }, blend: 'normal', fx: [], ...(gen ? { gen } : {}), ...extra };
}
export const newTrack = (kind: TrackKind, name: string, role?: Track['role'], clips: Clip[] = []): Track => ({ id: uid('t'), kind, name, clips, on: true, gain: 0, pan: 0, fx: [], ...(role ? { role } : {}) });
export const newFx = (type: string, p: Record<string, any> = {}, extra: Partial<Fx> = {}): Fx => ({ id: uid('f'), type, on: true, p, ...extra });
/** 속까지 같은가. 문서는 고치지 않은 가지를 그대로 나누어 쓰므로, 새로 만든 곳만 들여다보게 되어 빠르다. 값이 없는 칸과 undefined는 같다 */ export function equal(a: unknown, b: unknown): boolean { if (Object.is(a, b)) return true; if (typeof a !== 'object' || typeof b !== 'object' || !a || !b || Array.isArray(a) !== Array.isArray(b) || ArrayBuffer.isView(a) || ArrayBuffer.isView(b)) return false; if (Array.isArray(a) && a.length !== (b as unknown[]).length) return false; const x = a as Record<string, unknown>, y = b as Record<string, unknown>; for (const k in x) if (!equal(x[k], y[k])) return false; for (const k in y) if (y[k] !== undefined && x[k] === undefined) return false; return true; }
export const newMask = (type: string, p: Record<string, any> = {}, extra: Partial<Mask> = {}): Mask => ({ id: uid('m'), type, on: true, op: 'add', p, ...extra });
export const marker = (t: Tick, name = '', kind: Marker['kind'] = 'mark', extra: Partial<Marker> = {}): Marker => ({ id: uid('k'), t, name, kind, ...extra });

export function newSeq(name = '새 시퀀스', w = 1920, h = 1080, r: Rate = rate(30)): Seq {
  return { id: uid('s'), name, w, h, rate: r, bg: '#000000', markers: [], holds: [], tracks: [newTrack('video', '화면', 'program'), newTrack('video', '겹침', 'overlay'), newTrack('video', '자막', 'text'), newTrack('audio', '음악', 'music'), newTrack('audio', '효과음', 'fx')] };
}
export function newProject(name = '새 프로젝트', seq: Seq = newSeq('편집본')): Project {
  return { v: 16, id: uid('p'), name, seqs: [seq], active: seq.id, assets: [], sets: [], data: {} };
}

export const activeSeq = (p: Project): Seq => p.seqs.find(s => s.id === p.active) ?? p.seqs[0]!;
export const assetOf = (p: Project, id?: Id): Asset | undefined => (id ? p.assets.find(a => a.id === id) : undefined);
export function findClip(q: Seq, id: Id): { track: Track; clip: Clip; ti: number; ci: number } | undefined {
  for (let ti = 0; ti < q.tracks.length; ti++) { const track = q.tracks[ti]!; const ci = track.clips.findIndex(c => c.id === id); if (ci >= 0) return { track, clip: track.clips[ci]!, ti, ci }; }
  return undefined;
}
export const clipAt = (t: Track, at: Tick): Clip | undefined => t.clips.find(c => c.start <= at && at < endOf(c));
export const trackOf = (q: Seq, role: NonNullable<Track['role']>): Track | undefined => q.tracks.find(t => t.role === role);

export const withSeq = (p: Project, q: Seq): Project => ({ ...p, seqs: p.seqs.map(s => (s.id === q.id ? q : s)) });
export const withTrack = (q: Seq, t: Track): Seq => ({ ...q, tracks: q.tracks.map(x => (x.id === t.id ? t : x)) });
export const sortClips = (cs: Clip[]): Clip[] => [...cs].sort((a, b) => a.start - b.start || (a.id < b.id ? -1 : 1));
export function withClip(q: Seq, c: Clip): Seq {
  return { ...q, tracks: q.tracks.map(t => (t.clips.some(x => x.id === c.id) ? { ...t, clips: sortClips(t.clips.map(x => (x.id === c.id ? c : x))) } : t)) };
}
export const mapClips = (q: Seq, f: (c: Clip, t: Track) => Clip | null): Seq => ({ ...q, tracks: q.tracks.map(t => { let ch = false; const out: Clip[] = []; for (const c of t.clips) { const n = f(c, t); if (n !== c) ch = true; if (n) out.push(n); } return ch ? { ...t, clips: sortClips(out) } : t; }) });

/** 시퀀스를 따로 떼어 베낀다. 안의 식별자를 모두 새로 붙이고, 서로를 가리키던 곳(매트·연결·효과 마스크·따라가는 상대)도 새 식별자로 옮긴다. 원본과 분석 자료를 가리키는 것은 그대로 둔다. */
export function copySeq(q: Seq, name?: string): Seq {
  const m = new Map<string, string>(), put = (x: string | undefined, k: string) => { if (x && !m.has(x)) m.set(x, uid(k)); };
  put(q.id, 's'); for (const x of q.markers) put(x.id, 'k'); for (const f of q.afx ?? []) put(f.id, 'f');
  for (const t of q.tracks) { put(t.id, 't'); for (const f of [...t.fx, ...(t.afx ?? [])]) put(f.id, 'f'); for (const c of t.clips) { put(c.id, 'c'); put(c.group, 'g'); put(c.link, 'k'); for (const f of [...c.fx, ...((c.aud as any)?.fx ?? [])]) put(f.id, 'f'); for (const k of c.masks ?? []) put(k.id, 'm'); } }
  const go = (v: any): any => (typeof v === 'string' ? (m.get(v) ?? (v[0] === '!' && m.has(v.slice(1)) ? `!${m.get(v.slice(1))}` : v)) : Array.isArray(v) ? v.map(go) : v && typeof v === 'object' && Object.getPrototypeOf(v) === Object.prototype ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, go(x)])) : v);
  return { ...go(q), ...(name ? { name } : {}) };
}
/** 문서 불변 조건 검사. 어기는 항목의 설명 목록을 돌려준다(빈 배열이면 정상). */
export function validate(p: Project): string[] {
  const e: string[] = []; const ids = new Set<string>();
  const id = (x: string, w: string) => { if (ids.has(x)) e.push(`중복 식별자 ${w} ${x}`); ids.add(x); };
  for (const a of p.assets) { id(a.id, '원본'); if (!Number.isSafeInteger(a.dur) || a.dur < 0) e.push(`원본 길이 오류 ${a.name}`); }
  for (const q of p.seqs) {
    id(q.id, '시퀀스');
    for (const t of q.tracks) {
      id(t.id, '트랙'); let prev = -Infinity;
      for (const c of t.clips) {
        id(c.id, '클립');
        if (!Number.isSafeInteger(c.start) || c.start < 0) e.push(`클립 시작 오류 ${c.id}`);
        if (!c.map.length || c.map.some(s => !Number.isSafeInteger(s.d) || s.d <= 0 || !Number.isSafeInteger(s.s) || !Number.isFinite(s.v0 + s.v1))) e.push(`시간 매핑 오류 ${c.id}`);
        if (c.start < prev) e.push(`겹친 클립 ${c.id}`); prev = endOf(c);
        if (c.kind === 'media' && !p.assets.some(a => a.id === c.asset)) e.push(`없는 원본 ${c.id}`);
        if (endOf(c) > TPS * 35000) e.push(`길이 한도 초과 ${c.id}`);
      }
    }
  }
  if (!p.seqs.some(q => q.id === p.active)) e.push('활성 시퀀스 없음');
  return e;
}
