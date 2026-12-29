/** 음향 원본을 48 kHz 스테레오 덩어리로 읽는다. 어느 위치에서 읽어도 표본이 이어진다. */
import { AudioSampleSink, type InputAudioTrack } from 'mediabunny';
import type { Id } from '../core/model.ts';
import { type Kernel, out } from '../core/kernel.ts';
import { SR } from '../core/time.ts';

export const CHUNK = SR * 5;
export type Stereo = [Float32Array, Float32Array];
/** 덩어리 단위 음원 공급자. n은 48 kHz 표본 전체 길이. */
export interface PcmSource { n: number; ch: number; chunk(i: number): Promise<Stereo> | Stereo }

export class TrackPcm implements PcmSource {
  n = 0; ch = 2; sr = SR; private sink: AudioSampleSink; private t0: number; readonly k: Kernel; readonly track: InputAudioTrack;
  constructor(track: InputAudioTrack, k: Kernel, zero = 0) { this.track = track; this.k = k; this.t0 = zero; this.sink = new AudioSampleSink(track); }
  async open(): Promise<void> { this.sr = await this.track.getSampleRate(); this.ch = Math.min(2, await this.track.getNumberOfChannels()); const d = (await this.track.getDurationFromMetadata()) ?? (await this.track.computeDuration()); this.n = Math.max(0, Math.round((d - this.t0) * SR)); }
  async chunk(i: number): Promise<Stereo> {
    const a = i * CHUNK, len = Math.min(CHUNK, this.n - a); if (len <= 0) return [new Float32Array(0), new Float32Array(0)]; const pad = 64 / this.sr, s0 = a / SR + this.t0 - pad, s1 = (a + len) / SR + this.t0 + pad; const f0 = Math.floor(s0 * this.sr), nf = Math.ceil((s1 - s0) * this.sr) + 2; const buf: Stereo = [new Float32Array(nf), new Float32Array(nf)];
    for await (const s of this.sink.samples(Math.max(await this.first(), s0 - 0.05), s1)) { const at = Math.round(s.timestamp * this.sr) - f0, m = s.numberOfFrames; if (at < nf && at + m > 0) { const nc = s.numberOfChannels, tmp = new Float32Array(m); const cp = (c: number, d: Float32Array, g = 1, add = false) => { s.copyTo(tmp, { planeIndex: c, format: 'f32-planar' }); const x0 = Math.max(0, -at), x1 = Math.min(m, nf - at); if (add) for (let x = x0; x < x1; x++) d[at + x]! += tmp[x]! * g; else if (g === 1) d.set(tmp.subarray(x0, x1), at + x0); else for (let x = x0; x < x1; x++) d[at + x] = tmp[x]! * g; };
        if (nc === 1) { cp(0, buf[0]); buf[1].set(buf[0].subarray(Math.max(0, at), Math.min(nf, at + m)), Math.max(0, at)); } else { const six = nc >= 6; cp(0, buf[0], six ? 0.7071 : 1); cp(1, buf[1], six ? 0.7071 : 1); if (six) { cp(2, buf[0], 0.5, true); cp(2, buf[1], 0.5, true); cp(4, buf[0], 0.35, true); cp(5, buf[1], 0.35, true); } } } s.close(); }
    if (this.sr === SR && Number.isInteger(this.t0 * SR)) { const o = a + this.t0 * SR - f0; return [buf[0].slice(o, o + len), buf[1].slice(o, o + len)]; }
    const r: Stereo = [new Float32Array(len), new Float32Array(len)], start = (a / SR + this.t0) * this.sr - f0; for (const c of [0, 1] as const) { if (c === 1 && this.ch === 1) { r[1] = r[0]; break; } this.k.call('resample', buf[c], nf, start, this.sr / SR, out(r[c]), len); } return r;
  }
  private f?: number; private async first(): Promise<number> { return (this.f ??= await this.track.getFirstTimestamp()); }
}
/** 메모리에 있는 음원(합성음·녹음·처리 결과) */
export class MemPcm implements PcmSource { n: number; ch = 2; d: Stereo; constructor(l: Float32Array, r: Float32Array = l) { this.d = [l, r]; this.n = l.length; } chunk(i: number): Stereo { return [this.d[0].subarray(i * CHUNK, (i + 1) * CHUNK), this.d[1].subarray(i * CHUNK, (i + 1) * CHUNK)]; } }

