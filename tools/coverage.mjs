// 시험 이름의 표시([D01-04], [D02-10·D02-11], [N03], [G02], [E09])를 모아 기법·차세대 항목마다 어떤 시험이 지키는지 센다.
//   node tools/coverage.mjs            모자란 것만 보여 준다
//   node tools/coverage.mjs --json     전체를 JSON으로
import { readFileSync, readdirSync } from 'node:fs'; import { dirname, join } from 'node:path'; import { fileURLToPath } from 'node:url'; import { TECHS, GROUPS } from '../src/tech/catalog.ts'; import { RECIPES } from '../src/tech/recipes.ts';
const root = join(dirname(fileURLToPath(import.meta.url)), '..'); const files = [...['unit', 'browser', 'app'].flatMap(d => readdirSync(join(root, 'tests', d)).filter(f => /\.(test|bt)\.ts$|\.app\.mjs$/.test(f)).map(f => [d, `tests/${d}/${f}`])), ...readdirSync(join(root, 'engine/src')).filter(f => f.endsWith('.rs')).map(f => ['rust', `engine/src/${f}`])];
export function scan() {
  const by = new Map(); const add = (id, kind, name, file) => { const l = by.get(id) ?? []; if (!l.some(x => x.name === name && x.file === file)) l.push({ kind, name, file }); by.set(id, l); };
  for (const [kind, f] of files) { const src = readFileSync(join(root, f), 'utf8'); for (const m of src.matchAll(/((?:\[(?:[A-Z]\d{2}(?:-\d{2})?)(?:[·,~ ]+[A-Z]?\d{2}(?:-\d{2})?)*\]\s?(?:과|와|·|그리고)?\s?)+)([^'"`\n]{0,90})/g)) { const ids = []; for (const g of m[1].matchAll(/\[([^\]]+)\]/g)) { for (const p of g[1].split(/[·,\s]+/)) { const r = /^([A-Z])(\d{2})(?:-(\d{2}))?~(?:\1?\2-)?(\d{2})$/.exec(p); if (r) { for (let k = +(r[3] ?? r[2]); k <= +r[4]; k++) ids.push(r[3] ? `${r[1]}${r[2]}-${String(k).padStart(2, '0')}` : `${r[1]}${String(k).padStart(2, '0')}`); } else if (/^[A-Z]\d{2}(-\d{2})?$/.test(p)) ids.push(p); } } for (const id of ids) add(id, kind, m[2].trim().replace(/[:,]$/, ''), f); }  /* 표현 시험은 묶음으로 적는다: group('사람과 빛', {}, ['A06', …]) */ for (const m of src.matchAll(/^group\('([^']+)', [^[]*\[([^\]]+)\]/gm)) for (const q of m[2].matchAll(/'([A-Z]\d{2})'/g)) add(q[1], kind, m[1], f); }
  return by;
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const by = scan(), T = TECHS.map(t => ({ id: t.id ?? t[0], name: t.name ?? t[1] })), none = T.filter(t => !(by.get(t.id) ?? []).length); if (process.argv.includes('--json')) { console.log(JSON.stringify(Object.fromEntries(by))); process.exit(0); }
  console.log(`기법 ${T.length}개 가운데 판정 기준 시험이 있는 것 ${T.length - none.length}개`); if (none.length) console.log('없는 것:', none.map(t => `${t.id} ${t.name}`).join(', ')); const N = [...by.keys()].filter(k => /^[NGXERS]/.test(k)).sort(); console.log('그 밖의 표시:', N.map(k => `${k}(${by.get(k).length})`).join(' ')); const E = RECIPES.filter(r => !by.has(r.id)); console.log(`표현 ${RECIPES.length}개 가운데 표시된 시험이 없는 것 ${E.length}개`); void GROUPS;
}
