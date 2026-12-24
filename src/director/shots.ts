/** 완성된 영상에서 컷 자리를 찾는다 (N23). 장면 차이를 재고, 주변보다 뚜렷하게 튀는 곳만 컷으로 본다. */
/** 작은 그림(RGB 바이트, w×h) 두 장의 차이: 자리마다의 차이와 색 분포 차이를 함께 본다. 0..1 */
export function apartPics(a: ArrayLike<number>, b: ArrayLike<number>, w: number, h: number, ch = 4): number {
  const n = w * h; let s = 0; const H = 48, ha = new Float32Array(H), hb = new Float32Array(H);
  // 조금 움직여도 같은 장면으로 보도록 한 칸씩 밀어 본 값 가운데 가장 작은 차이를 쓴다.
  const g = (p: ArrayLike<number>, x: number, y: number, k: number) => p[(y * w + x) * ch + k]!; for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) { let m = Infinity; for (const [dx, dy] of NEAR) { let d = 0; for (let k = 0; k < 3; k++) d += Math.abs(g(a, x, y, k) - g(b, x + dx!, y + dy!, k)); if (d < m) m = d; } s += m; }
  for (let i = 0; i < n; i++) for (let k = 0; k < 3; k++) { ha[k * 16 + (a[i * ch + k]! >> 4)]!++; hb[k * 16 + (b[i * ch + k]! >> 4)]!++; } let d = 0; for (let i = 0; i < H; i++) d += Math.abs(ha[i]! - hb[i]!); return Math.min(1, 0.6 * (s / ((w - 2) * (h - 2) * 3 * 60)) + 0.4 * (d / (n * 6)) * 1.6);
}
const NEAR = [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1]];
/** 두 작은 그림의 짜임(밝기의 로그 기울기)이 얼마나 같은가 −1..1. 조명만 바뀌면 1에 가깝고 다른 장면이면 0에 가깝다. */
export function sameShape(a: ArrayLike<number>, b: ArrayLike<number>, w: number, h: number, ch = 4): number {
  const L = (p: ArrayLike<number>): Float32Array => { const o = new Float32Array(w * h); for (let i = 0; i < w * h; i++) o[i] = Math.log(12 + p[i * ch]! * 0.3 + p[i * ch + 1]! * 0.59 + p[i * ch + 2]! * 0.11); return o; }, A = L(a), B = L(b); let best = -1;
  /* 카메라가 조금 움직였을 수 있으니 한 칸씩 밀어 본 값 가운데 가장 큰 값 */ for (const [dx, dy] of NEAR) { let s = 0, m = 0, n = 0; for (let y = 2; y < h - 2; y++) for (let x = 2; x < w - 2; x++) { const i = y * w + x, j = (y + dy!) * w + x + dx!, ax = A[i + 1]! - A[i - 1]!, ay = A[i + w]! - A[i - w]!, bx = B[j + 1]! - B[j - 1]!, by = B[j + w]! - B[j - w]!; s += ax * bx + ay * by; m += ax * ax + ay * ay; n += bx * bx + by * by; } best = Math.max(best, s / Math.sqrt(Math.max(1e-9, m * n))); } return best;
}
/** 바로 앞 장과의 차이 d(0~255)가 무엇 때문인가. usual: 평소의 차이, shape: 두 장의 짜임이 닮은 정도. 조명이 확 바뀐 것은 장면이 바뀐 것이 아니고, 같은 방을 비슷한 밝기로 찍은 두 장면은 화소 차이가 작아도 짜임이 전혀 다르다 */
export function turnOf(d: number, usual: number, shape: () => number): 'cut' | 'light' | null { if (d <= 8 || d <= usual * 4) return null; const s = shape(); return s < (d > 16 ? 0.5 : 0.25) ? 'cut' : d > 16 ? 'light' : null; }
/** 빈 배경을 따로 만들 구간의 경계: 장면이 바뀐 자리와, 조명이 바뀐 뒤 그대로 머문 자리. 번쩍이다 돌아오는 조명(앞뒤가 least보다 짧음)에서는 나누지 않는다 */
export function lightCuts(cuts: readonly number[], lit: readonly number[], n: number, least: number): number[] { const all = [...new Set([0, ...cuts, ...lit, n])].sort((a, b) => a - b), hard = new Set([0, ...cuts, n]); return all.filter((x, i) => hard.has(x) || (x - all[i - 1]! >= least && all[i + 1]! - x >= least)); }
/** 차이 값의 줄에서 컷을 고른다. i번 값은 i−1번과 i번 장 사이의 차이다. 돌려주는 값은 새 장면의 첫 장 번호 */
export function cutsFrom(d: ArrayLike<number>, o: { min?: number; gap?: number; win?: number } = {}): number[] {
  const n = d.length, W = o.win ?? 12, floor = o.min ?? 0.11, gap = o.gap ?? 4, out: number[] = []; for (let i = 1; i < n; i++) { const v = d[i]!; if (v < floor) continue; const r: number[] = []; let top = true; for (let k = Math.max(1, i - W); k <= Math.min(n - 1, i + W); k++) { if (k === i) continue; if (Math.abs(k - i) <= 2 && d[k]! > v) top = false; r.push(d[k]!); } if (!top || !r.length) continue; r.sort((a, b) => a - b); const med = r[r.length >> 1]!, hi = r[Math.floor(r.length * 0.86)]!; if (v < med * 3 + 0.05 || v < hi * 1.7 + 0.02) { if (v < 0.5 || v < hi * 1.25) continue; } if (out.length && i - out[out.length - 1]! < gap) { if (v > d[out[out.length - 1]!]!) out[out.length - 1] = i; continue; } out.push(i); }
  return out;
}
/** 번쩍임(한두 장만 밝다가 제자리로 돌아옴)은 컷이 아니다. pics는 필요한 장만 꺼내 준다. */
export function dropFlashes(cuts: readonly number[], pair: (a: number, b: number) => number, n: number): number[] { return cuts.filter(c => { for (const k of [1, 2, 3]) { const b = c + k; if (b >= n || c - 1 < 0) break; if (pair(c - 1, b) < 0.07) return false; } return true; }).filter((c, i, l) => { const p = l[i - 1]; return !(p !== undefined && c - p <= 3 && pair(p - 1, c) < 0.07); }); }
/** 찾은 컷이 정답과 얼마나 맞는가 */
export function cutScoreOf(gt: readonly number[], pr: readonly number[], tol = 1): { f1: number; miss: number[]; extra: number[] } { const used = new Set<number>(), miss: number[] = []; for (const g of gt) { let b = -1, e = tol + 1; pr.forEach((p, i) => { const q = Math.abs(p - g); if (!used.has(i) && q < e) { e = q; b = i; } }); if (b < 0) miss.push(g); else used.add(b); } const extra = pr.filter((_, i) => !used.has(i)), tp = used.size; return { f1: gt.length || pr.length ? (2 * tp) / (gt.length + pr.length) : 1, miss, extra }; }
