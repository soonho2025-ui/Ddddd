/** 고르는 카드에 그릴 모습. 고르기 전에 무엇이 달라지는지 보이도록, 보통 값이 ‘그대로’인 효과는 눈에 띄는 값으로 그리고 왼쪽 반은 원본으로 남긴다. */
import { TECHS } from '../tech/catalog.ts'; import { CARDS } from './cards.gen.ts';
export interface Show { /** 카드에서만 쓰는 값 */ p?: Record<string, any>; /** 왼쪽 반은 그대로 두어 견주게 한다 */ half?: boolean; /** 전환이 얼마나 지났을 때를 보일지(0–1) */ at?: number; /** 내 영상으로 그리지 않고 글이나 보기 그림을 쓴다 */ told?: boolean }
export const SHOW: Record<string, Show> = {
  'fx:exposure': { p: { ev: 1 }, half: true }, 'fx:wb': { p: { temp: 0.5 }, half: true }, 'fx:contrast': { p: { k: 1.5 }, half: true }, 'fx:curve': { p: { m: [[0, 0], [0.28, 0.13], [0.72, 0.87], [1, 1]] }, half: true }, 'fx:saturation': { p: { s: 1.8 }, half: true },
  'fx:grade': { p: { sh: [-0.05, 0.01, 0.1], hi: [0.12, 0.03, -0.1] }, half: true }, 'fx:splittone': { p: { k: 0.8 }, half: true }, 'fx:bw': { half: true }, 'fx:glow': { p: { k: 1.3, thr: 0.4, r: 44 }, half: true }, 'fx:halation': { p: { k: 1.2 }, half: true }, 'fx:rolloff': { told: true }, 'fx:cst': { told: true },
  'fx:corner': { told: true }, 'fx:portal': { told: true }, 'fx:ring3d': { told: true }, 'fx:particles': { told: true }, 'fx:shockwave': { told: true },
  'tr:black': { at: 0.3 }, 'tr:flash': { at: 0.32 }, 'tr:clock': { at: 0.62 }, 'tr:wipe': { at: 0.4 }, 'tr:luma': { at: 0.78 }, 'tr:mask': { told: true },
};
/** 영상의 흠을 고치는 것은 고칠 흠이 있어야 보이므로 말로 알린다 */ export const told = (ref: string, cat = ''): boolean => cat === 'restore' || !!SHOW[ref]?.told;
/** 효과나 전환이 하는 일 한 문장 */
export const sayOf = (ref: string, tech: readonly string[]): string => (TECHS.find(t => t.do === ref) ?? TECHS.find(t => t.id === tech[0]))?.say ?? '';
/** 보기 그림이 담긴 자리. 없으면 null */
export const cardAt = (ref: string): { x: number; y: number; cols: number; rows: number } | null => { const i = CARDS.list.indexOf(ref); return i < 0 ? null : { x: i % CARDS.cols, y: Math.floor(i / CARDS.cols), cols: CARDS.cols, rows: CARDS.rows }; };
