/** 지운 자리 메우기(N71)의 앞뒤 손질: 칠한 자리를 ‘꼭 지울 곳’과 ‘남겨도 되는 둘레’로 나누고, 그 언저리만 잘라 엔진(fill.rs)에 맡긴다. */
import { type Kernel, out } from '../core/kernel.ts'; import type { M3 } from '../core/mat.ts'; import type { Patch } from '../render/bank.ts';
export interface Hole { /** 화면(RGBA 0–255) */ px: Uint8Array; w: number; h: number; /** 칠한 자리(0이 아니면 그 자리) */ hole: ArrayLike<number>; /** 칠한 테두리에서 이만큼(화소) 안쪽은 꼭 지운다. 그 바깥은 옆 물건을 자르지 않게 남겨도 된다 */ deep: number; /** 보고 베끼면 안 되는 자리(그 앞에 선 사람, 함께 지울 다른 물건) */ bad?: ArrayLike<number> | null; /** bad를 더 넓힐 만큼(화소) */ grow?: number }
export interface Fill { d: Patch; /** 이음매의 어긋남(0–255) */ err: number; /** 베낄 데가 없어 둘레 색으로만 메운 비율 */ soft: number }
/** 0이 아닌 곳의 안쪽 깊이(화소). 화면 끝은 테두리로 치지 않는다 */
function depth(m: Uint8Array, w: number, h: number): Float32Array { const d = new Float32Array(w * h); for (let i = 0; i < d.length; i++) d[i] = m[i] ? 1e6 : 0; const near = (i: number, j: number, s: number): void => { if (d[j]! + s < d[i]!) d[i] = d[j]! + s; }; for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const i = y * w + x; if (x) near(i, i - 1, 1); if (y) { near(i, i - w, 1); if (x) near(i, i - w - 1, 1.414); if (x < w - 1) near(i, i - w + 1, 1.414); } } for (let y = h - 1; y >= 0; y--) for (let x = w - 1; x >= 0; x--) { const i = y * w + x; if (x < w - 1) near(i, i + 1, 1); if (y < h - 1) { near(i, i + w, 1); if (x) near(i, i + w - 1, 1.414); if (x < w - 1) near(i, i + w + 1, 1.414); } } return d; }
type Area = [x0: number, y0: number, x1: number, y1: number];
/** 메울 자리(hole)와 그 언저리(box). 화소, 끝은 빼고 센다. 언저리는 넉넉히 잡되, 너무 크면 엔진의 기억이 모자라므로 넓이를 묶는다 */
export function around(m: ArrayLike<number>, w: number, h: number): { hole: Area; box: Area } | null {
  let x0 = w, y0 = h, x1 = -1, y1 = -1; for (let y = 0; y < h; y++) for (let u = 0; u < w; u++) if (m[y * w + u]) { x0 = Math.min(x0, u); x1 = Math.max(x1, u); y0 = Math.min(y0, y); y1 = y; } if (x1 < 0) return null;
  const side = Math.max(x1 - x0, y1 - y0) + 1; let mg = Math.max(0.085 * Math.max(w, h), 1.3 * side), box: Area = [0, 0, w, h]; for (let t = 0; t < 12; t++, mg *= 0.8) { box = [Math.max(0, Math.floor(x0 - mg)), Math.max(0, Math.floor(y0 - mg)), Math.min(w, Math.ceil(x1 + 1 + mg)), Math.min(h, Math.ceil(y1 + 1 + mg))]; if ((box[2] - box[0]) * (box[3] - box[1]) <= 1.3e6) break; } return { hole: [x0, y0, x1 + 1, y1 + 1], box };
}
/** 40이 넘는 곳을 g화소 넓힌다(0/255) */
export function fat(m: ArrayLike<number>, w: number, h: number, g: number): Uint8Array {
  const t = new Uint8Array(w * h), o = new Uint8Array(w * h); for (let y = 0; y < h; y++) { let last = -1e9; for (let u = -g; u < w; u++) { const q = u + g; if (q < w && q >= 0 && m[y * w + q]! > 40) last = q; if (u >= 0 && last >= u - g) t[y * w + u] = 1; } } for (let u = 0; u < w; u++) { let last = -1e9; for (let y = -g; y < h; y++) { const q = y + g; if (q < h && q >= 0 && t[q * w + u]) last = q; if (y >= 0 && last >= y - g) o[y * w + u] = 255; } } return o;
}
/** 여러 장의 같은 자리를 한 장 위에 모은다. 기준 장에서 사람에 가린 데는 다른 장에서 가져오고, 물건이 있던 본래 모습을 사람 없이 그린다. 장마다 다른 빛은 여섯 칸씩 나눈 네모에서 견주어 맞춘다 */
export class Stack {
  readonly w: number; readonly h: number; readonly box: Readonly<Area>; private l: Uint8Array[] = [];
  constructor(w: number, h: number, box: Readonly<Area>) { this.w = w; this.h = h; this.box = box; }
  /** 처음 더하는 장이 기준이다. bad: 보면 안 되는 자리(사람), to: 기준 장의 자리를 이 장의 자리로 옮기는 행렬(원본 비율) */
  add(px: Uint8Array, bad: ArrayLike<number> | null, to: M3 | null = null): void {
    const { w, h } = this, [a, b, c, e] = this.box, n = c - a, m = e - b, o = new Uint8Array(n * m * 4), [m0, m1, m2, m3, m4, m5, m6, m7, m8] = (to ?? [1, 0, 0, 0, 1, 0, 0, 0, 1]) as [number, number, number, number, number, number, number, number, number]; this.l.push(o);
    for (let y = 0, i = 0; y < m; y++) for (let x = 0; x < n; x++, i += 4) {
      if (!to) { const j = (y + b) * w + x + a; if (bad?.[j]) continue; o[i] = px[j * 4]!; o[i + 1] = px[j * 4 + 1]!; o[i + 2] = px[j * 4 + 2]!; o[i + 3] = 255; continue; }
      const X = (x + a + 0.5) / w, Y = (y + b + 0.5) / h, d = m2 * X + m5 * Y + m8, u = ((m0 * X + m3 * Y + m6) / d) * w - 0.5, v = ((m1 * X + m4 * Y + m7) / d) * h - 0.5, U = Math.floor(u), V = Math.floor(v); if (!(U >= 0 && V >= 0 && U < w - 1 && V < h - 1)) continue; const j = V * w + U; if (bad && (bad[j] || bad[j + 1] || bad[j + w] || bad[j + w + 1])) continue; const fu = u - U, fv = v - V, p = j * 4, q = p + w * 4; for (let k = 0; k < 3; k++) o[i + k] = Math.round((px[p + k]! * (1 - fu) + px[p + 4 + k]! * fu) * (1 - fv) + (px[q + k]! * (1 - fu) + px[q + 4 + k]! * fu) * fv); o[i + 3] = 255;
    }
  }
  /** 기준 장의 px(RGBA)와 bad를 그 네모 안에서 고쳐 쓰고, 본래 모습을 돌려준다(네모 크기의 RGBA, 알파 0은 모르는 곳) */
  done(px: Uint8Array, bad: Uint8Array): Uint8Array {
    const { w } = this, [a, b, c, e] = this.box, n = c - a, m = e - b, G = 6, N = n * m, base = this.l[0]!, ln = new Float32Array(256).map((_, i) => Math.log(i + 6)), mid = (l: number[]): number => { l.sort((x, y) => x - y); return l[l.length >> 1]!; }, use: { o: Uint8Array; g: Float32Array; far: number }[] = [];
    for (const o of this.l.slice(1)) { /* 칸마다 이 장이 기준 장보다 얼마나 어두운가 */ const cell: number[][] = Array.from({ length: G * G * 3 }, () => []); for (let y = 1; y < m; y += 3) for (let x = 1; x < n; x += 3) { const i = (y * n + x) * 4; if (!base[i + 3] || !o[i + 3]) continue; const z = (Math.floor((y * G) / m) * G + Math.floor((x * G) / n)) * 3; for (let k = 0; k < 3; k++) cell[z + k]!.push(ln[base[i + k]!]! - ln[o[i + k]!]!); }
      const all = [0, 1, 2].map(k => { const l = cell.filter((_, i) => i % 3 === k).flat(); return l.length < 60 ? null : mid(l); }); if (all.some(v => v === null)) continue; const g = new Float32Array(G * G * 3); for (let i = 0; i < g.length; i++) g[i] = Math.exp(cell[i]!.length < 40 ? all[i % 3]! : mid(cell[i]!));
      let far = 0, cnt = 0; for (let y = 1; y < m; y += 3) for (let x = 1; x < n; x += 3) { const i = (y * n + x) * 4; if (!base[i + 3] || !o[i + 3]) continue; const z = (Math.floor((y * G) / m) * G + Math.floor((x * G) / n)) * 3; for (let k = 0; k < 3; k++) far += Math.abs((o[i + k]! + 6) * g[z + k]! - 6 - base[i + k]!); cnt += 3; } use.push({ o, g, far: far / cnt }); }
    /* 자리가 잘 맞지 않는 장(가려진 동안 어림한 길)은 뺀다 */ const best = Math.min(Infinity, ...use.map(u => u.far)), good = use.filter(u => u.far < Math.max(9, best * 2.2)), was = new Uint8Array(N * 4), v = [new Float32Array(good.length + 1), new Float32Array(good.length + 1), new Float32Array(good.length + 1)], at = (g: Float32Array, x: number, y: number, k: number): number => { const u = Math.max(0, Math.min(G - 1.001, ((x + 0.5) * G) / n - 0.5)), t = Math.max(0, Math.min(G - 1.001, ((y + 0.5) * G) / m - 0.5)), i = Math.floor(u), j = Math.floor(t), p = (j * G + i) * 3 + k, fu = u - i, ft = t - j; return (g[p]! * (1 - fu) + g[p + 3]! * fu) * (1 - ft) + (g[p + G * 3]! * (1 - fu) + g[p + G * 3 + 3]! * fu) * ft; };
    for (let y = 0, i = 0; y < m; y++) for (let x = 0; x < n; x++, i += 4) { let cnt = 0; if (base[i + 3]) { for (let k = 0; k < 3; k++) v[k]![0] = base[i + k]!; cnt = 1; } for (const { o, g } of good) { if (!o[i + 3]) continue; for (let k = 0; k < 3; k++) { const l = v[k]!, z = (o[i + k]! + 6) * at(g, x, y, k) - 6; let q = cnt; while (q > 0 && l[q - 1]! > z) { l[q] = l[q - 1]!; q--; } l[q] = z; } cnt++; } if (!cnt) continue;
      const j = (y + b) * w + x + a, fresh = !base[i + 3]; for (let k = 0; k < 3; k++) { const l = v[k]!, z = Math.max(0, Math.min(255, Math.round(cnt % 2 ? l[cnt >> 1]! : (l[cnt / 2 - 1]! + l[cnt / 2]!) / 2))); was[i + k] = z; if (fresh) px[j * 4 + k] = z; } was[i + 3] = 255; if (fresh) bad[j] = 0; }
    return was;
  }
  /** 본래 모습에서 메운 그림과 같은 네모만 */ cut(was: Uint8Array, d: Patch): Uint8Array { const [a, b, c] = this.box, n = c - a, X = Math.round(d.box[0] * this.w) - a, Y = Math.round(d.box[1] * this.h) - b, o = new Uint8Array(d.w * d.h * 4); for (let y = 0; y < d.h; y++) o.set(was.subarray(((y + Y) * n + X) * 4, ((y + Y) * n + X + d.w) * 4), y * d.w * 4); return o; }
}
/** 칠한 자리를 둘레와 이어지게 메운 그림. 가져올 데가 없으면 null */
export function fillIn(k: Kernel, x: Hole): Fill | null {
  const { w, h } = x, z = around(x.hole, w, h); if (!z) return null; const [x0, y0, x1, y1] = z.hole, [a, b, c, e] = z.box, side = Math.max(x1 - x0, y1 - y0);
  const W = c - a, H = e - b, px = new Uint8Array(W * H * 4), hole = new Uint8Array(W * H), no = new Uint8Array(W * H), g = Math.round(x.grow ?? 0); for (let y = 0; y < H; y++) { const i = (y + b) * w + a; px.set(x.px.subarray(i * 4, (i + W) * 4), y * W * 4); for (let u = 0; u < W; u++) hole[y * W + u] = x.hole[i + u] ? 1 : 0; }
  if (x.bad) { const t = g ? fat(x.bad, w, h, g) : x.bad; for (let y = 0; y < H; y++) for (let u = 0; u < W; u++) if (t[(y + b) * w + u + a]! > 40) no[y * W + u] = 1; }
  const d = depth(hole, W, H); let top = 0; for (const v of d) if (v < 1e6 && v > top) top = v; const deep = Math.max(1, Math.min(x.deep, (top || 1) * 0.6)); for (let i = 0; i < d.length; i++) if (hole[i]) hole[i] = d[i]! >= deep ? 255 : Math.max(1, Math.min(254, Math.round((d[i]! / deep) * 254)));
  const res = new Uint8Array(W * H * 4), info = new Float32Array(3), err = k.call('fill_in', px, W, H, hole, no, out(res), out(info)); if (!(err >= 0) || info[1]! > 0.6) return null;
  /* 메운 자리와 그 둘레만 남긴다. 둘레는 다른 장의 빛을 견줄 때 쓴다 */ const r = Math.ceil(Math.max(14, side * 0.22)), X0 = Math.max(0, x0 - a - r), Y0 = Math.max(0, y0 - b - r), X1 = Math.min(W, x1 - a + r), Y1 = Math.min(H, y1 - b + r), n = X1 - X0, m = Y1 - Y0, o = new Uint8Array(n * m * 4); for (let y = 0; y < m; y++) o.set(res.subarray(((y + Y0) * W + X0) * 4, ((y + Y0) * W + X1) * 4), y * n * 4);
  return { d: { kind: 'patch', w: n, h: m, px: o, box: [(X0 + a) / w, (Y0 + b) / h, (X1 + a) / w, (Y1 + b) / h] }, err, soft: info[1]! };
}
