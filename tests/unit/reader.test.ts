/** 말귀의 곁가지(N21): 못 알아들은 마디 알리기, 파일을 놓을 자리, 이름을 고르는 말, 답을 고를 때 어떤 글에도 쓰러지지 않는지 */
import { test } from 'node:test'; import assert from 'node:assert/strict'; import { readdirSync } from 'node:fs'; import { load } from '../say.mjs';
import { clauses, parse, suggest } from '../../src/director/say.ts'; import { fileCmd } from '../../src/director/file.ts';
const NAMES = ['지우', '하린'], files = readdirSync('tests/data').filter(f => /^say\.\w+\.txt$/.test(f)).sort(), all = files.flatMap(f => (load(`tests/data/${f}`) as unknown as { s: string; names: string[] }[]).map(x => ({ s: x.s, names: x.names.length ? x.names : NAMES }))), lost = (s: string, names: readonly string[] = NAMES): string[] => { const l: string[] = []; parse(s, names, l); return l; };
test('[N21] 못 알아들은 마디만 알린다: 알아들은 문장 묶음에서는 헛알림이 하나도 없다', () => {
  assert.ok(all.length > 2100); const bad = all.filter(({ s, names }) => parse(s, names).length && lost(s, names).length).map(x => x.s); assert.deepEqual(bad, []);
  for (const [s, w] of [['흑백으로 바꾸고 뭔가 몽글몽글하게 해줘', '몽글몽글'], ['음악 키우고 어쩌구 저쩌구 해줘', '어쩌구 저쩌구'], ['제목 넣고 살짝 쫄깃하게 해줘', '쫄깃하게'], ['화면 밝게 하고 우주선 띄워주고 음악 줄여줘', '우주선']] as const) { const l = lost(s); assert.equal(l.length, 1, `${s} ${l}`); assert.ok(l[0]!.includes(w), l[0]); assert.ok(parse(s, NAMES).length >= 1); }
  /* 막연한 바람은 이제 알아듣는다: 무엇을 할지 단추로 묻는다 */ for (const s of ['흑백으로 바꾸고 뭔가 있어 보이게 해줘', '제목 넣고 살짝 간지나게 해줘']) { assert.deepEqual(lost(s), [], s); assert.equal(parse(s, NAMES).at(-1)!.act, 'nice', s); }
  for (const s of ['춤추면서 화면 흔들어줘', '음악만 남기고 다 꺼줘', '안녕 클로드야 흑백으로 바꿔줘', '너무 어두워서 밝게 해줘', '고마워 이제 음악 줄여줘', '배경은 그대로 두고 사람만 밝게', '일단 제목 넣고 그다음에 음악 키워줘']) assert.deepEqual(lost(s), [], s);
});
test('[N21] 가진 파일을 놓을 자리: 맨 앞·여기·이 컷 뒤·몇 번째 컷·몇 초를 가려 듣고, 비슷한 다른 말은 건드리지 않는다', () => {
  for (const [s, a] of [['맨 앞에 사진 붙여줘', { at: 'start' }], ['여기에 영상 끼워줘', { at: 'here' }], ['두 번째 컷 뒤에 사진 넣어줘', { cut: 2 }]] as const) { const c = parse(s)[0]!; assert.equal(c.act, 'file.add', s); for (const [k, v] of Object.entries(a)) assert.equal(c.args[k], v, `${s} ${JSON.stringify(c.args)}`); } const t = parse('5초에 사진 넣어줘')[0]!; assert.equal(t.at, 5); assert.equal(t.args.at, 'here');
  for (const s of ['맨 앞에 제목 붙여줘', '여기에 하트 넣어줘', '5초에 번쩍', '두 번째 컷 뒤에 흑백 전환 넣어줘', '영상 앞부분 잘라줘', '사진처럼 멈춰줘', '사진 저장해줘', '영상 만들어줘']) { assert.equal(fileCmd(s), null, s); assert.notEqual(parse(s)[0]?.act, 'file.add', s); }
});
test('[N21] 어떤 글을 넣어도 쓰러지지 않고, 같은 말은 늘 같은 뜻이다', () => {
  let z = 99; const r = (n: number): number => { z = (z * 1103515245 + 12345) & 0x7fffffff; return z % n; }, bits = all.flatMap(x => x.s.split(/\s+/)), odd = ['', ' ', '...', '!!!', 'ㅋㅋㅋ', '“', '"제목', '😀🔥', '123456789012345678901234567890', '-1초', '0박', '<script>', '${x}', '\\', '가'.repeat(400), '해줘 '.repeat(80), 'null', 'NaN초로 줄여줘', '9999999번째 컷 지워줘']; const t0 = Date.now(); let n = 0;
  for (let i = 0; i < 1500; i++) { const s = i < odd.length ? odd[i]! : Array.from({ length: 1 + r(7) }, () => bits[r(bits.length)]!).join(' '), l: string[] = []; const a = parse(s, NAMES, l), b = parse(s, NAMES); assert.deepEqual(a, b, s); assert.ok(clauses(s).length < 200); for (const c of a) { assert.equal(typeof c.act, 'string'); assert.ok(typeof c.n === 'string' && c.n.length > 0 && !/undefined|NaN|\[object/.test(c.n), `${s} → ${c.n}`); for (const v of Object.values(c.args)) assert.ok(typeof v !== 'number' || Number.isFinite(v), `${s} → ${JSON.stringify(c.args)}`); } if (i % 10 === 0) for (const c of suggest(s, 4, NAMES)) assert.ok(!/undefined|NaN|\[object/.test(c.n), `${s} ⇢ ${c.n}`); n++; } assert.equal(n, 1500); assert.ok(Date.now() - t0 < 60000);
});
