/** 파일을 열어 원본 정보와 읽기 도구를 만든다. */
import { readChapters, readTimecode } from './chapters.ts';
import { ALL_FORMATS, BlobSource, EncodedPacketSink, Input } from 'mediabunny';
import { type Asset, uid } from '../core/model.ts';
import { SR, fps, fromSample } from '../core/time.ts';
import type { Kernel } from '../core/kernel.ts';
import { TrackPcm, type PcmSource } from './pcm.ts';
import { VideoReader } from './reader.ts';
import { proresInfo, soft } from './soft.ts';

export interface Opened { asset: Asset; reader?: VideoReader; pcm?: PcmSource; bitmap?: ImageBitmap; warn: string[]; dispose(): void }
/** 크기 + 앞·가운데·끝 표본의 SHA-256. 같은 파일을 다시 연결할 때 쓴다. */
export async function fingerprint(b: Blob): Promise<string> { const N = 262144, s = b.size; const parts = s <= N * 3 ? [b] : [b.slice(0, N), b.slice(s / 2 - N / 2, s / 2 + N / 2), b.slice(s - N)]; const d = await new Blob([String(s), ...parts]).arrayBuffer(); return [...new Uint8Array(await crypto.subtle.digest('SHA-256', d))].slice(0, 16).map(x => x.toString(16).padStart(2, '0')).join(''); }
const TC = /^\d\d:\d\d:\d\d[:;.]\d\d/;

