/** 파일 없이도 쓰는 색표. 17칸 격자를 식으로 만든다(화면 밝기 기준). */
import type { Lut } from '../render/bank.ts';
type C = [number, number, number]; const cl = (v: number) => Math.max(0, Math.min(1, v)), mix = (a: number, b: number, t: number) => a + (b - a) * t, Y = (c: C) => 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2], s = (x: number, a: number, b: number) => { const t = cl((x - a) / (b - a)); return t * t * (3 - 2 * t); };
const tone = (c: C, k: number): C => c.map(v => cl(0.5 + (v - 0.5) * k + 0.08 * k * Math.sin((v - 0.5) * Math.PI) * 0.25)) as C, sat = (c: C, k: number): C => { const y = Y(c); return c.map(v => cl(y + (v - y) * k)) as C; }, tint = (c: C, lo: C, hi: C, k: number): C => { const t = s(Y(c), 0.12, 0.82); return c.map((v, i) => cl(v + (mix(lo[i]!, hi[i]!, t) - 0.5) * k)) as C; };
export const LUTS: Record<string, { name: string; f: (c: C) => C }> = {
  same: { name: '바꾸지 않음', f: c => c },
  teal: { name: '청록과 주황', f: c => sat(tint(tone(c, 1.08), [0.34, 0.54, 0.62], [0.64, 0.51, 0.36], 0.42), 1.06) },
  warm: { name: '따뜻한 필름', f: c => { const t = tint(tone(c, 1.02), [0.53, 0.49, 0.5], [0.59, 0.51, 0.38], 0.34); return t.map((v, i) => cl(0.028 * (i === 2 ? 1.3 : 1) + v * 0.95)) as C; } },
  cold: { name: '차가운 새벽', f: c => sat(tint(tone(c, 1.06), [0.42, 0.49, 0.62], [0.46, 0.52, 0.56], 0.4), 0.86) },
  silver: { name: '은빛 흑백', f: c => { const y = cl(0.36 * c[0] + 0.5 * c[1] + 0.14 * c[2]), v = tone([y, y, y], 1.2); return [v[0], v[1], cl(v[2] * 1.015)]; } },
  pastel: { name: '파스텔', f: c => sat(c.map(v => cl(0.1 + v * 0.88 + 0.03 * Math.sin(v * Math.PI))) as C, 0.82) },
  neon: { name: '밤거리 네온', f: c => sat(tint(tone(c, 1.14), [0.44, 0.44, 0.64], [0.66, 0.44, 0.6], 0.36), 1.24) },
  bleach: { name: '빛바랜 금속', f: c => { const y = Y(c); return tone(c.map(v => mix(v, y < 0.5 ? 2 * v * y : 1 - 2 * (1 - v) * (1 - y), 0.55)) as C, 1.02).map((v, i, z) => mix(v, Y(z as C), 0.38)) as C; } },
};
export function makeLut(id: string, size = 17): Lut { const l = LUTS[id] ?? LUTS.same!, rgb = new Float32Array(size ** 3 * 3); let o = 0; for (let b = 0; b < size; b++) for (let g = 0; g < size; g++) for (let r = 0; r < size; r++) { const v = l.f([r / (size - 1), g / (size - 1), b / (size - 1)]); rgb[o++] = v[0]; rgb[o++] = v[1]; rgb[o++] = v[2]; } return { kind: 'lut', size, dim: 3, rgb, min: [0, 0, 0], max: [1, 1, 1], name: l.name }; }
