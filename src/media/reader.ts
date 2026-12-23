/** 영상 파일의 프레임 표와 프레임 단위 해독기. 요청한 번호의 프레임을 정확히 한 번 돌려준다. */
import { EncodedPacketSink, type EncodedPacket, type InputVideoTrack } from 'mediabunny';
import { RATES, type Rate, type Tick, TPS, rate, sec } from '../core/time.ts';
import { type Frames, regularize } from '../core/speed.ts';
import { SoftDecoder } from './soft.ts';
const isSoft = (c: string) => /^ap(c[nhso]|4[hx])/.test(c);

export type OnFrame = (idx: number, f: VideoFrame) => void | Promise<void>;
export const MAXDEC = { n: 4 }; // 동시에 열어 둘 해독기 수(휴대폰 기준)
const live = new Set<VideoReader>();

export class VideoReader {
  frames!: Frames; rate: Rate | null = null; keys!: Int32Array; decoded = 0; seeks = 0; config!: VideoDecoderConfig; error: string | null = null;
  private sink: EncodedPacketSink; private byUs = new Map<number, number>(); private dec: VideoDecoder | null = null; private it: AsyncGenerator<EncodedPacket> | null = null; private next = 0; private fed = -1; private ended = false; private want = new Map<number, { p: Promise<void>; ok: () => void; no: (e: Error) => void; firm: boolean }>(); private busy = false; private used = 0; private soft = false; private wake: (() => void) | null = null; private gen = 0; onFrame: OnFrame = () => {}; /** 요청보다 앞서 해독된 다음 프레임(버리지 않고 보관하면 이어 읽기가 빨라진다) */ onExtra: OnFrame | null = null; private goal = Infinity;
  readonly track: InputVideoTrack; private zero: number;
  /** zero: 파일 전체의 시작 시각(초). 이 값이 0초가 된다. */
  constructor(track: InputVideoTrack, zero = 0) { this.track = track; this.zero = zero; this.sink = new EncodedPacketSink(track); }
  async open(progress?: (n: number) => void): Promise<void> {
    const c = await this.track.getDecoderConfig(); if (!c) throw new Error('해독 설정을 읽지 못했습니다'); this.config = c; const unit = 1 / (await this.track.getTimeResolution()); const ts: number[] = [], du: number[] = [], ky: boolean[] = [];
    for await (const p of this.sink.packets(undefined, undefined, { metadataOnly: true })) { ts.push(p.timestamp); du.push(p.duration); ky.push(p.type === 'key'); if (ts.length % 5000 === 0) progress?.(ts.length); }
    if (!ts.length) throw new Error('영상 프레임이 없습니다'); let o = ts.map((_, i) => i).sort((a, b) => ts[a]! - ts[b]!); const z = this.zero;
    // 편집 목록으로 잘린 음수 시각 프레임은 감춘다. 0초를 덮는 프레임이 없으면 직전 한 장을 0초로 쓴다.
    const eps = unit * 0.51, first = o.findIndex(i => ts[i]! - z >= -eps); if (first > 0) { const cover = ts[o[first]!]! - z > eps ? first - 1 : first; o = o.slice(cover); } else if (first < 0) o = o.slice(-1);
    // 같은 시각이 겹친 프레임은 화면에 보이는 마지막 것만 남긴다.
    const us = (i: number) => Math.round(ts[i]! * 1e6); o = o.filter((i, k) => { const same = k + 1 < o.length && us(o[k + 1]!) === us(i); if (same) this.dup.set(us(i), (this.dup.get(us(i)) ?? 1) + 1); return !same; });
    const pts = o.map((i, k) => (k === 0 ? Math.max(0, ts[i]! - z) : ts[i]! - z)); const last = o[o.length - 1]!, tail = du[last]! > 0 ? du[last]! : pts.length > 1 ? (pts[pts.length - 1]! - pts[0]!) / (pts.length - 1) : 1 / 30;
    const near = Object.values(RATES) as Rate[]; const est = pts.length > 1 ? (pts.length - 1) / (pts[pts.length - 1]! - pts[0]!) : 30; const cand = [...near]; for (const n of [10, 12, 15, 48, 90, 100, 144, 200]) cand.push(rate(n)); if (Number.isFinite(est) && est > 0) cand.push(rate(Math.max(1, Math.round(est * 100)), 100));
    const r = regularize(pts.map(sec), sec(pts[pts.length - 1]! + tail), Math.max(1, Math.round(unit * TPS)), cand); this.frames = r.frames; this.rate = r.rate;
    this.keys = new Int32Array(o.length); let k = 0; o.forEach((i, n) => { if (ky[i]) k = n; this.keys[n] = k; this.byUs.set(us(i), n); }); this.raw = Float64Array.from(o, i => ts[i]!);
  }
  private raw!: Float64Array;
  /** 같은 프레임 표를 나눠 쓰는 다른 해독기: 분석이 미리보기의 해독 순서를 흔들지 않는다. */
  twin(): VideoReader { const r = new VideoReader(this.track, this.zero); r.frames = this.frames; r.rate = this.rate; r.keys = this.keys; r.config = this.config; r.raw = this.raw; r.byUs = this.byUs; r.dup = this.dup; return r; }
  get count(): number { return this.raw.length; }
  /** 파일 안에서 0초로 삼은 시각(초) */ get origin(): number { return this.zero; }
  get pending(): number { return this.want.size; }
  /** 프레임 idx가 onFrame으로 전달되면 끝난다. firm: 재생이나 훑어보기가 밀어내지 못한다 */
  need(idx: number, firm = false): Promise<void> {
    const e = this.want.get(idx); if (e) { if (firm) e.firm = true; return e.p; } if (this.error) return Promise.reject(new Error(this.error)); let ok!: () => void, no!: (e: Error) => void; const p = new Promise<void>((a, b) => { ok = a; no = b; }); p.catch(() => {}); this.want.set(idx, { p, ok, no, firm }); this.kick(); if (!this.busy) void this.pump(); return p;
  }
  /** 더 필요 없는 요청을 거둔다(빠른 훑어보기). */
  cancel(keep: (i: number) => boolean, all = false): void { for (const [i, w] of this.want) if ((all || !w.firm) && !keep(i)) { this.want.delete(i); w.no(new Error('취소')); } }
  private kick(): void { const w = this.wake; this.wake = null; w?.(); }
  private nap(ms: number): Promise<void> { return new Promise(z => { const t = setTimeout(done, ms); function done() { clearTimeout(t); z(); } this.wake = done; }); }
  private async start(key: number): Promise<void> {
    this.stop(); const g = ++this.gen; this.seeks++; while (live.size >= MAXDEC.n) { let old: VideoReader | null = null; for (const r of live) if (!r.busy && r !== this && (!old || r.used < old.used)) old = r; if (!old) break; old.stop(); } live.add(this);
    const seen = new Map<number, number>(); this.dec = new (isSoft(this.config.codec) ? (SoftDecoder as unknown as typeof VideoDecoder) : VideoDecoder)({ output: f => { if (g !== this.gen) { f.close(); return; } this.decoded++; const dn = this.dup.get(f.timestamp); if (dn) { const c = (seen.get(f.timestamp) ?? 0) + 1; seen.set(f.timestamp, c); if (c < dn) { f.close(); return; } } const i = this.byUs.get(f.timestamp) ?? this.nearest(f.timestamp); this.next = i + 1; const w = this.want.get(i); if (!w) { let r: void | Promise<void> = undefined; if (this.onExtra && i > this.goal) try { r = this.onExtra(i, f); } catch { /* 미리 받은 프레임이라 실패해도 된다 */ } if (r) { this.hold++; const z = () => { this.hold--; f.close(); this.kick(); }; r.then(z, z); } else { f.close(); this.kick(); } return; } const end = (e?: Error) => { f.close(); this.want.delete(i); if (e) w.no(e); else w.ok(); this.kick(); }; try { const r = this.onFrame(i, f); if (r) { this.want.delete(i); this.hold++; r.then(() => { this.hold--; end(); }, e => { this.hold--; end(e as Error); }); } else end(); } catch (e) { end(e as Error); } }, error: e => { if (g !== this.gen) return; this.fail = e; this.kick(); } });
    this.dec.configure({ ...this.config, ...(this.soft ? { hardwareAcceleration: 'prefer-software' as const } : {}) }); const kp = await this.sink.getPacket(this.raw[key]! + 1e-9); if (g !== this.gen) return; this.it = this.sink.packets(kp ?? undefined); this.next = key; this.fed = key - 1; this.ended = false;
  }
  private fail: Error | null = null;
  private nearest(us: number): number { let lo = 0, hi = this.raw.length; while (lo < hi) { const m = (lo + hi) >> 1; if (this.raw[m]! * 1e6 <= us + 1.5) lo = m + 1; else hi = m; } return Math.max(0, lo - 1); }
  stop(): void { live.delete(this); this.gen++; if (this.dec && this.dec.state !== 'closed') try { this.dec.close(); } catch { /* 이미 닫힘 */ } this.dec = null; void this.it?.return(undefined); this.it = null; }
  private async pump(): Promise<void> {
    this.busy = true; let fails = 0;
    try {
      while (this.want.size) {
        this.used = performance.now(); if (this.fail) { this.fail = null; this.stop(); if (++fails > 3) throw new Error('이 기기에서 해독하지 못한 영상입니다'); this.soft = fails > 1; }
        const w = [...this.want.keys()].sort((a, b) => a - b); const t = w.find(i => i >= this.next) ?? w[0]!; this.goal = w[0]!;
        if (!this.dec || t < this.next || (this.keys[t]! > this.fed + 1 && this.keys[t]! > this.next + 8) || (this.ended && this.dec.decodeQueueSize === 0 && this.next <= t && this.flushed)) await this.start(this.keys[t]!);
        const d = this.dec!; this.flushed = false; if (d.state === 'closed') { this.fail ??= new Error('닫힘'); continue; }
        if (this.ended) { await this.nap(20); continue; } if (d.decodeQueueSize > 5 || this.hold > 3) { await this.nap(12); continue; }
        const r = await this.it!.next(); if (this.dec !== d) continue; if (r.done) { this.ended = true; try { await d.flush(); } catch (e) { this.fail = e as Error; } this.flushed = true; continue; }
        const p = r.value; const i = this.byUs.get(Math.round(p.timestamp * 1e6)); if (i !== undefined) this.fed = Math.max(this.fed, i); const c = new EncodedVideoChunk({ type: p.type, timestamp: Math.round(p.timestamp * 1e6), duration: Math.max(0, Math.round(p.duration * 1e6)), data: p.data }); try { d.decode(c); } catch (e) { this.fail = e as Error; }
      }
    } catch (e) { this.error = (e as Error).message; for (const w of this.want.values()) w.no(e as Error); this.want.clear(); this.stop(); } finally { this.busy = false; if (this.want.size && !this.error) void this.pump(); }
  }
  private flushed = false; private hold = 0; private dup = new Map<number, number>();
  dispose(): void { this.cancel(() => false, true); this.stop(); }
}
export const readerStats = () => ({ live: live.size });
export type { Tick };
