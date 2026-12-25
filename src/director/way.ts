/** 결과를 보고 하는 말(N21): "너무 느려", "음악 덜 크게", "사람이 더 컸으면 좋겠어"가 무엇을 어느 쪽으로 옮기라는 뜻인지 읽는다.
 *  "너무 밝아"는 어둡게, "덜 느리게"는 빠르게 해 달라는 말이다. 낱말만 보고 밝기나 느리기를 걸면 거꾸로 한다. 모두 빈칸을 뺀 글에서 읽는다. */
import { jo, josa } from '../core/josa.ts'; import { OFFS, offBy } from './off.ts'; import type { Cmd } from './say.ts';
export type WayName = 'speed' | 'light' | 'blur' | 'size' | 'len' | 'often' | 'near' | 'loud' | 'warm' | 'many' | 'high' | 'thick' | 'power';
export interface Found { way: WayName; /** 바라는 쪽: 1은 늘리기, -1은 줄이기 */ dir: 1 | -1; /** 얼마나(1보다 크다) */ k: number; /** 무엇이: "음악", "이 컷", 없으면 빈 글 */ subj: string; /** 결과가 어떻다고만 한 말(너무 …해) */ plain?: true; /** 잡거나 찍는 일이라고 짚은 말("더 크게 잡아 줘") */ shot?: true }
/** 하다가 붙는 말의 꼴 */ const ha = (...l: string[]): string => l.map(x => `${x}(?:하|해|한|했|함)`).join('|');
interface Word { w: WayName; d: 1 | -1; /** "…하게" */ ad: string; /** "너무 …"의 뒤에 오는 줄기 */ is: string }
const WORDS: Word[] = [
  { w: 'speed', d: 1, ad: '빠르게|빨리|신속하게|스피디하게|속도감있게', is: '빨라|빠르|빠른|빨랐|급해|급한' }, { w: 'speed', d: -1, ad: '느리게|천천히|느긋하게|슬로우로|슬로로|슬로우모션으로', is: '느려|느리|느린|느렸' },
  { w: 'light', d: 1, ad: '밝게|환하게|화사하게', is: `밝|눈부|하얗|하얘|${ha('환', '화사')}` }, { w: 'light', d: -1, ad: '어둡게|침침하게|어둑하게|컴컴하게', is: `어두워|어두운|어두웠|어둡|${ha('침침', '컴컴', '깜깜', '어둑')}` },
  { w: 'blur', d: 1, ad: '흐리게|흐릿하게|뿌옇게|뿌얗게', is: `흐려|흐리|흐린|흐렸|뿌얘|뿌옇|뿌연|${ha('흐릿')}` }, { w: 'blur', d: -1, ad: '또렷하게|선명하게|또렷이', is: ha('또렷', '선명') },
  { w: 'len', d: 1, ad: '길게|오래|오랫동안|길어지게', is: '길어|길|긴|오래' }, { w: 'len', d: -1, ad: '짧게|짧아지게', is: '짧' },
  { w: 'often', d: 1, ad: '자주|빈번하게|촘촘하게|촘촘히', is: `잦아|잦은|잦|${ha('촘촘', '빈번')}` }, { w: 'often', d: -1, ad: '가끔씩만|가끔만|가끔|드문드문|드물게|뜸하게|띄엄띄엄', is: `드물|${ha('뜸')}|(?:잘)?안바뀌|(?:잘)?안바뀐` },
  { w: 'near', d: 1, ad: '가까이에서|가까이서|가까이|가깝게|바짝|타이트하게|당겨서', is: `가까워|가깝|가까운|가까웠|가까이|${ha('타이트')}` }, { w: 'near', d: -1, ad: '멀리에서|멀리서|멀리|멀게|멀찍이|넓게|널찍하게', is: '멀어|멀리|멀|먼|넓' },
  { w: 'loud', d: 1, ad: '시끄럽게|우렁차게|빵빵하게|웅장하게', is: `시끄러|시끄럽|${ha('요란')}` }, { w: 'loud', d: -1, ad: '조용하게|조용히|잔잔하게|나직하게', is: `(?:잘)?안들려|(?:잘)?안들리|(?:잘)?안들린|묻혀|묻히|묻힌|${ha('조용')}` },
  { w: 'warm', d: 1, ad: '따뜻하게|따듯하게|포근하게|누렇게|노랗게|붉게', is: `누래|누렇|누런|노래|노랗|노란|붉|${ha('따뜻', '따듯')}` }, { w: 'warm', d: -1, ad: '차갑게|시원하게|쿨하게|푸르게|파랗게', is: '차가워|차갑|차가운|차가웠|푸르|퍼래|파래|파랗|시퍼' },
  { w: 'many', d: 1, ad: '많이|많게|잔뜩|풍성하게|가득', is: '많' }, { w: 'many', d: -1, ad: '적게', is: '적|모자라' },
  { w: 'high', d: 1, ad: '높게|높이', is: '높' }, { w: 'high', d: -1, ad: '낮게', is: '낮' }, { w: 'thick', d: 1, ad: '굵게|두껍게|두툼하게', is: '굵|두꺼|두껍' }, { w: 'thick', d: -1, ad: '얇게|가늘게|가느다랗게', is: '얇|가늘|가느' },
  { w: 'power', d: 1, ad: '세게|쎄게|강하게|강렬하게|진하게|확실하게|뚜렷하게|티나게|과하게|심하게|화려하게|생생하게|쨍하게', is: `세|쎄|센|쎈|셌|튀어|튀는|튄|튀|부담스|정신없|거슬|쨍|${ha('강', '강렬', '진', '심', '과', '화려')}` },
  { w: 'power', d: -1, ad: '약하게|연하게|은은하게|살살|옅게|부드럽게|자연스럽게', is: `옅|티가안나|티안나|${ha('약', '연', '밋밋', '심심', '부족')}` },
  { w: 'size', d: 1, ad: '크게|큼직하게|커다랗게|큼지막하게|커지게', is: '커|큰|컸|크|큼직|커다' }, { w: 'size', d: -1, ad: '작게|조그맣게|쪼그맣게|작아지게', is: '작|조그|쪼그' }
];
const FEW = '조금만|조금|쪼금만|쪼금|쫌만|쫌|좀|살짝만|살짝|약간만|약간', BIG = '훨씬|많이|한참|한층|확|엄청|진짜|아예|완전|최대한|아주', Q = `(?:${FEW}|${BIG})*`, TOO = '너무나|너무|넘|지나치게|유독|쓸데없이';
/** "…하게" 뒤에 붙어 뜻을 바꾸지 않는 말 */ const TAIL = '(?:만|좀|도|해|하|보여|보이|나오|나타나|들리|들어|되|만들|바꿔|바꾸|바뀌|잡|찍|틀|조절|조정|맞춰|움직이|뿌려|번쩍이|흔들리|유지|남겨|남|있|했|였|으면|면|게|도록|줘|주|줄래|세요|라|봐|볼래|자|요|좋겠|어|아|다|네|싶|될까|수|을|를|는|데|래|지|서|나|와|가|시|켜|고|려)*';
/** "너무 …" 뒤: 어떻다는 말끝과 "좀 고쳐 줘"만 */ const REST = '(?:아|어|여|워|은|는|ㄴ|네|다|지|음|데|요|죠|습니다|ㅂ니다|것같|거같|것같은|거같은|것|거|같|듯|느낌|편|긴|이|야|에|예|해|한|하|니|보|나|와|왔|찍|혔|혀|힌|잡|들|려|리|려서|느|껴|져|돼|됐|되|있|떠|남|서|안|잘|게|만|도|건|인|때문|못)*(?:(?:좀|조금|살짝)?(?:고쳐|조절해|조정해|바꿔|맞춰|어떻게(?:좀)?(?:해)?)(?:줘|주세요|봐)?)?';
/** 어떻게 나왔다는 말 */ const SEEN = '나와|나오|나왔|나온|보여|보이|보인|보였|찍혀|찍혔|찍힌|잡혀|잡혔|잡힌|들려|들리|들린|들렸|느껴|돼|됐|되|바뀌|바껴|바뀐|번쩍|흔들|사라|지나|없어|넘어|떠|남아|멈춰|반복|나타|돌아';
const WISH = '(?:았|었|였|했|ㅆ)?(?:으)?면(?:좋|해|싶|하|한|돼|되|어때)[가-힣]*';
interface Pat { x: Word; cmp: RegExp; post: RegExp; wish: RegExp; seen: RegExp; is: RegExp }
const PATS: Pat[] = WORDS.map(x => ({ x, cmp: new RegExp(`^(.*?)(${Q})(더|덜)(${Q})(?:${x.ad})(?:${TAIL})$`), post: new RegExp(`^(.*?)(?:${x.ad})(${Q})(더|덜)(${Q})(?:${TAIL})$`), wish: new RegExp(`^(.*?)(${Q})(더|덜)?(${Q})(?:${x.is}|(?:${x.ad})(?:${SEEN}))${WISH}$`), seen: new RegExp(`^(.*?)((?:${TOO}|${FEW}|${BIG})*)(?:${x.ad})(${SEEN})(?:${REST})$`), is: new RegExp(`^(.*?)((?:${TOO}|${FEW}|${BIG})*)(?:${x.is})(?:${REST})$`) }));
/** "좀"은 부드럽게 말하는 것일 뿐 적게라는 뜻이 아니다 */ const amount = (t: string): number => (/조금|쪼금|쫌|살짝|약간/.test(t) ? 1.3 : new RegExp(BIG.replace('|많이', '')).test(t) || /많이/.test(t) ? 2.2 : 1.6);
/** 칭찬은 덜어 낸다: "딱 좋은데 조금만 더 크게" */ export const unpraise = (s: string): string => s.replace(/^.*?(좋은데|좋긴\s?한데|좋지만|괜찮은데|맘에\s?드는데|마음에\s?드는데|맞는데)[,\s]+(?=\S)/, '');
const bare = (s: string): string => s.toLowerCase().replace(/[“”"'‘’][^“”"'‘’]*[“”"'‘’]/g, '').replace(/[\s.!?~…,ㅠㅜㅋㅎ]+/g, '');
/** 무엇이 어느 쪽으로 가야 하는지. 바라는 일을 따로 말했거나("너무 길어 1분으로 줄여 줘") 어느 쪽도 짚지 않은 말이면 null */
export function wayOf(s: string): Found | null {
  const t = bare(unpraise(s)); if (!t || t.length > 40) return null; const lessen = new RegExp(`^(.*?)(${Q})덜(?:하게|해|하)(?:${TAIL})$`).exec(t); if (lessen) return { way: 'power', dir: -1, k: amount(lessen[2]!), subj: lessen[1]! }; const want = new RegExp(`^(.*?)(${Q})(?:(줄이|줄였으|낮추|낮췄으|내리|내렸으)|키우|키웠으|높이|높였으|올리|올렸으|늘리|늘렸으)면(?:좋|해|싶|하|한|돼|되|어때)[가-힣]*$`).exec(t); if (want) return { way: 'power', dir: want[3] ? -1 : 1, k: amount(want[2]!), subj: want[1]! }; const shot = /(잡|찍|당겨)(아|혀|혔|히|힌|었|으|게|줘|서)/.test(t); let best: (Found & { n: number }) | null = null; const put = (f: Found, n: number): void => { if (!best || f.subj.length < best.subj.length || (f.subj.length === best.subj.length && n > best.n)) best = { ...f, n }; };
  for (const { x, cmp, post, wish, seen, is } of PATS) {
    let m = cmp.exec(t) ?? (/(더|덜)/.test(t) ? post.exec(t) : null); if (m) { const less = m[3] === '덜', q = `${m[2] ?? ''}${m[4] ?? ''}`; put({ way: x.w, dir: (less ? -x.d : x.d) as 1 | -1, k: less && !q ? 1.45 : amount(q), subj: m[1]! }, 3); continue; }
    m = wish.exec(t); if (m) { put({ way: x.w, dir: (m[3] === '덜' ? -x.d : x.d) as 1 | -1, k: amount(`${m[2] ?? ''}${m[4] ?? ''}`), subj: m[1]! }, 2); continue; }
    if (/(해|하|혀|려|겨|와|꿔|춰|줄|넣|빼|워|켜|여|둬|게|쳐|아|어)(줘|주세요|줄래)/.test(t) && !/(고쳐|조절해|조정해|맞춰|바꿔|어떻게(좀)?(해)?)(줘|주세요)$/.test(t)) continue;
    if (/게(만|좀)?$/.test(t)) continue; m = seen.exec(t); if (m) { const v = m[3]!; let { w, d } = x; /* "너무 빨리 사라져"는 짧다는, "너무 빨리 바뀌어"는 잦다는 말이다 */ if (w === 'speed' && /사라|지나|없어|넘어/.test(v)) { w = 'len'; d = -d as 1 | -1; } else if (w === 'speed' && /바뀌|바껴|바뀐/.test(v)) w = 'often'; put({ way: w, dir: -d as 1 | -1, k: /조금|약간|살짝/.test(m[2] ?? '') ? 1.3 : 1.6, subj: m[1]!, plain: true }, 1); continue; }
    m = is.exec(t); if (m && (m[2] || (m[1] && /(은|는|이|가|도)$/.test(m[1])) || /^(?:잘)?안들/.test(t.slice(m[1]!.length)))) put({ way: x.w, dir: -x.d as 1 | -1, k: /조금|약간|살짝/.test(m[2] ?? '') && !new RegExp(TOO).test(m[2] ?? '') ? 1.3 : 1.6, subj: m[1]!, plain: true }, 0);
  }
  if (!best) return null; const { n: _n, ...f } = best as Found & { n: number }; return { ...f, subj: f.subj.replace(new RegExp(`(?:${TOO}|${FEW}|${BIG})+$`), ''), ...(shot ? { shot: true as const } : {}) };
}
// ── 무엇을 ──
const STEP: Record<'few' | 'mid' | 'big', number> = { few: 0, mid: 1, big: 2 }, size = (k: number): 'few' | 'mid' | 'big' => (k < 1.4 ? 'few' : k > 2 ? 'big' : 'mid'), by = (f: Found, up: readonly number[], down: readonly number[]): number => (f.dir > 0 ? up : down)[STEP[size(f.k)]]!;
const word = (f: Found, a: string, b: string): string => (f.dir > 0 ? a : b);
/** 이름표에 없는 부르는 말 */ const ALSO: [RegExp, string][] = [[/(정지화면|정지된?(장면|부분)|멈춘(장면|부분|화면)|멈춤|프리즈)$/, 'freeze'], [/(슬로우?(모션)?(구간|부분|장면)?|느린(부분|구간|장면))$/, 'slow'], [/(줌(인|아웃)?|확대|클로즈업|카메라(워크|움직임))$/, 'cam'], [/(박수|함성)(소리)?$/, 'clap'], [/(발|발자국)소리$/, 'steps_snd'], [/번쩍(임|이는(거|것))$/, 'flash']];
const NAMES: Record<string, string> = { freeze: '멈춘 장면', slow: '느린 구간' }; /** 고칠 수 있는 것의 이름 */ export const thingName = (id: string): string => NAMES[id] ?? offBy(id)?.n ?? '그것';
const TEXTS = /^(cap|title|text|name|count)$/, HEARD = /^(clap|sfx|steps_snd)$/, TIMED = /^(flash|shake|punch|bounce|wavefx|party)$/, trim = (s: string): string => s.replace(/(소리가|효과가)$/, m => m.slice(0, -1)).replace(/(이|가|은|는|을|를|도|만|의|에서|으로|로)$/, '');
/** 말끝에 놓인 이름. 가장 길게 맞는 것 */ export function thingOf(subj: string): string | null { const t = trim(subj); if (!t) return null; const a = ALSO.find(([r]) => r.test(t)); if (a) return a[1]; let best: { id: string; n: number } | null = null; for (const o of OFFS) { const m = new RegExp(`(?:${o.w})$`, 'i').exec(t); if (m && m[0].length > (best?.n ?? 0)) best = { id: o.id, n: m[0].length }; } return best && !/^(grade|fx|mark|mask|key|gone|ax|light)$/.test(best.id) ? best.id : null; }
type Kind = 'music' | 'voice' | 'cam' | 'sound' | 'low' | 'treble' | 'key' | 'face' | 'bg' | 'man' | 'color' | 'contrast' | 'bright' | 'cut1' | 'cuts' | 'pic';
const KINDS: [RegExp, Kind][] = [
  [/(노래|음악|곡)?(의)?(키|음정|음높이|피치)$/, 'key'], [/(저음|베이스|둥둥거리는소리)$/, 'low'], [/고음$/, 'treble'], [/(음악|노래|곡|브금|bgm|엠알|\bmr|반주)(의)?(소리|볼륨|음량|크기|빠르기|속도|템포)?$/, 'music'], [/(목소리|말소리|보컬|보이스|나레이션|내레이션)(볼륨|음량|크기)?$/, 'voice'], [/(현장(소리|음)|카메라소리|원본소리|촬영(된)?소리|주변소리|영상소리|녹음(된)?소리)(볼륨|음량|크기)?$/, 'cam'], [/(소리|볼륨|음량|사운드|오디오)(크기)?$/, 'sound'],
  [/(얼굴|표정)$/, 'face'], [/(배경|뒤쪽|뒷배경)$/, 'bg'], [/(이|지금|요|방금)(컷|장면|클립|샷)$/, 'cut1'], [/(컷|컷들|컷전환|화면전환|장면전환|카메라전환|앵글|카메라|컷편집)$/, 'cuts'], [/(대비|명암|콘트라스트)$/, 'contrast'], [/(밝기|노출)$/, 'bright'], [/(색|색감|색상|색깔|채도|컬러|톤|색온도)$/, 'color'], [/(사람|댄서|멤버|몸|인물|인원|주인공|센터|사람들|춤추는사람|모습|나|내가|저|제)$/, 'man'],
  [/(화면|영상|장면|전체|동영상|비디오|춤|동작|움직임|안무|분위기|느낌|이부분|여기|구간|부분|대목|처음|끝|후렴|코러스|벌스|브레이크|인트로|아웃트로|속도|빠르기)$/, 'pic']
];
const kindOf = (subj: string): Kind | null => { const t = trim(subj); return KINDS.find(([r]) => r.test(t))?.[1] ?? null; };
/** 화면이나 소리의 갈래마다, 그쪽으로 옮기는 동작 */
function direct(kind: Kind, f: Found): Cmd | null {
  const w = f.way, loud = /^(size|loud|power|many)$/.test(w), gain = (to: string | undefined, what: string): Cmd => ({ act: 'sound.gain', args: { db: by(f, [3, 5, 8], [-3, -6, -10]), ...(to ? { to } : {}) }, n: `${jo(what, '을/를')} ${word(f, '키웁니다', '줄입니다')}` });
  switch (kind) {
    case 'music': return loud ? gain('music', '음악 소리') : w === 'speed' ? { act: 'song.tempo', args: { v: by(f, [1.05, 1.1, 1.2], [0.95, 0.9, 0.82]) }, n: `음악과 춤을 함께 ${word(f, '빠르게', '느리게')} 합니다` } : w === 'len' ? { act: 'song.fit', args: {}, n: '음악 길이를 화면에 맞춥니다' } : w === 'high' ? { act: 'sound.pitch', args: { semi: by(f, [1, 2, 4], [-1, -2, -4]), to: 'music' }, n: `음악의 음을 ${word(f, '높입니다', '낮춥니다')}` } : null;
    case 'voice': return loud ? gain('voice', '목소리') : null; case 'cam': return loud ? gain('cam', '현장 소리') : null; case 'sound': return loud ? gain(undefined, '소리') : null;
    case 'low': return loud || w === 'thick' ? { act: 'sound.tone', args: { low: by(f, [3, 5, 8], [-3, -5, -8]) }, n: `저음을 ${word(f, '키웁니다', '줄입니다')}` } : null; case 'treble': return loud ? { act: 'sound.tone', args: { high: by(f, [2, 4, 7], [-2, -4, -7]) }, n: `고음을 ${word(f, '키웁니다', '줄입니다')}` } : null;
    case 'key': return w === 'high' ? { act: 'sound.pitch', args: { semi: by(f, [1, 2, 4], [-1, -2, -4]), to: 'music' }, n: `음악의 음을 ${word(f, '높입니다', '낮춥니다')}` } : null;
    case 'face': return w === 'light' ? { act: 'people.light', args: { part: 'face', ev: by(f, [0.3, 0.6, 1], [-0.3, -0.5, -0.9]) }, n: `얼굴만 ${word(f, '밝게', '어둡게')} 합니다` } : /^(size|near)$/.test(w) ? (f.dir > 0 ? { act: 'cam.follow', args: { kind: 'face' }, n: '얼굴을 크게 따라갑니다' } : { act: 'cam.follow', args: { near: -1 }, n: '한 걸음 물러나 잡습니다' }) : null;
    case 'man': return w === 'light' ? { act: 'people.light', args: { ev: by(f, [0.25, 0.5, 0.9], [-0.25, -0.5, -0.9]) }, n: `춤추는 사람만 ${word(f, '밝게', '어둡게')} 합니다` } : /^(size|near)$/.test(w) ? near(f) : w === 'speed' ? direct('pic', f) : null;
    case 'bg': return w === 'light' ? (f.dir > 0 ? { act: 'people.bg', args: { kind: 'lift', ev: by(f, [0.4, 0.8, 1.4], [0, 0, 0]) }, n: '배경을 밝게 합니다' } : { act: 'people.bg', args: { kind: 'dim', ev: by(f, [0, 0, 0], [-1, -2, -3]) }, n: '배경을 어둡게 합니다' }) : w === 'blur' ? (f.dir > 0 ? { ...thing('bg', f)!, or: { act: 'people.bg', args: { kind: 'blur' }, n: '배경을 흐립니다' } } : thing('bg', f)) : null;
    case 'color': return w === 'power' || w === 'blur' ? { act: 'color.sat', args: { s: by(w === 'blur' ? { ...f, dir: -f.dir as 1 | -1 } : f, [1.15, 1.25, 1.4], [0.85, 0.75, 0.6]), all: true }, n: `색을 ${word(w === 'blur' ? { ...f, dir: -f.dir as 1 | -1 } : f, '진하게', '옅게')} 합니다` } : w === 'light' || w === 'warm' ? direct('pic', f) : null;
    case 'contrast': return /^(size|power|high|light)$/.test(w) ? { act: 'color.contrast', args: { k: by(f, [1.08, 1.15, 1.3], [0.93, 0.87, 0.77]), all: true }, n: `명암 차이를 ${word(f, '키웁니다', '줄입니다')}` } : null;
    case 'bright': return /^(size|power|high|light)$/.test(w) ? direct('pic', { ...f, way: 'light' }) : null;
    case 'cut1': return w === 'len' ? { act: 'cut.len', args: { k: by(f, [1.25, 1.5, 2], [0.8, 0.67, 0.5]) }, n: `이 컷을 ${word(f, '길게', '짧게')} 합니다` } : direct('pic', f);
    case 'cuts': { const up = w === 'len' ? -f.dir : /^(often|speed|many)$/.test(w) ? f.dir : 0; return up ? { act: 'auto.direct', args: { mood: up > 0 ? 'fast' : 'calm' }, n: up > 0 ? '컷을 더 자주 바꾸도록 다시 엮습니다' : '컷을 덜 바꾸도록 다시 엮습니다' } : null; }
    case 'pic': switch (w) {
      case 'light': return { act: 'color.bright', args: { ev: by(f, [0.25, 0.45, 0.8], [-0.25, -0.45, -0.8]), all: true }, n: word(f, '밝게 합니다', '어둡게 합니다') };
      case 'speed': return { act: 'speed.set', args: { v: by(f, [1.2, 1.4, 1.8], [0.85, 0.7, 0.5]), rel: true }, n: word(f, '더 빠르게 합니다', '더 느리게 합니다') };
      case 'warm': return { act: 'color.temp', args: { v: by(f, [0.15, 0.25, 0.4], [-0.15, -0.25, -0.4]), all: true }, n: word(f, '따뜻한 색으로 바꿉니다', '차가운 색으로 바꿉니다') };
      case 'len': return f.dir < 0 ? { act: 'auto.highlight', args: { part: by(f, [0, 0, 0], [0.8, 0.6, 0.4]) }, n: '좋은 부분만 남겨 짧게 만듭니다' } : null;
      case 'near': case 'size': return near(f); case 'loud': return gain(undefined, '소리'); case 'often': return direct('cuts', f); case 'blur': return f.plain && f.dir < 0 ? { act: 'fx:deblur', args: {}, n: '흐려진 화면을 되살립니다' } : f.dir < 0 ? { act: 'fx:sharpen', args: { k: by(f, [0, 0, 0], [0.5, 0.8, 1.4]) }, n: '또렷하게 합니다' } : { act: 'fx:gaussian', args: { r: by(f, [6, 12, 24], [0, 0, 0]) }, n: '화면을 흐립니다' }; default: return null;
    }
  }
}
const near = (f: Found): Cmd => ({ act: 'cam.follow', args: { near: f.dir }, n: f.dir > 0 ? '사람을 더 크게 잡습니다' : '한 걸음 물러나 넓게 잡습니다' });
const LESS: Record<number, number> = { 1.3: 0.75, 1.45: 0.65, 1.6: 0.6, 2.2: 0.35 };
/** 이름을 부른 것을 고친다 */
function thing(id: string, f: Found): Cmd | null {
  const n = thingName(id), turn = (way: WayName, dir: number, say: string): Cmd => ({ act: 'last', args: { how: 'turn', what: id, way, dir, k: f.k }, n: `${jo(n, '을/를')} ${say} 합니다` }), how = (): Cmd => ({ act: 'last', args: { how: f.dir > 0 ? 'more' : 'less', k: f.dir > 0 ? f.k : LESS[f.k] ?? 0.6, what: id }, n: `${jo(n, '을/를')} ${f.dir > 0 ? '더 세게' : '약하게'} 합니다` }), w = f.way;
  if (TEXTS.test(id)) return w === 'size' ? { act: 'text.tune', args: { what: id, size: by(f, [1.15, 1.3, 1.6], [0.87, 0.75, 0.55]) }, n: `${jo(n, '을/를')} ${word(f, '더 크게', '더 작게')} 합니다` } : w === 'len' ? turn('len', f.dir, word(f, '더 오래 보이게', '더 짧게 보이게')) : null;
  if (id === 'tr') return w === 'len' || w === 'speed' ? { ...turn('len', w === 'speed' ? -f.dir : f.dir, word(w === 'speed' ? { ...f, dir: -f.dir as 1 | -1 } : f, '길게', '짧게')), or: direct('cuts', f) ?? undefined } : null; if (id === 'freeze') return w === 'len' ? turn('len', f.dir, word(f, '더 오래', '더 짧게')) : null; if (id === 'slow') return w === 'len' ? turn('len', f.dir, word(f, '더 길게', '더 짧게')) : w === 'speed' ? turn('speed', f.dir, word(f, '덜 느리게', '더 느리게')) : null;
  if (id === 'twin' && w === 'many') return turn('many', f.dir, word(f, '더 많이', '더 적게')); if (TIMED.test(id) && (w === 'often' || (w === 'speed' && id !== 'party'))) return turn('often', f.dir, word(f, '더 자주', '덜 자주')); if (id === 'trail' && w === 'len') return turn('len', f.dir, word(f, '더 길게', '더 짧게')); if (id === 'cam' && w === 'speed') return turn('speed', f.dir, word(f, '더 빠르게', '더 천천히'));
  if (HEARD.test(id)) return /^(size|loud|power|many)$/.test(w) ? { ...how(), n: `${jo(n, '을/를')} ${word(f, '크게', '작게')} 합니다` } : null; if (w === 'len') return id === 'echo' ? how() : /^(arrow|shape|draw|write|bar|wave)$/.test(id) ? turn('len', f.dir, word(f, '더 오래 보이게', '더 짧게 보이게')) : null; const or: Cmd | undefined = f.dir > 0 ? undefined : id === 'reverb' ? { act: 'sound.clean', args: { dry: 0.7 }, n: '울림을 줄입니다' } : id === 'shake' ? { act: 'fix.steady', args: {}, n: '흔들린 화면을 바로잡습니다' } : undefined; return /^(power|size|light|blur|many|thick)$/.test(w) ? { ...how(), ...(or ? { or } : {}) } : null;
}
/** 움직임으로 부른 것: "덜 번쩍이게", "너무 번쩍거려" */ const DOING: [string, string][] = [['번쩍(?:이|거리|여|거려|인|거린|임)', 'flash'], ['흔들(?:리|려|린|거리|거려|흔들)', 'shake'], ['들썩(?:이|거리|여|거려)', 'bounce'], ['튀(?:게|어|는)', 'punch']];
function doing(t: string): Cmd | null {
  for (const [v, id] of DOING) { let m = new RegExp(`(${Q})(더|덜)(${Q})${v}`).exec(t); if (m) { const more = m[2] === '더', k = amount(`${m[1]}${m[3]}`); return { act: 'last', args: { how: more ? 'more' : 'less', k: more ? k : LESS[k] ?? 0.6, what: id }, n: `${jo(thingName(id), '을/를')} ${more ? '더 세게' : '약하게'} 합니다`, ...(id === 'shake' && !more ? { or: { act: 'fix.steady', args: {}, n: '흔들린 화면을 바로잡습니다' } } : {}) }; }
    m = new RegExp(`(?:${TOO})(?:자주|많이|심하게|계속)?${v}(?:${REST})$`).exec(t); if (m && id !== 'shake') return { act: 'last', args: { how: 'less', k: 0.6, what: id }, n: `${jo(thingName(id), '을/를')} 약하게 합니다` }; }
  return null;
}
/** 아무것도 짚지 않은 말("더 크게")은 방금 한 일에 대한 것이다. 방금 한 일에 그런 성질이 없으면 or를 한다 */ const ALONE: Record<WayName, readonly [string, string]> = { speed: ['더 빠르게', '더 느리게'], light: ['더 밝게', '더 어둡게'], blur: ['더 흐리게', '더 또렷하게'], size: ['더 크게', '더 작게'], len: ['더 길게', '더 짧게'], often: ['더 자주', '덜 자주'], near: ['더 가까이', '더 멀리'], loud: ['더 크게 들리게', '더 조용하게'], warm: ['더 따뜻하게', '더 차갑게'], many: ['더 많이', '더 적게'], high: ['더 높게', '더 낮게'], thick: ['더 굵게', '더 얇게'], power: ['더 세게', '더 약하게'] };
export const wayName = (way: WayName, dir: number): string => ALONE[way][dir > 0 ? 0 : 1];
const standalone = (f: Found): Cmd | undefined => (f.shot && f.way === 'size' ? near(f) : /* "너무 누렇게 나왔어"는 색을 재서 바로잡을 일이다 */ f.plain && f.way === 'warm' ? { act: 'color.auto', args: { all: true }, n: '색과 밝기를 자동으로 맞춥니다' } : f.way === 'len' ? direct('cut1', f) : f.way === 'often' ? direct('cuts', f) : /^(speed|light|blur|near|loud|warm)$/.test(f.way) ? direct('pic', f) : null) ?? undefined;
/** 다른 뜻일 때 한 번에 고를 수 있는 것들 */ export function others(way: WayName, dir: 1 | -1, k: number): Cmd[] { const f: Found = { way, dir, k, subj: '' }, l: (Cmd | null)[] = way === 'size' ? [thing('text', f), near(f), direct('sound', f)] : way === 'len' ? [direct('cut1', f), thing('text', f), direct('cuts', f)] : way === 'speed' ? [direct('pic', f), direct('music', f), direct('cuts', f)] : way === 'light' ? [direct('pic', f), direct('man', f), direct('bg', f)] : way === 'blur' ? [direct('bg', f), direct('pic', f)] : way === 'often' ? [direct('cuts', f), thing('flash', f)] : way === 'near' ? [near(f)] : way === 'loud' ? [direct('music', f), direct('cam', f), direct('voice', f)] : way === 'warm' ? [direct('pic', f)] : []; return l.filter((c): c is Cmd => !!c); }
/** 말한 것을 명령으로. here는 "여기", "이 컷"처럼 자리를 함께 짚었을 때. 모르는 것을 말했으면 null */
export function wayCmd(s: string, o: { placed?: boolean; who?: boolean } = {}): Cmd | null {
  const t = bare(unpraise(s)), z = doing(t); if (z) return z; const f = wayOf(s); if (!f) return null; const subj = trim(f.subj.replace(/^(그런데|근데|그리고|아니|음|어|아|와|그|저기)+/, '')), pro = /^(방금|아까|지금|이번)?(한|넣은|건|만든|시킨)?(그|이|저)?(거|것|게|건|걸|효과|일)?(은|는|이|가)?$/.test(subj), id = /색감$/.test(subj) ? null : thingOf(f.subj), kind = id ? null : kindOf(f.subj); if (f.shot && f.way === 'size' && (!subj || pro)) return near(f);
  /* 번쩍임이나 자막처럼 이름이 있는 것이 먼저다. "컷 전환"은 전환 효과가 아니라 컷이 바뀌는 일이다 */ if (id && !(id === 'tr' && /컷전환|카메라전환|앵글전환/.test(f.subj))) return thing(id, f); if (id) return direct('cuts', f); if (kind) return direct(kind, f);
  if (o.who && /^(size|near|light)$/.test(f.way)) return direct('man', f); if (!subj || pro || o.placed) { if (f.way === 'power' || f.way === 'thick') return subj || o.placed ? null : { act: 'last', args: { how: f.dir > 0 ? 'more' : 'less', k: f.dir > 0 ? f.k : LESS[f.k] ?? 0.6 }, n: f.dir > 0 ? '방금 한 것을 더 세게 합니다' : '방금 한 것을 약하게 합니다' }; if (o.placed && !pro) return standalone(f) ?? null; const or = standalone(f); return { act: 'last', args: { how: 'turn', way: f.way, dir: f.dir, k: f.k }, n: `방금 한 것을 ${wayName(f.way, f.dir)} 합니다`, ...(or ? { or } : {}) }; } return null;
}
void josa;
