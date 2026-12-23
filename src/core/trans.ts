import type { Trans } from './model.ts'; import type { Tick } from './time.ts';
/** 전환이 걸리는 시각 범위. 화면과 소리가 같은 규칙을 쓴다. */
export const transWin = (tr: Trans, cut: Tick): [Tick, Tick] => { const pre = tr.align === 'center' ? Math.round(tr.dur / 2) : tr.align === 'end' ? tr.dur : 0; return [cut - pre, cut - pre + tr.dur]; };
