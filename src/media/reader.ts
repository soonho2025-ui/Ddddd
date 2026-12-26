/** 영상 파일의 프레임 표와 프레임 단위 해독기. 요청한 번호의 프레임을 정확히 한 번 돌려준다. */
import { EncodedPacketSink, type EncodedPacket, type InputVideoTrack } from 'mediabunny';
import { RATES, type Rate, type Tick, TPS, rate, sec } from '../core/time.ts';
import { type Frames, regularize } from '../core/speed.ts';
import { SoftDecoder } from './soft.ts';
const isSoft = (c: string) => /^ap(c[nhso]|4[hx])/.test(c);

export type OnFrame = (idx: number, f: VideoFrame) => void | Promise<void>;
/** 청하지 않은 장을 미리 건네받는다. 받아 갔으면 약속을, 이미 갖고 있어 필요 없으면 false를, 지금은 받지 않으면 undefined를 돌려준다 */
export type OnExtra = (idx: number, f: VideoFrame) => void | false | Promise<void>;
export const MAXDEC = { n: 4 }; // 동시에 열어 둘 해독기 수(휴대폰 기준)
const live = new Set<VideoReader>();

export class VideoReader {
  frames!: Frames; rate: Rate | null = null; keys!: Int32Array; decoded = 0; seeks = 0; config!: VideoDecoderConfig; error: string | null = null;
  private sink: EncodedPacketSink; private byUs = new Map<number, number>(); private dec: VideoDecoder | null = null; private it: AsyncGenerator<EncodedPacket> | null = null; private next = 0; private fed = -1; private ended = false; private want = new Map<number, { p: Promise<void>; ok: () => void; no: (e: Error) => void; firm: boolean }>(); private busy = false; private used = 0; private soft = false; private wake: (() => void) | null = null; private gen = 0; onFrame: OnFrame = () => {}; /** 요청보다 앞서 해독된 다음 프레임 */ onExtra: OnExtra | null = null; private goal = Infinity;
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
  /** 겹치는 전환이나 나란한 화면처럼 한 영상의 두세 곳을 번갈아 읽을 때는 자리마다 해독기를 하나씩 둔다. 하나로 오가면 한 장마다 열쇠 장부터 다시 풀어야 한다. */
  private mates: VideoReader[] = []; private boss: VideoReader | null = null; /** 요즘 읽던 자리들과 그 자리로 이어 읽은 횟수 */ private trail: { i: number; n: number }[] = [];
  /** 다시 시작하지 않고 곧 장 i에 닿는가 */ private near1(i: number): boolean { return this.want.has(i) || this.landing.has(i) || this.shelf.has(i) || (!!this.dec && !this.error && i >= this.next && (i - this.next <= 12 || (this.keys[i]! <= this.fed + 1 && i - this.next <= 40))); }
  private head(i: number): VideoReader {
    if (this.boss) return this; const k = this.trail.findIndex(z => Math.abs(z.i - i) <= 8), e = k < 0 ? { i, n: 0 } : this.trail.splice(k, 1)[0]!; e.i = i; if (k >= 0) e.n++; this.trail.push(e); if (this.trail.length > 4) this.trail.shift();
    if (!this.mates.length && (!this.dec || this.near1(i))) return this; const l = [this as VideoReader, ...this.mates].filter(r => r === this || !r.error); for (const r of l) if (r.near1(i)) return r; /* 거꾸로 읽는 자리 */ for (const r of l) if (r.dec && Math.abs(r.asked - i) <= 8) return r;
    const now = performance.now(), old = l.reduce((a, b) => (b.used < a.used ? b : a)); /* 얼마 전까지 이어 읽던 자리를 다시 청했다: 여러 곳을 번갈아 읽는 중이다 */ if (e.n < 2) return old; const free = l.find(r => !r.dec || (!r.busy && now - r.used > r.quiet / 1.5)); if (free) return free; if (this.mates.length >= 2) return old;
    const m = this.twin(); m.boss = this; m.onFrame = (k, f) => this.onFrame(k, f); m.onExtra = this.onExtra ? (k, f) => (this.onExtra ? this.onExtra(k, f) : false) : null; this.mates.push(m); return m;
  }
  /** 프레임 idx가 onFrame으로 전달되면 끝난다. firm: 재생이나 훑어보기가 밀어내지 못한다 */
  need(idx: number, firm = false): Promise<void> {
    const h = this.head(idx); if (h !== this) return h.need(idx, firm); const now = performance.now(), d = now - this.heard; if (this.heard && d < 5000) this.gap = Math.max(d, this.gap * 0.7); this.heard = now; const e = this.want.get(idx); if (e) { if (firm) e.firm = true; return e.p; } /* 이미 풀려서 올라가고 있는 장이면 그것을 기다린다. 처음부터 다시 풀지 않는다 */ const l = this.landing.get(idx); if (l) return l.catch(() => this.need(idx, firm)); const s = idx - this.asked; if (s) { this.run = s === this.step ? this.run + 1 : 0; this.step = s; this.asked = idx; } if (this.error) return Promise.reject(new Error(this.error)); let ok!: () => void, no!: (e: Error) => void; const p = new Promise<void>((a, b) => { ok = a; no = b; }); p.catch(() => {}); this.want.set(idx, { p, ok, no, firm }); this.kick(); if (!this.busy) void this.pump(); return p;
  }
  /** 더 필요 없는 요청을 거둔다(빠른 훑어보기). */
  cancel(keep: (i: number) => boolean, all = false): void { for (const [i, w] of this.want) if ((all || !w.firm) && !keep(i)) { this.want.delete(i); w.no(new Error('취소')); } for (const m of this.mates) m.cancel(keep, all); }
  private kick(): void { const w = this.wake; this.wake = null; w?.(); }
  /** 잠깐 쉰다. 그 사이 무슨 일이 있어 깨어났으면 true */ private nap(ms: number): Promise<boolean> { return new Promise(z => { const t = setTimeout(() => { this.wake = null; z(false); }, ms); this.wake = () => { clearTimeout(t); z(true); }; }); }
  /** 차례로 읽는 중인지 보는 값: 마지막에 청한 장, 앞 청과의 간격, 같은 간격이 이어진 횟수 */ private asked = -9; private step = 0; private run = 0;
  /** 차례로 읽는 중이면 청이 없는 동안에도 다음 몇 장을 미리 풀어 둔다. 그리는 동안 해독이 함께 나아간다 */ private get lead(): boolean { return this.run > 1 && this.step > 0 && this.step <= 4 && !!this.dec && this.dec.state === 'configured' && !this.ended && !this.fail && this.fed - this.goal < Math.min(this.room(), 4 * this.step); }
  /** 거꾸로 읽는 중이면 청한 장의 앞 몇 장을 함께 남긴다. 버리면 한 장 앞으로 갈 때마다 처음부터 다시 풀어야 한다 */ private get back(): boolean { return this.run > 0 && this.step < 0 && this.step >= -4; }
  private async start(key: number): Promise<void> {
    this.stop(); const g = ++this.gen; (this.boss ?? this).seeks++; while (live.size >= MAXDEC.n) { let old: VideoReader | null = null; for (const r of live) if (!r.busy && r !== this && (!old || r.used < old.used)) old = r; if (!old) break; old.stop(); } live.add(this);
    const seen = new Map<number, number>(); this.dec = new (isSoft(this.config.codec) ? (SoftDecoder as unknown as typeof VideoDecoder) : VideoDecoder)({ output: f => { if (g !== this.gen) { f.close(); return; } (this.boss ?? this).decoded++; const dn = this.dup.get(f.timestamp); if (dn) { const c = (seen.get(f.timestamp) ?? 0) + 1; seen.set(f.timestamp, c); if (c < dn) { f.close(); return; } } const i = this.byUs.get(f.timestamp) ?? this.nearest(f.timestamp); this.next = i + 1; this.take(i, f); }, error: e => { if (g !== this.gen) return; this.fail = e; this.kick(); } });
    this.dec.configure({ ...this.config, ...(this.soft ? { hardwareAcceleration: 'prefer-software' as const } : {}) }); const kp = await this.sink.getPacket(this.raw[key]! + 1e-9); if (g !== this.gen) return; this.it = this.sink.packets(kp ?? undefined); this.next = key; this.fed = key - 1; this.ended = false;
  }
  /** 풀려 나온 한 장: 청한 장이면 건네고, 앞서 풀린 장이면 미리 건네거나 선반에 올려 둔다. 청하기 전에 버리면 다음 청에서 열쇠 장부터 모두 다시 풀어야 한다. */
  private take(i: number, f: VideoFrame): void {
    const w = this.want.get(i); if (w) { this.want.delete(i); if (!this.want.size) this.goal = i; const end = (e?: Error) => { f.close(); if (e) w.no(e); else w.ok(); this.kick(); }; try { const r = this.onFrame(i, f); if (r) { this.hold++; this.landing.set(i, w.p); const z = () => { this.hold--; this.landing.delete(i); }; r.then(() => { z(); end(); }, e => { z(); end(e as Error); }); } else end(); } catch (e) { end(e as Error); } return; }
    if (this.back && i < this.goal && i >= this.goal - this.room() && !this.landing.has(i) && !this.shelf.has(i)) { if (this.shelf.size >= this.room()) this.sweep(Math.min(...this.shelf.keys()) + 1); this.shelf.set(i, f); this.kick(); return; }
    let r: void | false | Promise<void> = undefined; if (i <= this.goal || this.landing.has(i)) r = false; else if (this.onExtra) try { r = this.onExtra(i, f); } catch { /* 미리 받은 프레임이라 실패해도 된다 */ r = false; }
    if (r) { this.hold++; const z = () => { this.hold--; this.landing.delete(i); f.close(); this.kick(); }, q = r.then(z, e => { z(); throw e; }); q.catch(() => {}); this.landing.set(i, q); } else if (r === undefined && !this.shelf.has(i) && this.shelf.size < this.room()) { this.shelf.set(i, f); this.kick(); } else { f.close(); this.kick(); }
  }
  /** 앞서 풀렸지만 아직 청하지 않은 장들. 해독기의 그림판을 붙들고 있으므로 몇 장만, 잠깐만 둔다 */ private shelf = new Map<number, VideoFrame>(); private tidy: ReturnType<typeof setTimeout> | null = null;
  private room(): number { return Math.max(3, Math.min(8, Math.floor(5e7 / Math.max(1, (this.config.codedWidth || 1920) * (this.config.codedHeight || 1080) * 1.5)))); }
  /** 선반에서 before보다 앞의 장(after가 있으면 그보다 뒤의 장도)을 치운다 */ private sweep(before: number, after = Infinity): void { for (const [i, f] of this.shelf) if (i < before || i > after) { this.shelf.delete(i); f.close(); } }
  private rest(): void { if (this.tidy) clearTimeout(this.tidy); this.tidy = this.shelf.size || this.boss ? setTimeout(() => { this.tidy = null; if (this.busy) return; if (this.boss) this.stop(); else this.sweep(Infinity); }, this.quiet) : null; }
  /** 내보내기나 분석처럼 한 장에 오래 걸릴 수 있는 일이 읽고 있다 */ patient = false; private heard = 0; private gap = 0;
  /** 청이 이만큼(ms) 끊기면 다 읽은 것으로 본다. 느린 기기에서 한 장 그리는 데 걸리는 시간보다 짧으면, 이어 읽을 자리를 버리고 한 장마다 열쇠 장부터 다시 풀게 된다 */ private get quiet(): number { return (this.boss ?? this).patient ? 15000 : Math.max(1500, Math.min(15000, 4 * this.gap)); }
  private fail: Error | null = null; /** 해독이 끝나 그림 장치로 올라가고 있는 장 */ private landing = new Map<number, Promise<void>>();
  private nearest(us: number): number { let lo = 0, hi = this.raw.length; while (lo < hi) { const m = (lo + hi) >> 1; if (this.raw[m]! * 1e6 <= us + 1.5) lo = m + 1; else hi = m; } return Math.max(0, lo - 1); }
  stop(): void { live.delete(this); this.gen++; this.sweep(Infinity); if (this.dec && this.dec.state !== 'closed') try { this.dec.close(); } catch { /* 이미 닫힘 */ } this.dec = null; void this.it?.return(undefined); this.it = null; }
  private async pump(): Promise<void> {
    this.busy = true; let fails = 0, slow = 0;
    try {
      while (this.want.size || this.lead) {
        this.used = performance.now(); if (this.fail) { this.fail = null; this.stop(); if (++fails > 3) throw new Error('이 기기에서 해독하지 못한 영상입니다'); this.soft = fails > 1; }
        const w = [...this.want.keys()].sort((a, b) => a - b), idle = !w.length; if (!idle) { this.goal = w[0]!; if (this.back) this.sweep(-1, w[w.length - 1]!); else this.sweep(this.goal); let got = false; if (this.shelf.size) for (const i of w) { const f = this.shelf.get(i); if (f) { this.shelf.delete(i); this.take(i, f); got = true; } } if (got) continue; } const t = idle ? this.next : w.find(i => i >= this.next) ?? w[0]!;
        if (!this.dec || t < this.next || (this.keys[t]! > this.fed + 1 && this.keys[t]! > this.next + 8) || (this.ended && this.dec.decodeQueueSize === 0 && this.next <= t && this.flushed)) await this.start(this.keys[t]!);
        const d = this.dec!; this.flushed = false; if (d.state === 'closed') { this.fail ??= new Error('닫힘'); continue; }
        if (this.ended) { await this.nap(20); continue; } if (d.decodeQueueSize > 5 || this.hold > 3) { await this.nap(12); continue; }
        /* 청한 장까지 다 넣었으면 선반에 둘 수 있는 만큼만 더 넣는다. 해독기가 넣은 것을 다 풀고도 내놓지 않으면 뒤의 장을 더 봐야 하는 영상이다. 아직 푸는 중이면 기다린다(바쁠 때 더 넣으면 둘 곳이 없어 버리고 다시 풀게 된다) */ if (!idle && this.fed - w[w.length - 1]! >= this.room() - this.shelf.size) { if ((await this.nap(12)) || (d.decodeQueueSize > 0 && ++slow < 60)) continue; } slow = 0;
        const r = await this.it!.next(); if (this.dec !== d) continue; if (r.done) { this.ended = true; try { await d.flush(); } catch (e) { this.fail = e as Error; } this.flushed = true; continue; }
        const p = r.value; const i = this.byUs.get(Math.round(p.timestamp * 1e6)); if (i !== undefined) this.fed = Math.max(this.fed, i); const c = new EncodedVideoChunk({ type: p.type, timestamp: Math.round(p.timestamp * 1e6), duration: Math.max(0, Math.round(p.duration * 1e6)), data: p.data }); try { d.decode(c); } catch (e) { this.fail = e as Error; }
      }
    } catch (e) { this.error = (e as Error).message; for (const w of this.want.values()) w.no(e as Error); this.want.clear(); this.stop(); } finally { this.busy = false; this.rest(); if (this.want.size && !this.error) void this.pump(); }
  }
  private flushed = false; private hold = 0; private dup = new Map<number, number>();
  dispose(): void { this.cancel(() => false, true); this.stop(); for (const m of this.mates) m.dispose(); this.mates = []; }
}
export const readerStats = () => ({ live: live.size });
export type { Tick };