/** 여러 음원의 덩어리를 용량 한도 안에서 보관한다. */
export class PcmBank {
  /** 이름만으로 만들 수 있는 음원(분리·늘이기·중첩 시퀀스)을 그때 만든다. */ resolver: ((id: Id) => PcmSource | null) | null = null; private find(id: Id): PcmSource | undefined { let s = this.src.get(id); if (!s && this.resolver) { s = this.resolver(id) ?? undefined; if (s) this.src.set(id, s); } return s; }
  private src = new Map<string, PcmSource>(); private cache = new Map<string, Stereo>(); private load = new Map<string, Promise<void>>(); private shorts = new Map<Id, Stereo>(); budget = 1.6e8; bytes = 0;
  add(id: Id, s: PcmSource): void { this.remove(id); this.src.set(id, s); }
  remove(id: Id): void { this.src.delete(id); this.shorts.delete(id); for (const k of this.src.keys()) if (k.startsWith(id + '~')) this.src.delete(k); for (const [k, v] of this.cache) if (k.startsWith(id + '#') || k.startsWith(id + '~')) { this.cache.delete(k); this.bytes -= v[0].byteLength * 2; } /* 읽는 중이던 것은 다 읽어도 담지 않는다. 바뀌기 전의 소리가 새 이름으로 남는다 */ for (const k of this.load.keys()) if (k.startsWith(id + '#') || k.startsWith(id + '~')) this.load.delete(k); }
  has(id: Id): boolean { return this.src.has(id); }
  len(id: Id): number { return this.find(id)?.n ?? 0; }
  source(id: Id): PcmSource | undefined { return this.find(id); }
  async prepare(id: Id, a: number, n: number): Promise<void> {
    const s = this.find(id); if (!s) return; const j: Promise<void>[] = []; for (let i = Math.max(0, Math.floor(a / CHUNK)); i * CHUNK < Math.min(a + n, s.n); i++) { const k = `${id}#${i}`; const c = this.cache.get(k); if (c) { this.cache.delete(k); this.cache.set(k, c); continue; } let p = this.load.get(k); if (!p) { const mine = (): boolean => this.load.get(k) === p; p = Promise.resolve(s.chunk(i)).then(v => { if (!mine()) return; this.cache.set(k, v); this.bytes += v[0].byteLength * 2; this.trim(); }).finally(() => { if (mine()) this.load.delete(k); }); this.load.set(k, p); } j.push(p); } if (j.length) await Promise.all(j);
  }
  private trim(): void { for (const [k, v] of this.cache) { if (this.bytes <= this.budget) return; this.cache.delete(k); this.bytes -= v[0].byteLength * 2; } }
  /** [a, a+n)을 dst의 at 위치에 채운다. 범위 밖은 0이다. 준비되지 않은 구간이 있으면 false. */
  read(id: Id, a: number, n: number, dst: Stereo, at = 0): boolean {
    const s = this.src.get(id); if (!s) return !(id.includes('~') || id.startsWith('seq:')); let ok = true; let x = Math.max(a, 0); const e = Math.min(a + n, s.n); while (x < e) { const i = Math.floor(x / CHUNK), o = x - i * CHUNK, m = Math.min(CHUNK - o, e - x), c = this.cache.get(`${id}#${i}`); if (c) { dst[0].set(c[0].subarray(o, o + m), at + x - a); dst[1].set(c[1].subarray(o, o + m), at + x - a); } else ok = false; x += m; } return ok;
  }
  /** 처음부터 끝까지 한 번만 훑는 일(파형 그리기)이 쓰는 덩어리. 있으면 그것을 주고, 없으면 읽되 담아 두지 않는다. 담아 두면 곧 틀 소리가 밀려난다 */
  async scan(id: Id, i: number): Promise<Stereo> { const k = `${id}#${i}`; await this.load.get(k); return this.cache.get(k) ?? this.find(id)?.chunk(i) ?? [new Float32Array(0), new Float32Array(0)]; }
  /** 통째로 쓰는 짧은 소리(잔향 응답). 아직 다 올라오지 않았으면 null */
  short(id: Id, most: number): Stereo | null { const e = this.shorts.get(id); if (e) return e; const n = Math.min(this.len(id), most); if (!n) return null; const x: Stereo = [new Float32Array(n), new Float32Array(n)]; if (!this.read(id, 0, n, x)) return null; this.shorts.set(id, x); return x; }
  async whole(id: Id, a = 0, n = this.len(id) - a): Promise<Stereo> { const d: Stereo = [new Float32Array(n), new Float32Array(n)]; for (let x = 0; x < n; x += CHUNK) { const m = Math.min(CHUNK, n - x); await this.prepare(id, a + x, m); this.read(id, a + x, m, d, x); } return d; }
}
