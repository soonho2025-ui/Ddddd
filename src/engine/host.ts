/** 편집 문서를 소리와 화면으로 바꾸는 데 필요한 부품 묶음. 미리보기·음향 작업자·내보내기 작업자가 함께 쓴다. */
import '../audio/tasks.ts'; import '../fx/index.ts';
import type { Kernel } from '../core/kernel.ts';
import type { Asset, Id, Project, Seq } from '../core/model.ts'; import type { Tick } from '../core/time.ts';
import { Deriver } from '../audio/derive.ts'; import { genPcm } from '../audio/gen.ts'; import { Mixer } from '../audio/mixer.ts';
import { MemPcm, PcmBank, type PcmSource, type Stereo } from '../media/pcm.ts'; import { openMedia, openSound } from '../media/open.ts';
import type { Lab } from '../vision/lab.ts'; import { GL2, type Gpu, type Tex, WGPU } from '../gpu/gpu.ts'; import { Gfx } from '../gpu/gfx.ts';
import { FrameStore } from '../media/store.ts'; import { Bank } from '../render/bank.ts'; import { Flows } from '../render/flow.ts'; import { Renderer } from '../render/renderer.ts';
/** 원본을 여는 재료. 파일이거나 이미 풀어 둔 소리다. */
export interface Source { blob?: Blob; pcm?: Stereo; name?: string }
export class Sound {
  readonly bank = new PcmBank(); readonly derive: Deriver; readonly mixer: Mixer; readonly k: Kernel; readonly lab: Lab;
  constructor(k: Kernel, lab: Lab) { this.k = k; this.lab = lab; this.derive = new Deriver(this.bank, lab, k); this.mixer = new Mixer(this.bank, k); }
  async attach(a: Asset, s: Source): Promise<boolean> { const add = (x: PcmSource | null): boolean => { if (x) { this.bank.add(a.id, x); this.derive.touch(a.id); } return !!x; }; if (s.pcm) return add(new MemPcm(s.pcm[0], s.pcm[1])); const g = genPcm(a); if (g) return add(g); if (!s.blob || a.kind === 'image' || !a.audio) return false; return add(await openSound(s.blob, this.k)); }
  detach(id: Id): void { this.bank.remove(id); this.derive.touch(id); }
  set(p: Project, q: Seq): void { this.derive.set(p); this.mixer.set(p, q); }
}
export type Backend = 'auto' | 'webgpu' | 'webgl2';
/** 정한 색을 화면에 내보내고 다시 읽어, 그린 것이 정말 화면에 나오는지 확인한다. 일부 기기는 장치를 열고도 화면에 내보내지 못한다. */
export async function shows(g: WGPU, c: HTMLCanvasElement): Promise<boolean> { const t = document.createElement('canvas'); t.width = t.height = 4; const x = t.getContext('2d', { willReadFrequently: true })!; for (const v of [[1, 0, 1], [0, 1, 0]] as const) { g.wash([v[0], v[1], v[2], 1]); x.clearRect(0, 0, 4, 4); x.drawImage(c, 0, 0, 4, 4); const d = x.getImageData(1, 1, 1, 1).data; if (v.some((k, i) => Math.abs(d[i]! - k * 255) > 12)) return false; await new Promise(z => setTimeout(z, 0)); } return !g.lost; }
export async function openGpu(c: HTMLCanvasElement | OffscreenCanvas, b: Backend = 'auto', make?: () => HTMLCanvasElement | OffscreenCanvas): Promise<Gpu> { if (b !== 'webgl2') { try { const g = await WGPU.create(c, b === 'webgpu'); if (g) { if (typeof HTMLCanvasElement === 'undefined' || !(c instanceof HTMLCanvasElement) || (await shows(g, c))) return g; g.dispose(); } } catch { /* 아래에서 WebGL2로 */ } if (b === 'webgpu') throw new Error('이 기기에서 WebGPU를 쓸 수 없습니다'); } try { return new GL2(c); } catch (e) { if (make) return new GL2(make()); throw e; } }
export class Host {
  readonly gpu: Gpu; readonly g: Gfx; readonly store: FrameStore; readonly bank: Bank; readonly flows: Flows; readonly r: Renderer; readonly k: Kernel; readonly lab: Lab;
  constructor(gpu: Gpu, k: Kernel, lab: Lab, o: { maxSide?: number; precise?: boolean; budget?: number; flow?: number } = {}) { this.gpu = gpu; this.k = k; this.lab = lab; this.g = new Gfx(gpu); this.store = new FrameStore(this.g, o); this.bank = new Bank(this.g); this.flows = new Flows(this.store, lab, o.flow ?? 640); this.r = new Renderer(this.g, this.store, this.bank, this.flows); }
  /** 원본을 연결한다. 이미 아는 원본이면 프레임 표만 새로 읽는다. */
  async attach(a: Asset, s: Source, progress?: (t: string) => void): Promise<string[]> { if (a.kind === 'audio' || !s.blob) return []; const m = await openMedia(s.blob, s.name ?? a.name, this.k, a, progress); this.store.add(a, { ...(m.reader ? { reader: m.reader } : {}), ...(m.bitmap ? { bitmap: m.bitmap } : {}) }); return m.warn; }
  detach(id: Id): void { this.store.remove(id); this.flows.clear(id); }
  /** 저장할 그림 한 장. 미리보기는 원본을 줄여 읽으므로, 따로 원본 크기로 읽어 그린다 */
  async full<X>(p: Project, q: Seq, T: Tick, W: number, H: number, use: (t: Tex) => Promise<X>): Promise<X> { const st = this.store.lane({ maxSide: 8192, budget: 4e8 }), fl = new Flows(st, this.lab, 640), r = new Renderer(this.g, st, this.bank, fl); try { const t = await r.still(p, q, T, W, H); try { return await use(t); } finally { r.release(t); } } finally { r.close(); fl.clear(); st.close(); } }
}
