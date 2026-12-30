/** WebGPU·WebGL2 공용 그래픽 장치. 모든 텍스처는 0행이 화면 위쪽이며 색은 선형·미리 곱한 알파다. */
import { SHADERS, type ShaderDef } from './shaders.gen.ts';

export type Fmt = 'rgba16f' | 'rgba32f' | 'rgba8' | 'srgb8' | 'r8' | 'rg8' | 'r16f' | 'r32f';
export interface Tex { readonly id: number; readonly w: number; readonly h: number; readonly d: number; readonly fmt: Fmt; readonly n: any; readonly bytes: number }
export type Uni = Record<string, number | readonly number[] | Float32Array>;
export interface PassOpt { rect?: [number, number, number, number]; keep?: boolean; blend?: 'over' | 'add' | 'none' }
export interface TriOpt extends PassOpt { depth?: boolean }
export const BPP: Record<Fmt, number> = { rgba16f: 8, rgba32f: 16, rgba8: 4, srgb8: 4, r8: 1, rg8: 2, r16f: 2, r32f: 4 };
export const VERT = 10; // x y z w · u v · r g b a

const fb = new Float32Array(1), ib = new Uint32Array(fb.buffer);
export function toHalf(v: number): number {
  fb[0] = v; const x = ib[0]!, s = (x >>> 16) & 0x8000, e = (x >>> 23) & 255; let m = x & 0x7fffff;
  if (e === 255) return s | 0x7c00 | (m ? 0x200 : 0); const h = e - 112; if (h >= 31) return s | 0x7c00;
  if (h <= 0) { if (h < -10) return s; m |= 0x800000; const sh = 14 - h, q = m >>> sh, r = m & ((1 << sh) - 1), half = 1 << (sh - 1); return s | (q + (r > half || (r === half && (q & 1)) ? 1 : 0)); }
  const q = m >>> 13, r = m & 0x1fff; return s | ((h << 10) + q + (r > 0x1000 || (r === 0x1000 && (q & 1)) ? 1 : 0));
}
let half2f: Float32Array | null = null;
export function halfTable(): Float32Array {
  if (half2f) return half2f; const t = new Float32Array(65536);
  for (let i = 0; i < 65536; i++) { const s = i & 0x8000 ? -1 : 1, e = (i >> 10) & 31, m = i & 1023; t[i] = e === 31 ? (m ? NaN : s * Infinity) : e ? s * 2 ** (e - 15) * (1 + m / 1024) : s * 2 ** -14 * (m / 1024); }
  return (half2f = t);
}
const halves = (a: ArrayLike<number>): Uint16Array<ArrayBuffer> => { const r = new Uint16Array(a.length); for (let i = 0; i < a.length; i++) r[i] = toHalf(a[i]!); return r; };

export function packUni(d: ShaderDef, u: Uni, out: Float32Array): void {
  for (const k in d.at) {
    const [o, t, n] = d.at[k]!; const v = u[k]; if (v === undefined) throw new Error(`유니폼 ${k}이(가) 없습니다`);
    if (typeof v === 'number') out[o] = v;
    else if (t === 'mat3x3f') for (let c = 0; c < 3; c++) for (let r = 0; r < 3; r++) out[o + c * 4 + r] = v[c * 3 + r]!; // 열 우선 9개
    else { const len = n ? n * 4 : t === 'vec2f' ? 2 : t === 'vec3f' ? 3 : 4; for (let i = 0; i < len; i++) out[o + i] = v[i] ?? 0; }
  }
}

/** 곧 그릴 일 하나: 셰이더, 담을 그림의 꼴, 섞는 방식, 깊이를 쓰는지 */ export type Soon = readonly [name: string, fmt: Fmt, blend: string, depth: boolean];
export abstract class Gpu {
  abstract readonly kind: 'webgpu' | 'webgl2'; abstract readonly name: string; abstract readonly maxTex: number;
  /** 작업 형식. 정밀 모드(rgba32f)는 지원할 때만 켜진다. */ work: Fmt = 'rgba16f'; canPrecise = false; lost = false; onlost?: () => void; /** 장치가 끊긴 것을 알게 되었다 */ protected fell(): void { if (this.lost) return; this.lost = true; this.onlost?.(); } /** 끊겼다고 적고 그만둔다 */ gone(): never { this.fell(); throw new Error(GONE); }
  bytes = 0; passes = 0; budget = 1.2e9; private pool = new Map<string, Tex[]>(); private pooled = 0; protected nextId = 1;
  protected abstract create(w: number, h: number, fmt: Fmt, d: number): Tex;
  protected abstract destroy(t: Tex): void;
  abstract put(t: Tex, data: ArrayBufferView, o?: { x?: number; y?: number; w?: number; h?: number }): void;
  /** 영상 프레임·비트맵·캔버스를 rgba8 텍스처에 올린다. 색 변환은 하지 않는다. */
  abstract putImage(t: Tex, src: any): void;
  /** 영상 프레임을 가장 빠른 경로로 올린 임시 텍스처(다음 호출 때 덮어쓴다). */
  abstract video(src: any, w: number, h: number): Tex;
  abstract run(name: string, out: Tex | null, tex: Tex[], uni: Uni, o?: PassOpt): void;
  abstract tris(name: string, out: Tex, verts: Float32Array, count: number, tex: Tex[], uni: Uni, o?: TriOpt): void;
  abstract read(t: Tex, x?: number, y?: number, w?: number, h?: number): Promise<Float32Array | Uint8Array>;
  /** 화면 캔버스 크기를 맞춘다. 이후 run(…, null, …)이 캔버스에 그린다. */
  abstract resize(w: number, h: number): void;
  abstract flush(): void;
  abstract finish(): Promise<void>;
  /** 처음 나오는 효과 앞에서 그림이 멈추지 않게, 곧 쓸 것을 앱을 붙들지 않고 미리 만들어 둔다 */ abstract prewarm(l: readonly Soon[]): void;
  /** 지금까지 보낸 일의 끝에 표시를 둔다. */ mark(): void {}
  /** 표시해 둔 일 가운데 그림 장치가 아직 끝내지 못한 것의 수. 밀린 일이 끝없이 쌓이지 않게 하는 데 쓴다 */ get lag(): number { return 0; }
  dispose(): void { this.trim(0); }

