/** 가상 무대 영상과 정답(tools/stage.mjs가 만든다) */
import { Kernel } from '../../src/core/kernel.ts'; import { openMedia, type Opened } from '../../src/media/open.ts'; import wasm from '../../src/wasm/engine.wasm';
export const K = Kernel.openSync(wasm as any);
export interface GtPerson { /** 23관절 × (x, y, 거리) 화소 */ j: number[]; /** 세계 좌표(m) */ w: number[]; head: number[]; f: [number, number] }
export interface Gt { w: number; h: number; fps: number; t0: number; n: number; beat: number; who: number[]; late: number[]; joints: string[]; frames: { cam: number[]; p: GtPerson[] }[] }
export class Scene {
  gt!: Gt; o!: Opened; private mb!: DataView; private at: number[] = []; private cur = -1; private bit: ImageBitmap | null = null; private waits = new Map<number, (b: ImageBitmap) => void>();
  async open(file: (p: string) => Promise<ArrayBuffer>, name: string, video?: string): Promise<this> { const b = `/build/stage/${name}`; const [j, m, v] = await Promise.all([file(`${b}.json`), file(`${b}.mask`), file(video ?? `${b}.v.mp4`)]); this.gt = JSON.parse(new TextDecoder().decode(j)); this.mb = new DataView(m); let p = 12; for (let i = 0; i < this.gt.n; i++) { this.at.push(p); p += 4 + this.mb.getUint32(p, true); } this.o = await openMedia(new Blob([v], { type: 'video/mp4' }), name + '.mp4', K); this.o.reader!.onFrame = (i, f) => { const w = this.waits.get(i); if (w) { this.waits.delete(i); return createImageBitmap(f).then(w); } }; return this; }
  /** 프레임의 인물 번호 지도(0은 배경) */
  ids(i: number): Uint8Array { const o = new Uint8Array(this.gt.w * this.gt.h); let p = this.at[i]!, e = p + 4 + this.mb.getUint32(p, true), k = 0; p += 4; for (; p < e; p += 3) { const n = this.mb.getUint16(p + 1, true); o.fill(this.mb.getUint8(p), k, k + n); k += n; } return o; }
  async frame(i: number): Promise<ImageBitmap> { if (this.cur === i) return this.bit!; const p = new Promise<ImageBitmap>(z => this.waits.set(i, z)); await this.o.reader!.need(i); this.bit?.close(); this.bit = await p; this.cur = i; return this.bit; }
  close(): void { this.o.dispose(); this.bit?.close(); }
}
export const URLS = Object.fromEntries([...['detect.tflite', 'pose.task', 'parts.tflite', 'touch.tflite', 'embed.tflite', 'vision_wasm_internal.js', 'vision_wasm_internal.wasm'].map(n => [n, `/assets/models/${n}`]), ...['detect8.tflite', 'detect2.tflite', 'pose_lite.task', 'deeplab.tflite', 'selfie.tflite', 'face.task'].map(n => [n, `/models/${n}`])]);
