/** 무거운 영상의 가벼운 편집용 사본을 뒤에서 만들고 잇는다. 재생하거나 내보내는 동안에는 쉬고, 내보내기에는 언제나 원본을 쓴다. */
import { effect, signal } from '@preact/signals'; import type { Studio } from './studio.ts'; import type { Asset, Id } from '../core/model.ts'; import { GOP, type Lite, heavy, makeLite, openLite } from '../media/lite.ts'; import { stored, sweep } from '../engine/sink.ts';
export type LiteState = { s: 'wait' | 'run' | 'on' | 'no'; p?: number; why?: string; size?: number };
/** 자료 번호 → 사본의 상태 */ export const lites = signal<Record<Id, LiteState>>({}); const put = (id: Id, x: LiteState | null): void => { const l = { ...lites.peek() }; if (x) l[id] = x; else delete l[id]; lites.value = l; };
let S!: Studio, now: { id: Id; w: Worker | null; stop: () => void } | null = null; const line: Asset[] = [], open = new Set<Id>(); /** 화면이 밀린 원본 */ const late = new Map<Id, number>();
const side = (): number => S.player.host.store.maxSide, key = (a: Asset): string => `lite/${a.hash ?? a.id}`;
/** 내보내는 중인지 알려 주는 곳(내보내기 화면이 채운다) */ export const exporting = signal(false);
export function bindLite(s: Studio): void {
  S = s; void tidy(); effect(() => { const quiet = s.playing.value || exporting.value; now?.w?.postMessage({ t: quiet ? 'pause' : 'resume' }); });
  /* 화면이 두 번 밀리면 크기와 상관없이 이 기기에는 무거운 것이다 */ s.player.onheavy = ids => { for (const id of ids) { const n = (late.get(id) ?? 0) + 1; late.set(id, n); const a = s.doc.peek().assets.find(x => x.id === id); if (a && n >= 2 && a.kind === 'video' && Math.max(a.w ?? 0, a.h ?? 0) > side() && !lites.peek()[id]) void lighten(a, true); } };
}
/** 큰 사본은 기기 저장소에 파일로 두고 여기에는 이름만 적는다 */ type Kept = Omit<Lite, 'blob'> & { blob?: Blob; file?: string; name: string; at: number };
/** 앱이 꺼지며 남은, 아무도 가리키지 않는 파일을 치운다. */ async function tidy(): Promise<void> { const on = new Set<string>(); for (const k of await S.vault.keys('files', 'lite/')) { const f = (await S.vault.get<Kept>('files', k).catch(() => undefined))?.file; if (f) on.add(f); } await sweep('lite', n => on.has(n), 6e5); await sweep('out', () => false, 864e5); }
async function load(a: Asset): Promise<Lite | null> { const r = await S.vault.get<Kept>('files', key(a)).catch(() => undefined); if (!r) return null; const b = r.blob ?? (r.file ? await stored('lite', r.file) : null); if (!b) { await S.vault.del('files', key(a)).catch(() => {}); return null; } return { ...r, blob: b }; }
/** 저장해 둔 사본의 파일과 기록을 지운다. */ export async function dropLite(a: Asset, v = S.vault): Promise<void> { const r = await v.get<Kept>('files', key(a)).catch(() => undefined); if (r?.file) await sweep('lite', r.file); await v.del('files', key(a)).catch(() => {}); }
/** 저장해 둔 사본이 있으면 잇고, 없으면 필요할 때 만든다. */
export async function lighten(a: Asset, force = false): Promise<void> {
  if (a.kind !== 'video' || !a.frames) return; const mode = S.prefs.peek().lite ?? 'auto', st = S.player.host.store; if (mode === 'off' && !force) return; if (!st.entry(a.id)) return; const cur = lites.peek()[a.id]; if (cur && cur.s !== 'no') return;
  const kept = await load(a); if (kept && kept.n === a.frames && (await join(a, kept))) return;
  if (!force && !heavy(a, side())) return; if (typeof VideoEncoder === 'undefined') { put(a.id, { s: 'no', why: '이 브라우저는 영상을 만들 수 없습니다' }); return; } const need = est(a), r = await S.vault.room(); if (r && r.quota - r.used < need * 2 + 1e8) { put(a.id, { s: 'no', why: '저장 공간이 부족합니다' }); return; } put(a.id, { s: 'wait' }); line.push(a); void next();
}
/** 어림한 크기(바이트) */ const est = (a: Asset): number => { const k = Math.min(1, side() / Math.max(a.w!, a.h!)); return (a.w! * k * a.h! * k * 0.2 * (a.frames ?? 1)) / 8; };
async function join(a: Asset, l: Lite): Promise<boolean> { try { const o = await openLite(l, a.frames!); if (!S.player.host.store.entry(a.id)) { o.dispose(); return false; } S.player.host.store.lite(a.id, { reader: o.reader, side: l.side, ...(l.color ? { color: l.color } : {}), dispose: o.dispose }); put(a.id, { s: 'on', size: l.blob.size }); S.player.touch(); open.add(a.id); return true; } catch (e) { console.warn('가벼운 사본을 열지 못했습니다', e); await dropLite(a); return false; } }
async function next(): Promise<void> {
  if (now || !line.length) return; const a = line.shift()!, src = S.player.source(a.id); if (!src?.blob) { put(a.id, null); void next(); return; } let stopped = false; const file = `${(a.hash ?? a.id).slice(0, 24)}-${Date.now()}.mp4`; let disk = false; now = { id: a.id, w: null, stop: () => { stopped = true; now?.w?.postMessage({ t: 'stop' }); } }; put(a.id, { s: 'run', p: 0 });
  try { const say = (p: number) => put(a.id, { s: 'run', p }); const wasm = await S.files.wasm(); let l: Lite;
    try { const w = S.files.worker('export'); now.w = w; l = await new Promise<Lite>((ok, no) => { let up = false; const t = setTimeout(() => { if (!up) no(new Error('작업자 없음')); }, 15000); w.onerror = e => no(new Error(up ? e.message || '사본 작업자가 멈췄습니다' : '작업자 없음')); w.onmessage = e => { const m = e.data; if (m.t === 'up') { up = true; clearTimeout(t); w.postMessage({ t: 'lite', blob: src.blob, name: src.name ?? a.name, a, side: side(), wasm, file }); if (S.playing.peek() || exporting.peek()) w.postMessage({ t: 'pause' }); } else if (m.t === 'p') say(m.p); else if (m.t === 'done') { disk = m.file; ok(m.d); } else if (m.t === 'err') no(new Error(m.e)); }; }); }
    catch (e) { if ((e as Error).message !== '작업자 없음') throw e; now.w = null; l = await makeLite(src.blob, src.name ?? a.name, a, side(), S.kernel, { stop: () => stopped, wait: () => (S.playing.peek() || exporting.peek() ? new Promise<void>(z => { const t = setInterval(() => { if (stopped || !(S.playing.peek() || exporting.peek())) { clearInterval(t); z(); } }, 200); }) : null), progress: say }); }
    if (stopped) throw new Error('그만두었습니다'); const { blob, ...rest } = l; await S.vault.put('files', key(a), { ...rest, ...(disk ? { file } : { blob }), name: a.name, at: Date.now() } satisfies Kept).catch(() => {}); if (!(await join(a, { ...l, blob }))) put(a.id, { s: 'no', why: '사본이 원본과 맞지 않아 쓰지 않습니다' });
  } catch (e) { void sweep('lite', file); put(a.id, stopped ? null : { s: 'no', why: (e as Error).message }); } finally { now?.w?.terminate(); now = null; void next(); }
}
/** 사본을 떼고 지운다. 만들고 있었다면 멈춘다. */
export async function heavyAgain(a: Asset): Promise<void> { if (now?.id === a.id) now.stop(); const i = line.findIndex(x => x.id === a.id); if (i >= 0) line.splice(i, 1); S.player.host.store.lite(a.id, null); open.delete(a.id); put(a.id, null); await dropLite(a); }
/** 자료를 뺐거나 다른 문서를 열었을 때: 상태만 비우고 파일은 남긴다. */
export function forget(id?: Id): void { if (id) { if (now?.id === id) now.stop(); put(id, null); open.delete(id); return; } now?.stop(); line.length = 0; lites.value = {}; open.clear(); }
/** 문서를 지울 때 함께 지울 사본의 이름 */ export const liteKey = key; void GOP;
