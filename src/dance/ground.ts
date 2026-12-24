/** 사람마다 딛고 선 바닥의 높이(화면 비율). 그림자와 반사가 발밑에서 시작되게 한다. */
import { bodyOf, readRoom } from '../vision/room.ts'; import type { PoseTrack } from '../render/bank.ts'; import { conf, pt } from './pose.ts'; import { fromFloor, walk } from './formation.ts';
/** 한 장에서 보이는 발 가운데 가장 아래. 발이 안 보이면 -1 */ const lowest = (b: ReturnType<typeof bodyOf>, i: number): number => { let y = -1; for (const k of [29, 30, 31, 32, 27, 28]) if (conf(b, i, k) > 0.3) y = Math.max(y, pt(b, i, k)[1]); return y; };
const made = new WeakMap<PoseTrack, Map<number, { a: number; y: Float32Array }>>();
/** 장마다의 바닥선. 몸이 선 바닥 자리를 화면에 되비춘 줄과 지금 가장 낮은 발 가운데 아래쪽을 쓴다. 뛰어오르면 발은 올라가지만 몸이 선 바닥은 그대로라 줄이 따라 올라가지 않는다. */
export function groundLines(d: PoseTrack, fps: number, aspect: number): Map<number, { a: number; y: Float32Array }> {
  let r = made.get(d); if (r) return r; r = new Map(); const room = readRoom(d.people, fps, aspect, null);
  for (const p of d.people) { const b = bodyOf(p, fps, aspect), N = b.n, W = room.floor.ok ? walk(room.floor, b) : null, low = Float32Array.from({ length: N }, (_, i) => lowest(b, i)), R = Math.round(fps * 0.4), g = new Float32Array(N), h = new Float32Array(N);
    for (let i = 0; i < N; i++) { let y: number; if (W) y = fromFloor(room.floor, W[i]![0], W[i]![1])[1]; else { /* 바닥을 재지 못한 짧은 영상: 앞뒤 0.4초의 가장 낮은 발. 먼 순간일수록 조금씩 덜 믿는다 */ y = -1; for (let q = -R; q <= R; q++) { const v = low[Math.max(0, Math.min(N - 1, i + q))]!; if (v >= 0) y = Math.max(y, v - (Math.abs(q) / fps) * 0.075); } } g[i] = Math.max(y, low[i]!); h[i] = Math.max(0, g[i]! - pt(b, i, 0)[1]); }
    /* 발을 바꿔 디딜 때 튀지 않게 고르고, 발 관절에서 신발 바닥까지(키의 2%)를 더한다 */ const s = fps * 0.045, Q = Math.ceil(s * 2.5), o = new Float32Array(N); for (let i = 0; i < N; i++) { let v = 0, t = 0, w = 0; for (let q = -Q; q <= Q; q++) { const k = Math.max(0, Math.min(N - 1, i + q)), e = Math.exp((-q * q) / (2 * s * s)); v += g[k]! * e; t += h[k]! * e; w += e; } o[i] = v / w + (t / w) * 0.02; } r.set(p.id, { a: p.a, y: o }); }
  made.set(d, r); return r;
}
/** 그 장에서 그 사람(0이거나 없으면 첫 사람)의 바닥선. 화면에 없으면 null */
export function groundAt(d: PoseTrack, person: number, i: number, fps = 30, aspect = 16 / 9): number | null { const m = groundLines(d, fps, aspect), g = m.get(person) ?? m.values().next().value; if (!g) return null; const k = Math.round(i) - g.a; return k < 0 || k >= g.y.length ? null : g.y[k]!; }
