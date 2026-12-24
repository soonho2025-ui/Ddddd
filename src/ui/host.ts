/** 앱을 띄운 곳(브라우저, 설치한 앱, 클로드 안)이 빌려주는 기능. 없으면 없는 대로 돈다. */
import { signal } from '@preact/signals'; import type { Studio } from './studio.ts';
export interface Hears { /** 지금까지 들은 말 */ text(t: string): void; end(t: string): void; fail(why: string): void }
export interface Ear { start(on: Hears): void; stop(): void }
export const inside = (): boolean => typeof (globalThis as any).claude?.use === 'function';
/** 말을 글로 받아 주는 귀 */ export const ear = signal<Ear | null>(null);
/** 물으면 JSON으로 답하는 클로드 */ export const mind = signal<((q: string) => Promise<unknown>) | null>(null);
/** 컴퓨터 앱으로 설치하기 */ export const setup = signal<{ n: string; go(): void } | null>(null);
const DENY = '마이크를 쓰도록 허락해 주세요', DEAF = '잘 듣지 못했습니다. 글로 적어 주세요';
/** 브라우저에 들어 있는 받아쓰기 */
function browserEar(): Ear | null {
  const H = (globalThis as any).SpeechRecognition ?? (globalThis as any).webkitSpeechRecognition; if (!H) return null; let e: any = null;
  return { stop: () => e?.stop(), start(on) { e = new H(); e.lang = 'ko-KR'; e.interimResults = true; let last = '', bad = false; e.onresult = (v: any) => { last = [...v.results].map((z: any) => z[0].transcript).join(' '); on.text(last); }; e.onerror = (v: any) => { bad = true; on.fail(v.error === 'not-allowed' ? DENY : DEAF); }; e.onend = () => { if (!bad) on.end(last); }; try { e.start(); } catch { on.fail('마이크를 열지 못했습니다'); } } };
}
/** 클로드가 빌려주는 받아쓰기: 짐작한 말은 갈아 끼우고 굳은 말은 이어 붙인다 */
function hostEar(d: any): Ear {
  let on: Hears | null = null, done = '', part = '', live = false; const all = () => [done, part].filter(Boolean).join(' ').trim();
  d.onPartial(({ text }: { text: string }) => { part = text; on?.text(all()); }); d.onFinal(({ text }: { text: string }) => { done = [done, text].filter(Boolean).join(' '); part = ''; on?.text(all()); /* 한 마디면 충분하다 */ if (live) void d.stop?.().catch(() => {}); });
  d.onState(({ state }: { state: string }) => { if (state === 'listening') live = true; else if (state === 'idle' && live) { live = false; const h = on; on = null; h?.end(all()); } });
  return { stop: () => { void d.stop?.().catch(() => {}); }, start(h) { on = h; done = part = ''; live = false; Promise.resolve(d.start()).catch((e: any) => { on = null; if (e?.code === 'not_granted') { ear.value = null; h.fail('받아쓰기를 허락하지 않으셨습니다. 글로 적어 주세요'); } else h.fail(e?.code === 'dismissed' ? DENY : DEAF); }); } };
}
/** 켜질 때 한 번 부른다. 빌릴 수 있는 것이 늦게 오면 그때 화면에 나타난다. */
export function borrow(s: Studio): void {
  const use = (n: string): Promise<any> => (globalThis as any).claude.use(n).catch(() => null);
  if (!inside()) { ear.value = browserEar(); return; }
  void use('dictation').then(d => { if (d?.start) ear.value = hostEar(d); });
  void use('sample').then(m => { if (m?.json) mind.value = q => m.json(q, { modelTier: 'default', cache: false }).catch((e: any) => { if (e?.code === 'not_granted') { mind.value = null; throw new Error('클로드에게 물어보기를 허락하지 않으셨습니다'); } throw new Error(e?.code === 'rate_limited' ? '지금은 물어볼 수 있는 횟수를 다 썼습니다. 조금 뒤에 다시 해 주세요' : '클로드의 답을 받지 못했습니다. 다시 해 주세요'); }); });
  void use('desktop').then(async d => { const i = d?.install; if (!i?.state) return; const look = async () => { const v = await i.state().catch(() => ''); setup.value = v === 'available' ? { n: '컴퓨터 앱으로 설치', go: () => { void Promise.resolve(i.request()).then(look, look); } } : v === 'installed' && i.open ? { n: '설치한 앱 열기', go: () => { void i.open(); } } : null; }; await look(); });
  keep(s);
}
// ── 보던 자리 지키기: 새 판이 올라오거나 카메라를 허락하면 쪽이 다시 열린다 ──
interface Spot { id: string; t: number; panel: string | null; sub: any; at: number } const KEY = '8count.spot';
export const spot = (s: Studio): Spot | null => (s.screen.peek() === 'edit' ? { id: s.doc.peek().id, t: s.T.peek(), panel: s.panel.peek(), sub: s.sub.peek(), at: Date.now() } : null);
const plain = (v: unknown): any => { try { return JSON.parse(JSON.stringify(v ?? null)); } catch { return null; } };
export function note(s: Studio): void { try { const v = spot(s); if (v) sessionStorage.setItem(KEY, JSON.stringify(plain(v))); else sessionStorage.removeItem(KEY); } catch { /* 저장 못 하는 화면 */ } }
function keep(s: Studio): void { try { (globalThis as any).claude?.hot?.snapshot?.(() => ({ spot: plain(spot(s)) })); } catch { /* 없는 판 */ } }
/** 방금 다시 열린 쪽이면 보던 자리를 돌려준다. */
export async function resume(): Promise<Spot | null> {
  let v: Spot | null = null; const hot = (globalThis as any).claude?.hot; try { const d = hot?.ready ? await Promise.race([new Promise<any>(ok => hot.ready((x: any) => ok(x))), new Promise<any>(ok => setTimeout(() => ok(null), 600))]) : hot?.data; v = d?.spot ?? null; } catch { /* 없는 판 */ }
  if (!v) try { const x = JSON.parse(sessionStorage.getItem(KEY) ?? 'null'); if (x && Date.now() - x.at < 45000) v = x; } catch { /* 저장 못 하는 화면 */ } try { sessionStorage.removeItem(KEY); } catch { /* 같음 */ } return v && typeof v.id === 'string' ? v : null;
}
