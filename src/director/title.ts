/** 목록에 있는 기법과 표현의 이름을 그대로 말했으면 그 일을 한다(N21). "롤 편집 해 줘"를 편집이라는 낱말만 보고 자동 편집으로 읽지 않는다. */
import type { Cmd } from './say.ts'; import { TECHS } from '../tech/catalog.ts'; import { RECIPES } from '../tech/recipes.ts';
const bare = (s: string): string => s.toLowerCase().replace(/[\s·,./()[\]-]/g, '');
/** 편집하는 사람들이 줄여 부르는 말 */ const SLANG: [string, string][] = [['D01-14', '제이컷 j컷 jcut'], ['D01-15', '엘컷 l컷 lcut'], ['D03-01', '오케이컷 ok컷'], ['D04-14', '스톱모션 스탑모션'], ['D04-03', '스피드램프 스피드램핑 램핑'], ['D07-02', '크로스페이드 크로스디졸브'], ['D08-06', '곱하기 멀티플라이'], ['D10-13', '듀오톤 투톤'], ['D13-09', '비주얼라이저 비쥬얼라이저 음악막대'], ['D13-13', '프로그레스 프로그레스바']];
let mem: Map<string, Cmd> | null = null;
/** 이름 → 할 일. 기법과 표현의 이름이 같으면 기법이 먼저다 */ const titles = (): Map<string, Cmd> => { if (mem) return mem; mem = new Map(); for (const r of RECIPES) mem.set(bare(r.name), { act: 'auto.recipe', args: { id: r.id }, n: r.say }); for (const [id, l] of SLANG) { const t = TECHS.find(z => z.id === id)!; for (const w of l.split(' ')) mem.set(w, { act: t.do, args: { ...(t.args ?? {}) }, n: t.say }); } for (const t of TECHS) mem.set(bare(t.name), { act: t.do, args: { ...(t.args ?? {}) }, n: t.say }); return mem; };
const ASK = /\s?(?:(?:좀|한\s?번|하나)\s?)*(?:(?:해|넣어|걸어|써|만들어|켜|적용해|추가해|적용|추가|하게\s?해)(?:\s?(?:줘|주세요|주라|봐|봐줘|줄래|볼래|줄\s?수\s?있어))?|하자|할래|할게|하기|하고|넣고|걸고|부탁(?:해|드려요)?)?요?$/;
/** "점프 컷이랑 스매시 컷 넣어 줘": 이름만 늘어놓았으면 그 일들 */
export function titles2(s: string): Cmd[] | null { const l = s.trim().split(/(?:이랑|랑|하고|와|과)\s+|\s*[,+]\s*/).filter(Boolean); if (l.length < 2) return null; const o = l.map(titled); return o.every(c => c) ? (o as Cmd[]) : null; }
/** 이 말이 기법이나 표현의 이름뿐이면 그 일 */
export function titled(s: string): Cmd | null {
  const a = s.trim().replace(/[\s.!?~…]+$/, ''), b = a.replace(ASK, '').trim(); if (bare(b).length < 2) return null; const l = titles();
  for (const z of [a, b, b.replace(/(?:을|를|으로|로|도|처럼|같이)$/, ''), b.replace(/\s?(?:효과|기법|전환)(?:을|를|으로|로)?$/, '')]) { const h = l.get(bare(z)); if (h) return { ...h, args: { ...h.args } }; }
  return null;
}
