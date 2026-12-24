/** 가벼운 편집용 사본: 큰 영상을 미리보기 크기로 줄인 같은 장 수의 사본. 번호가 원본과 하나씩 맞고, 내보내기에는 쓰지 않는다. */
import { ALL_FORMATS, BlobSource, EncodedPacket, EncodedVideoPacketSource, Input, Mp4OutputFormat, Output, WebMOutputFormat, type InputVideoTrack } from 'mediabunny';
import { type Kernel, out } from '../core/kernel.ts'; import type { Asset } from '../core/model.ts'; import { fps } from '../core/time.ts';
import { type VCodec, encoderFor } from '../engine/codec.ts'; import { type Sink, memorySink } from '../engine/sink.ts'; import { VideoReader } from './reader.ts'; import { openMedia } from './open.ts';
export interface Lite { blob: Blob; n: number; w: number; h: number; side: number; codec: string; /** 원본과 다른 색 표시로 담겼을 때만 */ color?: NonNullable<Asset['color']>; ms: number }
export interface LiteCtl { stop?: () => boolean; wait?: () => Promise<void> | null; progress?: (p: number) => void; sink?: Sink }
/** 처음 장에서 뒤로 여덟 장만 풀면 어느 장이든 나온다 */ export const GOP = 8;
/** 저절로 만들 만큼 무거운가: 미리보기보다 1.5배 이상 크고, 1080p 60장보다 풀 화소가 많거나 풀기 느린 형식 */
export function heavy(a: Asset, side: number): boolean { if (a.kind !== 'video' || !a.w || !a.h) return false; const big = Math.max(a.w, a.h); if (big < side * 1.5) return false; const px = a.w * a.h * (a.rate ? fps(a.rate) : 30); return px > 1920 * 1080 * 60 * 1.02 || (/^ap/.test(a.codec ?? '') && big > 1920); }
/** 사본의 크기(원본의 화소 방향 그대로, 회전 전) */
export function liteSize(w: number, h: number, side: number): [number, number] { const k = Math.min(1, side / Math.max(w, h)); return [Math.max(16, Math.round((w * k) / 2) * 2), Math.max(16, Math.round((h * k) / 2) * 2)]; }
const NEXT: VCodec[] = ['avc', 'vp9', 'vp8', 'av1'];
export async function makeLite(blob: Blob, name: string, a: Asset, side: number, k: Kernel, ctl: LiteCtl = {}): Promise<Lite> {
  const t0 = performance.now(), m = await openMedia(blob, name, k, a), rd = m.reader; if (!rd) { m.dispose(); throw new Error('영상이 아닙니다'); } const sink = ctl.sink ?? memorySink(); let enc: VideoEncoder | null = null;
  try {
    const n = rd.count, turn = (((a.rot ?? 0) % 180) + 180) % 180 === 90, [w, h] = liteSize(turn ? a.h! : a.w!, turn ? a.w! : a.h!, side), rate = a.rate ? fps(a.rate) : 30, bps = Math.round(Math.max(1.2e6, w * h * Math.min(60, rate) * 0.2));
    let cfg: VideoEncoderConfig | null = null, codec: VCodec = 'avc'; for (const c of NEXT) { cfg = await encoderFor({ codec: c, w, h, fps: rate, bps, bits: 8, look: 'bt709' }); if (cfg) { codec = c; break; } } if (!cfg) throw new Error('이 기기에서는 사본을 만들 수 없습니다');
    const O = new Output({ format: codec === 'avc' ? new Mp4OutputFormat({ fastStart: 'reserve' }) : new WebMOutputFormat(), target: sink.target }), src = new EncodedVideoPacketSource(codec); O.addVideoTrack(src, { maximumPacketCount: n }); await O.start();
    let fail: Error | null = null, dconf: VideoDecoderConfig | undefined, exact = true, put = 0, chain: Promise<void> = Promise.resolve(); const us = (i: number) => Math.round((i * 1e6) / 30);
    enc = new VideoEncoder({ output: (c, md) => { if (md?.decoderConfig && !dconf) dconf = md.decoderConfig; const d = new Uint8Array(c.byteLength); c.copyTo(d); const i = Math.round((c.timestamp * 30) / 1e6), first = put++ === 0; chain = chain.then(() => src.add(new EncodedPacket(d, c.type, i / 30, 1 / 30), first && dconf ? { decoderConfig: dconf } : undefined)).catch(e => { fail ??= e as Error; }); }, error: e => { fail ??= e as Error; } }); enc.configure(cfg);
    const cv = new Map<number, VideoFrame>(); let cx: OffscreenCanvasRenderingContext2D | null = null;
    rd.onFrame = async (i, f) => {
      const cs = f.colorSpace, fm = f.format ?? ''; if (/^(I420|I420A|NV12|I422|I444|I420P10|I420P12|I422P10|I444P10)$/.test(fm) && exact) {
        const r = f.visibleRect ?? { width: f.codedWidth, height: f.codedHeight }, W = r.width, H = r.height, nv = fm === 'NV12', bits = /P10/.test(fm) ? 10 : /P12/.test(fm) ? 12 : 8, sx = /422|420|NV12/.test(fm) ? 2 : 1, sy = /420|NV12/.test(fm) ? 2 : 1, b = new Uint8Array(f.allocationSize()), lay = await f.copyTo(b);
        const o = new Uint8Array((w * h * 3) / 2), cw = w / 2, ch = h / 2; const plane = (q: number, pw: number, ph: number, c: number, dst: Uint8Array, dw: number, dh: number, shift: number) => { const L = lay[q]!, len = L.stride * (ph - 1) + pw * c * (bits > 8 ? 2 : 1); k.call('plane_shrink', b.subarray(L.offset, L.offset + len), len, pw, ph, L.stride, c, bits, out(dst), dw, dh, shift); };
        plane(0, W, H, 1, o.subarray(0, w * h), w, h, 0); const pw = Math.ceil(W / sx), ph = Math.ceil(H / sy); /* 색 표본은 밝기 표본 왼쪽에 맞춰져 있다: 줄인 뒤에도 같은 자리에 두려면 덮는 범위를 옮긴다 */ const shift = sx === 2 ? (1 - pw / cw) / 4 : 0.25 - pw / cw / 4;
        if (nv) { const t = new Uint8Array(cw * ch * 2); plane(1, pw, ph, 2, t, cw, ch, shift); for (let q = 0, u = w * h, v = u + cw * ch; q < cw * ch; q++) { o[u + q] = t[q * 2]!; o[v + q] = t[q * 2 + 1]!; } } else { plane(1, pw, ph, 1, o.subarray(w * h, w * h + cw * ch), cw, ch, shift); plane(2, pw, ph, 1, o.subarray(w * h + cw * ch), cw, ch, shift); }
        cv.set(i, new VideoFrame(o, { format: 'I420', codedWidth: w, codedHeight: h, timestamp: us(i), colorSpace: { primaries: cs?.primaries ?? 'bt709', transfer: cs?.transfer ?? 'bt709', matrix: cs?.matrix ?? 'bt709', fullRange: cs?.fullRange ?? false } as VideoColorSpaceInit })); return; }
      /* 화소를 바로 읽을 수 없는 장치(여러 휴대폰의 하드웨어 해독기)는 그림판에 줄여 그린다. 이때 색 표시는 사본의 것을 따른다 */
      if (i && exact && cv.size + put) throw new Error('해독 형식이 중간에 바뀌었습니다'); exact = false; if (!cx) { cx = new OffscreenCanvas(w, h).getContext('2d', { alpha: false })!; cx.imageSmoothingEnabled = true; cx.imageSmoothingQuality = 'high'; } cx.drawImage(f, 0, 0, w, h); cv.set(i, new VideoFrame(cx.canvas, { timestamp: us(i), alpha: 'discard' }));
    };
    const ahead: Promise<void>[] = []; for (let i = 0; i < Math.min(5, n); i++) { const p = rd.need(i, true); p.catch(() => {}); ahead.push(p); }
    for (let i = 0; i < n; i++) {
      if (ctl.stop?.()) throw new Error('그만두었습니다'); const z = ctl.wait?.(); if (z) await z; await ahead[i]; if (i + 5 < n) { const p = rd.need(i + 5, true); p.catch(() => {}); ahead[i + 5] = p; } const f = cv.get(i); if (!f) throw new Error(`${i}번 화면을 읽지 못했습니다`); cv.delete(i);
      while (enc.encodeQueueSize > 4 && !fail) await new Promise(q => setTimeout(q, 2)); if (fail) { f.close(); throw fail; } enc.encode(f, { keyFrame: i % GOP === 0 }); f.close(); if (i % 8 === 0) { ctl.progress?.(i / n); await chain; }
    }
    await enc.flush(); await chain; if (fail) throw fail; if (put !== n) throw new Error(`사본의 장 수가 다릅니다(${put}/${n})`); await O.finalize(); const b = await sink.done(codec === 'avc' ? 'video/mp4' : 'video/webm'); ctl.progress?.(1); const c = dconf?.colorSpace;
    return { blob: b, n, w, h, side, codec: cfg.codec, ms: performance.now() - t0, ...(exact ? {} : { color: { prim: c?.primaries ?? 'bt709', trc: (c?.transfer as string) ?? 'bt709', mat: (c?.matrix as string) ?? 'bt709', full: c?.fullRange ?? false } }) };
  } catch (e) { await sink.drop(); throw e; } finally { if (enc && enc.state !== 'closed') enc.close(); m.dispose(); }
}
/** 사본을 열어 원본과 장 수가 같은지 확인하고 읽기 도구를 돌려준다. */
export async function openLite(l: Pick<Lite, 'blob'>, n: number): Promise<{ reader: VideoReader; dispose(): void }> { const input = new Input({ source: new BlobSource(l.blob), formats: ALL_FORMATS }); try { const v = (await input.getPrimaryVideoTrack()) as InputVideoTrack | null; if (!v) throw new Error('사본이 비어 있습니다'); const reader = new VideoReader(v, 0); await reader.open(); if (reader.count !== n) throw new Error(`사본의 장 수가 다릅니다(${reader.count}/${n})`); return { reader, dispose: () => { reader.dispose(); input.dispose(); } }; } catch (e) { input.dispose(); throw e; } }
