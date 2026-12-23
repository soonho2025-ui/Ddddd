/** 기기 안 보관소(IndexedDB). 원본 파일·문서·분석 자료·끝난 내보내기 구간을 담는다. 쓸 수 없으면 메모리로 대신한다. */
import type { Id } from '../core/model.ts'; import type { Datum, Spill } from '../render/bank.ts'; import type { Seg, SegStore } from './export.ts';
export type Store = 'files' | 'docs' | 'data' | 'segs' | 'kv';
const STORES: Store[] = ['files', 'docs', 'data', 'segs', 'kv']; const wrap = <T>(r: IDBRequest<T>): Promise<T> => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error ?? new Error('보관소 오류')); });
export interface Kept { blob: Blob; name: string; hash?: string; at: number }
/** 다른 자료에서 빌려 온 부분을 뺀 저장용 모습 */ export const slim = (d: Datum): Datum => { if (d.kind !== 'depth' || !d.of) return d; const { cut: _c, who: _w, ...r } = d; return r; };
export class Vault implements Spill {
  private mem = new Map<string, any>(); private db: IDBDatabase | null; constructor(db: IDBDatabase | null) { this.db = db; }
  /** 앱을 닫아도 남는가 */ get lasting(): boolean { return !!this.db; }
  static async open(name = 'eight-count'): Promise<Vault> { try { const db = await Promise.race([new Promise<IDBDatabase>((ok, no) => { const r = indexedDB.open(name, 1); r.onupgradeneeded = () => { for (const s of STORES) if (!r.result.objectStoreNames.contains(s)) r.result.createObjectStore(s); }; r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); r.onblocked = () => no(new Error('막힘')); }), new Promise<never>((_, no) => setTimeout(() => no(new Error('시간 초과')), 4000))]); db.onversionchange = () => db.close(); return new Vault(db); } catch { return new Vault(null); } }
  private os(s: Store, m: IDBTransactionMode): IDBObjectStore { return this.db!.transaction(s, m, m === 'readwrite' ? { durability: 'relaxed' } : undefined).objectStore(s); }
  async get<T = any>(s: Store, k: string): Promise<T | undefined> { if (!this.db) return this.mem.get(`${s}/${k}`); return wrap(this.os(s, 'readonly').get(k)); }
  async put(s: Store, k: string, v: any): Promise<void> { if (!this.db) { this.mem.set(`${s}/${k}`, v); return; } const o = this.os(s, 'readwrite'), t = o.transaction; const done = new Promise<void>((ok, no) => { t.oncomplete = () => ok(); t.onabort = t.onerror = () => no(t.error ?? new Error('저장 공간이 부족합니다')); }); o.put(v, k); await done; }
  async del(s: Store, k: string): Promise<void> { if (!this.db) { this.mem.delete(`${s}/${k}`); return; } await wrap(this.os(s, 'readwrite').delete(k)); }
  async keys(s: Store, prefix = ''): Promise<string[]> { const l = this.db ? ((await wrap(this.os(s, 'readonly').getAllKeys(prefix ? IDBKeyRange.bound(prefix, prefix + '\uffff') : undefined))) as string[]) : [...this.mem.keys()].filter(k => k.startsWith(`${s}/`)).map(k => k.slice(s.length + 1)); return l.filter(k => k.startsWith(prefix)); }
  async wipe(s: Store, prefix = ''): Promise<void> { for (const k of await this.keys(s, prefix)) await this.del(s, k); }
  /** 이미 읽어 둔 자료는 같은 것을 돌려주고, 깊이 자료는 빌려 온 사람 영역을 다시 이어 붙인다. */ private near = new Map<Id, WeakRef<object>>();
  async load(id: Id): Promise<Datum | null> { const h = this.near.get(id)?.deref() as Datum | undefined; if (h) return h; let d = (await this.get<Datum>('data', id)) ?? null; if (d?.kind === 'depth' && d.of && !d.cut) { const m = await this.load(d.of); if (m?.kind === 'matte') d = { ...d, cut: m.frames, ...(m.who ? { who: m.who } : {}) }; } if (d) this.near.set(id, new WeakRef(d)); return d; }
  async save(id: Id, d: Datum): Promise<void> { this.near.delete(id); await this.put('data', id, slim(d)); }
  /** 남은 공간(바이트). 모르면 null */
  async room(): Promise<{ used: number; quota: number } | null> { try { const e = await navigator.storage.estimate(); return e.quota ? { used: e.usage ?? 0, quota: e.quota } : null; } catch { return null; } }
  async keepFile(id: Id, b: Blob, name: string, hash?: string): Promise<boolean> { if (!this.db) { this.mem.set(`files/${id}`, { blob: b, name, hash, at: Date.now() }); return false; } const r = await this.room(); if (r && r.quota - r.used < b.size * 1.05 + 5e7) return false; try { await this.put('files', id, { blob: b, name, ...(hash ? { hash } : {}), at: Date.now() } satisfies Kept); return true; } catch { return false; } }
}
const pack = (s: Seg) => { const n = s.pk.reduce((a, p) => a + p.d.length, 0), d = new Uint8Array(n); let o = 0; const ix = s.pk.map(p => { d.set(p.d, o); o += p.d.length; return [p.d.length, p.key ? 1 : 0, p.n]; }); return { a: s.a, b: s.b, bps: s.bps, d, ix }; };
const unpack = (x: ReturnType<typeof pack>): Seg => { let o = 0; return { a: x.a, b: x.b, bps: x.bps, pk: x.ix.map(([n, k, i]) => { const d = x.d.subarray(o, o + n!); o += n!; return { d, key: !!k, n: i! }; }) }; };
/** 끝난 구간을 기기에 남겨 앱이 꺼져도 이어서 내보낸다. */
export const vaultSegs = (v: Vault, job: string): SegStore & { clear(): Promise<void>; count(): Promise<number> } => ({ get: async i => { const x = await v.get('segs', `${job}/${i}`); return x ? unpack(x) : null; }, put: (i, s) => v.put('segs', `${job}/${i}`, pack(s)), meta: async m => { if (m) { await v.put('segs', `${job}/meta`, m); return m; } return (await v.get('segs', `${job}/meta`)) ?? null; }, clear: () => v.wipe('segs', `${job}/`), count: async () => (await v.keys('segs', `${job}/`)).filter(k => !k.endsWith('meta')).length });
/** 같은 문서·같은 설정이면 같은 작업 번호 */
export async function jobKey(...x: any[]): Promise<string> { const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(x))); return [...new Uint8Array(d)].slice(0, 12).map(b => b.toString(16).padStart(2, '0')).join(''); }
