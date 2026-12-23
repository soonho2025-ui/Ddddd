/** 분석 자료를 만들고 붙이는 동작 */
import type { Studio } from './studio.ts'; import { parseCube } from '../fx/color.ts'; import { uid } from '../core/model.ts';
export async function importLut(s: Studio, f: File): Promise<string> { const l = parseCube(await f.text()); if (!l.name) l.name = f.name.replace(/\.cube$/i, ''); const id = uid('d'); s.setData(id, l, { kind: 'lut', info: { name: l.name } }); if (s.target()) s.addFx('lut', { lut: id }); s.say(`${l.name} 색표를 불러왔습니다`, 'ok'); return id; }
