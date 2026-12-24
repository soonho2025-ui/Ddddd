/* 8COUNT 설치판. 앱을 이루는 파일은 설치할 때 모두 담고, 큰 분석 모델과 연습용 무대는 처음 쓸 때 담아 다음부터 인터넷 없이 연다. 목록과 지문은 build.mjs가 채운다. */
const SHELL = /*SHELL*/{}, BIG = /*BIG*/{}, V = /*V*/'dev', KEEP = '8count-shell-' + V, HEAVY = '8count-heavy', SHARE = '8count-share';
const at = p => new URL(p, registration.scope).href, key = p => at(p) + '?h=' + (SHELL[p] || BIG[p]), path = u => decodeURIComponent(u.pathname.slice(new URL(registration.scope).pathname.length)) || 'index.html';
/** 지난 판에서 지문이 같은 파일은 다시 받지 않는다 */
async function take(p) { for (const k of await caches.keys()) if (k.startsWith('8count-shell-') && k !== KEEP) { const r = await (await caches.open(k)).match(key(p)); if (r) return r; } const r = await fetch(at(p), { cache: 'no-cache' }); if (!r.ok) throw new Error(p + ' ' + r.status); return r; }
self.addEventListener('install', e => e.waitUntil((async () => { const c = await caches.open(KEEP); await Promise.all(Object.keys(SHELL).map(async p => c.put(key(p), await take(p)))); })()));
self.addEventListener('activate', e => e.waitUntil((async () => { for (const k of await caches.keys()) if (k.startsWith('8count-shell-') && k !== KEEP) await caches.delete(k); const h = await caches.open(HEAVY), ok = new Set(Object.keys(BIG).map(key)); for (const r of await h.keys()) if (!ok.has(r.url)) await h.delete(r); await clients.claim(); })()));
self.addEventListener('message', e => { if (e.data === 'skip') void self.skipWaiting(); });
/** 다른 앱(갤러리 따위)에서 '공유'로 보낸 파일: 잠시 담아 두고 앱을 연다 */
async function shared(req) { try { const f = (await req.formData()).getAll('media').filter(x => x && x.size), c = await caches.open(SHARE); for (const r of await c.keys()) await c.delete(r); for (const [i, x] of f.entries()) await c.put(at('shared/' + i), new Response(x, { headers: { 'content-type': x.type || 'application/octet-stream', 'x-name': encodeURIComponent(x.name || '영상 ' + (i + 1)) } })); return Response.redirect(at('./?go=share'), 303); } catch { return Response.redirect(at('./?go=share-lost'), 303); } }
/** 담아 둔 큰 파일에서 일부만 달라는 요청(동영상 태그) */
async function part(r, range) { const m = /^bytes=(\d*)-(\d*)$/.exec(range); if (!m) return r; const b = await r.blob(), n = b.size, a = m[1] ? +m[1] : Math.max(0, n - +m[2]), z = m[1] && m[2] ? Math.min(+m[2], n - 1) : n - 1; if (a > z) return new Response(null, { status: 416, headers: { 'content-range': `bytes */${n}` } }); return new Response(b.slice(a, z + 1), { status: 206, headers: { 'content-type': r.headers.get('content-type') || '', 'content-range': `bytes ${a}-${z}/${n}`, 'content-length': String(z - a + 1), 'accept-ranges': 'bytes' } }); }
self.addEventListener('fetch', e => {
  const q = e.request, u = new URL(q.url); if (!u.href.startsWith(registration.scope)) return; const p = path(u); if (q.method === 'POST' && p === 'share') { e.respondWith(shared(q)); return; } if (q.method !== 'GET') return;
  const f = q.mode === 'navigate' ? 'index.html' : p, range = q.headers.get('range'); if (!SHELL[f] && !BIG[f]) return;
  e.respondWith((async () => { const c = await caches.open(SHELL[f] ? KEEP : HEAVY), hit = await c.match(key(f)); if (hit) return range ? part(hit, range) : hit; if (range) return fetch(q); const r = await fetch(q); if (r.ok && r.status === 200) { const x = r.clone(); e.waitUntil(c.put(key(f), x).catch(() => {})); } return r; })());
});
