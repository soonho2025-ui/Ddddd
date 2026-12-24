/** 텍스처 수명을 범위로 묶어 주는 그리기 도구. 범위가 끝나면 결과를 뺀 임시 텍스처가 자동 반납된다. */
import { type Fmt, type Gpu, type PassOpt, type Tex, type TriOpt, type Uni, VERT } from './gpu.ts';

export class Gfx {
  private stack: Set<Tex>[] = [];
  constructor(readonly gpu: Gpu) {}
  tmp(w: number, h: number, fmt?: Fmt): Tex { const t = this.gpu.make(w, h, fmt); this.stack[this.stack.length - 1]?.add(t); return t; }
  scope<R>(f: () => R): R {
    const s = new Set<Tex>(); this.stack.push(s); let r: R; try { r = f(); } finally { this.stack.pop(); }
    const keep = new Set<Tex>(); const mark = (v: any, d = 0): void => { if (!v || d > 3) return; if (typeof v === 'object') { if (s.has(v)) keep.add(v); else if (Array.isArray(v)) v.forEach(x => mark(x, d + 1)); else if (!('fmt' in v)) Object.values(v).forEach(x => mark(x, d + 1)); } }; mark(r);
    const up = this.stack[this.stack.length - 1]; for (const t of s) if (keep.has(t)) up?.add(t); else this.gpu.free(t); return r;
  }
  /** 지금 범위에서 만든 텍스처를 곧바로 반납한다(다른 범위의 것은 그대로 둔다). */
  drop(t: Tex | null | undefined): void { const s = this.stack[this.stack.length - 1]; if (t && s?.has(t)) { s.delete(t); this.gpu.free(t); } }
  pass(name: string, tex: Tex[], uni: Uni = {}, w?: number, h?: number, fmt?: Fmt): Tex { const o = this.tmp(w ?? tex[0]!.w, h ?? tex[0]!.h, fmt); this.gpu.run(name, o, tex, uni); return o; }
  into(name: string, out: Tex | null, tex: Tex[], uni: Uni = {}, o?: PassOpt): void { this.gpu.run(name, out, tex, uni, o); }
  tri(name: string, out: Tex, v: Tri, uni: Uni = { k: 1 }, o: TriOpt = {}, tex: Tex[] = []): void { this.gpu.tris(name, out, v.data, v.n, tex, uni, o); }
  copy(t: Tex, w = t.w, h = t.h, fmt?: Fmt): Tex { return this.pass('copy', [t], { k: 1 }, w, h, fmt); }
  fill(w: number, h: number, c: readonly number[]): Tex { const o = this.tmp(w, h); this.gpu.run('fill', o, [], { color: c }); return o; }
  /** 가우시안 흐림(σ는 화소). 큰 σ는 정수배로 줄여 처리한 뒤 되돌린다. */
  blur(t: Tex, sigma: number, sigmaY = sigma): Tex {
    if (sigma <= 0.01 && sigmaY <= 0.01) return t;
    return this.scope(() => {
      let s = t, k = 1, v = 0; while (Math.min(sigma, sigmaY) / k > 6 && s.w > 32 && s.h > 32) { s = this.pass('half', [s], { k: 1 }, Math.ceil(s.w / 2), Math.ceil(s.h / 2)); v += 0.75 * k * k; k *= 2; } if (k > 1) v += (k * k) / 3;
      const rest = (g: number) => Math.sqrt(Math.max(g * g - v, 0)) / k; const one = (x: Tex, sg: number, dx: number, dy: number) => (sg < 0.05 ? x : this.pass('gauss', [x], { dir: [dx / x.w, dy / x.h], sigma: sg, rad: Math.min(48, Math.ceil(sg * 3)) }));
      const r = one(one(s, rest(sigma), 1, 0), rest(sigmaY), 0, 1); return k > 1 ? this.pass('up', [r], { s: [t.w / (k * s.w), t.h / (k * s.h)] }, t.w, t.h) : r;
    });
  }
  /** 텍스처를 살려 두고 싶을 때(캐시) 범위에서 떼어 낸다. */
  detach(t: Tex): Tex { for (const s of this.stack) s.delete(t); return t; }
}

