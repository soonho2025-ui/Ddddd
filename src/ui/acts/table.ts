/** 동작 이름표. 아무것도 가져오지 않아, 어느 화면이 먼저 열려도 맨 먼저 준비된다. */
import type { Cmd } from '../../director/say.ts';
export type Args = Record<string, any>; export interface Act { id: string; n: string; run(a: Args): unknown }
export const ACTS = new Map<string, Act>(); export const act = (id: string, n: string, run: Act['run']): void => { if (ACTS.has(id)) throw new Error(`동작 이름 중복 ${id}`); ACTS.set(id, { id, n, run }); };
/** 사용자가 먼저 해 줘야 할 일이 있을 때 */ export class Need extends Error {} export const need = (m: string): never => { throw new Need(m); };
/** 일을 마친 동작이 이어서 고르게 하고 싶은 것(돌린 방향이 반대였을 때처럼). 고르면 방금 한 일을 물리고 그것을 한다 */ export const hint: { alt: Cmd[]; /** 방금 한 일은 그대로 두고 이어서 할 만한 것(다른 카메라에서도 칠하기) */ next: Cmd[]; /** 결과를 보려면 봐야 할 때(고친 뒤의 시각) */ at?: number | undefined } = { alt: [], next: [] };
/** 어느 쪽인지 되물어야 할 때: 고를 수 있는 일을 함께 낸다 */ export class Ask extends Need { alt: Cmd[]; constructor(m: string, alt: Cmd[]) { super(m); this.alt = alt; } }
