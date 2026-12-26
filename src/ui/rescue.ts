/** 열어 둔 동안 원본 파일이 지워지거나 바뀌면 브라우저는 그 파일을 더 읽지 못한다. 앱에 보관해 둔 사본으로 바꿔 이어 가고, 사본도 없으면 무엇을 다시 골라야 하는지 알린다. */
import type { Studio } from './studio.ts'; import type { Kept } from '../engine/vault.ts'; import { jo } from '../core/josa.ts';
/** 파일을 더 읽을 수 없을 때 브라우저마다 내는 말 */
export const UNREAD = /network error|could not be (?:read|found)|I\/O read operation failed|WebKitBlobResource|error in input stream|file (?:was )?not found/i;
/** 바뀐 파일은 첫 바이트부터 읽히지 않는다 */ const reads = (b: Blob): Promise<boolean> => b.slice(0, 1).arrayBuffer().then(() => true, () => false);
const few = (l: string[]): string => (l.length > 2 ? `${l[0]} 외 ${l.length - 1}개` : l.join(', '));
/** 읽히지 않는 원본을 찾아 바꾼다. 바꾼 수를 돌려준다 */
export async function rescue(s: Studio): Promise<number> {
  const back: string[] = [], gone: string[] = [], lost = new Set(s.lost.peek());
  for (const a of s.doc.peek().assets) {
    const o = s.player.source(a.id); if (!o?.blob || lost.has(a.id) || (await reads(o.blob))) continue;
    const k = await s.vault.get<Kept>('files', a.src.store ?? a.id).catch(() => undefined);
    if (k?.blob && (a.size === undefined || k.blob.size === a.size) && (await reads(k.blob))) { await s.player.attach(a, { ...o, blob: k.blob }); back.push(a.name); } else { lost.add(a.id); gone.push(a.name); }
  }
  if (gone.length) { s.lost.value = [...lost]; s.say(`${jo(few(gone), '은/는')} 지워졌거나 바뀌어 더 읽을 수 없습니다. 같은 파일을 다시 골라 주세요`, 'bad', { name: '파일 고르기', run: () => s.openPanel('media') }); }
  else if (back.length) s.say(`${jo(few(back), '이/가')} 지워졌거나 바뀌어, 앱에 보관한 사본으로 이어 갑니다`, 'ok');
  else s.say('파일을 받다가 끊겼습니다. 연결을 확인하고 다시 해 주세요', 'bad');
  s.player.touch(); return back.length;
}