  make(w: number, h: number, fmt: Fmt = this.work, d = 0): Tex {
    w = Math.max(1, Math.round(w)); h = Math.max(1, Math.round(h)); const k = `${w},${h},${d},${fmt}`, l = this.pool.get(k); const p = l?.pop();
    if (p) { this.pooled -= p.bytes; return p; } if (this.bytes > this.budget) this.trim(this.budget * 0.6); const t = this.create(w, h, fmt, d); this.bytes += t.bytes; return t;
  }
  free(t: Tex | null | undefined): void { if (!t) return; const k = `${t.w},${t.h},${t.d},${t.fmt}`; let l = this.pool.get(k); if (!l) this.pool.set(k, (l = [])); if (l.includes(t)) throw new Error('이미 반납한 텍스처입니다'); l.push(t); this.pooled += t.bytes; }
  kill(t: Tex | null | undefined): void { if (t) { this.bytes -= t.bytes; this.destroy(t); } }
  /** 쉬고 있는 텍스처를 풀에서 비운다. */
  trim(target: number): void { for (const [k, l] of this.pool) { while (l.length && this.bytes > target) { const t = l.shift()!; this.pooled -= t.bytes; this.bytes -= t.bytes; this.destroy(t); } if (!l.length) this.pool.delete(k); } }
  get idle(): number { return this.pooled; }
}

// ── WebGL2 ────────────────────────────────────────────────────
const VS_FULL = `#version 300 es
out vec2 _vs2fs_location0; uniform float flip;
void main(){ vec2 p = vec2(float((gl_VertexID<<1)&2), float(gl_VertexID&2)); _vs2fs_location0 = p; gl_Position = vec4(p.x*2.-1., (p.y*2.-1.)*flip, 0., 1.); }`;
const VS_TRI = `#version 300 es
layout(location=0) in vec4 p; layout(location=1) in vec2 t; layout(location=2) in vec4 c; out vec2 _vs2fs_location0; out vec4 _vs2fs_location1;
void main(){ _vs2fs_location0 = t; _vs2fs_location1 = c; gl_Position = vec4(p.x, -p.y, p.z*2.-p.w, p.w); }`;

