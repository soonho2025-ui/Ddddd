/** 컷 앞뒤 두 화면을 견주어 어긋난 것을 가려낸다 (D02-06~09·15). 화면을 읽는 일(ui/review.ts)과 떼어 두어 가려내는 셈만 따로 시험한다. */
import type { Id } from '../core/model.ts'; import * as R from './rules.ts';
export type FlowKind = 'dir' | 'gaze' | 'axis' | 'thirty' | 'pose' | 'color' | 'gap' | 'short' | 'sound';
export interface Fix { n: string; act: string; args?: Record<string, any> }
/** 그 순간 원본에 있는 사람 하나. 지금 화면 밖에 있을 수도 있다 */
export interface Body { id: number; /** 화면에서의 가로 자리(왼끝 0, 오른끝 1) */ x: number; /** 카메라에서 본 바닥의 자리 [오른쪽, 앞](m) */ at: readonly [number, number] }
/** 컷 한쪽 끝에서 가장 크게 보이는 사람 */
export interface One { who: number; /** 화면에서의 골반 가운데(0~1)와 키 */ x: number; y: number; h: number; /** 그 앞뒤로 옮겨 간 양(화면 폭의 비율) */ dx: number; look: R.Dir; /** 카메라를 향한 각도(도) */ yaw: number; pose: R.Pose; f: number; all: Body[] }
export interface Ties { /** 뒤 컷 */ id: Id; /** 두 화면이 한 순간으로 이어지는가(0.5초 안) */ flow: boolean; /** 같은 공연을 찍은 다른 카메라인가 */ set: boolean; /** 같은 원본인가 */ one: boolean; /** 이음매에서 원본이 곧바로 이어지는가 */ joined: boolean; /** 앞 화면의 번호에 맞는 뒤 화면의 번호 */ mate: (id: number) => number | undefined; /** 뒤 화면의 번호로 그 사람을 부르는 말 */ call: (id: number) => string; /** 자세까지 꼼꼼히 볼 것인가 */ strict: boolean; /** 여러 사람의 몸과 바닥 자리를 함께 맞추어 잰, 두 카메라가 선 각도(도). 한 장에서 한 사람의 몸으로만 재면 참값에서 24~43도나 벗어난다 */ deg?: number; /** 두 카메라가 함께 본 장이나 사람이 적어 각도가 헐거운가 */ thin?: boolean }
export interface Note { kind: FlowKind; text: string; fix?: Fix[] }
const { WAY } = R, against = (a: R.Dir, b: R.Dir): boolean => a !== 'front' && b !== 'front' && a !== b, rad = (d: number): number => (d * Math.PI) / 180;
/** 화면에 보이는 자리 u(원본 폭의 비율)와 코에서 발목까지의 길이 h(원본 높이의 비율)로 어림한, 카메라에서 본 바닥의 자리(m). 긴 변의 화각을 65도, 코에서 발목까지를 1.55m로 본다 */
export const floorAt = (u: number, h: number, asp: number): [number, number] => { const f = 0.785 * Math.max(1, asp), z = (f * 1.55) / Math.max(0.02, h); return [((u - 0.5) * asp * z) / f, z]; };
/** 카메라가 축을 넘었는가. 두 화면에 같이 나오는 사람이 둘 이상이면 가장 멀리 떨어진 둘을 잇는 선이, 하나뿐이면 그 사람의 어깨선이 축이다 */
export function overAxis(A: One, B: One, mate: Ties['mate'], deg?: number): boolean {
  let far = 0.8, a = 0, b = 0; for (const [i, p] of A.all.entries()) for (const q of A.all.slice(i + 1)) { const d = Math.hypot(p.at[0] - q.at[0], p.at[1] - q.at[1]), P = B.all.find(x => x.id === mate(p.id)), Q = B.all.find(x => x.id === mate(q.id)); if (d <= far || !P || !Q) continue; far = d; a = R.sideOf(p.at, q.at, [0, 0]); b = R.sideOf(P.at, Q.at, [0, 0]); }
  /* 자리를 그림에서 어림했으므로 반 미터까지는 선 위로 본다 */ return far > 0.8 ? R.across(a, b, 0.5) : R.across(Math.cos(rad(A.yaw)), Math.cos(rad(deg === undefined ? B.yaw : A.yaw - deg)), 0.35);
}
/** 앞 사람의 눈길이 향한 쪽에 있던 사람을 먼저, 가까운 차례로. dir은 앞 사람에게서 본 쪽 */
export const inGaze = (A: One): (Body & { dir: R.Dir })[] => R.byGaze(A.look, A.all.filter(b => b.id !== A.who).sort((a, b) => Math.abs(a.x - A.x) - Math.abs(b.x - A.x)).map(b => ({ ...b, dir: b.x > A.x + 0.04 ? 'right' : b.x < A.x - 0.04 ? 'left' : 'front' })));
export function judge(A: One, B: One, t: Ties): Note[] {
  const o: Note[] = [], add = (kind: FlowKind, text: string, fix?: Fix[]): void => { o.push({ kind, text, ...(fix ? { fix } : {}) }); }, same = B.who === t.mate(A.who), flip: Fix = { n: '뒤 화면 뒤집기', act: 'view.flip', args: { id: t.id } }, wide: Fix = { n: '사이에 전체 화면', act: 'cut.wide', args: {} };
  if (R.flips(A.dx, B.dx)) add('dir', `앞은 ${WAY[A.dx > 0 ? 'right' : 'left']}으로 ${Math.round(Math.abs(A.dx) * 100)}%, 뒤는 반대로 ${Math.round(Math.abs(B.dx) * 100)}% 움직입니다`, [wide, flip]);
  if (same) { if (t.flow && against(A.look, B.look)) add('gaze', `같은 사람이 앞에서는 ${WAY[A.look]}, 뒤에서는 ${WAY[B.look]}을 봅니다`, [flip]); }
  else { /* 앞 사람이 화면에서 사라지고 다른 사람이 나온다. 보는 사람은 앞 사람이 바라본 쪽에 있던 사람을 기다린다 */ const l = inGaze(A), now = l.find(b => t.mate(b.id) === B.who); if (now && against(A.look, now.dir)) add('gaze', `앞 사람은 ${WAY[A.look]}을 보는데 ${WAY[now.dir]}에 있던 사람이 나옵니다`, [...l.filter(b => b.dir === A.look && t.mate(b.id) !== undefined).slice(0, 2).map(b => ({ n: `${WAY[A.look]}의 ${t.call(t.mate(b.id)!)} 보여 주기`, act: 'view.who', args: { id: t.id, who: t.mate(b.id)! } })), wide]); }
  if (same && (t.flow || t.set)) {
    const far = t.deg === undefined ? R.turnBy(A.yaw, B.yaw) : Math.abs(t.deg), turn = Math.round(far); if (!t.one && Math.hypot(A.x - B.x, A.y - B.y) < 0.16 && R.tooClose({ deg: 0, h: A.h }, { deg: far, h: B.h }, t.thin ? 24 : 30)) add('thirty', `두 화면의 각도 차이가 ${t.deg === undefined ? '' : '약 '}${turn}°뿐이라 튀어 보입니다`, [{ n: '크기를 다르게', act: 'view.size', args: { id: t.id, k: 1.45 } }]);
    else { const size = Math.abs(Math.log2(B.h / A.h)); if (t.one && size > 0.042 && size < 0.23 && t.joined) add('thirty', '크기만 조금 바뀌어 튀어 보입니다', [{ n: '더 크게 바꾸기', act: 'view.size', args: { id: t.id, k: 1.4 } }]); }
    if (t.set && t.flow && overAxis(A, B, t.mate, t.deg)) add('axis', `카메라가 무대 반대편으로 넘어갑니다(${turn}°). 좌우가 뒤바뀌어 보입니다`, [wide]);
  }
  if (!t.set && !t.one && t.strict) { const l = R.poseDiff(A.pose, B.pose, 40).slice(0, 2); if (l.length > 1) add('pose', l.map(x => `${x.what} ${x.from} → ${x.to}`).join(', ')); }
  return o;
}
