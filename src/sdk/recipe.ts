/** 내 레시피 파일(N69): 말로 적은 줄 글 또는 동작 목록(JSON) */
import type { Step } from '../tech/recipes.ts'; import { uid } from '../core/model.ts';
export interface Mine { id: string; src: string }
export interface MyRecipe { id: string; name: string; /** 말로 적은 일 */ lines?: string[]; /** 동작 목록 */ steps?: Step[] }
/** 첫 줄이 “# 이름”이면 이름이고, 나머지 줄은 한 줄에 한 가지 일이다. “//”로 시작하는 줄은 건너뛴다. */
export function readRecipe(txt: string, fallback = '내 레시피'): MyRecipe {
  const t = txt.replace(/^\uFEFF/, '').trim(); if (t.length > 200_000) throw new Error('레시피 파일이 너무 큽니다'); if (t[0] === '{') { let j: any; try { j = JSON.parse(t); } catch { throw new Error('레시피 파일이 깨져 있습니다'); } if (j['8count'] !== 'recipe' || !Array.isArray(j.steps)) throw new Error('8COUNT 레시피 파일이 아닙니다'); const steps: Step[] = []; for (const s of j.steps.slice(0, 200)) { if (typeof s?.do !== 'string' || !/^[a-z]+[.:][a-z0-9]+$/i.test(s.do)) throw new Error(`${steps.length + 1}번째 일을 읽지 못했습니다`); steps.push({ t: typeof s.t === 'string' ? s.t : '', do: s.do, ...(s.args && typeof s.args === 'object' && !Array.isArray(s.args) ? { args: s.args } : {}), ...(s.off ? { off: true } : {}), ...(typeof s.n === 'string' ? { n: s.n.slice(0, 60) } : {}) }); } return { id: uid('r'), name: String(j.name ?? fallback).slice(0, 40), steps }; }
  const l = t.split(/\r?\n/).map(x => x.trim()).filter(x => x && !x.startsWith('//')); let name = fallback; if (l[0]?.startsWith('#')) name = l.shift()!.replace(/^#+\s*/, '').slice(0, 40) || fallback; return { id: uid('r'), name, lines: l.slice(0, 200).map(x => x.replace(/^(?:[-*•]|\d+[.)])\s*/, '').slice(0, 200)) };
}
export const recipeText = (r: MyRecipe): string => (r.steps ? JSON.stringify({ '8count': 'recipe', name: r.name, steps: r.steps.map(({ t, ...s }) => (t ? { t, ...s } : s)) }, null, 1) : `# ${r.name}\n${(r.lines ?? []).join('\n')}\n`);
