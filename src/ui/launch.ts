/** 앱으로 설치하기, 인터넷 없이 열기, 다른 앱에서 보낸 파일 받기 */
import { signal } from '@preact/signals'; import type { Studio } from './studio.ts';
/** 지금 설치할 수 있으면 누를 일. 아이폰은 사파리의 공유 단추로만 넣을 수 있어 방법을 알려 준다 */
export const install = signal<{ n: string; go: () => void } | null>(null);
const nav = navigator as any, alone = (): boolean => matchMedia('(display-mode:standalone)').matches || nav.standalone === true;
const base = (name: string): string => name.replace(/\.[^.]+$/, '').slice(0, 24) || '새 프로젝트';
const bring = async (s: Studio, l: File[]): Promise<void> => { if (!l.length) return; if (s.screen.peek() !== 'edit') await s.fresh(base(l[0]!.name)); await s.addFiles(l); };
/** 갤러리의 '공유'로 온 파일. 도우미(sw.js)가 잠시 담아 둔 것을 꺼내고 비운다 */
async function parcels(): Promise<File[]> { if (!('caches' in window)) return []; const c = await caches.open('8count-share'), l: File[] = []; for (const r of await c.keys()) { const x = await c.match(r); if (x) l.push(new File([await x.blob()], decodeURIComponent(x.headers.get('x-name') ?? '영상'), { type: x.headers.get('content-type') ?? '' })); await c.delete(r); } return l; }
/** 화면이 준비된 뒤 한 번 부른다 */
export async function launched(s: Studio): Promise<void> {
  const go = new URLSearchParams(location.search).get('go'); if (go) { const u = new URL(location.href); u.searchParams.delete('go'); history.replaceState(null, '', u); }
  if (go === 'new') await s.fresh(); else if (go === 'demo') await (await import('./demo.ts')).openDemo(s); else if (go === 'share') { const l = await parcels(); if (l.length) await bring(s, l); else s.say('받은 파일이 없습니다. 다시 한 번 공유해 주세요', 'bad'); } else if (go === 'share-lost') s.say('파일이 너무 커서 넘겨받지 못했습니다. 앱 안에서 ‘영상 골라 시작하기’로 골라 주세요', 'bad');
  nav.launchQueue?.setConsumer?.((p: any) => { void (async () => { const l: File[] = []; for (const h of p.files ?? []) l.push(await h.getFile()); await bring(s, l); })().catch((e: Error) => s.say(e.message, 'bad')); });
}
/** 도우미를 등록하고, 새 판이 오면 알려 준다. 클로드 안이나 한 파일 판에서는 하지 않는다 */
export function settle(s: Studio): void {
  const here = new URLSearchParams(location.search); if (!('serviceWorker' in navigator) || !isSecureContext || window.__pack || /claude/i.test(location.hostname) || !document.querySelector('link[rel=manifest]') || (__DEV__ && !here.has('sw'))) return;
  addEventListener('beforeinstallprompt', (e: any) => { e.preventDefault(); install.value = { n: '앱으로 설치하기', go: () => { void e.prompt(); void e.userChoice?.then?.((r: any) => { if (r?.outcome === 'accepted') install.value = null; }); } }; }); addEventListener('appinstalled', () => { install.value = null; s.say('설치했습니다. 홈 화면의 8COUNT로 열 수 있습니다', 'ok'); });
  if (/iphone|ipad/i.test(navigator.userAgent) && !alone()) install.value = { n: '홈 화면에 넣기', go: () => s.say('사파리 아래쪽의 공유 단추를 누르고 ‘홈 화면에 추가’를 고르세요') };
  void navigator.serviceWorker.register('sw.js').then(r => { const ask = (w: ServiceWorker | null): void => { if (!w || !navigator.serviceWorker.controller) return; const tell = (): void => { if (w.state === 'installed') s.say('새 판을 받아 두었습니다', 'ok', { name: '다시 열기', run: () => { let once = false; navigator.serviceWorker.addEventListener('controllerchange', () => { if (!once) { once = true; void Promise.resolve(s.screen.peek() === 'edit' ? s.save() : null).finally(() => location.reload()); } }); w.postMessage('skip'); } }); }; w.addEventListener('statechange', tell); tell(); }; ask(r.waiting); r.addEventListener('updatefound', () => ask(r.installing)); }).catch(() => {});
}