/** 그림 장치가 끊겨 읽을 수 없을 때의 말 */ export const GONE = '그래픽 장치 연결이 끊겼습니다';
export class GL2 extends Gpu {
  readonly kind = 'webgl2' as const; name = ''; maxTex = 4096; gl: WebGL2RenderingContext; private progs = new Map<string, { p: WebGLProgram; flip: WebGLUniformLocation | null; ok: boolean }>(); private ubo: WebGLBuffer; private vao: WebGLVertexArrayObject; private tvao: WebGLVertexArrayObject; private vbo: WebGLBuffer; private stage = new Float32Array(1024); private vs: { full?: WebGLShader; tri?: WebGLShader } = {}; private depth = new Map<string, WebGLRenderbuffer>(); private halfOnly = false; private par: any;
  constructor(readonly canvas: HTMLCanvasElement | OffscreenCanvas, o: { alpha?: boolean; power?: 'high-performance' | 'low-power' } = {}) {
    super(); const gl = canvas.getContext('webgl2', { alpha: o.alpha ?? false, antialias: false, depth: false, stencil: false, premultipliedAlpha: true, preserveDrawingBuffer: false, powerPreference: o.power ?? 'high-performance', desynchronized: false } as WebGLContextAttributes) as WebGL2RenderingContext | null;
    if (!gl) throw new Error('WebGL2를 쓸 수 없습니다'); this.gl = gl; const full = !!gl.getExtension('EXT_color_buffer_float'), half = !!gl.getExtension('EXT_color_buffer_half_float'); gl.getExtension('OES_texture_float_linear') && full && (this.canPrecise = true);
    this.halfOnly = !full; if (!full && !half) this.work = 'rgba8'; this.par = gl.getExtension('KHR_parallel_shader_compile'); const dbg = gl.getExtension('WEBGL_debug_renderer_info'); this.name = String(gl.getParameter(dbg ? dbg.UNMASKED_RENDERER_WEBGL : gl.RENDERER)); this.maxTex = gl.getParameter(gl.MAX_TEXTURE_SIZE);
    this.ubo = gl.createBuffer()!; this.vao = gl.createVertexArray()!; this.tvao = gl.createVertexArray()!; this.vbo = gl.createBuffer()!; gl.bindVertexArray(this.tvao); gl.bindBuffer(gl.ARRAY_BUFFER, this.vbo); for (const [i, n, f] of [[0, 4, 0], [1, 2, 16], [2, 4, 24]] as const) { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, gl.FLOAT, false, 40, f); }
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); gl.disable(gl.DITHER);
    /* 브라우저가 되살린 장치는 그림과 셰이더를 모두 잃고도 성한 척하며 0만 돌려준다. 되살려 달라고 하지 않고(preventDefault를 부르지 않는다) 앱이 새 장치를 연다 */ (canvas as any).addEventListener?.('webglcontextlost', () => this.fell());
  }
  private f(fmt: Fmt): [number, number, number] { const g = this.gl; return ({ rgba16f: [g.RGBA16F, g.RGBA, g.HALF_FLOAT], rgba32f: [g.RGBA32F, g.RGBA, g.FLOAT], rgba8: [g.RGBA8, g.RGBA, g.UNSIGNED_BYTE], srgb8: [g.SRGB8_ALPHA8, g.RGBA, g.UNSIGNED_BYTE], r8: [g.R8, g.RED, g.UNSIGNED_BYTE], rg8: [g.RG8, g.RG, g.UNSIGNED_BYTE], r16f: [g.R16F, g.RED, g.HALF_FLOAT], r32f: [g.R32F, g.RED, g.FLOAT] } as Record<Fmt, [number, number, number]>)[fmt]; }
  protected create(w: number, h: number, fmt: Fmt, d: number): Tex {
    const g = this.gl, t = g.createTexture()!, T = d ? g.TEXTURE_3D : g.TEXTURE_2D; g.activeTexture(g.TEXTURE0); g.bindTexture(T, t); const i = this.f(fmt)[0]; if (d) g.texStorage3D(T, 1, i, w, h, d); else g.texStorage2D(T, 1, i, w, h);
    const lin = fmt === 'rgba32f' || fmt === 'r32f' ? (this.canPrecise ? g.LINEAR : g.NEAREST) : g.LINEAR; g.texParameteri(T, g.TEXTURE_MIN_FILTER, lin); g.texParameteri(T, g.TEXTURE_MAG_FILTER, lin); for (const k of [g.TEXTURE_WRAP_S, g.TEXTURE_WRAP_T, g.TEXTURE_WRAP_R]) if (d || k !== g.TEXTURE_WRAP_R) g.texParameteri(T, k, g.CLAMP_TO_EDGE);
    return { id: this.nextId++, w, h, d, fmt, n: { t, f: null as WebGLFramebuffer | null }, bytes: w * h * Math.max(1, d) * BPP[fmt] };
  }
  protected destroy(t: Tex): void { this.gl.deleteTexture(t.n.t); if (t.n.f) this.gl.deleteFramebuffer(t.n.f); }
  put(t: Tex, data: ArrayBufferView, o: { x?: number; y?: number; w?: number; h?: number } = {}): void {
    const g = this.gl; let [, F, Y] = this.f(t.fmt); if (data instanceof Float32Array) Y = g.FLOAT; else if (data instanceof Uint8ClampedArray) data = new Uint8Array(data.buffer, data.byteOffset, data.byteLength); g.activeTexture(g.TEXTURE0); if (t.d) { g.bindTexture(g.TEXTURE_3D, t.n.t); g.texSubImage3D(g.TEXTURE_3D, 0, 0, 0, 0, t.w, t.h, t.d, F, Y, data as any); } else { g.bindTexture(g.TEXTURE_2D, t.n.t); g.texSubImage2D(g.TEXTURE_2D, 0, o.x ?? 0, o.y ?? 0, o.w ?? t.w, o.h ?? t.h, F, Y, data as any); }
  }
  putImage(t: Tex, src: any): void { const g = this.gl; g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, t.n.t); g.texSubImage2D(g.TEXTURE_2D, 0, 0, 0, g.RGBA, g.UNSIGNED_BYTE, src); }
  private up: Tex | null = null;
  video(src: any, w: number, h: number): Tex { const g = this.gl; g.activeTexture(g.TEXTURE0); if (!this.up || this.up.w !== w || this.up.h !== h) { if (this.up) g.deleteTexture(this.up.n.t); const t = g.createTexture()!; g.bindTexture(g.TEXTURE_2D, t); for (const k of [g.TEXTURE_MIN_FILTER, g.TEXTURE_MAG_FILTER]) g.texParameteri(g.TEXTURE_2D, k, g.LINEAR); for (const k of [g.TEXTURE_WRAP_S, g.TEXTURE_WRAP_T]) g.texParameteri(g.TEXTURE_2D, k, g.CLAMP_TO_EDGE); this.up = { id: this.nextId++, w, h, d: 0, fmt: 'rgba8', n: { t, f: null }, bytes: w * h * 4 }; } g.bindTexture(g.TEXTURE_2D, this.up.n.t); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, src); return this.up; }
  private sh(type: number, src: string): WebGLShader { const g = this.gl, s = g.createShader(type)!; g.shaderSource(s, src); g.compileShader(s); return s; }
  private begin(name: string) {
    let e = this.progs.get(name); if (e) return e; const g = this.gl, d = SHADERS[name]; if (!d) throw new Error(`없는 셰이더 ${name}`); const vs = d.tri ? (this.vs.tri ??= this.sh(g.VERTEX_SHADER, VS_TRI)) : (this.vs.full ??= this.sh(g.VERTEX_SHADER, VS_FULL)); const fs = this.sh(g.FRAGMENT_SHADER, d.glsl), p = g.createProgram()!; g.attachShader(p, vs); g.attachShader(p, fs); g.linkProgram(p); g.deleteShader(fs); e = { p, flip: null, ok: false }; this.progs.set(name, e); return e;
  }
  private prog(name: string) {
    const e = this.begin(name); if (e.ok) return e; const g = this.gl, d = SHADERS[name]!; if (!g.getProgramParameter(e.p, g.LINK_STATUS) && !g.isContextLost()) { const m = (g.getAttachedShaders(e.p) ?? []).map(s => g.getShaderInfoLog(s)).join('\n') + g.getProgramInfoLog(e.p); throw new Error(`셰이더 ${name}: ${m}`); }
    g.useProgram(e.p); d.tex.forEach((_, i) => { const l = g.getUniformLocation(e.p, `_group_0_binding_${i + 2}_fs`); if (l) g.uniform1i(l, i); }); const b = g.getUniformBlockIndex(e.p, 'U_block_0Fragment'); if (b !== g.INVALID_INDEX) g.uniformBlockBinding(e.p, b, 0); e.flip = g.getUniformLocation(e.p, 'flip'); e.ok = true; return e;
  }
  prewarm(l: readonly Soon[]): void { let any = false; for (const [n] of l) if (!this.progs.has(n)) { this.begin(n); any = true; } if (any) this.gl.flush(); }
  private bind(name: string, out: Tex | null, tex: Tex[], uni: Uni, o: PassOpt) {
    const g = this.gl, d = SHADERS[name]!, e = this.prog(name); g.useProgram(e.p);
    if (tex.length !== d.tex.length) throw new Error(`${name}: 텍스처 ${d.tex.length}개가 필요하지만 ${tex.length}개를 받았습니다`);
    tex.forEach((t, i) => { if (t === out) throw new Error(`${name}: 입력과 출력이 같습니다`); g.activeTexture(g.TEXTURE0 + i); g.bindTexture(d.dim3 & (1 << i) ? g.TEXTURE_3D : g.TEXTURE_2D, t.n.t); });
    if (Object.keys(d.at).length) { if (this.stage.length * 4 < d.size) this.stage = new Float32Array(d.size / 2); const s = this.stage.subarray(0, d.size / 4); s.fill(0); packUni(d, uni, s); g.bindBufferBase(g.UNIFORM_BUFFER, 0, this.ubo); g.bufferData(g.UNIFORM_BUFFER, s, g.STREAM_DRAW); }
    if (out) { if (!out.n.f) { out.n.f = g.createFramebuffer()!; g.bindFramebuffer(g.FRAMEBUFFER, out.n.f); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, out.n.t, 0); } else g.bindFramebuffer(g.FRAMEBUFFER, out.n.f); } else g.bindFramebuffer(g.FRAMEBUFFER, null);
    const W = out ? out.w : this.canvas.width, H = out ? out.h : this.canvas.height, r = o.rect ?? [0, 0, W, H]; g.viewport(r[0], out ? r[1] : H - r[1] - r[3], r[2], r[3]);
    if (o.blend && o.blend !== 'none') { g.enable(g.BLEND); g.blendFunc(g.ONE, o.blend === 'add' ? g.ONE : g.ONE_MINUS_SRC_ALPHA); } else g.disable(g.BLEND); this.passes++; return e;
  }
  run(name: string, out: Tex | null, tex: Tex[], uni: Uni, o: PassOpt = {}): void { const g = this.gl, e = this.bind(name, out, tex, uni, o); g.disable(g.DEPTH_TEST); g.uniform1f(e.flip, out ? 1 : -1); g.bindVertexArray(this.vao); g.drawArrays(g.TRIANGLES, 0, 3); }
  tris(name: string, out: Tex, v: Float32Array, count: number, tex: Tex[], uni: Uni, o: TriOpt = {}): void {
    const g = this.gl; this.bind(name, out, tex, uni, o); if (o.depth) { const k = `${out.w},${out.h}`; let rb = this.depth.get(k); if (!rb) { if (this.depth.size > 3) { for (const x of this.depth.values()) g.deleteRenderbuffer(x); this.depth.clear(); } rb = g.createRenderbuffer()!; g.bindRenderbuffer(g.RENDERBUFFER, rb); g.renderbufferStorage(g.RENDERBUFFER, g.DEPTH_COMPONENT24, out.w, out.h); this.depth.set(k, rb); } g.framebufferRenderbuffer(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.RENDERBUFFER, rb); g.enable(g.DEPTH_TEST); g.depthFunc(g.LEQUAL); g.depthMask(true); g.clearDepth(1); }
    else g.disable(g.DEPTH_TEST);
    if (!o.keep) { g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT | (o.depth ? g.DEPTH_BUFFER_BIT : 0)); } else if (o.depth) g.clear(g.DEPTH_BUFFER_BIT);
    if (count) { g.bindVertexArray(this.tvao); g.bindBuffer(g.ARRAY_BUFFER, this.vbo); g.bufferData(g.ARRAY_BUFFER, v.subarray(0, count * VERT), g.STREAM_DRAW); g.drawArrays(g.TRIANGLES, 0, count); } if (o.depth) g.framebufferRenderbuffer(g.FRAMEBUFFER, g.DEPTH_ATTACHMENT, g.RENDERBUFFER, null);
  }
  async read(t: Tex, x = 0, y = 0, w = t.w, h = t.h): Promise<Float32Array | Uint8Array> {
    const g = this.gl; const fl = t.fmt !== 'rgba8' && t.fmt !== 'r8' && t.fmt !== 'rg8'; let src = t, tmp: Tex | null = null; if (t.fmt !== 'rgba16f' && t.fmt !== 'rgba32f' && t.fmt !== 'rgba8') { tmp = this.make(t.w, t.h, fl ? 'rgba16f' : 'rgba8'); this.run('copy', tmp, [t], { k: 1 }); src = tmp; }
    if (!src.n.f) { src.n.f = g.createFramebuffer()!; g.bindFramebuffer(g.FRAMEBUFFER, src.n.f); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, src.n.t, 0); } else g.bindFramebuffer(g.FRAMEBUFFER, src.n.f);
    const n = w * h * 4, b = g.createBuffer()!; g.bindBuffer(g.PIXEL_PACK_BUFFER, b); g.bufferData(g.PIXEL_PACK_BUFFER, n * (fl ? 4 : 1), g.STREAM_READ); g.readPixels(x, y, w, h, g.RGBA, fl ? g.FLOAT : g.UNSIGNED_BYTE, 0); g.bindBuffer(g.PIXEL_PACK_BUFFER, null); if (tmp) this.free(tmp);
    /* 끊긴 장치는 잘못을 알리지 않고 0만 돌려준다. 그대로 쓰면 빈 화면을 내보내게 되므로, 가져오기 바로 앞과 뒤에서 본다. 한 번 끊긴 것은 브라우저가 되살렸어도 끊긴 것이다 */ const sound = () => { if (this.lost || g.isContextLost()) this.gone(); }; await this.fence(); sound(); const o = fl ? new Float32Array(n) : new Uint8Array(n); g.bindBuffer(g.PIXEL_PACK_BUFFER, b); g.getBufferSubData(g.PIXEL_PACK_BUFFER, 0, o); g.bindBuffer(g.PIXEL_PACK_BUFFER, null); g.deleteBuffer(b); sound(); return o;
  }
  private async fence(): Promise<void> { const g = this.gl, s = g.fenceSync(g.SYNC_GPU_COMMANDS_COMPLETE, 0); if (!s) return; g.flush(); for (let i = 0; ; i++) { const r = g.clientWaitSync(s, 0, 0); if (r === g.ALREADY_SIGNALED || r === g.CONDITION_SATISFIED || r === g.WAIT_FAILED || g.isContextLost()) break; await new Promise(z => setTimeout(z, i < 4 ? 0 : 1)); } g.deleteSync(s); }
  resize(w: number, h: number): void { if (this.canvas.width !== w) this.canvas.width = w; if (this.canvas.height !== h) this.canvas.height = h; }
  flush(): void { this.gl.flush(); }
  finish(): Promise<void> { return this.fence(); }
  private marks: WebGLSync[] = [];
  override mark(): void { const g = this.gl, s = g.fenceSync(g.SYNC_GPU_COMMANDS_COMPLETE, 0); g.flush(); if (s) this.marks.push(s); }
  override get lag(): number { const g = this.gl, l = this.marks; while (l.length) { if (!g.isContextLost() && g.clientWaitSync(l[0]!, 0, 0) === g.TIMEOUT_EXPIRED) break; g.deleteSync(l.shift()!); } return l.length; }
  override dispose(): void { super.dispose(); this.gl.getExtension('WEBGL_lose_context')?.loseContext(); }
}

