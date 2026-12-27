/** 손가락으로 칠한 획을 다루는 셈(N71): 빙 둘러 그렸는지, 어느 획들이 한 덩어리인지, 칠한 자리가 어느 화소인지. 점은 원본 비율, 길이는 원본 화소로 센다. */
import type { Dab } from '../fx/masks.ts'; import { coverage } from '../core/raster.ts'; import type { Limb } from '../dance/limbs.ts';
export type Box = [x0: number, y0: number, x1: number, y1: number];
/** 빙 둘러 그렸는가: 끝이 처음 근처로 돌아왔고, 갔다가 온 만큼은 길다. 조금 지나쳐 그려도 둘러 그린 것이다 */
export function looped(p: readonly (readonly number[])[], r: number, w: number, h: number): boolean {
  const n = p.length; if (n < 6) return false; const x = p.map(q => q[0]! * w), y = p.map(q => q[1]! * h), at = [0]; for (let i = 1; i < n; i++) at.push(at[i - 1]! + Math.hypot(x[i]! - x[i - 1]!, y[i]! - y[i - 1]!)); const len = at[n - 1]!, d = Math.hypot(Math.max(...x) - Math.min(...x), Math.max(...y) - Math.min(...y)); if (d < 5 * r || len < 1.8 * d) return false;
  let gap = Infinity; for (let i = 0; i < n && at[i]! < len * 0.25; i++) for (let j = n - 1; j > i && at[j]! > len * 0.75; j--) gap = Math.min(gap, Math.hypot(x[i]! - x[j]!, y[i]! - y[j]!)); return gap < Math.max(0.22 * d, 2.5 * r);
}
/** 획들을 둘러싼 네모(원본 비율). pad는 더 넓힐 만큼 */
export function boxOf(l: readonly Dab[], w: number, h: number, pad = 0): Box { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (const d of l) for (const [x, y] of d.p) { const a = (d.r + pad) / w, b = (d.r + pad) / h; x0 = Math.min(x0, x - a); x1 = Math.max(x1, x + a); y0 = Math.min(y0, y - b); y1 = Math.max(y1, y + b); } return [x0, y0, x1, y1]; }
const apart = (a: Box, b: Box): number => Math.hypot(Math.max(0, a[0] - b[2], b[0] - a[2]), Math.max(0, a[1] - b[3], b[1] - a[3]));
/** 같은 장에서 서로 닿거나 가까이 그은 획끼리 묶는다. many보다 많으면 가까운 묶음부터 합친다 */
export function bunches(l: readonly Dab[], w: number, h: number, many = 6): Dab[][] {
  const o: Dab[][] = l.map(d => [d]), box = (g: Dab[]): Box => boxOf(g, w, h, Math.max(w * 0.008, g[0]!.r * 0.5)), join = (lim: number): boolean => { let b: [number, number] | null = null, m = lim; for (let i = 0; i < o.length; i++) for (let j = i + 1; j < o.length; j++) { if (o[i]![0]!.f !== o[j]![0]!.f) continue; const d = apart(box(o[i]!), box(o[j]!)); if (d <= m) { m = d; b = [i, j]; } } if (!b) return false; o[b[0]]!.push(...o[b[1]]!); o.splice(b[1], 1); return true; };
  while (join(0)); while (o.length > many && join(Infinity)); return o;
}
/** 칠한 자리를 W×H 화면에 옮긴다(칠한 곳 255). more: 더 넓힐 만큼(원본 화소), to: 점을 다른 장의 자리로 옮기는 법 */
export function painted(l: readonly Dab[], w: number, W: number, H: number, more = 0, to: (x: number, y: number) => readonly [number, number] = (x, y) => [x, y]): Uint8Array {
  const o = new Uint8Array(W * H), k = W / w, cap = (ax: number, ay: number, bx: number, by: number, r: number): void => { const dx = bx - ax, dy = by - ay, L = dx * dx + dy * dy || 1e-9, R = r * r; for (let y = Math.max(0, Math.floor(Math.min(ay, by) - r)); y <= Math.min(H - 1, Math.ceil(Math.max(ay, by) + r)); y++) for (let x = Math.max(0, Math.floor(Math.min(ax, bx) - r)); x <= Math.min(W - 1, Math.ceil(Math.max(ax, bx) + r)); x++) { const px = x + 0.5 - ax, py = y + 0.5 - ay, t = Math.max(0, Math.min(1, (px * dx + py * dy) / L)); if ((px - dx * t) ** 2 + (py - dy * t) ** 2 <= R) o[y * W + x] = 255; } };
  for (const d of l) { if (d.e) continue; const z = d.p.map(q => { const v = to(q[0], q[1]); return [v[0] * W, v[1] * H] as [number, number]; }), r = Math.max(0.6, (d.r + more) * k); if (d.fill && z.length > 2) { const c = coverage([z], W, H); for (let i = 0; i < o.length; i++) if (c[i]! > 100) o[i] = 255; } if (z.length === 1) cap(z[0]![0], z[0]![1], z[0]![0], z[0]![1], r); for (let i = 1; i < z.length; i++) cap(z[i - 1]![0], z[i - 1]![1], z[i]![0], z[i]![1], r); if (d.fill && z.length > 2) cap(z[z.length - 1]![0], z[z.length - 1]![1], z[0]![0], z[0]![1], r); } return o;
}
/** 관절로 세운 몸(limbs.ts)이 가리는 화소. fat은 옷만큼 더 굵게 */
export function shade(l: readonly Limb[], W: number, H: number, fat = 1.15): Uint8Array {
  const o = new Uint8Array(W * H); for (const b of l) { const ax = b.x0 * H, ay = b.y0 * H, dx = (b.x1 - b.x0) * H, dy = (b.y1 - b.y0) * H, r0 = b.r0 * H * fat, r1 = b.r1 * H * fat, r = Math.max(r0, r1), L = dx * dx + dy * dy || 1e-9; for (let y = Math.max(0, Math.floor(Math.min(ay, ay + dy) - r)); y <= Math.min(H - 1, Math.ceil(Math.max(ay, ay + dy) + r)); y++) for (let x = Math.max(0, Math.floor(Math.min(ax, ax + dx) - r)); x <= Math.min(W - 1, Math.ceil(Math.max(ax, ax + dx) + r)); x++) { const px = x + 0.5 - ax, py = y + 0.5 - ay, t = Math.max(0, Math.min(1, (px * dx + py * dy) / L)), R = r0 + (r1 - r0) * t; if ((px - dx * t) ** 2 + (py - dy * t) ** 2 <= R * R) o[y * W + x] = 255; } } return o;
}
