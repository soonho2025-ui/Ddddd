/** 하지 말라는 말과 막연한 바람(N21): "흔들지 마"를 흔들라는 말로 읽지 않는다. "멋있게 해 줘"에는 고를 수 있는 일을 보여 준다. 바뀐 것이 없으면 편집으로 치지 않는다 */
import { test } from 'node:test'; import assert from 'node:assert/strict';
import { asIs, eo, idOf, leave, nayOf, same } from '../../src/director/nay.ts'; import { ASKS, type Nice, nice } from '../../src/director/nice.ts'; import { parse } from '../../src/director/say.ts'; import { TECHS } from '../../src/tech/catalog.ts'; import { offBy } from '../../src/director/off.ts';
import { equal, newProject, newSeq, newTrack } from '../../src/core/model.ts';
test('[N21] 말의 줄기에 아·어를 붙인다', () => {
  for (const [a, b] of [['흔들', '흔들어'], ['자르', '잘라'], ['바꾸', '바꿔'], ['줄이', '줄여'], ['끄', '꺼'], ['하', '해'], ['넣', '넣어'], ['누르', '눌러'], ['따르', '따라'], ['보', '봐'], ['되', '돼'], ['쓰', '써'], ['잡', '잡아'], ['크게 하', '크게 해'], ['모으', '모아'], ['보내', '보내']] as const) assert.equal(eo(a), b, a);
});
test('[N21] 하지 말라는 말에서 무엇을 하지 말라는지 읽는다', () => {
  const yes = (s: string): string | undefined => { const z = nayOf(s); return z && 'yes' in z ? z.yes : undefined; }, so = (s: string): string | undefined => { const z = nayOf(s); return z && 'so' in z ? z.so : undefined; };
  for (const [s, w] of [['흔들지 마', '흔들어줘'], ['흔들지 말아 주세요', '흔들어줘'], ['화면 자르지 마세요', '화면 잘라줘'], ['느리게 하지 말아줘', '느리게 해줘'], ['그만 흔들어', '흔들어줘'], ['이제 그만 좀 흔들어 줘', '흔들어줘'], ['자막 안 넣어도 돼', '자막 넣어줘'], ['자르지 않아도 돼', '잘라줘'], ['컷 자를 필요 없어', '컷 잘라줘'], ['흔들 필요 없어요', '흔들어줘']]) assert.equal(yes(s!), w, s);
  for (const [s, w] of [['번쩍이지 않게 해줘', '번쩍이는 거 빼줘'], ['흔들리지 않게 해줘', '흔들림 없애줘'], ['얼굴 안 잘리게 해줘', '온몸이 잘리지 않게 해줘'], ['느려지지 않게', '느린 거 빼줘'], ['줌하는 거 싫어', '줌하는 거 빼줘'], ['모자이크는 별로야', '모자이크 빼줘']]) assert.equal(so(s!), w, s);
  assert.ok((nayOf('건드리지 마') as any).keep); assert.ok((nayOf('그렇게 하지 마') as any).any); assert.equal((nayOf('너무 흔들지 마') as any).less, '덜 흔들어줘'); assert.equal((nayOf('나만 가리지 마') as any).but, '나 빼고 다 얼굴 가려줘'); assert.match((nayOf('후렴에서만 흔들지 마') as any).but, /빼고 다/);
  /* 하지 말라는 꼴이지만 바라는 것이 따로 있는 말과, 하지 말라는 말이 아닌 것 */ for (const s of ['멈추지 마', '걱정하지 마', '흔들어줘', '자막 넣어줘', '너무 울려서 듣기 싫어', '마지막 컷 지워줘', '필요한 것만 남겨줘']) assert.equal(nayOf(s), null, s);
});
test('[N21] 하지 말라고 한 일은 어떤 말끝으로 해도 하지 않는다', () => {
  /* [줄기, 앞말]: 하라고 했을 때 하는 일을 하지 말라고 하면 그 일이 나와서는 안 된다 */
  const L = ['화면 흔들', '컷 자르', '느리게 하', '빠르게 하', '얼굴 가리', '흑백으로 바꾸', '배경 지우', '사람 지우', '제목 넣', '자막 넣', '박자마다 번쩍이게 하', '음악 바꾸', '음악 줄이', '화면 확대하', '어둡게 하', '밝게 하', '배경 흐리게 하', '카메라 바꾸', '분신 만들', '잔상 넣', '거꾸로 돌리', '세로로 바꾸', '글자 크게 하'], out: string[] = []; let n = 0;
  for (const p of L) { const does = parse(`${eo(p)}줘`).filter(c => c.act !== 'last'); assert.ok(does.length, `${p}: 하라는 말을 못 읽는다`); for (const end of ['지 마', '지 마세요', '지 말아 줘', '지 말아주세요', '지 마라', '지는 마', '지 않아도 돼', '지 말고 그냥 둬', '지 말자']) { const s = p + end; n++; for (const c of parse(s)) if (does.some(d => d.act === c.act && same(d, c))) out.push(`${s} → ${c.act} ${JSON.stringify(c.args)}`); } }
  assert.deepEqual(out, []); assert.equal(n, L.length * 9);
});
test('[N21] "말고"와 "대신"은 앞의 것이 아니라 뒤의 것을 한다', () => {
  for (const [s, act, not] of [['어둡게 말고 밝게 해줘', 'color.bright', 'color.bright'], ['지우지 말고 흐리게 해줘', 'thing.on', null], ['흔들지 말고 밝게 해줘', 'color.bright', 'fx.beat'], ['2박 말고 4박마다 잘라줘', 'cut.beat', 'cut.beat']] as const) { const l = parse(s); assert.equal(l[0]?.act, act, s); if (not) assert.ok(l[0]!.not?.some(z => z.act === not || /^fx/.test(z.act)), `${s}: 무엇을 빼야 하는지 적혀 있어야 한다`); }
  assert.equal(parse('어둡게 말고 밝게 해줘')[0]!.args.ev as number > 0, true); assert.equal(parse('2박 말고 4박마다 잘라줘')[0]!.args.every, 4);
  assert.equal(leave('노래는 건드리지 말고 영상만 느리게 해줘'), '노래는 그대로 두고 영상만 느리게 해줘'); assert.equal(leave('컷 자를 필요 없어'), '컷 자르지 마'); assert.equal(leave('자르지 말고 놔둬'), '자르지 마'); assert.equal(leave('컷 자주 바꾸지 말고 천천히'), '컷 자주 바꾸지 말고 천천히');
  for (const s of ['그냥 둬', '그대로 보여줘', '놔둬', '냅둬', '가만히 둬']) assert.ok(asIs(s), s); for (const s of ['밝게 해줘', '그냥 지워줘', '흐리게']) assert.ok(!asIs(s), s);
});
test('[N21] 하지 않기로 한 일이 넣는 것은 빼는 표에 있는 이름이다', () => {
  for (const [s, id] of [['화면 흔들어줘', 'shake'], ['얼굴 가려줘', 'mosaic'], ['느리게 해줘', 'slow'], ['빠르게 해줘', 'fast'], ['제목 넣어줘', 'title'], ['자막 넣어줘', 'cap'], ['박자마다 번쩍이게 해줘', 'flash'], ['배경 흐리게 해줘', 'bg'], ['잔상 넣어줘', 'trail']] as const) { const k = idOf(parse(s)[0]!); assert.ok(k && offBy(k), `${s}: ${k}`); if (id !== 'trail') assert.equal(k, id, s); }
});
test('[N21] 막연한 바람에는 고를 수 있는 일을 보여 준다', () => {
  for (const [s, way] of [['멋있게 해줘', 'cool'], ['예쁘게 해줘', 'pretty'], ['효과 넣어줘', 'fx'], ['퀄리티 높여줘', 'clean'], ['재밌게 해줘', 'fun'], ['분위기 있게 해줘', 'mood'], ['제목 예쁘게 해줘', 'text']] as const) { const l = parse(s); assert.equal(l.length, 1, s); assert.equal(l[0]!.act, 'nice', s); assert.equal(l[0]!.args.way, way, s); }
  for (const way of Object.keys(ASKS) as Nice[]) { const l = nice(way), n = l.map(c => c.n); assert.ok(l.length >= 4 && l.length <= 6, `${way}: ${l.length}가지`); assert.equal(new Set(n).size, n.length, way); assert.ok(n.every(t => /기$/.test(t)), `${way}: ${n}`); assert.ok(ASKS[way].endsWith('까요?')); /* 한 대목만 두고 한 말이면 작품을 통째로 다시 엮지 않는다 */ assert.ok(!nice(way, { part: true }).some(c => c.act === 'auto.direct'), way); }
  assert.ok(nice('dance', { who: '@지우' }).filter(c => /^(people\.spot|cam\.follow|fx\.hit)$/.test(c.act)).every(c => c.args.who === '@지우')); assert.ok(nice('text', { what: 'title' }).every(c => c.args.what === 'title'));
});
test('[N21] 이름의 낱말 하나만 같은 기법을 대신 하지 않는다', () => {
  for (const s of ['얼굴 예쁘게 해줘', '얼굴 좀 봐줘', '배경 예쁘게 해줘', '조명 멋있게 해줘', '안무 살려줘', '자막 이상해']) assert.ok(!parse(s).some(c => /^(people\.mosaic|mk:|color\.white|cut\.lyric|text\.lyrics)/.test(c.act)), `${s} → ${parse(s).map(c => c.act)}`);
  /* 이름을 다 말하면 그대로 한다 */ assert.equal(parse('글자 안 영상')[0]?.act ?? 'x', TECHS.find(t => t.name === '글자 안 영상')?.do ?? 'x');
});
test('[N21] 속까지 같으면 편집이 아니다', () => {
  const q = newSeq('시험', 1920, 1080), p = newProject('작품', { ...q, tracks: [newTrack('video', '영상', 'program', [])] });
  assert.ok(equal(p, structuredClone(p))); assert.ok(equal({ a: 1, b: undefined }, { a: 1 })); assert.ok(equal([1, { x: [2, 3] }], [1, { x: [2, 3] }])); assert.ok(equal(NaN, NaN));
  for (const [a, b] of [[{ a: 1 }, { a: 2 }], [{ a: 1 }, { a: 1, b: 0 }], [[1, 2], [1]], [[], {}], [null, {}], [{ a: { b: [1] } }, { a: { b: [1, 1] } }], ['1', 1]] as [unknown, unknown][]) { assert.ok(!equal(a, b), JSON.stringify([a, b])); assert.ok(!equal(b, a), JSON.stringify([b, a])); }
  const moved = structuredClone(p); moved.seqs[0]!.tracks[0]!.gain = 0.5; assert.ok(!equal(p, moved));
});
