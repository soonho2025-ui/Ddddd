/** 연습용 무대 열기 */
import type { Studio } from './studio.ts'; export async function openDemo(s: Studio): Promise<void> { await s.fresh('연습용 무대'); }