export async function openMedia(blob: Blob, name: string, k: Kernel, prev?: Asset, progress?: (s: string) => void): Promise<Opened> {
  const warn: string[] = [], id = prev?.id ?? uid('a'); const hash = await fingerprint(blob); const base = { id, name, hash, size: blob.size, src: prev?.src ?? {} };
  if (/^image\//.test(blob.type) || /\.(png|jpe?g|webp|gif|avif|bmp|heic)$/i.test(name)) { const bm = await createImageBitmap(blob, { premultiplyAlpha: 'none' }).catch(() => { throw new Error('이 기기에서 열 수 없는 이미지입니다'); }); return { asset: { ...base, kind: 'image', dur: SR * 3600 * 5292000, w: bm.width, h: bm.height, ...keep(prev) }, bitmap: bm, warn, dispose: () => bm.close() }; }
  const input = new Input({ source: new BlobSource(blob), formats: ALL_FORMATS }); if (!(await input.canRead())) { input.dispose(); throw new Error('지원하지 않는 파일 형식입니다'); }
  try {
    const v = await input.getPrimaryVideoTrack(), au = (v && (await v.getPrimaryPairableAudioTrack())) ?? (await input.getPrimaryAudioTrack()); if (!v && !au) throw new Error('영상이나 소리가 들어 있지 않습니다'); const firsts = [v && (await v.getFirstTimestamp()), au && (await au.getFirstTimestamp())].filter((x): x is number => typeof x === 'number'); const zero = Math.max(0, Math.min(...firsts)); let reader: VideoReader | undefined, pcm: TrackPcm | undefined; let asset: Asset = { ...base, kind: v ? 'video' : 'audio', dur: 0 };
    if (v) {
      soft.k ??= k; const pro = (await v.getCodec()) === 'prores'; if (!pro && !(await v.canDecode().catch(() => false))) { const c = await v.getCodec(); throw new Error(`이 브라우저가 ${codecName(c)} 영상을 해독하지 못합니다. 크롬 최신판이나 다른 기기에서 열거나, 휴대폰 카메라 설정을 “높은 호환성(H.264)”으로 바꿔 촬영해 주세요`); }
      progress?.('프레임 표를 읽는 중'); reader = new VideoReader(v, zero); await reader.open(n => progress?.(`프레임 ${n.toLocaleString()}장 확인`)); const cs = await v.getColorSpace().catch(() => ({}) as VideoColorSpaceInit); const h = await v.getDisplayHeight(), w = await v.getDisplayWidth(); const cp = (await v.getCodecParameterString()) ?? ''; const bits = pro ? 10 : /^(hvc1|hev1)\.2|^av01\.\d+\.\w+\.10|^vp09\.02|^avc1\.(6E|7A)/i.test(cp) ? 10 : 8; const known = cs.matrix || cs.primaries;
      asset = { ...asset, dur: Math.round(reader.frames.end), w, h, rot: await v.getRotation(), frames: reader.count, vfr: !reader.rate, tol: reader.frames.tol, codec: cp || ((await v.getCodec()) ?? ''), color: { prim: cs.primaries ?? 'bt709', trc: (cs.transfer as string) ?? 'bt709', mat: (cs.matrix as string) ?? (h >= 720 || w >= 1280 ? 'bt709' : 'smpte170m'), full: cs.fullRange ?? false, bits, ...(known ? {} : { guessed: true }) } }; if (reader.rate) asset.rate = reader.rate; else { const f = reader.frames, n = f.pts.length; asset.rate = { num: Math.max(1, Math.round((n * 254016000000 * 1000) / f.end)), den: 1000 }; }
      if (pro) { const f = await new EncodedPacketSink(v).getFirstPacket(); const i = f && proresInfo(k, f.data); if (i) { asset.interlaced = i.inter === 1 ? 'tff' : i.inter === 2 ? 'bff' : ''; if (i.alpha) warn.push('ProRes의 투명 채널은 불투명으로 읽습니다.'); } if (Math.max(w, h) > 2000) warn.push('큰 ProRes 파일은 “가벼운 편집용 사본”을 만들면 훨씬 부드럽게 재생됩니다. 내보낼 때는 원본을 씁니다.'); }
      const br = await v.getAverageBitrate().catch(() => null); if (br) asset.bitrate = br; if (asset.vfr) warn.push('프레임 간격이 일정하지 않은 영상입니다. 원래 시각표를 그대로 사용합니다.');
    }
    if (au) { if (await au.canDecode().catch(() => false)) { pcm = new TrackPcm(au, k, zero); await pcm.open(); asset.audio = { sr: pcm.sr, ch: pcm.ch, codec: (await au.getCodec()) ?? '' }; if (!v) asset.dur = fromSample(pcm.n); } else warn.push(`소리 형식(${await au.getCodec()})을 해독할 수 없어 영상만 가져옵니다.`); }
    const tags = await input.getMetadataTags().catch(() => ({}) as any); if (tags.date) asset.captured = new Date(tags.date).toISOString(); for (const [key, val] of Object.entries(tags.raw ?? {})) if (/timecode/i.test(key) && typeof val === 'string' && TC.test(val)) asset.startTc = val; if (/mp4|quicktime|m4v/i.test(blob.type) || /\.(mp4|mov|m4v|m4a)$/i.test(name)) { if (!asset.startTc) { const tc = await readTimecode(blob, asset.rate ? Math.round(fps(asset.rate)) : 0).catch(() => null); if (tc) asset.startTc = tc; } const ch = await readChapters(blob).catch(() => []); if (ch.length) asset.chapters = ch.map(c => ({ t: Math.round(c.t * 254016000000), name: c.name })); }
    asset = { ...asset, ...keep(prev) }; return { asset, ...(reader ? { reader } : {}), ...(pcm ? { pcm } : {}), warn, dispose: () => { reader?.dispose(); input.dispose(); } };
  } catch (e) { input.dispose(); throw e; }
}
const keep = (p?: Asset): Partial<Asset> => { if (!p) return {}; const { grid, onsets, words, tags, rating, note, name, startTc } = p; return Object.fromEntries(Object.entries({ grid, onsets, words, tags, rating, note, name, startTc }).filter(([, v]) => v !== undefined)); };
const codecName = (c: string | null): string => ({ avc: 'H.264', hevc: 'HEVC(H.265)', av1: 'AV1', vp9: 'VP9', vp8: 'VP8', prores: 'ProRes' })[c ?? ''] ?? (c || '알 수 없는 형식의');
/** 소리만 연다(음향 작업자용). 영상과 같은 0초 기준을 쓴다. */
export async function openSound(blob: Blob, k: Kernel): Promise<TrackPcm | null> { const input = new Input({ source: new BlobSource(blob), formats: ALL_FORMATS }); if (!(await input.canRead())) { input.dispose(); return null; } const v = await input.getPrimaryVideoTrack(), au = (v && (await v.getPrimaryPairableAudioTrack())) ?? (await input.getPrimaryAudioTrack()); if (!au || !(await au.canDecode().catch(() => false))) { input.dispose(); return null; } const firsts = [v && (await v.getFirstTimestamp()), await au.getFirstTimestamp()].filter((x): x is number => typeof x === 'number'); const p = new TrackPcm(au, k, Math.max(0, Math.min(...firsts))); await p.open(); return p; }