// ── WebGPU ────────────────────────────────────────────────────
const VS_WGSL = `struct O { @builtin(position) p: vec4f, @location(0) uv: vec2f }
@vertex fn full(@builtin(vertex_index) i: u32) -> O { let p = vec2f(f32((i << 1u) & 2u), f32(i & 2u)); return O(vec4f(p.x * 2.0 - 1.0, 1.0 - p.y * 2.0, 0.0, 1.0), p); }
struct T { @builtin(position) p: vec4f, @location(0) uv: vec2f, @location(1) c: vec4f }
@vertex fn tri(@location(0) p: vec4f, @location(1) t: vec2f, @location(2) c: vec4f) -> T { return T(p, t, c); }`;
export class WGPU extends Gpu {
  readonly kind = 'webgpu' as const; name = 'WebGPU'; maxTex = 8192; private enc: GPUCommandEncoder | null = null; private pipes = new Map<string, GPURenderPipeline>(); private mods = new Map<string, GPUShaderModule>(); private bgl = new Map<string, GPUBindGroupLayout>(); private vsm: GPUShaderModule; private smp: GPUSampler; private ring: GPUBuffer; private ringData: Float32Array<ArrayBuffer>; private at = 0; private ctx: GPUCanvasContext | null = null; private cfmt: GPUTextureFormat; private depth = new Map<string, GPUTexture>(); private dying: GPUTexture[] = []; private vb: GPUBuffer[] = [];
  private constructor(readonly dev: GPUDevice, readonly canvas: HTMLCanvasElement | OffscreenCanvas | null, f32: boolean, info: string) {
    super(); this.name = info; this.maxTex = dev.limits.maxTextureDimension2D; this.canPrecise = f32; this.vsm = dev.createShaderModule({ code: VS_WGSL }); this.smp = dev.createSampler({ magFilter: 'linear', minFilter: 'linear' }); this.ring = dev.createBuffer({ size: 1 << 20, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST }); this.ringData = new Float32Array(1 << 18); this.cfmt = navigator.gpu.getPreferredCanvasFormat();
    if (canvas) { this.ctx = canvas.getContext('webgpu') as GPUCanvasContext; this.ctx.configure({ device: dev, format: this.cfmt, alphaMode: 'opaque' }); } dev.lost.then(i => { if (i.reason !== 'destroyed') this.fell(); });
  }
  /** 화면 전체를 한 색으로 칠한다(출력 확인용) */ wash(v: [number, number, number, number]): void { const e = this.dev.createCommandEncoder(); e.beginRenderPass({ colorAttachments: [{ view: this.ctx!.getCurrentTexture().createView(), loadOp: 'clear', storeOp: 'store', clearValue: v }] }).end(); this.dev.queue.submit([e.finish()]); }
  /** soft: 그래픽 장치 없이 흉내 낸 WebGPU도 쓴다. 보통은 그럴 바에 훨씬 빠른 WebGL2로 넘긴다 */ static async create(canvas: HTMLCanvasElement | OffscreenCanvas | null, soft = true): Promise<WGPU | null> {
    const g = (globalThis.navigator as any)?.gpu as GPU | undefined; if (!g) return null; const a = await g.requestAdapter({ powerPreference: 'high-performance' }); if (!a) return null; if (!soft) { const z = (a as any).info ?? {}; if ((a as any).isFallbackAdapter || z.isFallbackAdapter || /swiftshader|llvmpipe|lavapipe|basic render/i.test([z.vendor, z.architecture, z.device, z.description].join(' '))) return null; } const f32 = a.features.has('float32-filterable'); const d = await a.requestDevice({ requiredFeatures: f32 ? ['float32-filterable'] : [], requiredLimits: { maxTextureDimension2D: a.limits.maxTextureDimension2D } }); const i = (a as any).info ?? {}; return new WGPU(d, canvas, f32, `WebGPU · ${[i.vendor, i.architecture, i.description].filter(Boolean).join(' ') || '어댑터'}`);
  }
  private gf(f: Fmt): GPUTextureFormat { return ({ rgba16f: 'rgba16float', rgba32f: 'rgba32float', rgba8: 'rgba8unorm', srgb8: 'rgba8unorm-srgb', r8: 'r8unorm', rg8: 'rg8unorm', r16f: 'r16float', r32f: 'r32float' } as const)[f]; }
  protected create(w: number, h: number, fmt: Fmt, d: number): Tex { const t = this.dev.createTexture({ size: [w, h, Math.max(1, d)], dimension: d ? '3d' : '2d', format: this.gf(fmt), usage: GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_DST | GPUTextureUsage.COPY_SRC | (d ? 0 : GPUTextureUsage.RENDER_ATTACHMENT) }); return { id: this.nextId++, w, h, d, fmt, n: { t, v: t.createView() }, bytes: w * h * Math.max(1, d) * BPP[fmt] }; }
  protected destroy(t: Tex): void { this.dying.push(t.n.t); if (!this.enc) this.reap(); }
  private reap() { for (const t of this.dying) t.destroy(); this.dying = []; }
  put(t: Tex, data: ArrayBufferView, o: { x?: number; y?: number; w?: number; h?: number } = {}): void {
    if (this.enc) this.flush(); if (data instanceof Float32Array && (t.fmt === 'rgba16f' || t.fmt === 'r16f')) data = halves(data); const w = o.w ?? t.w, h = o.h ?? t.h; this.dev.queue.writeTexture({ texture: t.n.t, origin: [o.x ?? 0, o.y ?? 0, 0] }, data as any, { bytesPerRow: w * BPP[t.fmt], rowsPerImage: h }, [w, h, Math.max(1, t.d)]);
  }
  putImage(t: Tex, src: any): void { if (this.enc) this.flush(); this.dev.queue.copyExternalImageToTexture({ source: src }, { texture: t.n.t }, [t.w, t.h]); }
  private up: Tex | null = null;
  video(src: any, w: number, h: number): Tex { if (!this.up || this.up.w !== w || this.up.h !== h) { this.kill(this.up); this.up = this.create(w, h, 'rgba8', 0); this.bytes += this.up.bytes; } this.putImage(this.up, src); return this.up; }
  private layoutOf(d: ShaderDef): GPUBindGroupLayout {
    const u = Object.keys(d.at).length > 0, k = `${u ? 1 : 0},${d.tex.length},${d.dim3}`; let l = this.bgl.get(k); if (!l) { const e: GPUBindGroupLayoutEntry[] = []; if (u) e.push({ binding: 0, visibility: GPUShaderStage.FRAGMENT, buffer: { type: 'uniform', hasDynamicOffset: true } }); if (d.tex.length) e.push({ binding: 1, visibility: GPUShaderStage.FRAGMENT, sampler: { type: 'filtering' } }); d.tex.forEach((_, i) => e.push({ binding: i + 2, visibility: GPUShaderStage.FRAGMENT, texture: { sampleType: 'float', viewDimension: d.dim3 & (1 << i) ? '3d' : '2d' } })); l = this.dev.createBindGroupLayout({ entries: e }); this.bgl.set(k, l); } return l;
  }
  private plan(name: string, fmt: GPUTextureFormat, blend: string, depth: boolean): GPURenderPipelineDescriptor {
    const d = SHADERS[name]; if (!d) throw new Error(`없는 셰이더 ${name}`); let m = this.mods.get(name); if (!m) { m = this.dev.createShaderModule({ code: d.wgsl, label: name }); this.mods.set(name, m); }
    const b: GPUBlendComponent = { srcFactor: 'one', dstFactor: blend === 'add' ? 'one' : 'one-minus-src-alpha', operation: 'add' };
    return { label: name, layout: this.dev.createPipelineLayout({ bindGroupLayouts: [this.layoutOf(d)] }), vertex: { module: this.vsm, entryPoint: d.tri ? 'tri' : 'full', buffers: d.tri ? [{ arrayStride: 40, attributes: [{ shaderLocation: 0, offset: 0, format: 'float32x4' }, { shaderLocation: 1, offset: 16, format: 'float32x2' }, { shaderLocation: 2, offset: 24, format: 'float32x4' }] }] : [] }, fragment: { module: m, entryPoint: 'fs', targets: [{ format: fmt, ...(blend !== 'none' ? { blend: { color: b, alpha: b } } : {}) }] }, primitive: { topology: 'triangle-list' }, ...(depth ? { depthStencil: { format: 'depth24plus' as const, depthWriteEnabled: true, depthCompare: 'less-equal' as const } } : {}) };
  }
  private pipe(name: string, fmt: GPUTextureFormat, blend: string, depth: boolean): GPURenderPipeline { const k = `${name},${fmt},${blend},${depth}`; let p = this.pipes.get(k); if (!p) this.pipes.set(k, (p = this.dev.createRenderPipeline(this.plan(name, fmt, blend, depth)))); return p; }
  /** 만드는 중인 것 */ private soon = new Set<string>();
  prewarm(l: readonly Soon[]): void { for (const [name, f, blend, depth] of l) { const fmt = this.gf(f), k = `${name},${fmt},${blend},${depth}`; if (this.pipes.has(k) || this.soon.has(k)) continue; this.soon.add(k); this.dev.createRenderPipelineAsync(this.plan(name, fmt, blend, depth)).then(p => { if (!this.pipes.has(k)) this.pipes.set(k, p); }, () => {}).finally(() => { this.soon.delete(k); }); } }
  private draw(name: string, out: Tex | null, tex: Tex[], uni: Uni, o: TriOpt, v?: Float32Array, count = 3): void {
    const d = SHADERS[name]; if (!d) throw new Error(`없는 셰이더 ${name}`); if (tex.length !== d.tex.length) throw new Error(`${name}: 텍스처 ${d.tex.length}개가 필요하지만 ${tex.length}개를 받았습니다`); const has = Object.keys(d.at).length > 0, size = Math.ceil(d.size / 256) * 256; if (has && (this.at + size) * 1 > this.ringData.byteLength) this.flush();
    const enc = (this.enc ??= this.dev.createCommandEncoder()); let off = 0; if (has) { off = this.at; const s = this.ringData.subarray(off / 4, off / 4 + d.size / 4); s.fill(0); packUni(d, uni, s); this.at += size; }
    const e: GPUBindGroupEntry[] = []; if (has) e.push({ binding: 0, resource: { buffer: this.ring, size: d.size } }); if (tex.length) e.push({ binding: 1, resource: this.smp }); tex.forEach((t, i) => { if (t === out) throw new Error(`${name}: 입력과 출력이 같습니다`); e.push({ binding: i + 2, resource: t.n.v }); });
    const W = out ? out.w : this.canvas!.width, H = out ? out.h : this.canvas!.height; let dv: GPUTexture | undefined; if (o.depth) { const k = `${W},${H}`; dv = this.depth.get(k); if (!dv) { dv = this.dev.createTexture({ size: [W, H], format: 'depth24plus', usage: GPUTextureUsage.RENDER_ATTACHMENT }); this.depth.set(k, dv); } }
    const load = o.keep || o.rect || (!v && o.blend && o.blend !== 'none') ? 'load' : 'clear'; const p = enc.beginRenderPass({ colorAttachments: [{ view: out ? out.n.v : this.ctx!.getCurrentTexture().createView(), loadOp: load, storeOp: 'store', clearValue: [0, 0, 0, 0] }], ...(dv ? { depthStencilAttachment: { view: dv.createView(), depthLoadOp: 'clear' as const, depthStoreOp: 'discard' as const, depthClearValue: 1 } } : {}) });
    if (count) { p.setPipeline(this.pipe(name, out ? this.gf(out.fmt) : this.cfmt, o.blend ?? 'none', !!o.depth)); p.setBindGroup(0, this.dev.createBindGroup({ layout: this.layoutOf(d), entries: e }), has ? [off] : []); if (o.rect) p.setViewport(o.rect[0], o.rect[1], o.rect[2], o.rect[3], 0, 1); if (v) { const b = this.dev.createBuffer({ size: Math.max(40, count * 40), usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST }); this.dev.queue.writeBuffer(b, 0, v as any, 0, count * VERT); this.vb.push(b); p.setVertexBuffer(0, b); } p.draw(count); } p.end(); this.passes++;
  }
  run(name: string, out: Tex | null, tex: Tex[], uni: Uni, o: PassOpt = {}): void { this.draw(name, out, tex, uni, o); }
  tris(name: string, out: Tex, v: Float32Array, count: number, tex: Tex[], uni: Uni, o: TriOpt = {}): void { this.draw(name, out, tex, uni, o, v, count); }
  flush(): void { if (!this.enc) return; if (this.at) this.dev.queue.writeBuffer(this.ring, 0, this.ringData, 0, this.at / 4); this.dev.queue.submit([this.enc.finish()]); this.enc = null; this.at = 0; for (const b of this.vb) b.destroy(); this.vb = []; this.reap(); }
  async read(t: Tex, x = 0, y = 0, w = t.w, h = t.h): Promise<Float32Array | Uint8Array> {
    if (t.fmt === 'srgb8' || t.fmt === 'r8' || t.fmt === 'rg8' || t.fmt === 'r16f' || t.fmt === 'r32f') { const q = this.make(t.w, t.h, t.fmt === 'r8' || t.fmt === 'rg8' ? 'rgba8' : 'rgba16f'); this.run('copy', q, [t], { k: 1 }); const r = await this.read(q, x, y, w, h); this.free(q); return r; }
    const enc = (this.enc ??= this.dev.createCommandEncoder()), bp = BPP[t.fmt], row = Math.ceil((w * bp) / 256) * 256, b = this.dev.createBuffer({ size: row * h, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ }); enc.copyTextureToBuffer({ texture: t.n.t, origin: [x, y, 0] }, { buffer: b, bytesPerRow: row }, [w, h, 1]); this.flush(); await b.mapAsync(GPUMapMode.READ); if (this.lost) this.gone(); const m = b.getMappedRange(); let o: Float32Array | Uint8Array;
    if (t.fmt === 'rgba8') { o = new Uint8Array(w * h * 4); const s = new Uint8Array(m); for (let j = 0; j < h; j++) o.set(s.subarray(j * row, j * row + w * 4), j * w * 4); } else { o = new Float32Array(w * h * 4); if (t.fmt === 'rgba32f') { const s = new Float32Array(m); for (let j = 0; j < h; j++) o.set(s.subarray((j * row) / 4, (j * row) / 4 + w * 4), j * w * 4); } else { const s = new Uint16Array(m), T = halfTable(); for (let j = 0; j < h; j++) for (let i = 0; i < w * 4; i++) o[j * w * 4 + i] = T[s[(j * row) / 2 + i]!]!; } } b.unmap(); b.destroy(); return o;
  }
  resize(w: number, h: number): void { const c = this.canvas; if (c) { if (c.width !== w) c.width = w; if (c.height !== h) c.height = h; } }
  async finish(): Promise<void> { this.flush(); await this.dev.queue.onSubmittedWorkDone(); }
  private due = 0; override get lag(): number { return this.lost ? 0 : this.due; }
  override mark(): void { this.flush(); this.due++; const z = () => { this.due--; }; this.dev.queue.onSubmittedWorkDone().then(z, z); }
  override dispose(): void { this.flush(); super.dispose(); this.dev.destroy(); }
}

export async function openGpu(canvas: HTMLCanvasElement | OffscreenCanvas, prefer: 'auto' | 'webgpu' | 'webgl2' = 'auto'): Promise<Gpu> {
  // 자동 선택은 WebGL2를 기본으로 쓴다: 휴대폰에서 영상 프레임 업로드가 가장 안정적이고 두 백엔드의 결과가 같기 때문이다.
  if (prefer === 'webgpu') { const g = await WGPU.create(canvas); if (g) return g; }
  try { return new GL2(canvas); } catch (e) { const g = await WGPU.create(canvas); if (g) return g; throw e; }
}
