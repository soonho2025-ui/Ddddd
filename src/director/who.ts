/** 누구를 말하는가: 화면에서의 자리, 몇 번째, 붙여 둔 이름, 그리고 ‘나’ */
import { KN, numOf } from './num.ts'; import { jo } from '../core/josa.ts';
/** me는 ‘나’, @로 시작하면 붙여 둔 이름 */ export type Who = 'left' | 'right' | 'center' | 'front' | 'back' | 'me' | /** 춤과 상관없이 지나가거나 서 있는 사람 */ 'stray' | `@${string}` | /** 화면에 적힌 번호 */ `#${number}` | /** 맨 앞·맨 뒤·가운데에서 k번째로 가까운 사람 */ `${'front' | 'back' | 'center'}${number}` | /** 왼쪽부터 몇 번째. 음수는 오른쪽부터 */ number;
const PN: Record<string, string> = { left: '왼쪽 사람', right: '오른쪽 사람', center: '가운데 사람', front: '맨 앞 사람', back: '맨 뒤 사람', me: '나', stray: '지나가는 사람' };
const RANK = /^(front|back|center)(\d+)$/, RN: Record<string, string> = { front: '앞', back: '뒤', center: '가운데' };
/** "여자들"처럼 한 말로 부르는 여러 사람 가운데 하나(@여자들/2) */ const PART = /\/\d+$/;
/** 여럿을 부르는 말: "왼쪽 2명", "지우와 하린", "1번과 3번 사람" */ const manyName = (l0: readonly Who[]): string => { const l = l0.filter((w, i) => typeof w !== 'string' || !PART.test(w) || l0.findIndex(z => typeof z === 'string' && z.replace(PART, '') === w.replace(PART, '')) === i), n = l.length; if (n === 1) return whoName(l[0]); if (l.every(w => typeof w === 'number' && w < 0 === (l[0] as number) < 0) && !l.every((w, i) => Math.abs(w as number) === i + 1)) { const z = l.map(w => `${Math.abs(w as number)}번째`), e = z.pop()!; return `${(l[0] as number) < 0 ? '오른쪽' : '왼쪽'}에서 ${z.join(', ')}와 ${e} 사람`; } if (n === 2 && l.includes('left') && l.includes('right')) return '양쪽 사람'; if (l.every((w, i) => w === i + 1)) return `왼쪽 ${n}명`; if (l.every((w, i) => w === -i - 1)) return `오른쪽 ${n}명`; for (const k of ['front', 'back', 'center']) if (l.every((w, i) => w === (i ? `${k}${i + 1}` : k))) return `${RN[k]} ${n}명`; const num = l.every(w => typeof w === 'string' && w[0] === '#'), a = l.map(w => (num ? `${String(w).slice(1)}번` : whoName(w))), z = a.pop()!; return `${a.slice(0, -1).map(x => `${x}, `).join('')}${jo(a[a.length - 1]!, '과/와')} ${z}${num ? ' 사람' : ''}`; };
/** 여럿을 부른 것인가 */ export const isMany = (w: unknown): w is readonly Who[] => Array.isArray(w);
/** 부르는 말 */ export const whoName = (w: Who | readonly Who[] | undefined, d = '춤추는 사람'): string => (w === undefined ? d : isMany(w) ? (w.length > 1 ? manyName(w) : whoName(w[0], d)) : typeof w === 'string' && RANK.test(w) ? w.replace(RANK, (_, k: string, i: string) => (k === 'center' ? `가운데에서 ${i}번째로 가까운 사람` : `${RN[k]}에서 ${i}번째 사람`)) : typeof w === 'number' ? `${w < 0 ? '오른쪽' : '왼쪽'}에서 ${Math.abs(w)}번째 사람` : w[0] === '#' ? `${w.slice(1)}번 사람` : w[0] === '@' ? w.slice(1).replace(PART, '') : PN[w]!);
const MAN = '사람|멤버|댄서|애|친구|분'; /** 번호 뒤에 와서 사람의 번호임을 알려 주는 말("2번 얼굴", "3번 빼고") */ export const OF_MAN = '빼고|말고|남기고|두고|제외|얼굴|표정|뼈대|관절|테두리|윤곽|실루엣|이름|분신|손끝|발끝|손목|발목|동선|이동선|발자국|손(?!뼉)|발(?!구르|소리|을)|팔(?!굽)|다리|몸|옷|머리|직캠|혼자|위주|중심|안\\s?(?:보이|나오)';
const FROM = new RegExp(`(왼쪽|오른쪽|좌측|우측)(?:에서|부터)(${KN})번(?:째)?`), NTH = new RegExp(`(${KN})번째(?:에)?(?:있는|선)?(?:${MAN})`), LEFT = new RegExp(`왼(쪽|편)?(끝)?(에)?(있는|선)?(${MAN})|왼쪽(만|을|를|이|한테)`), RIGHT = new RegExp(`오른(쪽|편)?(끝)?(에)?(있는|선)?(${MAN})|오른쪽(만|을|를|이|한테)`), MIDDLE = new RegExp(`(가운데|센터|중앙|중간)(에)?(있는|선)?(${MAN}|만|를|을|한테|직캠)|센터|주인공`), DEEP = /(맨|제일|가장)?(앞|뒤|뒷)(쪽|줄|열)?(에)?(있는|선|서있는)?(사람|멤버|댄서|애|친구)(?!들)/;
const NUM = new RegExp(`(\\d+)번(?:${MAN}|만|을|를|한테|에게|${OF_MAN})`);
/** 붙여 쓴 글에서 짚은 사람 */
/** 춤추지 않는 사람 */ const STRAY = /지나(가|다니)(는|던|간)\S{0,3}(사람|행인|애|분)|행인|구경(하는|하던|중인)?(꾼|사람|애|분)|(모르는|상관없는|엉뚱한|안추는|춤안추는)(사람|애|분)|(서있|앉아있|걸어가|걸어다니)(는|던)(사람|애|분)/;
export function whoOf(t: string): Who | undefined {
  if (STRAY.test(t)) return 'stray';
  const f = FROM.exec(t), v = f ? numOf(f[2]!) : null; if (v) return /오른|우측/.test(f![1]!) ? -v : v; const n = NTH.exec(t), k = n ? numOf(n[1]!) : null; if (k) return k;
  const d = NUM.exec(t); if (d) return `#${+d[1]!}`;
  if (LEFT.test(t)) return 'left'; if (RIGHT.test(t)) return 'right'; if (MIDDLE.test(t)) return 'center'; const z = DEEP.exec(t); return z ? (z[2] === '앞' ? 'front' : 'back') : undefined;
}
/** ‘나’. "하나만", "누나", "나머지", "나오게"와 섞이지 않게 띄어 쓴 글에서 본다 */
const ME = /(^|[\s,])(?:(?:나|저)(?=(?:만|를|을|(?:한테|에게)(?:만|도)?|도|랑)(?:[\s,]|$))|나(?=\s+(?:위주|중심|따라|크게|혼자|얼굴|테두리|직캠|빼고|말고|가운데|센터|(?:안\s?)?(?:나오|보이)(?:게|도록)|화면에))|(?:내|제)(?=\s?(?:얼굴|모습|춤추는|몸|손|발|테두리|직캠|이름|옆|주변|동선|발자국|뼈대|분신))|(?:내|제)(?=가\s.*(?:제일|가장|나오|나온|보이|크게|명으로|명처럼|가운데|중앙|센터|중심|주인공|돋보|또렷)))/;
/** 이름을 찾는 식. 띄어쓰기는 달라도 된다 */ export const nameRe = (s: string): string => s.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s?'); /** "우리 지우", "내 동생" */ export const OUR = '(?:(?:우리|울|저희|내|제)\\s?)?'; export const SHORT = /^(?:딸|형)$/, /** "지우 씨", "준호님" */ TITLE = '(?:\\s?(?:씨|님|쌤))?';
/** 붙여 둔 이름과 ‘나’를 "가운데 사람"처럼 읽히게 바꾸고, 누구인지는 따로 돌려준다. 규칙은 "가운데 사람"만 알면 된다 */
export function alias(s: string, names: readonly string[]): [string, Who | undefined] {
  for (const n of [...names].sort((a, b) => b.length - a.length)) { /* 한 글자 이름은 "딸", "형"뿐이다 */ if (n.trim().length < 2 && !SHORT.test(n)) continue; const m = new RegExp(`(^|[\\s,])${OUR}${nameRe(n)}(?:이(?=가|만|를|한테|에게|도|랑|는|[\\s,]))?${TITLE}(?=만|를|을|이|가|한테|에게|의|도|랑|은|는|[\\s,]|$)`, 'i').exec(s); if (m) return [`${s.slice(0, m.index)}${m[1]}가운데 사람${s.slice(m.index + m[0].length)}`, `@${n}`]; }
  const m = ME.exec(s); return m ? [`${s.slice(0, m.index)}${m[1]}가운데 사람${s.slice(m.index + m[0].length).replace(/^가\s/, '이 ')}`, 'me'] : [s, undefined];
}
export interface Intro { who: Who; /** 붙일 이름 */ name?: string; /** 그 사람이 나 */ me?: true; /** "…고"로 끝나 앞뒤에 같은 말이 있어야 확실한 것 */ weak?: true }
const END = '(?:이야|야|이에요|예요|에요|입니다|이다)', PLACE = `(?:맨|제일|가장)?\\s?(?:왼쪽|오른쪽|가운데|센터|중앙|앞|뒤|(?:${KN})\\s?번째?)(?:쪽|줄|끝)?(?:(?:에서|부터)\\s?(?:${KN})\\s?번째?)?(?:에)?(?:\\s?(?:있는|서\\s?있는|선))?(?:\\s?(?:${MAN}))?`;
const SELF = new RegExp(`^(?:나|저|내|제)(?:는|은|가)?\\s+(${PLACE})\\s?(?:${END}|(이고|고))?$`), GIVE = new RegExp(`^(${PLACE})(?:의)?(?:\\s?이름)?(?:은|는|이|가|을|를)?\\s+(\\S{1,10}?)(?:${END}|(이고|고)|(?:이)?라고\\s?(?:불러|기억|해|부를|하자)\\S*(?:\\s?(?:줘|둬|두자))?)$`), TELL = new RegExp(`^(\\S{2,10}?)(?:이)?(?:는|은|가)\\s+(${PLACE})\\s?(?:${END}|(이고|고))$`);
/** 자리를 짚은 말만 떼어 누구인지 읽는다 */ const at = (p: string): Who | undefined => { const t = p.replace(/\s/g, ''); return whoOf(new RegExp(`(${MAN})$`).test(t) ? t : /(쪽|줄|끝|가운데|센터|중앙|앞|뒤)$/.test(t) ? `${t}에있는사람` : /\d번$/.test(t) ? `${t}사람` : /번$/.test(t) ? `${t}째사람` : `${t}사람`); };
/** "나는 왼쪽에서 두 번째야", "왼쪽 사람은 민지야", "민지는 가운데 사람이야": 누가 누구인지 알려 주는 말 */
export function introduce(raw: string, quote?: string, names: readonly string[] = []): Intro | null {
  const s = raw.replace(/["“”'‘’「」『』]/g, '').replace(/[.!?~…]+$/, '').replace(/\s+/g, ' ').trim(); let m = SELF.exec(s); if (m) { const w = at(m[1]!); return w === undefined ? null : { who: w, me: true, ...(m[2] ? { weak: true as const } : {}) }; }
  /* "내 이름은 지우야", "지우가 나야", "나는 지우야" */ m = /^(?:내|제)\s?이름은\s?(\S{1,10}?)(?:이야|야|이에요|예요|에요|입니다|이다)$/.exec(s); if (m) return { who: 'me', name: quote ?? m[1]! }; m = /^(?:나|저)(?:는|은)\s+(\S{1,10}?)(?:이야|야|이에요|예요|에요|입니다|이다)$/.exec(s) ?? /^(\S{1,10}?)(?:이)?(?:가|는|은)\s+(?:나|저)(?:야|예요|에요|입니다|이다)$/.exec(s); if (m && names.includes(m[1]!)) return { who: `@${m[1]!}`, me: true };
  m = GIVE.exec(s); if (m) { const w = at(m[1]!), n = quote ?? m[2]!; if (w === undefined) return null; if (/^(나|저)$/.test(n)) return { who: w, me: true }; return /^(누구|나머지|센터|리더|사람|주인공|가운데|왼쪽|오른쪽)$/.test(n) || !/^[가-힣a-z0-9]+$/i.test(n) ? null : { who: w, name: n, ...(m[3] ? { weak: true as const } : {}) }; }
  m = TELL.exec(s); if (m) { const w = at(m[2]!); return w === undefined || /^(누구|나머지|이거|여기|저기|이|그|저|이사람|그사람|주인공|센터|리더)$/.test(m[1]!) ? null : { who: w, name: m[1]!, ...(m[3] ? { weak: true as const } : {}) }; }
  return null;
}
