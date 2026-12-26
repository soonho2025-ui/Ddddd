/** 무거운 분석을 맡는 작업실. 여러 작업자에 나눠 맡기며, 시험과 단일 스레드에서는 바로 계산한다. */
import { Kernel } from '../core/kernel.ts';
import { TASKS } from './tasks.ts';
export interface Lab { readonly size: number; run<T = any>(task: string, input: any, move?: Transferable[]): Promise<T>; /** 한 작업자에 묶인 연속 작업(상태를 가진 추적) */ pinned(): Lab; close(): void }
export class InlineLab implements Lab { size = 1; readonly k: Kernel; private st: Record<string, any> = {}; constructor(k: Kernel) { this.k = k; } async run<T>(task: string, x: any): Promise<T> { return TASKS[task]!(this.k, x, this.st).out as T; } pinned(): Lab { return new InlineLab(this.k); } close(): void {} }
interface Job { task: string; input: any; move: Transferable[]; ok: (v: any) => void; no: (e: Error) => void }
class One { busy: Job | null = null; n = 0; w: Worker; private done: () => void; constructor(make: () => Worker, wasm: ArrayBuffer, done: () => void) { this.done = done; this.w = make(); this.w.postMessage({ init: wasm }); this.w.onmessage = e => { const j = this.busy; this.busy = null; if (j) { if (e.data.err) j.no(new Error(e.data.err)); else j.ok(e.data.out); } this.done(); }; this.w.onerror = e => { const j = this.busy; this.busy = null; j?.no(new Error('분석 작업자가 멈췄습니다: ' + (e.message ?? ''))); this.done(); }; } go(j: Job): void { this.busy = j; this.n++; this.w.postMessage({ task: j.task, input: j.input }, j.move); } }
export class PoolLab implements Lab {
  private ws: One[] = []; private q: Job[] = []; private pins: PoolLab[] = []; readonly size: number; private make: () => Worker; private wasm: ArrayBuffer;
  constructor(make: () => Worker, wasm: ArrayBuffer, size = Math.max(1, Math.min(6, (globalThis.navigator?.hardwareConcurrency ?? 4) - 1))) { this.make = make; this.wasm = wasm; this.size = size; }
  run<T>(task: string, input: any, move: Transferable[] = []): Promise<T> { return new Promise((ok, no) => { this.q.push({ task, input, move, ok, no }); this.pump(); }); }
  private pump(): void { while (this.q.length) { let w = this.ws.find(x => !x.busy); if (!w) { if (this.ws.length >= this.size) return; w = new One(this.make, this.wasm, () => this.pump()); this.ws.push(w); } w.go(this.q.shift()!); } }
  get waiting(): number { return this.q.length + this.ws.filter(w => w.busy).length; }
  pinned(): Lab { const p = new PoolLab(this.make, this.wasm, 1); this.pins.push(p); return p; }
  close(): void { for (const w of this.ws) w.w.terminate(); this.ws = []; for (const p of this.pins) p.close(); this.pins = []; for (const j of this.q) j.no(new Error('작업을 멈췄습니다')); this.q = []; }
}
/** 작업자 쪽 받는 고리 */
export function serve(self: any): void { let k: Kernel | null = null; let ready: Promise<void> = Promise.resolve(); const st: Record<string, any> = {}; self.onmessage = async (e: MessageEvent) => { if (e.data.init) { ready = Kernel.open(e.data.init).then(x => { k = x; }); return; } try { await ready; const r = TASKS[e.data.task]!(k!, e.data.input, st); self.postMessage({ out: r.out }, r.move ?? []); } catch (x) { /* 엔진이 계산하다 멈추면 안이 어지러워지므로 새로 연다. 다음 일은 새 엔진이 한다 */ if (x instanceof WebAssembly.RuntimeError && k) { const m = k.module; k = null; for (const z of Object.keys(st)) delete st[z]; ready = Kernel.open(m).then(z => { k = z; }); self.postMessage({ err: `계산이 멈췄습니다(${e.data.task})` }); } else self.postMessage({ err: (x as Error).message }); } }; }
