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
