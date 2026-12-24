/** 추적 자료에서 몸의 특정 위치를 꺼낸다(정규화 원본 좌표). */
import { type Datum, type PoseTrack, jointAt, pointAt } from './bank.ts';
import type { Id } from '../core/model.ts';
export const PARTS: readonly (readonly [string, string, readonly number[]])[] = [['torso', '상체', [11, 12, 23, 24]], ['head', '머리', [0]], ['chest', '가슴', [11, 12]], ['hip', '골반', [23, 24]], ['handL', '왼손', [15, 19]], ['handR', '오른손', [16, 20]], ['elbowL', '왼팔꿈치', [13]], ['elbowR', '오른팔꿈치', [14]], ['kneeL', '왼무릎', [25]], ['kneeR', '오른무릎', [26]], ['footL', '왼발', [27, 31]], ['footR', '오른발', [28, 32]], ['feet', '두 발', [27, 28, 31, 32]]];
/** 33관절의 이름(화면에서 고를 때 쓰는 순서) */
export const JOINTS: readonly (readonly [number, string])[] = [[0, '코'], [7, '왼귀'], [8, '오른귀'], [11, '왼어깨'], [12, '오른어깨'], [13, '왼팔꿈치'], [14, '오른팔꿈치'], [15, '왼손목'], [16, '오른손목'], [19, '왼손 끝'], [20, '오른손 끝'], [23, '왼골반'], [24, '오른골반'], [25, '왼무릎'], [26, '오른무릎'], [27, '왼발목'], [28, '오른발목'], [29, '왼뒤꿈치'], [30, '오른뒤꿈치'], [31, '왼발끝'], [32, '오른발끝']];
export function anchorAt(d: Datum | null, i: number, person = 0, part = 'torso'): [number, number, number] | null {
  if (!d) return null; if (d.kind === 'point') return pointAt(d, i); if (d.kind !== 'pose') return null; const js = PARTS.find(p => p[0] === part)?.[2] ?? [0]; let x = 0, y = 0, w = 0, c = 0; for (const j of js) { const q = jointAt(d, person, j, i); if (!q) return null; const k = Math.max(0.02, q[3]); x += q[0] * k; y += q[1] * k; w += k; c = Math.max(c, q[3]); } return [x / w, y / w, c];
}
/** 사람을 감싸는 범위 [왼쪽, 위, 오른쪽, 아래]. 머리 위와 발끝 여유를 더한다. */
export function bodyBox(d: PoseTrack, person: number, i: number, pad = 0.09): [number, number, number, number] | null { let a = 9, b = 9, c = -9, e = -9, n = 0; for (let j = 0; j < 33; j++) { const q = jointAt(d, person, j, i); if (!q) return null; if (q[3] < 0.2) continue; a = Math.min(a, q[0]); b = Math.min(b, q[1]); c = Math.max(c, q[0]); e = Math.max(e, q[1]); n++; } if (n < 4) return null; const h = e - b; return [a - h * pad * 0.35, b - h * pad, c + h * pad * 0.35, e + h * pad * 0.35]; }
export const heightAt = (d: PoseTrack, person: number, i: number): number => { const h = anchorAt(d, i, person, 'head'), l = jointAt(d, person, 29, i) ?? jointAt(d, person, 27, i), r = jointAt(d, person, 30, i) ?? jointAt(d, person, 28, i); return h && l && r ? Math.max(l[1], r[1]) - h[1] : 0; };
export type { Id };
/** 세 점이 이루는 각도(가운데 점 기준, 도) */
export const angleAt = (a: readonly number[], b: readonly number[], c: readonly number[]): number => { const u = a.map((v, i) => v - b[i]!), v = c.map((w, i) => w - b[i]!); const d = u.reduce((s, x, i) => s + x * v[i]!, 0), n = Math.hypot(...u) * Math.hypot(...v); return n ? (Math.acos(Math.max(-1, Math.min(1, d / n))) * 180) / Math.PI : 0; };
