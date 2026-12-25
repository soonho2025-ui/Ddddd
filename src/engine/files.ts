/** 작업자·글꼴·계산 모듈을 불러오는 곳. 여러 파일로 나눈 판과 한 파일로 묶은 판이 같은 이름으로 부른다. */
export type WorkerName = 'audio' | 'lab' | 'export' | 'vision';
export interface Files { wasm(): Promise<ArrayBuffer>; worker(n: WorkerName): Worker; /** AudioWorklet 모듈 주소 */ worklet(): string; blob(path: string): Promise<Blob>; url(path: string): string; packed: boolean }
declare global { interface Window { __pack?: Record<string, string> } }
const b64 = (s: string): Uint8Array<ArrayBuffer> => { const b = atob(s), o = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) o[i] = b.charCodeAt(i); return o; };
const TYPE: Record<string, string> = { js: 'text/javascript', wasm: 'application/wasm', woff2: 'font/woff2', mp4: 'video/mp4', json: 'application/json', png: 'image/png', jpg: 'image/jpeg', webp: 'image/webp' };
/** 작업자를 연다. 쪽과 주소의 집이 달라 바로 열 수 없으면(남의 집에 얹힌 판) 작은 글을 거쳐 연다. */
export function startWorker(u: string): Worker { try { return new Worker(u); } catch { return new Worker(URL.createObjectURL(new Blob([`importScripts(${JSON.stringify(u)})`], { type: 'text/javascript' }))); } }
export function openFiles(base = document.baseURI): Files {
  const pack = window.__pack, urls = new Map<string, string>(); const blobOf = (p: string): Blob | null => { const s = pack?.[p]; return s === undefined ? null : new Blob([b64(s)], { type: TYPE[p.split('.').pop()!] ?? '' }); };
  const url = (p: string): string => { const o = urls.get(p); if (o) return o; const b = blobOf(p), u = b ? URL.createObjectURL(b) : new URL(p, base).href; urls.set(p, u); return u; };
  const get = async (p: string): Promise<Blob> => { const b = blobOf(p); if (b) return b; const r = await fetch(url(p)); if (!r.ok) throw new Error(`${p} 파일을 불러오지 못했습니다(${r.status})`); return r.blob(); };
  let w: Promise<ArrayBuffer> | null = null; return { packed: !!pack, url, blob: get, worklet: () => url('worklet.js'), wasm: () => (w ??= get('engine.wasm').then(b => b.arrayBuffer())), worker: n => startWorker(url(`${n}.worker.js`)) };
}