/** 삼각형 묶음. 좌표는 화소 단위로 받아 클립 공간으로 바꾼다. */
export class Tri {
  data = new Float32Array(VERT * 384); n = 0;
  constructor(readonly w: number, readonly h: number) {}
  private grow(k: number) { if ((this.n + k) * VERT > this.data.length) { const d = new Float32Array(Math.max(this.data.length * 2, (this.n + k) * VERT)); d.set(this.data); this.data = d; } }
  v(x: number, y: number, u: number, v: number, c: readonly number[], z = 0, w = 1): void { this.grow(1); const o = this.n++ * VERT, d = this.data; d[o] = ((x / this.w) * 2 - 1) * w; d[o + 1] = (1 - (y / this.h) * 2) * w; d[o + 2] = z * w; d[o + 3] = w; d[o + 4] = u; d[o + 5] = v; d[o + 6] = c[0]!; d[o + 7] = c[1]!; d[o + 8] = c[2]!; d[o + 9] = c[3]!; }
  /** 중심·반폭·반높이·회전을 갖는 사각형. uv는 -1..1. */
  quad(x: number, y: number, rx: number, ry: number, a: number, c: readonly number[], uv01 = false): void { const s = Math.sin(a), k = Math.cos(a); const p = [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]]; for (const [i, j] of p as [number, number][]) this.v(x + i * rx * k - j * ry * s, y + i * rx * s + j * ry * k, uv01 ? (i + 1) / 2 : i, uv01 ? (j + 1) / 2 : j, c); }
  /** 두께가 변하는 선분. 1화소 여유를 두고 셰이더에서 가장자리를 다듬는다. */
  line(x0: number, y0: number, x1: number, y1: number, w0: number, w1: number, c0: readonly number[], c1: readonly number[] = c0): void {
    const L = Math.hypot(x1 - x0, y1 - y0) || 1e-6, nx = -(y1 - y0) / L, ny = (x1 - x0) / L; const h0 = w0 / 2, h1 = w1 / 2, e0 = (h0 + 1) / Math.max(h0, 1e-3), e1 = (h1 + 1) / Math.max(h1, 1e-3);
    const p: [number, number, number, number, number, readonly number[]][] = [[x0, y0, e0, h0, 1, c0], [x0, y0, e0, h0, -1, c0], [x1, y1, e1, h1, 1, c1], [x1, y1, e1, h1, 1, c1], [x0, y0, e0, h0, -1, c0], [x1, y1, e1, h1, -1, c1]]; for (const [x, y, e, h, s, c] of p) this.v(x + nx * s * h * e, y + ny * s * h * e, s * e, h, c);
  }
  /** 굽은 띠: 이웃한 마디가 모서리를 함께 써서 틈이 없고, 양 끝과 확 꺾이는 곳은 둥글다. */
  ribbon(ps: readonly { x: number; y: number; w: number; c: readonly number[] }[]): void {
    const l = ps.filter((p, i) => !i || i === ps.length - 1 || Math.hypot(p.x - ps[i - 1]!.x, p.y - ps[i - 1]!.y) > 0.05); if (l.length < 2) return; const dir = (a: number, b: number): [number, number] => { const x = l[b]!.x - l[a]!.x, y = l[b]!.y - l[a]!.y, d = Math.hypot(x, y); return d > 1e-6 ? [x / d, y / d] : [1, 0]; };
    const cap = (p: (typeof l)[number], t: [number, number], s: 1 | -1): void => { const h = p.w / 2, r = h + 1, e = r / Math.max(h, 1e-3), N = Math.max(4, Math.min(24, Math.ceil(r))), a0 = Math.atan2(t[1] * s, t[0] * s) - Math.PI / 2; for (let i = 0; i < N; i++) { const a = a0 + (i / N) * Math.PI, b = a0 + ((i + 1) / N) * Math.PI; this.v(p.x, p.y, 0, h, p.c); this.v(p.x + Math.cos(a) * r, p.y + Math.sin(a) * r, e, h, p.c); this.v(p.x + Math.cos(b) * r, p.y + Math.sin(b) * r, e, h, p.c); } };
    let from = 0; const flush = (to: number): void => { if (to <= from) return; const t = (i: number): [number, number] => { if (i === from) return dir(i, i + 1); if (i === to) return dir(i - 1, i); const a = dir(i - 1, i), b = dir(i, i + 1), x = a[0] + b[0], y = a[1] + b[1], d = Math.hypot(x, y); return d > 1e-3 ? [x / d, y / d] : b; }; cap(l[from]!, t(from), -1); let p = l[from]!, d = t(from); for (let i = from + 1; i <= to; i++) { const q = l[i]!, u = t(i), hp = p.w / 2, hq = q.w / 2, rp = hp + 1, rq = hq + 1, ep = rp / Math.max(hp, 1e-3), eq = rq / Math.max(hq, 1e-3); const A = [p.x - d[1] * rp, p.y + d[0] * rp] as const, B = [p.x + d[1] * rp, p.y - d[0] * rp] as const, C = [q.x - u[1] * rq, q.y + u[0] * rq] as const, D = [q.x + u[1] * rq, q.y - u[0] * rq] as const; this.v(A[0], A[1], ep, hp, p.c); this.v(B[0], B[1], -ep, hp, p.c); this.v(C[0], C[1], eq, hq, q.c); this.v(C[0], C[1], eq, hq, q.c); this.v(B[0], B[1], -ep, hp, p.c); this.v(D[0], D[1], -eq, hq, q.c); p = q; d = u; } cap(l[to]!, t(to), 1); from = to; };
    for (let i = 1; i < l.length - 1; i++) { const a = dir(i - 1, i), b = dir(i, i + 1); if (a[0] * b[0] + a[1] * b[1] < 0) flush(i); } flush(l.length - 1);
  }
  tri(a: number[], b: number[], c: number[], col: readonly number[]): void { this.v(a[0]!, a[1]!, 0, 0, col); this.v(b[0]!, b[1]!, 0, 0, col); this.v(c[0]!, c[1]!, 0, 0, col); }
}
