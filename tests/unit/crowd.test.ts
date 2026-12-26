/** 여러 사람을 한꺼번에(N21·N34): 부르는 말을 여럿으로 읽기, 자료 이름에 여럿을 적기, 화소와 자리에서 그들만 고르기 */
import { test } from 'node:test'; import assert from 'node:assert/strict';
import { crowd } from '../../src/director/crowd.ts'; import { parse, suggest } from '../../src/director/say.ts'; import { type Who, whoName, whoOf } from '../../src/director/who.ts'; import { jo } from '../../src/core/josa.ts';
import { type Matte, type PoseTrack, bare, crewId, crewOn, mapAt, personOf, picked, toggled } from '../../src/render/bank.ts'; import { pack8 } from '../../src/render/rle.ts'; import { fromMiddle, leftToRight, nearToFar } from '../../src/dance/view.ts';
const N = ['지우', '하린', '민지'], Q = /["“][^"”]*["”]/, of = (s: string): Who[][] => { const c = crowd(s, N, Q); return c ? c.fakes.map(f => c.open<any>(`@${f}`)) : []; };
test('[N21] 여럿을 부르는 말을 한 무리로 묶는다', () => {
  for (const [s, w] of [['지우랑 하린만 컬러로', ['@지우', '@하린']], ['지우, 하린, 민지 지워줘', ['@지우', '@하린', '@민지']], ['나랑 지우만 남겨줘', ['me', '@지우']], ['1번이랑 3번 사람 흐리게', ['#1', '#3']], ['1, 3번 사람 지워줘', ['#1', '#3']], ['왼쪽 두 명만 컬러로', [1, 2]], ['오른쪽 세 명 지워줘', [-1, -2, -3]], ['양쪽 사람 어둡게', ['left', 'right']], ['앞 두 명만 밝게', ['front', 'front2']], ['가운데 세 명만 밝게', ['center', 'center2', 'center3']], ['왼쪽 사람이랑 센터만 컬러로', ['left', 'center']], ['첫 번째랑 세 번째 사람 지워줘', [1, 3]]] as [string, Who[]][]) assert.deepEqual(of(s), [w], s);
});
test('[N21] 사람이 아닌 것의 번호와 자리, 따옴표 안의 글은 묶지 않는다', () => {
  for (const s of ['1번이랑 3번 컷 지워줘', '첫 번째랑 세 번째 컷 흑백으로', '1, 3번 카메라 바꿔줘', '왼쪽이랑 오른쪽 여백 없애줘', '제목이랑 이름 넣어줘', '음악이랑 현장음 다 키워줘', '“지우랑 하린” 글자 넣어줘', '두 번째 컷이랑 네 번째 컷 합쳐줘', '지우만 컬러로', '왼쪽 사람 지워줘', '화면에 나와 지우가 보이게', '앞뒤로 움직여줘', '가운데로 모아줘']) assert.deepEqual(of(s), [], s);
});
test('[N21] 묶은 사람들은 명령마다 그대로 돌아오고, 가짜 이름은 남지 않는다', () => {
  for (const [s, acts, w] of [['지우랑 하린만 컬러로 하고 이름표 달아줘', ['people.color', 'people.name'], ['@지우', '@하린']], ['왼쪽 두 명 빼고 흐리게 해줘', ['people.blur'], [1, 2]], ['1번이랑 2번 얼굴 가려줘', ['people.mosaic'], ['#1', '#2']]] as [string, string[], Who[]][]) { const c = parse(s, N); assert.deepEqual(c.map(x => x.act), acts, s); for (const x of c) assert.deepEqual(x.args.who, w, `${s} ${x.act} ${JSON.stringify(x.args)}`); assert.ok(!JSON.stringify(c).includes('모둠'), s); }
  const lost: string[] = []; parse('지우랑 하린만 컬러로 하고 지우랑 하린 뭔가 있어 보이게 해줘', N, lost); assert.ok(lost.every(x => !x.includes('모둠')), lost.join('/')); for (const s of ['지우랑 하린 좀 어떻게 해줘', '양쪽 사람 이상해', '1번이랑 3번 사람 말이야']) assert.ok(!JSON.stringify(suggest(s, 4, N)).includes('모둠'), s);
});
test('[N21] 여럿을 부르는 이름은 토씨까지 자연스럽다', () => {
  for (const [w, s] of [[['@지우', '@하린'], '지우와 하린'], [['@하린', '@지우'], '하린과 지우'], [['@지우', '@하린', '@민지'], '지우, 하린과 민지'], [['left', 'right'], '양쪽 사람'], [[1, 2], '왼쪽 2명'], [[-1, -2, -3], '오른쪽 3명'], [[1, 3], '왼쪽에서 1번째와 3번째 사람'], [['front', 'front2'], '앞 2명'], [['center', 'center2', 'center3'], '가운데 3명'], [['#1', '#3'], '1번과 3번 사람'], [['me', '@지우'], '나와 지우'], [['@지우'], '지우']] as [Who[], string][]) assert.equal(whoName(w), s);
  assert.equal(jo('나', '이/가'), '내가'); assert.equal(jo('나', '을/를'), '나를'); assert.equal(jo('지우', '이/가'), '지우가');
});
test('[N21] 번호 뒤에 사람의 몸이나 “빼고”가 오면 사람의 번호다', () => {
  for (const [t, w] of [['2번얼굴가려줘', '#2'], ['3번빼고다지워줘', '#3'], ['1번뼈대보여줘', '#1'], ['4번만컬러로', '#4'], ['2번안보이게해줘', '#2']] as [string, Who][]) assert.equal(whoOf(t), w, t); for (const t of ['2번컷지워줘', '3번카메라로', '손뼉2번쳐', '2번발구르는소리']) assert.equal(whoOf(t), undefined, t);
});
test('[N34] 자료 이름에 여러 사람을 적고 다시 읽는다', () => {
  assert.equal(crewId('d12', [3, 1, 3]), 'd12#1,3'); assert.equal(crewId('d12#2', [-3, -1]), 'd12#-1,3'); assert.equal(crewId('d12#2', []), 'd12'); assert.equal(crewId('d12', [0]), 'd12');
  for (const [id, l] of [['d12', []], ['d12#3', [3]], ['d12#1,3', [1, 3]], ['d12#-1,3', [-1, -3]], ['d12#-2', [-2]]] as [string, number[]][]) { assert.deepEqual(crewOn(id), l, id); assert.equal(personOf(id), l[0] ?? 0); assert.equal(bare(id), 'd12'); assert.equal(crewId('d12', l), id); }
  const on = (id: string, p = 0) => [1, 2, 3, 4].filter(picked(id, p)); assert.deepEqual(on('d#1,3'), [1, 3]); assert.deepEqual(on('d#-1,3'), [2, 4]); assert.deepEqual(on('d'), [1, 2, 3, 4]); assert.deepEqual(on('d', 2), [2]); assert.deepEqual(on('d#1,3', 2), [1, 3]);
  /* 얼굴을 누를 때마다 넣고 뺀다. ‘그들만 빼고’에서는 거꾸로다 */ assert.deepEqual(toggled([], 2), [2]); assert.deepEqual(toggled([2], 4), [2, 4]); assert.deepEqual(toggled([2, 4], 2), [4]); assert.deepEqual(toggled([4], 4), []); assert.deepEqual(toggled([-1, -3], 3), [-1]); assert.deepEqual(toggled([-1], 2), [-1, -2]);
});
test('[N34] 사람 오려내기에서 고른 여럿만, 또는 그들만 빼고 남긴다', () => {
  const who = Uint8Array.from([0, 1, 1, 2, 2, 3, 3, 0]), a = Uint8Array.from([9, 255, 200, 255, 100, 255, 50, 0]), m = (pack: boolean): Matte => ({ kind: 'matte', n: 1, w: 8, h: 1, ch: 1, frames: [a], who: [pack ? pack8(who) : who] }), px = (d: Matte, w: number | number[]): number[] => [...mapAt(d, 0, w)!.px()];
  for (const d of [m(false), m(true)]) { assert.deepEqual(px(d, [1, 3]), [0, 255, 200, 0, 0, 255, 50, 0]); assert.deepEqual(px(d, [-1, -3]), [9, 0, 0, 255, 100, 0, 0, 0]); assert.deepEqual(px(d, 2), [0, 0, 0, 255, 100, 0, 0, 0]); assert.deepEqual(px(d, []), [...a]); assert.deepEqual(px(d, 0), [...a]); /* 고른 사람들과 나머지를 더하면 모두다 */ const x = px(d, [1, 3]), y = px(d, [-1, -3]); assert.deepEqual(x.map((v, i) => v + y[i]!), [...a]); }
});
test('[N21] 자리로 고르기: 왼쪽부터, 앞줄부터, 가운데부터', () => {
  const man = (id: number, x: number, foot: number, a = 0, b = 40): PoseTrack['people'][number] => { const j = new Float32Array((b - a + 1) * 132); for (let f = 0; f <= b - a; f++) for (let k = 0; k < 33; k++) { const o = f * 132 + k * 4; j[o] = x; /* 20장째에 모두 뛰어오른다 */ j[o + 1] = k >= 27 ? foot - (a + f >= 18 && a + f <= 22 ? 0.2 : 0) : foot - 0.4; j[o + 3] = 1; } return { id, a, b, j }; };
  const d = { kind: 'pose', n: 41, people: [man(1, 0.5, 0.95), man(2, 0.1, 0.7), man(3, 0.7, 0.9), man(4, 0.25, 0.8), man(5, 0.96, 0.75), man(6, 0.05, 0.99, 0, 10)] } as PoseTrack;
  assert.deepEqual(leftToRight(d, 20), [2, 4, 1, 3, 5]); assert.deepEqual(nearToFar(d, 20), [1, 3, 4, 5, 2]); assert.deepEqual(fromMiddle(d, 20), [1, 3, 4, 2, 5]); assert.deepEqual(leftToRight(d, 5), [6, 2, 4, 1, 3, 5]); assert.deepEqual(fromMiddle({ ...d, people: [] }, 5), []);
  assert.deepEqual(fromMiddle({ ...d, people: d.people.slice(0, 2) }, 20), [2, 1]);
});
