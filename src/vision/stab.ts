/** 카메라 경로에서 화면 보정 행렬을 만든다. 경로 M(i)는 기준 화면의 정규화 좌표를 i번 화면의 좌표로 옮긴다(행 우선 3×3). */
import type { MatTrack } from '../render/bank.ts';
import { ID, type M3, homography, mapP, minv, mmul, similarity } from '../core/mat.ts';
export type Kind = 'shift' | 'sim' | 'affine' | 'persp';
export interface StabOpt { kind: Kind; /** 부드럽게 하는 폭(프레임). 0이면 기준 화면에 고정 */ win: number; ref: number; k: number; asp: number; border: 'fill' | 'crop' | 'none'; cover: boolean }
export const rowM = (d: ArrayLike<number>, o = 0): M3 => [d[o]!, d[o + 3]!, d[o + 6]!, d[o + 1]!, d[o + 4]!, d[o + 7]!, d[o + 2]!, d[o + 5]!, d[o + 8]!];
export const toRow = (m: M3): number[] => { const w = m[8]!; return [m[0]!, m[3]!, m[6]!, m[1]!, m[4]!, m[7]!, m[2]!, m[5]!, m[8]!].map(v => v / w); };
const CN: [number, number][] = [[0, 0], [1, 0], [1, 1], [0, 1]];
/** 네 모서리의 이동을 허용한 움직임 종류로 줄인다. */
export function fitKind(q: [number, number][], kind: Kind, asp: number): M3 {
  if (kind === 'persp') return homography(CN, q) ?? ID; if (kind === 'shift') { let x = 0, y = 0; q.forEach((p, i) => { x += (p[0] - CN[i]![0]) / 4; y += (p[1] - CN[i]![1]) / 4; }); return [1, 0, 0, 0, 1, 0, x, y, 1]; }
  if (kind === 'sim') { const a = CN.map(p => [p[0] * asp, p[1]] as [number, number]), b = q.map(p => [p[0] * asp, p[1]] as [number, number]); const cx = b.reduce((s, p) => s + p[0], 0) / 4, cy = b.reduce((s, p) => s + p[1], 0) / 4, ax = asp / 2, ay = 0.5; let c = 0, s = 0, n = 0; for (let i = 0; i < 4; i++) { const u = a[i]![0] - ax, v = a[i]![1] - ay, x = b[i]![0] - cx, y = b[i]![1] - cy; c += u * x + v * y; s += u * y - v * x; n += u * u + v * v; } c /= n; s /= n; const m: M3 = [c, s, 0, -s, c, 0, cx - c * ax + s * ay, cy - s * ax - c * ay, 1]; return mmul([1 / asp, 0, 0, 0, 1, 0, 0, 0, 1], m, [asp, 0, 0, 0, 1, 0, 0, 0, 1]); }
  const x = (k: 0 | 1, i: number) => q[i]![k]; const col = (k: 0 | 1): [number, number, number] => [(x(k, 1) - x(k, 0) + x(k, 2) - x(k, 3)) / 2, (x(k, 3) - x(k, 0) + x(k, 2) - x(k, 1)) / 2, (x(k, 0) + x(k, 1) + x(k, 2) + x(k, 3)) / 4]; const a = col(0), b = col(1); return [a[0], b[0], 0, a[1], b[1], 0, a[2] - a[0] / 2 - a[1] / 2, b[2] - b[0] / 2 - b[1] / 2, 1];
}
/** 프레임마다의 보정 행렬(원본 좌표 → 보정된 원본 좌표)과 빈 모서리를 없애는 확대율 */
export function stabilize(t: MatTrack, o: StabOpt): { m: M3[]; zoom: number } {
  const n = t.n, P: [number, number][][] = []; const ref = Math.max(0, Math.min(n - 1, o.ref)), R = minv(rowM(t.m, ref * 9)); const path: M3[] = []; for (let i = 0; i < n; i++) { const m = mmul(rowM(t.m, i * 9), o.win > 0 ? ID : R); path.push(m); P.push(CN.map(p => mapP(m, p[0], p[1]))); }
  // 창 안의 직선 맞춤. 기울기는 잡음보다 뚜렷할 때만 인정해, 멈춰 찍은 화면은 양 끝에서도 완전히 멈춘다.
  const goal: [number, number][][] = []; const rad = Math.ceil(o.win * 1.5), sg = Math.max(o.win / 2, 0.3); for (let i = 0; i < n; i++) { if (o.win <= 0) { goal.push(CN); continue; } const a = Math.max(0, i - rad), b = Math.min(n - 1, i + rad); let w = 0, mx = 0; const g: number[] = []; for (let j = a; j <= b; j++) { const q = Math.exp((-(j - i) * (j - i)) / (2 * sg * sg)); g.push(q); w += q; mx += q * j; } mx /= w; goal.push(CN.map((_, z) => [0, 1].map(k => { let my = 0; for (let j = a; j <= b; j++) my += g[j - a]! * P[j]![z]![k]!; my /= w; let sxx = 0, sxy = 0, syy = 0; for (let j = a; j <= b; j++) { const u = j - mx, v = P[j]![z]![k]! - my; sxx += g[j - a]! * u * u; sxy += g[j - a]! * u * v; syy += g[j - a]! * v * v; } if (sxx < 1e-9) return my; const sl = sxy / sxx, rv = Math.max(0, syy - sl * sxy) / w, vs = (rv * w) / sxx / Math.max(1, w - 2); return my + sl * (i - mx) * ((sl * sl) / (sl * sl + 9 * vs + 1e-18)); }) as [number, number])); }
  const out: M3[] = []; for (let i = 0; i < n; i++) { const inv = minv(path[i]!); const c0 = CN.map((_, z) => mapP(homography(CN, goal[i]!) ?? ID, ...mapP(inv, CN[z]![0], CN[z]![1]))); let c = fitKind(c0, o.kind, o.asp); if (o.k < 1) c = fitKind(CN.map(p => { const q = mapP(c, p[0], p[1]); return [p[0] + (q[0] - p[0]) * o.k, p[1] + (q[1] - p[1]) * o.k] as [number, number]; }), o.kind, o.asp); out.push(c); }
  let zoom = 1; if (o.cover) for (const m of out) zoom = Math.max(zoom, coverZoom(m)); return { m: out, zoom: Math.min(zoom, 3) };
}
/** 보정 뒤 빈 모서리가 없도록 필요한 가운데 기준 확대율 */
export function coverZoom(m: M3): number { const inv = minv(m); let lo = 1, hi = 1; const ok = (z: number) => CN.every(p => { const q = mapP(inv, 0.5 + (p[0] - 0.5) / z, 0.5 + (p[1] - 0.5) / z); return q[0] >= -1e-6 && q[1] >= -1e-6 && q[0] <= 1.000001 && q[1] <= 1.000001; }); if (ok(1)) return 1; while (!ok(hi) && hi < 8) hi *= 1.3; for (let i = 0; i < 24; i++) { const c = (lo + hi) / 2; if (ok(c)) hi = c; else lo = c; } return hi; }
/** 각속도(rad/s, x·y·z)를 적분해 프레임마다의 화면 이동 행렬로 바꾼다. pts는 초, off는 영상보다 자이로가 늦은 시간(초), f는 세로 길이 기준 초점거리 */
export function gyroPath(w: ArrayLike<number>, rate: number, pts: readonly number[], o: { off?: number; f: number; asp: number }): MatTrack {
  const n = Math.floor(w.length / 3), q: number[][] = [[1, 0, 0, 0]]; const mul = (a: number[], b: number[]) => [a[0]! * b[0]! - a[1]! * b[1]! - a[2]! * b[2]! - a[3]! * b[3]!, a[0]! * b[1]! + a[1]! * b[0]! + a[2]! * b[3]! - a[3]! * b[2]!, a[0]! * b[2]! - a[1]! * b[3]! + a[2]! * b[0]! + a[3]! * b[1]!, a[0]! * b[3]! + a[1]! * b[2]! - a[2]! * b[1]! + a[3]! * b[0]!];
  for (let i = 0; i < n - 1; i++) { const v = [0, 1, 2].map(k => (w[i * 3 + k]! + w[i * 3 + 3 + k]!) / 2), a = Math.hypot(...v) / rate, s = a > 1e-12 ? Math.sin(a / 2) / (a * rate) : 0.5 / rate; q.push(mul(q[i]!, [Math.cos(a / 2), v[0]! * s, v[1]! * s, v[2]! * s])); }
  const at = (t: number): number[] => { const x = Math.max(0, Math.min(n - 1, t * rate)), i = Math.min(n - 2, Math.floor(x)), f = x - i, a = q[Math.max(0, i)]!, b = q[Math.max(0, i) + 1] ?? a; const d = a.reduce((s, v, k) => s + v * b[k]!, 0) < 0 ? -1 : 1; const r = a.map((v, k) => v * (1 - f) + d * b[k]! * f), L = Math.hypot(...r); return r.map(v => v / L); };
  const m = new Float64Array(pts.length * 9), K: M3 = [o.f / o.asp, 0, 0, 0, o.f, 0, 0.5, 0.5, 1], Ki = minv(K), q0 = at((pts[0] ?? 0) + (o.off ?? 0)); pts.forEach((t, i) => { const c = at(t + (o.off ?? 0)), r = mul([c[0]!, -c[1]!, -c[2]!, -c[3]!], q0); const [a, b, d, e] = r as [number, number, number, number]; const R: M3 = [1 - 2 * (d * d + e * e), 2 * (b * d + a * e), 2 * (b * e - a * d), 2 * (b * d - a * e), 1 - 2 * (b * b + e * e), 2 * (d * e + a * b), 2 * (b * e + a * d), 2 * (d * e - a * b), 1 - 2 * (b * b + d * d)]; m.set(toRow(mmul(K, R, Ki)), i * 9); }); return { kind: 'mat', n: pts.length, m };
}
/** 바닥선 두 점(화소)에서 수평을 맞추는 회전각(도, 시계 방향 +) */
export const levelAngle = (a: [number, number], b: [number, number]): number => { let d = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI; if (d > 90) d -= 180; if (d < -90) d += 180; return -d; };
/** 회전한 화면이 칸을 가득 채우는 배율 */
export const fillScale = (deg: number, w: number, h: number): number => { const a = (Math.abs(deg) * Math.PI) / 180, c = Math.abs(Math.cos(a)), s = Math.abs(Math.sin(a)); return Math.max(c + (s * h) / w, c + (s * w) / h); };
void similarity;
