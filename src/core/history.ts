/** 작업 이력: 되돌리기와 버전 가지. 문서가 구조를 공유하므로 스냅샷 비용은 바뀐 부분만큼이다. */
import type { Project } from './model.ts';

export interface Node { id: number; parent: number; label: string; at: number; doc: Project; name?: string; key?: string }
export class History {
  nodes: Node[] = []; cur = 0; private redoOf = new Map<number, number>(); private seq = 0;
  limit = 400; onchange?: () => void;
  constructor(doc: Project, label = '열기') { this.nodes.push({ id: this.seq++, parent: -1, label, at: Date.now(), doc }); }
  node(id = this.cur): Node { return this.nodes.find(n => n.id === id)!; }
  get doc(): Project { return this.node().doc; }
  /** key가 같고 1.5초 안이면(끌기·슬라이더) 직전 기록에 합친다. */
  commit(doc: Project, label: string, key?: string): void {
    const c = this.node(); if (doc === c.doc) return; const now = Date.now();
    if (key && this.going(key, now)) { c.doc = doc; c.at = now; this.onchange?.(); return; }
    const n: Node = { id: this.seq++, parent: c.id, label, at: now, doc, ...(key ? { key } : {}) }; this.nodes.push(n); this.redoOf.set(c.id, n.id); this.cur = n.id; this.prune(); this.onchange?.();
  }
  /** 같은 key의 끌기가 아직 이어지고 있는가 */ private going(key: string, now = Date.now()): boolean { const c = this.node(); return c.key === key && now - c.at < 1500 && c.parent >= 0 && !c.name && !this.nodes.some(n => n.parent === c.id); }
  /** 그 끌기를 시작하기 전의 작품. 이어지는 끌기가 없으면 지금 작품 */ base(key: string): Project { return this.going(key) ? this.node(this.node().parent).doc : this.doc; }
  get canUndo(): boolean { return this.node().parent >= 0; }
  get canRedo(): boolean { return this.next() !== undefined; }
  private next(): number | undefined { const r = this.redoOf.get(this.cur); return r !== undefined && this.nodes.some(n => n.id === r) ? r : undefined; }
  undo(): Node | null { const c = this.node(); if (c.parent < 0) return null; this.redoOf.set(c.parent, c.id); this.cur = c.parent; this.onchange?.(); return c; }
  redo(): Node | null { const r = this.next(); if (r === undefined) return null; this.cur = r; this.onchange?.(); return this.node(); }
  /** 다른 가지의 어느 시점으로든 이동한다. */
  goto(id: number): void { if (!this.nodes.some(n => n.id === id)) return; let n = this.node(id); this.cur = id; while (n.parent >= 0) { this.redoOf.set(n.parent, n.id); n = this.node(n.parent); } this.onchange?.(); }
  /** base 뒤에 이어서 한 일들을 하나로 묶는다. 한 번 되돌리면 모두 되돌아간다. */
  squash(base: number, label: string): boolean {
    const mid: Node[] = []; let n: Node | undefined = this.node(); while (n && n.id !== base) { mid.push(n); n = this.nodes.find(x => x.id === n!.parent); } if (!n || mid.length < 1) return false; const top = mid[0]!; if (mid.length > 1) { const drop = new Set(mid.slice(1).filter(x => !x.name && this.children(x.id).every(c => mid.includes(c))).map(x => x.id)); if (drop.size === mid.length - 1) { top.parent = base; this.redoOf.set(base, top.id); for (const d of drop) this.redoOf.delete(d); this.nodes = this.nodes.filter(x => !drop.has(x.id)); } } top.label = label; delete top.key; this.onchange?.(); return true;
  }
  /** base 뒤에 이어서 한 일을 없던 것으로 한다(다시 하기에도 남지 않는다). 이름 붙인 판이나 다른 가지가 걸려 있으면 그대로 둔다. */
  forget(base: number): boolean { const gone = new Set<number>(); let n: Node | undefined = this.node(); while (n && n.id !== base) { if (n.name) return false; gone.add(n.id); n = this.nodes.find(x => x.id === n!.parent); } if (!n || !gone.size || this.nodes.some(x => !gone.has(x.id) && gone.has(x.parent))) return false; this.nodes = this.nodes.filter(x => !gone.has(x.id)); for (const g of gone) this.redoOf.delete(g); if (gone.has(this.redoOf.get(base)!)) this.redoOf.delete(base); this.cur = base; this.onchange?.(); return true; }
  /** 이름 있는 버전으로 고정한다(정리 대상에서 제외). */
  tag(name: string, id = this.cur): void { const n = this.node(id); n.name = name; delete n.key; this.onchange?.(); }
  get versions(): Node[] { return this.nodes.filter(n => n.name); }
  children(id: number): Node[] { return this.nodes.filter(n => n.parent === id); }
  /** 갈라진 가지의 끝점들 */
  get tips(): Node[] { return this.nodes.filter(n => !this.nodes.some(m => m.parent === n.id)); }
  private prune(): void {
    while (this.nodes.length > this.limit) {
      const keep = new Set<number>(); let n: Node | undefined = this.node(); for (let k = 0; n && k < this.limit / 2; k++) { keep.add(n.id); n = this.nodes.find(x => x.id === n!.parent); }
      const v = this.nodes.find(x => !x.name && !keep.has(x.id)) ?? this.nodes.find(x => !x.name && x.id !== this.cur); if (!v) return;
      for (const c of this.children(v.id)) c.parent = v.parent; if (this.redoOf.get(v.parent) === v.id) { const r = this.redoOf.get(v.id); if (r !== undefined) this.redoOf.set(v.parent, r); } this.redoOf.delete(v.id); this.nodes = this.nodes.filter(x => x !== v);
    }
  }
}

