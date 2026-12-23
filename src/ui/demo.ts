/** 맛보기 무대: 카메라 세 대로 찍은 군무와 연습실 영상, 음악, 미리 끝낸 사람 분석까지 담겨 있어 바로 써 볼 수 있다. */
import type { Studio } from './studio.ts'; import { openParts } from './package.ts'; import { unload } from '../io/carry.ts'; import type { Project } from '../core/model.ts';
/** 지난번에 고친 맛보기가 있으면 이어서 연다. again이면 처음 모습으로 */
export async function openDemo(s: Studio, again = false): Promise<void> {
  if (!again && (await s.vault.get('docs', 'demo').catch(() => null))) { await s.openSaved('demo'); s.say('지난번 맛보기를 이어서 엽니다', 'info', { name: '처음부터', run: () => void openDemo(s, true) }); return; }
  const ok = await s.task('맛보기 무대 여는 중', async t => { const get = async (f: string): Promise<Response> => { const r = await fetch(s.files.url(`demo/${f}`)); if (!r.ok) throw new Error('맛보기 자료를 불러오지 못했습니다'); return r; }; const d = (await (await get('project.json')).json()) as { doc: Project }; t.p(0.05); const vids = d.doc.assets.filter(a => a.kind === 'video'); let k = 0; const step = <T>(v: T): T => (t.p(0.05 + (0.85 * ++k) / (vids.length + 1)), v); const [data, ...media] = await Promise.all([get('data.wasm').then(async r => step(unload(new Uint8Array(await r.arrayBuffer())))), ...vids.map(async a => step([a.id, new Blob([await (await get(`${a.id.replace('demo-', '')}.mp4`)).arrayBuffer()], { type: 'video/mp4' })] as [string, Blob]))]); if (!data) throw new Error('맛보기 자료가 상했습니다'); await openParts(s, d, media as [string, Blob][], [...data]); return true; });
  if (ok) s.say('맛보기 무대입니다. 재생을 누르거나 ‘자동 편집’에서 말로 시켜 보세요', 'ok');
}
