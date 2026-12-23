/** 러스트 엔진(wasm) 호출기. 배열은 복사해 넣고, out()으로 감싼 배열은 호출 뒤 되돌려 받는다. */
type Arr = Float32Array | Float64Array | Uint8Array | Int8Array | Uint16Array | Int16Array | Uint32Array | Int32Array | Uint8ClampedArray;
class Out { arr: Arr; constructor(a: Arr) { this.arr = a; } }
/** 엔진이 채워 돌려줄 배열 */
export const out = <T extends Arr>(a: T): Out => new Out(a);
export type Arg = number | Arr | Out | null;

export class Kernel {
  private x: any; private mem: WebAssembly.Memory; module: WebAssembly.Module;
  private constructor(m: WebAssembly.Module, i: WebAssembly.Instance) { this.module = m; this.x = i.exports; this.mem = i.exports.memory as WebAssembly.Memory; }
  static async open(src: BufferSource | WebAssembly.Module): Promise<Kernel> { const m = src instanceof WebAssembly.Module ? src : await WebAssembly.compile(src); return new Kernel(m, await WebAssembly.instantiate(m, {})); }
  static openSync(src: BufferSource): Kernel { const m = new WebAssembly.Module(src); return new Kernel(m, new WebAssembly.Instance(m, {})); }
  has(n: string): boolean { return typeof this.x[n] === 'function'; }
  alloc(bytes: number): number { const p = this.x.mem_alloc(bytes); if (!p) throw new Error(`엔진 메모리 ${(bytes / 1048576).toFixed(0)}MB를 확보하지 못했습니다`); return p >>> 0; }
  free(p: number, bytes: number): void { this.x.mem_free(p, bytes); }
  get heap(): number { return this.mem.buffer.byteLength; }
  view<T extends Arr>(C: new (b: ArrayBuffer, o: number, n: number) => T, p: number, n: number): T { return new C(this.mem.buffer as ArrayBuffer, p, n); }
  call(name: string, ...args: Arg[]): number {
    const f = this.x[name]; if (!f) throw new Error(`엔진 함수 ${name}이(가) 없습니다`); const held: [number, number, Arr, boolean][] = [];
    try {
      const a = args.map(v => { if (v === null) return 0; if (typeof v === 'number') return v; const o = v instanceof Out, s = o ? (v as Out).arr : (v as Arr), n = s.byteLength; const p = this.alloc(n); held.push([p, n, s, o]); return p; });
      for (const [p, n, s] of held) new Uint8Array(this.mem.buffer, p, n).set(new Uint8Array(s.buffer, s.byteOffset, n));
      const r = f(...a); for (const [p, n, s, o] of held) if (o) new Uint8Array(s.buffer, s.byteOffset, n).set(new Uint8Array(this.mem.buffer, p, n)); return typeof r === 'bigint' ? Number(r) : (r ?? 0);
    } finally { for (const [p, n] of held) this.free(p, n); }
  }
}
