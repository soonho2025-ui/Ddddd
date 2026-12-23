/** 3×3 행렬(열 우선 9개)과 2차원 맞춤 */
export type M3 = number[];
export const ID: M3 = [1, 0, 0, 0, 1, 0, 0, 0, 1];
export const mmul = (...ms: M3[]): M3 => ms.reduce((a, b) => { const r = new Array(9); for (let c = 0; c < 3; c++) for (let i = 0; i < 3; i++) r[c * 3 + i] = a[i]! * b[c * 3]! + a[3 + i]! * b[c * 3 + 1]! + a[6 + i]! * b[c * 3 + 2]!; return r; });
export function minv(m: M3): M3 { const [a, b, c, d, e, f, g, h, i] = m as [number, number, number, number, number, number, number, number, number]; const A = e * i - f * h, B = f * g - d * i, C = d * h - e * g, D = a * A + b * B + c * C; if (Math.abs(D) < 1e-18) return [0, 0, 0, 0, 0, 0, 0, 0, -1]; return [A, c * h - b * i, b * f - c * e, B, a * i - c * g, c * d - a * f, C, b * g - a * h, a * e - b * d].map(v => v / D); }
export const shift = (x: number, y: number): M3 => [1, 0, 0, 0, 1, 0, x, y, 1];
export const scaleM = (x: number, y = x): M3 => [x, 0, 0, 0, y, 0, 0, 0, 1];
/** 시계 방향이 +인 회전(y축이 아래를 향하는 화면 좌표). 각도는 도. */
export const rotM = (deg: number): M3 => { const a = (deg * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a); return [c, s, 0, -s, c, 0, 0, 0, 1]; };
export const about = (x: number, y: number, m: M3): M3 => mmul(shift(x, y), m, shift(-x, -y));
export const mapP = (m: M3, x: number, y: number): [number, number] => { const w = m[2]! * x + m[5]! * y + m[8]!; return [(m[0]! * x + m[3]! * y + m[6]!) / w, (m[1]! * x + m[4]! * y + m[7]!) / w]; };
/** (x,y) 부근에서 면적이 늘어나는 비율의 제곱근 */
export const zoomAt = (m: M3, x: number, y: number): number => { const [a, b] = mapP(m, x, y), [c, d] = mapP(m, x + 1, y), [e, f] = mapP(m, x, y + 1); return Math.sqrt(Math.abs((c - a) * (f - b) - (d - b) * (e - a))); };
/** 연립방정식 A x = b (부분 축 선택) */
export function solve(A: number[][], b: number[]): number[] | null { const n = b.length, M = A.map((r, i) => [...r, b[i]!]); for (let c = 0; c < n; c++) { let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(M[r]![c]!) > Math.abs(M[p]![c]!)) p = r; if (Math.abs(M[p]![c]!) < 1e-14) return null; [M[c], M[p]] = [M[p]!, M[c]!]; for (let r = 0; r < n; r++) if (r !== c) { const f = M[r]![c]! / M[c]![c]!; if (f) for (let k = c; k <= n; k++) M[r]![k]! -= f * M[c]![k]!; } } return M.map((r, i) => r[n]! / r[i]!); }
type P = readonly [number, number];
/** 네 점 이상의 대응으로 사영 변환을 구한다(정규화 최소제곱). */
export function homography(a: readonly P[], b: readonly P[]): M3 | null {
  const norm = (p: readonly P[]) => { const n = p.length, mx = p.reduce((s, q) => s + q[0], 0) / n, my = p.reduce((s, q) => s + q[1], 0) / n; const d = p.reduce((s, q) => s + Math.hypot(q[0] - mx, q[1] - my), 0) / n || 1, k = Math.SQRT2 / d; return { m: mmul(scaleM(k), shift(-mx, -my)), p: p.map(q => [(q[0] - mx) * k, (q[1] - my) * k] as P) }; };
  const A = norm(a), B = norm(b), N = Array.from({ length: 8 }, () => new Array(8).fill(0)), r = new Array(8).fill(0); A.p.forEach(([x, y], i) => { const [u, v] = B.p[i]!; for (const [row, t] of [[[x, y, 1, 0, 0, 0, -u * x, -u * y], u], [[0, 0, 0, x, y, 1, -v * x, -v * y], v]] as [number[], number][]) for (let j = 0; j < 8; j++) { r[j] += row[j]! * t; for (let k = 0; k < 8; k++) N[j]![k] += row[j]! * row[k]!; } });
  const h = solve(N, r); return h ? mmul(minv(B.m), [h[0]!, h[3]!, h[6]!, h[1]!, h[4]!, h[7]!, h[2]!, h[5]!, 1], A.m) : null;
}
/** 닮음 변환(이동·회전·균일 배율) 최소제곱 */
export function similarity(a: readonly P[], b: readonly P[]): M3 { const n = a.length; let ax = 0, ay = 0, bx = 0, by = 0; for (let i = 0; i < n; i++) { ax += a[i]![0]; ay += a[i]![1]; bx += b[i]![0]; by += b[i]![1]; } ax /= n; ay /= n; bx /= n; by /= n; let c = 0, s = 0, d = 0; for (let i = 0; i < n; i++) { const x = a[i]![0] - ax, y = a[i]![1] - ay, u = b[i]![0] - bx, v = b[i]![1] - by; c += x * u + y * v; s += x * v - y * u; d += x * x + y * y; } if (d < 1e-12) return shift(bx - ax, by - ay); c /= d; s /= d; return [c, s, 0, -s, c, 0, bx - c * ax + s * ay, by - s * ax - c * ay, 1]; }
/** 닮음 변환의 분해: 배율, 각도(도), 이동 */
export const decomp = (m: M3): { s: number; r: number; x: number; y: number } => ({ s: Math.hypot(m[0]!, m[1]!), r: (Math.atan2(m[1]!, m[0]!) * 180) / Math.PI, x: m[6]!, y: m[7]! });
