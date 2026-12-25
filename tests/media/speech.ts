/** 말소리를 닮은 소리: 웅웅대는 방에서 낱말처럼 이어졌다 끊기고, 쇳소리가 섞이고, 이따금 크게 터지고, 가운데쯤 1.6초를 쉰다. 왼쪽과 오른쪽이 조금 다르다. */
export const SR = 48000;
export function speech(sec = 12, k = 1): [Float32Array, Float32Array] {
  const n = sec * SR, x: [Float32Array, Float32Array] = [new Float32Array(n), new Float32Array(n)]; let r = 7; const rnd = () => ((r = (r * 1664525 + 1013904223) >>> 0) / 4294967296) * 2 - 1; let h = 0, ph = 0;
  for (let i = 0; i < n; i++) {
    const t = i / SR, w = t % 0.62, rest = t > 3.72 && t < 5.32, on = !rest && w < 0.36 ? Math.min(1, w / 0.02, (0.36 - w) / 0.06) : 0, sib = !rest && w > 0.36 && w < 0.44 ? Math.min(1, (w - 0.36) / 0.01, (0.44 - w) / 0.01) : 0; ph += (130 + 25 * Math.sin(t * 5)) / SR; let v = 0; if (on) for (let q = 1; q <= 18; q++) v += Math.sin(2 * Math.PI * ph * q) * (Math.exp(-(((q * 130 - 600) / 700) ** 2)) * 0.5 + Math.exp(-(((q * 130 - 1700) / 500) ** 2)) * 0.25);
    const nz = rnd(), hi = nz - h; h = nz; const big = Math.floor(t / 0.62) % 5 === 3 ? 1.9 : 0.8, base = rnd() * 0.0022 + 0.002 * Math.sin(2 * Math.PI * 60 * t), z = v * on * 0.2 * big;
    x[0][i] = k * Math.max(-0.99, Math.min(0.99, z + hi * sib * 0.13 + base)); x[1][i] = k * Math.max(-0.99, Math.min(0.99, z * 0.85 + rnd() * sib * 0.1 + base * 0.9));
  } return x;
}
/** 낱말이 울리는 때인지 */ export const isWord = (t: number): boolean => !(t > 3.72 && t < 5.32) && t % 0.62 > 0.05 && t % 0.62 < 0.28; export const isRest = (t: number): boolean => t > 4.2 && t < 5.2; export const isSib = (t: number): boolean => !(t > 3.72 && t < 5.32) && t % 0.62 > 0.375 && t % 0.62 < 0.425;
export const wav = (x: [Float32Array, Float32Array]): Buffer => { const n = x[0].length, b = Buffer.alloc(44 + n * 4); b.write('RIFF', 0); b.writeUInt32LE(36 + n * 4, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(2, 22); b.writeUInt32LE(SR, 24); b.writeUInt32LE(SR * 4, 28); b.writeUInt16LE(4, 32); b.writeUInt16LE(16, 34); b.write('data', 36); b.writeUInt32LE(n * 4, 40); for (let i = 0; i < n; i++) { b.writeInt16LE(Math.round(x[0][i]! * 32767), 44 + i * 4); b.writeInt16LE(Math.round(x[1][i]! * 32767), 46 + i * 4); } return b; };
