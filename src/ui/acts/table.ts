/** 동작 이름표. 아무것도 가져오지 않아, 어느 화면이 먼저 열려도 맨 먼저 준비된다. */
export type Args = Record<string, any>; export interface Act { id: string; n: string; run(a: Args): unknown }
export const ACTS = new Map<string, Act>(); export const act = (id: string, n: string, run: Act['run']): void => { if (ACTS.has(id)) throw new Error(`동작 이름 중복 ${id}`); ACTS.set(id, { id, n, run }); };
/** 사용자가 먼저 해 줘야 할 일이 있을 때 */ export class Need extends Error {} export const need = (m: string): never => { throw new Need(m); };
