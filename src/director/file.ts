/** 가진 파일을 어디에 넣으라는 말(N21): "맨 앞에 인트로 영상 붙여 줘", "여기에 사진 한 장 끼워 넣어 줘", "이 컷 뒤에 다른 영상 이어 줘". */
import type { Cmd } from './say.ts'; import { KN, numOf } from './num.ts';
const TO = '(?:에|에다|에다가|으로|로)';
/** 넣을 자리 */ const PLACES: [RegExp, string, string][] = [
  [new RegExp(`^(?:이|지금|요)?\\s?(?:컷|클립|장면)(?:의)?\\s?(?:바로)?\\s?(?:뒤|다음)${TO}?\\s*`), 'next', '이 컷 뒤에'], [new RegExp(`^(?:이|지금|요)\\s?(?:컷|클립|장면)(?:의)?\\s?(?:바로)?\\s?앞${TO}?\\s*`), 'prev', '이 컷 앞에'],
  [new RegExp(`^(?:전체\\s?)?(?:(?:영상|작품|춤|동영상)(?:의)?\\s?)?(?:맨|제일|가장)?\\s?(?:앞|처음|시작|첫머리|첫\\s?부분)(?:\\s?부분|쪽)?${TO}\\s*`), 'start', '맨 앞에'], [new RegExp(`^(?:전체\\s?)?(?:(?:영상|작품|춤|동영상)(?:의)?\\s?)?(?:맨|제일|가장)?\\s?(?:뒤|끝|마지막)(?:\\s?부분|쪽)?${TO}\\s*`), 'end', '맨 뒤에'],
  [new RegExp(`^(?:(?:영상|작품|춤)(?:의)?\\s?)?(?:중간|가운데|한가운데)(?:쯤)?${TO}\\s*`), 'mid', '가운데에'], [new RegExp(`^(?:지금\\s?)?(?:여기|요기|이\\s?자리|이\\s?쪽|이\\s?부분|이쯤|재생\\s?위치|지금)(?:서|다|다가|에|에다|에다가)?\\s*`), 'here', '재생 위치에'],
];
const ONE = '(?:을|를|도|좀|더|하나|한개|한장|한편|두개|두장|세장|몇개|몇장|여러개|여러장|이어서|이어|로|으로)*', PUT = '(?:끼워(?:넣어|줘|$)|끼우|끼어넣|넣(?!고)|붙여|붙이|이어붙|추가|삽입|불러|가져|골라|올려|나오게|보여주고시작)';
const FILE = new RegExp(`^((?:(?!\\S*(?:에|에서|부터|까지|에다|에다가|마다|만|은|는|으로)\\s)\\S{1,7}\\s){0,3}?\\S{0,6}?)(영상|동영상|비디오|촬영본|사진|이미지|짤)(?:\\s?파일)?(?=\\s|을|를|도|하|한|두|세|몇|여|좀|더)\\s*(.*)$`), VERB = new RegExp(`^${ONE}${PUT}`);
/** 파일이 아니라 화면을 다루는 말이다 */ const NOT = /배경|위에|겹|반복|복사|복제|느린|느리|빠른|빠르|박자|화면|흑백|배속|거꾸로|효과|자막|제목|글자|글씨|이름|썸네일|표지|커버|나누|나눠|옆|구석|모서리|만들|찍은\s?것처럼|처럼|같은|같이|슬로|춤추는|지금|현재|이\s|그\s|저장|캡처|캡쳐|스틸|멈춘|정지|음악|노래|소리|안에|틀|액자|테두리/;
/** "두 번째 컷 뒤에", "마지막 컷 앞에" */ const NTH = new RegExp(`^(?:(${KN})\\s?번\\s?째?|(첫(?:\\s?번째)?)|(마지막|맨\\s?끝))\\s?(?:컷|클립|장면)(?:의)?\\s?(?:바로)?\\s?(앞|뒤|다음)${TO}?\\s+`), /** "5초에", "1분 20초쯤에" */ WHEN = new RegExp(`^(?:(${KN})\\s?분\\s?)?(${KN})\\s?초(?:\\s?(?:쯤|지점|자리|대))?(?:에|에다|에다가)\\s+`);
export function fileCmd(s: string): Cmd | null {
  const x = s.trim(); if (x.length > 50) return null; const nth = NTH.exec(x), when = nth ? null : WHEN.exec(x);
  if (nth || when) { const z = fileCmd(x.slice((nth ?? when)![0].length)); if (!z || z.args.at) return null; const what = z.args.kind === 'video' ? '영상을' : '사진을'; if (when) { const t = (when[1] ? (numOf(when[1]) ?? 0) * 60 : 0) + (numOf(when[2]!) ?? 0); return { ...z, args: { ...z.args, at: 'here' }, at: t, n: `${t}초 자리에 끼울 ${what} 고릅니다` }; } const n = nth![3] ? -1 : nth![2] ? 1 : Math.round(numOf(nth![1]!) ?? 1), w = nth![4] === '앞' ? 'prev' : 'next'; return { ...z, args: { ...z.args, at: w, cut: n }, n: `${n < 0 ? '마지막' : `${n}번째`} 컷 ${w === 'prev' ? '앞에' : '뒤에'} 끼울 ${what} 고릅니다` }; }
  let rest = x, at = '', say = ''; for (const [r, k, n] of PLACES) { const m = r.exec(x); if (m && m[0].length < x.length) { rest = x.slice(m[0].length); at = k; say = n; break; } }
  const f = FILE.exec(rest); if (!f || NOT.test(f[1]!)) return null; let tail = f[3]!.replace(/[\s.!?~…]+/g, ''); /* "작년 공연 영상 앞에 붙여 줘" */ const back = at ? null : /^(?:을|를|은|도|하나|좀)*(맨|제일)?(앞|처음|시작|뒤|끝|마지막|중간|여기)(?:부분)?(?:에|에다|에다가|다|다가)?(?=끼|넣|붙|이어|추가|삽입)/.exec(tail); if (back) { tail = tail.slice(back[0].length); at = /앞|처음|시작/.test(back[2]!) ? 'start' : back[2] === '중간' ? 'mid' : back[2] === '여기' ? 'here' : 'end'; say = { start: '맨 앞에', mid: '가운데에', here: '재생 위치에', end: '맨 뒤에' }[at]!; } if (!(VERB.test(tail) || (at && new RegExp(`^${ONE}보여(?:줘|$)`).test(tail))) || /위에|겹|배경|화면|옆에|작게|크게|느리|빠르|흑백|효과/.test(tail)) return null; const video = /영상|비디오|촬영본/.test(f[2]!), what = video ? '영상을' : '사진을';
  return { act: 'file.add', args: { kind: video ? 'video' : 'photo', ...(at && at !== 'end' ? { at } : {}) }, n: at ? `${say} ${at === 'start' || at === 'end' ? '붙일' : '끼울'} ${what} 고릅니다` : `가져올 ${what} 고릅니다` };
}
