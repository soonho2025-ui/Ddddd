/** 필요한 분석을 골라 돌리고 자료 번호를 돌려준다. */
import type { Studio } from './studio.ts'; import { type Clip, type Id, assetOf, uid } from '../core/model.ts'; import { cameraPath, brightness, trackPoints } from '../vision/analyze.ts'; import { srcAt, srcRange, pickFrame } from '../core/speed.ts';
/** 이 클립이 쓰는 원본 프레임 범위(앞뒤 여유 포함) */
export function usedRange(s: Studio, c: Clip, pad = 12): { from: number; to: number } { const f = s.player.host.store.frames(c.asset!)!; const [a, b] = srcRange(c.map); return { from: Math.max(0, pickFrame(f, a) - pad), to: Math.min(f.pts.length, pickFrame(f, Math.max(0, b - 1)) + pad + 1) }; }
export async function analyzeFor(s: Studio, kind: string, clip: Clip | null): Promise<Id | null> {
  const c = clip ?? s.target()?.clip ?? null, a = assetOf(s.doc.peek(), c?.asset); if (!c || !a || a.kind !== 'video') { s.say('영상 클립을 먼저 골라 주세요'); return null; } s.player.pause(); const r = usedRange(s, c);
  if (kind === 'mat') return s.task('카메라 움직임 분석', async t => { const d = await cameraPath(s.grab, s.lab, a.id, { ...r, progress: t.p, stop: t.stopped }); const id = uid('d'); s.setData(id, d, { kind: 'mat', asset: a.id, info: { name: `카메라 움직임 ${a.name.slice(0, 10)}`, ...d.info } }); if ((d.info?.conf ?? 1) < 0.4) s.say('배경 무늬가 적어 정확도가 낮을 수 있습니다'); return id; });
  if (kind === 'series') { const m = s.doc.peek().assets.find(x => x.audio && x.kind === 'audio') ?? a; const { bandsOf } = await import('./listen.ts'); return bandsOf(s, m); }
  if (kind === 'bright') return s.task('밝기 흐름 분석', async t => { const d = await brightness(s.grab, s.lab, a.id, 1, { ...r, progress: t.p, stop: t.stopped }); const id = uid('d'); s.setData(id, d, { kind: 'series', asset: a.id, info: { name: '밝기 흐름' } }); return id; });
  if (kind === 'point') return pickAndTrack(s, c);
  const { people } = await import('./people.ts'); return people(s, kind, c);
}
/** 화면에서 짚은 점을 앞뒤로 따라간다. */
export function pickAndTrack(s: Studio, c: Clip): Promise<Id | null> { return new Promise(ok => { s.say('따라갈 곳을 화면에서 짚어 주세요'); s.pick.value = { why: 'track', done: (p, T) => { s.pick.value = null; void (async () => { const a = assetOf(s.doc.peek(), c.asset)!, f = s.player.host.store.frames(a.id)!, at = pickFrame(f, srcAt(c.map, T - c.start).t); const q = s.toSource(c, p, T); if (!q) { s.say('클립 바깥을 짚었습니다', 'bad'); ok(null); return; } ok(await s.task('점 추적', async t => { const [d] = await trackPoints(s.grab, s.lab, a.id, [q], at, { ...usedRange(s, c), progress: t.p, stop: t.stopped }); const id = uid('d'), lost = d!.ok.reduce((x, y) => x + (y ? 0 : 1), 0); s.setData(id, d!, { kind: 'point', asset: a.id, info: { name: `점 추적 ${Object.keys(s.doc.peek().data).length + 1}` } }); if (lost > d!.n * 0.2) s.say('가려진 구간이 많습니다. 어긋난 곳은 직접 고쳐 주세요'); return id; })); })(); } }; }); }
