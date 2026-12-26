/** 작품의 어느 대목을 앞에 세운 말(N21): "후렴이 너무 느려", "앞부분만 흑백으로", "초반에는 …", "2절 좀 짧게". 대목을 떼어 내고 나머지를 따로 읽게 한다. */
import { KN, numOf } from './num.ts'; import type { Cmd, Range } from './say.ts';
/** 곡의 구간을 부르는 말과 박자 판의 이름 */
export const SECT: [RegExp, string][] = [[/프리코러스|후렴(?:직)?전|훅전/, '프리코러스'], [/후렴구?|코러스|훅(?!전)|사비|드롭|드랍/, '후렴'], [/벌스|절(?!반)/, '벌스'], [/인트로|도입부(?!터)|도입|전주/, '도입'], [/브레이크|댄스브레이크|간주/, '브레이크'], [/아웃트로|마무리/, '마무리']];
export interface Lead { r: Range; /** 대목 뒤의 말 */ rest: string; /** 붙은 조사 */ j: string }
const BIT = '(?:부분|구간|대목|파트|쪽)', J = '(에서는|에서만|에서|에는|에만|에도|에|은|는|만|이|가|을|를|도|의)?', END = '(?:[\\s,]+|$)', PRE = '^\\s*(?:(?:그런데|근데|그리고|음+|어+|아+)[\\s,.~…]+)?';
/** 자리를 이르는 말이 뒤에 오면 화면의 앞뒤다: "뒤쪽 사람들" */ const ROOM = /^(?:있는|서\s?있|사람|멤버|댄서|애들?(?:\s|은|만|이)|줄|친구|배경|벽|조명|무대)/;
const PARTS: [RegExp, NonNullable<Range['part']>][] = ([[`전반(?:부)?|(?:맨\\s?)?(?:앞|앞쪽|처음)\\s?절반|(?:처음부터\\s?)?(?:중간|절반|반)까지`, 'half1'], [`(?:후반|뒤|뒤쪽|나머지)\\s?절반|(?:중간|절반)(?:에서)?부터(?:\\s?끝까지)?|(?:중간|절반)\\s?이후`, 'half2'], [`(?:맨\\s?)?(?:앞|처음|시작|첫)\\s?${BIT}|초반(?:부)?`, 'head'], [`(?:중간|가운데)\\s?${BIT}|중반(?:부)?|중간(?=(?:이|은|에는|에서|에만)?[\\s,])`, 'mid'], [`(?:맨\\s?)?(?:뒷|뒤|끝|마지막|막판)\\s?${BIT}|후반(?:부)?|막판`, 'tail']] as const).map(([r, n]) => [new RegExp(`${PRE}(?:${r})${J}${END}(.*)$`), n]);
const SEC = SECT.map(([r, n]) => [new RegExp(`${PRE}(?:(첫|마지막|맨\\s?마지막|${KN}\\s?번째)\\s?)?(?:${n === '벌스' ? '벌스' : r.source})(?:\\s?${BIT})?${J}${END}(.*)$`), n] as const), VERSE = new RegExp(`${PRE}(?:(${KN}|첫|마지막)\\s?(?:번째)?\\s?)절(?!반)(?:\\s?${BIT})?${J}${END}(.*)$`);
const nthOf = (k?: string): number | undefined => (!k ? undefined : /^첫/.test(k) ? 1 : /마지막/.test(k) ? -1 : numOf(k.replace(/\s?번째$/, '')) ?? undefined);
export function leadOf(s: string): Lead | null {
  for (const [r, part] of PARTS) { const m = r.exec(s); if (m && !(/^(의)?$/.test(m[1] ?? '') && ROOM.test(m[2]!)) && !/^(있|서\s?있)/.test(m[2]!)) return { r: { part }, j: m[1] ?? '', rest: m[2]!.trim() }; }
  const v = VERSE.exec(s); if (v) { const n = nthOf(v[1]); if (n) return { r: { sec: '절', nth: n }, j: v[2] ?? '', rest: v[3]!.trim() }; }
  for (const [r, sec] of SEC) { const m = r.exec(s); if (m) { const nth = nthOf(m[1]); return { r: { sec, ...(nth ? { nth } : {}) }, j: m[2] ?? '', rest: m[3]!.trim() }; } } return null;
}
const NAME = { head: '앞', mid: '가운데', tail: '끝', here: '이', half1: '앞 절반', half2: '뒤 절반', early: '앞쪽', late: '뒤쪽' } as const;
/** 작품(길이 E)을 앞·가운데·끝으로 가르는 두 자리. 삼분의 일에 가까운 곡의 구간 경계(starts), 없으면 가까운 마디의 첫 박(downs), 그것도 없으면 딱 삼분의 일 */
/** 작품을 반으로 가르는 자리 */ export const halfOf = (E: number, starts: readonly number[] = [], downs: readonly number[] = []): number => { const near = (w: number, l: readonly number[]): number | undefined => l.filter(t => Math.abs(t - E / 2) <= w * E).sort((a, b) => Math.abs(a - E / 2) - Math.abs(b - E / 2))[0]; return near(0.06, starts) ?? near(0.12, downs) ?? E / 2; };
export function bordersOf(E: number, starts: readonly number[] = [], downs: readonly number[] = []): [number, number] {
  const near = (want: number, lo: number, hi: number, l: readonly number[]): number | undefined => l.filter(t => t >= lo * E && t <= hi * E).sort((a, b) => Math.abs(a - want * E) - Math.abs(b - want * E))[0];
  return [near(1 / 3, 0.2, 0.45, starts) ?? near(1 / 3, 0.22, 0.45, downs) ?? E / 3, near(2 / 3, 0.55, 0.8, starts) ?? near(2 / 3, 0.55, 0.78, downs) ?? (E * 2) / 3];
}
/** 분위기가 바뀌는 자리: 첫 후렴이 앞뒤로 여섯에 하나는 남겨 두고 시작하면 거기, 아니면 가운데에 가까운 구간이나 마디 */ export const turnAt = (E: number, chorus: readonly number[] = [], starts: readonly number[] = [], downs: readonly number[] = []): number => chorus.find(t => t >= E * 0.15 && t <= E * 0.85) ?? halfOf(E, starts, downs);
/** 대목을 짚고 짧게 해 달라거나, 지우거나, 그것만 남기라는 말 */
export function slimPart(l: Lead): Cmd | null {
  const t = l.rest.toLowerCase().replace(/[\s!?~…,.ㅠㅜㅋㅎ]+/g, ''), part = l.r.part, few = '(?:너무|넘|좀더|좀|조금만|조금|더|살짝|약간|확|훨씬|많이|한|지나치게|쓸데없이)*', half = /^(?:딱)?(?:반|절반|반토막)(?:으로|만|정도로|정도만|만큼)?(?:딱)?(?:줄|잘라|자르|짧|남|만들|날려|쳐)/.test(t), long = new RegExp(`^${few}(?:길(?!게)|늘어|늘어지|루즈|질질)`).test(t) && /^(이|가|은|는|도)?$/.test(l.j), less = new RegExp(`^${few}(?:짧게|짧아|줄여|줄이|줄였|짤막하게)`).test(t) && /^(은|는|을|를|만|도)?$/.test(l.j);
  if (part && l.j === '만' && /^(?:딱)?(?:남겨|남기|둬|두고|놔둬|살려|써|쓰)/.test(t)) return { act: 'edit.keep', args: {}, n: `${NAME[part]}${/^half/.test(part) ? '' : ' 부분'}만 남깁니다`, range: l.r }; if (part && /^half/.test(part)) return /^(은|는|을|를|만|도)?$/.test(l.j) && new RegExp(`^${few}(?:다|싹|전부|그냥)?(?:잘라|짤라|자르|자를|지워|지우|삭제|없애|날려|빼|버려|쳐내|덜어)`).test(t) ? { act: 'edit.range', args: {}, n: `${NAME[part]}을 지우고 당깁니다`, range: l.r } : null; const cut = part && /^(은|는|을|를|만|도)?$/.test(l.j) && new RegExp(`^${few}(?:다|싹|전부|그냥)?(?:잘라|짤라|자르|자를|지워|지우|삭제|없애|날려|빼|버려|쳐내|덜어)`).test(t);
  if (!half && !long && !less && !cut) return null; const big = /확|훨씬|많이/.test(t), small = /조금|살짝|약간/.test(t) && !/너무|넘/.test(t), args: Record<string, unknown> = { ...(part ? { side: part } : {}), ...(half ? { k: 0.5 } : big ? { k: 0.4 } : small ? { k: 0.75 } : {}) };
  return { act: 'edit.slim', args, n: part ? `${NAME[part] === '끝' ? '끝을' : `${NAME[part]} 부분을`} 줄입니다` : '그 대목을 줄입니다', ...(part ? {} : { range: l.r }) };
}
