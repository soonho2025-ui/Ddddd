/** 목록에 있는 이름을 말하면 그 일을 한다(N21): 기법 251개와 표현 47개 */
import { test } from 'node:test'; import assert from 'node:assert/strict';
import { TECHS } from '../../src/tech/catalog.ts'; import { RECIPES } from '../../src/tech/recipes.ts'; import { parse } from '../../src/director/say.ts'; import { titled } from '../../src/director/title.ts';
test('[N21] 기법 251개는 이름을 그대로 말하면 그 기법이다', () => {
  const bad: string[] = []; let n = 0; for (const t of TECHS) for (const s of [t.name, `${t.name} 해줘`, `${t.name} 넣어줘`, `${t.name} 적용해 주세요`]) { n++; const l = parse(s); if (!(l.length === 1 && l[0]!.act === t.do)) bad.push(`${t.id} ${s} → ${l.map(c => c.act).join('+') || '모름'}`); }
  assert.deepEqual(bad, []); assert.equal(n, 251 * 4);
});
test('[N21] 표현 47개는 이름을 말하면 그 표현이나 같은 이름의 기법이다', () => {
  const tech = new Map(TECHS.map(t => [t.name.replace(/[\s·]/g, ''), t.do])), bad: string[] = []; for (const r of RECIPES) for (const s of [r.name, `${r.name} 해줘`]) { const l = parse(s), k = r.name.replace(/[\s·]/g, ''), same = RECIPES.filter(z => z.name.replace(/[\s·]/g, '') === k).map(z => z.id); if (!(l.length === 1 && ((l[0]!.act === 'auto.recipe' && same.includes(String(l[0]!.args.id))) || l[0]!.act === tech.get(k)))) bad.push(`${r.id} ${s} → ${l.map(c => c.act).join('+') || '모름'}`); }
  assert.deepEqual(bad, []); assert.equal(RECIPES.length, 47);
});
test('[N21] 때를 붙이거나 늘어놓거나 하지 말라고 해도 이름을 알아본다', () => {
  for (const [s, act, sec] of [['후렴에 점프 컷 넣어줘', 'cut.jump', '후렴'], ['인트로에 불릿 타임 넣어줘', 'speed.bullet', '도입']] as const) { const l = parse(s); assert.equal(l[0]?.act, act, s); assert.equal(l[0]!.range?.sec, sec, s); }
  assert.deepEqual(parse('점프 컷이랑 스매시 컷 넣어줘').map(c => c.act), ['cut.jump', 'cut.smash']); assert.deepEqual(parse('롤 편집 하지 마').map(c => c.act), ['last']); assert.equal(parse('점프 컷 말고 스매시 컷 넣어줘')[0]!.act, 'cut.smash');
  for (const [s, act] of [['제이컷 넣어줘', 'cut.j'], ['엘컷', 'cut.l'], ['비주얼라이저 넣어줘', 'text.bars'], ['크로스페이드 넣어줘', 'tr:dissolve'], ['듀오톤으로 해줘', 'fx:splittone'], ['스톱모션처럼 해줘', 'speed.hold']] as const) assert.equal(parse(s)[0]?.act, act, s);
  /* 이름이 든 다른 말까지 이름으로 읽지는 않는다 */ for (const s of ['편집해줘', '영상 편집', '컷', '줌 빼줘', '점프할 때 멈춰줘']) assert.equal(titled(s), null, s);
});
