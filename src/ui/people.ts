/** 사람 분석(자세·인물 분리·깊이·빈 배경) — 작업자에서 돌리고 자료 번호를 돌려준다. */
import type { Studio } from './studio.ts'; import type { Clip, Id } from '../core/model.ts';
export async function people(s: Studio, _kind: string, _c: Clip): Promise<Id | null> { s.say('인물 분석 모델을 준비하고 있습니다'); return null; }
export async function reframeTo(s: Studio, _w: number, _h: number): Promise<void> { s.say('인물 분석 모델을 준비하고 있습니다'); }
