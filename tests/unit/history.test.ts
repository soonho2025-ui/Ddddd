import { test } from 'node:test';
import assert from 'node:assert/strict';
import { History, merge3 } from '../../src/core/history.ts';
import * as M from '../../src/core/model.ts';
import * as O from '../../src/core/ops.ts';
import { sec } from '../../src/core/time.ts';
import { valueAt, curve, bezierPoint, bezierEase, setKey, bezierByLength } from '../../src/core/anim.ts';

const mk = () => { const a: M.Asset = { id: 'A', kind: 'video', name: 'A', dur: sec(30), src: {} }; const q = M.newSeq(); q.tracks[0]!.clips = [M.mediaClip(a, 0, 0, sec(10)), M.mediaClip(a, sec(10), sec(10), sec(10))]; const p = M.newProject('x', q); p.assets = [a]; return p; };
test('[N60] 되돌리기·다시 실행·가지 이동', () => {
  const p = mk(), h = new History(p); const id = M.activeSeq(p).tracks[0]!.clips[0]!.id;
  h.commit(M.withSeq(p, O.setSpeed(M.activeSeq(p), id, 2)), '속도'); const a = h.doc; h.undo(); assert.equal(h.doc, p); h.redo(); assert.equal(h.doc, a); h.undo();
  h.commit(M.withSeq(p, O.reverse(M.activeSeq(p), id)), '역재생'); assert.equal(h.tips.length, 2); const tip = h.tips.find(n => n.doc === a)!; h.goto(tip.id); assert.equal(h.doc, a); h.undo(); h.redo(); assert.equal(h.doc, a);
  h.tag('버전 A'); h.limit = 20; for (let i = 0; i < 100; i++) h.commit({ ...h.doc, name: 'n' + i }, 'n'); assert.ok(h.nodes.length <= 20); assert.ok(h.versions.some(v => v.name === '버전 A')); assert.equal(h.doc.name, 'n99'); let k = 0; while (h.undo()) k++; assert.ok(k >= 9);
});
test('[N63] 서로 다른 클립을 고친 두 버전은 충돌 없이 합쳐지고, 같은 속성은 충돌로 알린다', () => {
  const p = mk(), q = M.activeSeq(p), [c1, c2] = q.tracks[0]!.clips; const A = M.withSeq(p, O.editClip(q, c1!.id, c => ({ ...c, name: '도입' }))), B = M.withSeq(p, O.editClip(q, c2!.id, c => ({ ...c, tf: { ...c.tf, sx: 1.5 } })));
  const r = merge3(p, A, B); assert.equal(r.conflicts.length, 0); const cs = M.activeSeq(r.doc).tracks[0]!.clips; assert.equal(cs[0]!.name, '도입'); assert.equal(cs[1]!.tf.sx, 1.5); assert.deepEqual(M.validate(r.doc), []);
  const C = M.withSeq(p, O.editClip(q, c1!.id, c => ({ ...c, name: '후렴' }))); const s = merge3(p, A, C); assert.equal(s.conflicts.length, 1); assert.match(s.conflicts[0]!.path, /name$/);
});
test('[D05-01] 0→200px 2초: 1초 100px, 3초 200px', () => { const c = curve([0, 0], [sec(2), 200]); assert.equal(valueAt(c, sec(1)), 100); assert.equal(valueAt(c, sec(3)), 200); });
test('[D05-02] 양쪽 완화 160px: 25%→25px, 75%→135px', () => { const c = curve([0, 0, 'inout'], [100, 160]); assert.equal(valueAt(c, 25), 25); assert.equal(valueAt(c, 75), 135); });
test('[D05-03] 베지어 매개변수 0.5 = (50,75)', () => { assert.deepEqual(bezierPoint([[0, 0], [0, 100], [100, 100], [100, 0]], 0.5), [50, 75]); assert.ok(Math.abs(bezierEase(0.42, 0, 0.58, 1, 0.5) - 0.5) < 1e-6); const p = bezierByLength([[0, 0], [0, 0], [100, 0], [100, 0]], 0.25); assert.ok(Math.abs(p[0]! - 25) < 0.05); });
test('키 추가는 같은 시각을 덮어쓴다', () => { let c: any = 5; c = setKey(c, 0, 1); c = setKey(c, 10, 3, 'hold'); c = setKey(c, 10, 4); assert.deepEqual(c.k, [{ t: 0, v: 1 }, { t: 10, v: 4, e: 'hold' }]); });
/* ── 두 사람이 따로 고친 편집 합치기 ── */
import { ancestor, choose, describe, mergeDocs } from '../../src/core/merge.ts';
const text = (q: M.Seq, at: number, s: string): M.Seq => O.place(q, q.tracks.find(t => t.role === 'text')!.id, M.genClip('text', at, sec(2), { type: 'title', p: { text: s } }));
test('[N63] 저쪽이 넣은 자막은 이쪽이 앞을 줄인 만큼 함께 옮겨 같은 장면에 놓인다', () => {
  const p = mk(), q = M.activeSeq(p), prog = q.tracks[0]!, A = M.withSeq(p, O.cutOut(q, prog.id, sec(2), sec(5))); /* 이쪽: 2~5초를 지우고 당김 */ const B = M.withSeq(p, text(q, sec(12), '후렴 시작')); /* 저쪽: 12초(둘째 클립의 2초)에 자막 */
  const was = M.activeSeq(p).tracks[0]!.clips[1]!, now = M.activeSeq(A).tracks[0]!.clips.find(c => c.id === was.id)!; assert.equal(was.start - now.start, sec(3)); const r = mergeDocs(p, A, B), t = M.activeSeq(r.doc).tracks.find(x => x.role === 'text')!.clips[0]!; assert.deepEqual(M.validate(r.doc), []); assert.equal(t.start, sec(9)); assert.equal(r.moved, 1); assert.equal(r.added, 1); assert.equal(r.conflicts.length, 0);
  /* 앞머리를 자른 클립 위의 자막도 같은 그림에 놓인다 */ const C = M.withSeq(p, O.cutOut(q, prog.id, sec(10), sec(11))), d = mergeDocs(p, C, B), u = M.activeSeq(d.doc).tracks.find(x => x.role === 'text')!.clips[0]!; assert.equal(u.start, sec(11));
});
test('[N63] 합친 뒤 겹치는 클립은 이쪽 자리를 지키고, 새 클립은 빈 자리로 간다', () => {
  const p = mk(), q = M.activeSeq(p), prog = q.tracks[0]!, a: M.Asset = p.assets[0]!; const A = M.withSeq(p, O.place(q, prog.id, M.mediaClip(a, sec(20), 0, sec(4)))), B = M.withSeq(p, O.place(q, prog.id, M.mediaClip(a, sec(21), 0, sec(4)))); const r = mergeDocs(p, A, B); assert.deepEqual(M.validate(r.doc), []); const all = M.activeSeq(r.doc).tracks.flatMap(t => t.clips); assert.equal(all.length, 4); assert.equal(M.activeSeq(r.doc).tracks[0]!.clips.length, 3);
  /* 한쪽은 앞 클립을 늘이고 한쪽은 뒤 클립을 당겼다 */ const [c1, c2] = prog.clips; const S1 = M.withSeq(p, O.editClip({ ...q, tracks: q.tracks.map(t => (t.id === prog.id ? { ...t, clips: [t.clips[0]!, { ...t.clips[1]!, start: sec(14) }] } : t)) }, c1!.id, c => ({ ...c, map: [M.seg(sec(14), 0)] }))), S2 = M.withSeq(p, O.editClip(q, c2!.id, c => ({ ...c, tf: { ...c.tf, sx: 1.2 } }))); const s = mergeDocs(p, S1, S2); assert.deepEqual(M.validate(s.doc), []); assert.equal(M.activeSeq(s.doc).tracks[0]!.clips[1]!.tf.sx, 1.2); assert.equal(M.activeSeq(s.doc).tracks[0]!.clips[1]!.start, sec(14));
});
test('[N63] 서로 다르게 고친 곳은 이쪽을 따르고, 읽을 수 있는 말로 알려 주며, 저쪽으로 바꿀 수 있다', () => {
  const p = mk(), q = M.activeSeq(p), c = q.tracks[0]!.clips[0]!, A = M.withSeq(p, O.editClip(q, c.id, x => ({ ...x, name: '도입' }))), B = M.withSeq(p, O.editClip(q, c.id, x => ({ ...x, name: '첫 장면' }))); const r = mergeDocs(p, A, B); assert.equal(r.conflicts.length, 1); assert.equal(M.activeSeq(r.doc).tracks[0]!.clips[0]!.name, '도입'); const d = describe(r.doc, r.conflicts[0]!); assert.equal(d.what, '이름'); assert.equal(d.a, '도입'); assert.equal(d.b, '첫 장면'); assert.equal(d.clip, c.id); const z = choose(r.doc, r.conflicts[0]!, 'b'); assert.equal(M.activeSeq(z).tracks[0]!.clips[0]!.name, '첫 장면'); assert.deepEqual(M.validate(z), []); assert.equal(M.activeSeq(choose(z, r.conflicts[0]!, 'a')).tracks[0]!.clips[0]!.name, '도입');
  /* 한쪽은 지우고 한쪽은 고쳤다 */ const D = M.withSeq(p, O.remove(q, [c.id], false)), e = mergeDocs(p, D, B); assert.equal(e.conflicts.length, 1); assert.ok(M.activeSeq(e.doc).tracks[0]!.clips.some(x => x.id === c.id)); assert.equal(describe(e.doc, e.conflicts[0]!).a, '지움'); assert.ok(!M.activeSeq(choose(e.doc, e.conflicts[0]!, 'a')).tracks[0]!.clips.some(x => x.id === c.id));
});
test('[N63] 갈라진 판을 찾고, 같은 파일을 따로 넣어도 하나로 본다', () => {
  const p = mk(), h = new History(p); h.tag('보낸 판'); const q = M.activeSeq(p); h.commit(M.withSeq(p, { ...q, name: '이쪽' }), '이름'); const copy = JSON.parse(JSON.stringify(p)) as M.Project, B = M.withSeq(copy, { ...M.activeSeq(copy), bg: '#112233' }); assert.equal(ancestor(h.nodes, [copy, B]), p); assert.equal(ancestor(h.nodes, [B]), null); const r = mergeDocs(ancestor(h.nodes, [copy, B]), h.doc, B); assert.equal(M.activeSeq(r.doc).name, '이쪽'); assert.equal(M.activeSeq(r.doc).bg, '#112233'); assert.equal(r.conflicts.length, 0);
  const s1: M.Asset = { id: 'S1', kind: 'audio', name: '노래', dur: sec(30), hash: 'h', size: 9, src: {} }, s2 = { ...s1, id: 'S2' }, put = (d: M.Project, s: M.Asset, at: number) => { const z = { ...d, assets: [...d.assets, s] }, y = M.activeSeq(z); return M.withSeq(z, O.place(y, y.tracks.find(t => t.role === 'music')!.id, M.mediaClip(s, at, 0, sec(5)))); }; const m = mergeDocs(p, put(p, s1, 0), put(p, s2, sec(6))); assert.equal(m.doc.assets.filter(a => a.hash === 'h').length, 1); assert.deepEqual(M.validate(m.doc), []); assert.ok(M.activeSeq(m.doc).tracks.find(t => t.role === 'music')!.clips.every(c => c.asset === 'S1'));
  /* 갈라진 판을 모르면 둘 다 남기고 서로 다른 곳은 이쪽을 따른다 */ const n = mergeDocs(null, h.doc, B); assert.equal(M.activeSeq(n.doc).name, '이쪽'); assert.ok(n.conflicts.length >= 1); assert.deepEqual(M.validate(n.doc), []);
});