/** 세 갈래 병합: base에서 갈라진 a와 b를 항목 단위로 합친다. 같은 항목의 같은 속성을 다르게 바꾸면 충돌로 알리고 a를 택한다. */
export interface Conflict { path: string; base: any; a: any; b: any }
export function merge3<T>(base: T, a: T, b: T): { doc: T; conflicts: Conflict[] } {
  const conflicts: Conflict[] = []; const eq = (x: any, y: any) => x === y || JSON.stringify(x) === JSON.stringify(y);
  const isIdList = (x: any): x is { id: string }[] => Array.isArray(x) && x.length > 0 && x.every(v => v && typeof v === 'object' && typeof v.id === 'string');
  const m = (o: any, x: any, y: any, path: string): any => {
    if (eq(x, y)) return x; if (eq(o, x)) return y; if (eq(o, y)) return x;
    if ((isIdList(x) || isIdList(y)) && Array.isArray(x) && Array.isArray(y) && Array.isArray(o ?? [])) {
      const O = new Map((o ?? []).map((v: any) => [v.id, v])), X = new Map(x.map((v: any) => [v.id, v])), Y = new Map(y.map((v: any) => [v.id, v])); const out: any[] = [];
      for (const v of [...x, ...y.filter((w: any) => !X.has(w.id))]) { const ov: any = O.get(v.id), xv: any = X.get(v.id), yv: any = Y.get(v.id); if (xv && yv) out.push(m(ov, xv, yv, `${path}/${v.id}`)); else if (!ov) out.push(v); else { const kept = xv ?? yv; if (!eq(kept, ov)) { conflicts.push({ path: `${path}/${v.id}`, base: ov, a: xv ?? null, b: yv ?? null }); out.push(kept); } } }
      return out.every((v: any) => typeof v.start === 'number') ? out.sort((p: any, q: any) => p.start - q.start) : out;
    }
    if (x && y && typeof x === 'object' && typeof y === 'object' && !Array.isArray(x) && !Array.isArray(y)) { const r: any = {}; for (const k of new Set([...Object.keys(x), ...Object.keys(y)])) { const v = m(o?.[k], x[k], y[k], `${path}/${k}`); if (v !== undefined) r[k] = v; } return r; }
    conflicts.push({ path, base: o, a: x, b: y }); return x;
  };
  return { doc: m(base, a, b, ''), conflicts };
}
