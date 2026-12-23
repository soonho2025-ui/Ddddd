/** 색 정의: 원색 변환, YUV 행렬, 전달함수 번호. 행렬은 열 우선 9개다. */
export type M3 = number[];
export const I3: M3 = [1, 0, 0, 0, 1, 0, 0, 0, 1];
export const mul3 = (a: M3, b: M3): M3 => { const r = new Array(9).fill(0); for (let c = 0; c < 3; c++) for (let i = 0; i < 3; i++) for (let k = 0; k < 3; k++) r[c * 3 + i] += a[k * 3 + i]! * b[c * 3 + k]!; return r; };
export function inv3(m: M3): M3 { const [a, b, c, d, e, f, g, h, i] = m as [number, number, number, number, number, number, number, number, number]; const A = e * i - f * h, B = f * g - d * i, C = d * h - e * g, D = a * A + b * B + c * C; if (!D) throw new Error('뒤집을 수 없는 행렬'); return [A, c * h - b * i, b * f - c * e, B, a * i - c * g, c * d - a * f, C, b * g - a * h, a * e - b * d].map(v => v / D); }
export const apply3 = (m: M3, v: readonly number[]): number[] => [0, 1, 2].map(r => m[r]! * v[0]! + m[3 + r]! * v[1]! + m[6 + r]! * v[2]!);
/** xy 원색과 흰점 → XYZ */
function toXYZ(p: number[], w: number[]): M3 { const col = (x: number, y: number) => [x / y, 1, (1 - x - y) / y]; const m = [...col(p[0]!, p[1]!), ...col(p[2]!, p[3]!), ...col(p[4]!, p[5]!)]; const s = apply3(inv3(m), col(w[0]!, w[1]!)); return m.map((v, i) => v * s[Math.floor(i / 3)]!); }
const D65 = [0.3127, 0.329], D60 = [0.32168, 0.33767];
export const PRIM: Record<string, { xyz: M3; w: number[]; name: string }> = {
  bt709: { xyz: toXYZ([0.64, 0.33, 0.3, 0.6, 0.15, 0.06], D65), w: D65, name: 'Rec.709 / sRGB' }, bt2020: { xyz: toXYZ([0.708, 0.292, 0.17, 0.797, 0.131, 0.046], D65), w: D65, name: 'Rec.2020' }, p3: { xyz: toXYZ([0.68, 0.32, 0.265, 0.69, 0.15, 0.06], D65), w: D65, name: 'Display P3' },
  smpte170m: { xyz: toXYZ([0.63, 0.34, 0.31, 0.595, 0.155, 0.07], D65), w: D65, name: 'SMPTE-C (NTSC)' }, bt470bg: { xyz: toXYZ([0.64, 0.33, 0.29, 0.6, 0.15, 0.06], D65), w: D65, name: 'EBU (PAL)' }, acescg: { xyz: toXYZ([0.713, 0.293, 0.165, 0.83, 0.128, 0.044], D60), w: D60, name: 'ACEScg' },
};
const BRAD: M3 = [0.8951, -0.7502, 0.0389, 0.2664, 1.7135, -0.0685, -0.1614, 0.0367, 1.0296];
function adapt(a: number[], b: number[]): M3 { if (a[0] === b[0] && a[1] === b[1]) return I3; const X = (w: number[]) => apply3(BRAD, [w[0]! / w[1]!, 1, (1 - w[0]! - w[1]!) / w[1]!]); const p = X(a), q = X(b); return mul3(inv3(BRAD), mul3([q[0]! / p[0]!, 0, 0, 0, q[1]! / p[1]!, 0, 0, 0, q[2]! / p[2]!], BRAD)); }
/** 선형 RGB 원색 변환 행렬 */
export function primMat(from: string, to: string): M3 { if (from === to) return I3; const a = PRIM[from] ?? PRIM.bt709!, b = PRIM[to] ?? PRIM.bt709!; return mul3(inv3(b.xyz), mul3(adapt(a.w, b.w), a.xyz)); }
export const TRC: Record<string, number> = { linear: 0, srgb: 1, 'iec61966-2-1': 1, bt709: 1, smpte170m: 1, camera709: 2, gamma22: 3, gamma24: 4, pq: 5, smpte2084: 5, hlg: 6, 'arib-std-b67': 6, acescct: 7 };
const KR: Record<string, [number, number]> = { bt709: [0.2126, 0.0722], smpte170m: [0.299, 0.114], bt470bg: [0.299, 0.114], 'bt2020-ncl': [0.2627, 0.0593], bt2020: [0.2627, 0.0593], smpte240m: [0.212, 0.087] };
/** YUV(0..1 코드) → R'G'B': rgb = m·(yuv·scale − off) */
export function yuvIn(mat: string, full: boolean, bits = 8): { m: M3; off: number[]; scale: number[] } {
  const [r, b] = KR[mat] ?? KR.bt709!, g = 1 - r - b, mx = 2 ** bits - 1, q = 2 ** (bits - 8); const m = [1, 1, 1, 0, (-2 * b * (1 - b)) / g, 2 * (1 - b), 2 * (1 - r), (-2 * r * (1 - r)) / g, 0];
  return full ? { m, scale: [1, 1, 1], off: [0, (128 * q) / mx, (128 * q) / mx] } : { m, scale: [mx / (219 * q), mx / (224 * q), mx / (224 * q)], off: [16 / 219, 128 / 224, 128 / 224] };
}
/** R'G'B' → YUV(0..1 코드): yuv = m·rgb + off */
export function yuvOut(mat: string, full: boolean, bits = 8): { m: M3; off: number[] } {
  const [r, b] = KR[mat] ?? KR.bt709!, g = 1 - r - b, mx = 2 ** bits - 1, q = 2 ** (bits - 8), sy = full ? 1 : (219 * q) / mx, sc = full ? 1 : (224 * q) / mx, oy = full ? 0 : (16 * q) / mx, oc = (128 * q) / mx; const cb = [-r / (2 * (1 - b)), -g / (2 * (1 - b)), 0.5], cr = [0.5, -g / (2 * (1 - r)), -b / (2 * (1 - r))];
  return { m: [r * sy, cb[0]! * sc, cr[0]! * sc, g * sy, cb[1]! * sc, cr[1]! * sc, b * sy, cb[2]! * sc, cr[2]! * sc], off: [oy, oc, oc] };
}
export const srgbDec = (x: number): number => (Math.abs(x) <= 0.04045 ? x / 12.92 : Math.sign(x) * ((Math.abs(x) + 0.055) / 1.055) ** 2.4);
export const srgbEnc = (x: number): number => (Math.abs(x) <= 0.0031308 ? x * 12.92 : Math.sign(x) * (1.055 * Math.abs(x) ** (1 / 2.4) - 0.055));
/** '#rrggbb[aa]' → 선형 RGBA */
export function hexLin(h: string): [number, number, number, number] { const s = h.replace('#', ''); const f = s.length < 6 ? [...s].map(c => c + c).join('') : s; const v = [0, 2, 4, 6].map(i => (f.length > i ? parseInt(f.slice(i, i + 2), 16) / 255 : 1)); return [srgbDec(v[0]!), srgbDec(v[1]!), srgbDec(v[2]!), v[3]!]; }
export const linHex = (c: readonly number[]): string => '#' + [0, 1, 2].map(i => Math.round(Math.min(1, Math.max(0, srgbEnc(c[i]!))) * 255).toString(16).padStart(2, '0')).join('');
/** 화면 방향(위가 위) → 저장 방향 좌표 회전 (2×2, 열 우선) */
export const rotMat = (deg: number): number[] => (deg === 90 ? [0, -1, 1, 0] : deg === 180 ? [-1, 0, 0, -1] : deg === 270 ? [0, 1, -1, 0] : [1, 0, 0, 1]);
