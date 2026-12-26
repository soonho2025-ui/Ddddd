/** 재생 엔진. 소리 장치의 시계를 기준으로 화면을 그리고, 앞으로 쓸 프레임을 미리 풀어 둔다. */
import type { Kernel } from '../core/kernel.ts'; import { type Asset, type Id, type Project, type Seq, seqEnd } from '../core/model.ts';
import { type Tick, SR, TICKS_PER_SAMPLE as TS, frameAt, frameStart, fps } from '../core/time.ts';
import { hexLin } from '../gpu/color.ts'; import type { Gpu, Tex } from '../gpu/gpu.ts'; import { type Backend, Host, type Source, openGpu } from './host.ts'; import type { Files } from './files.ts'; import { Pace } from './pace.ts'; import type { Need } from '../render/renderer.ts'; import type { Lab } from '../vision/lab.ts'; import type { St } from '../audio/fx.ts';
export interface Meters { n: number; m: [Id, { peak: [number, number]; rms: number }][]; red: number; mo: number; sh: number; late: number }
export type ViewMode = 'plain' | 'zebra' | 'heat' | 'focus' | 'diff';
const VIEW: Record<ViewMode, number> = { plain: 0, zebra: 1, heat: 2, focus: 3, diff: 4 };
/** 비교 화면: 나눔선 오른쪽(또는 전체)에 보일 문서와 시각 */
export interface Compare { p: Project; q: Seq; t: (T: Tick) => Tick; split: number }
export interface Stats { fps: number; want: number; draw: number; /** 그림 장치에서 한 장에 든 시간(어림) */ gpu: number; q: number; dry: number; miss: number; bytes: number; late: number }
export interface PlayerOpt { canvas: HTMLCanvasElement; files: Files; kernel: Kernel; lab: Lab; backend?: Backend; maxSide?: number; budget?: number; replace?: () => HTMLCanvasElement }
const bufs = (x: any): Transferable[] => (ArrayBuffer.isView(x) ? [x.buffer as ArrayBuffer] : x && typeof x === 'object' ? Object.values(x).filter(v => ArrayBuffer.isView(v)).map(v => (v as ArrayBufferView).buffer as ArrayBuffer) : []);
export class Player {
  host!: Host; p!: Project; q!: Seq; T: Tick = 0; playing = false; waiting = false; speed = 1; loop: [Tick, Tick] | null = null; volume = 1; /** 블루투스 등 추가 지연(ms) */ lag = 0;
  ac: AudioContext | null = null; private node: AudioWorkletNode | null = null; private out: GainNode | null = null; private aw!: Worker; private ready!: Promise<void>; private calls = new Map<string, [(v: any) => void, (e: Error) => void]>(); private seq = 0; private have = new Map<Id, Source>();
  private gen = -1; private heardGen = -1; private rep: { n: number; f: number; on: boolean; gen: number } | null = null; private wrap: [number, number] | null = null; private base = { T: 0, at: 0 }; private endT = Infinity; private mute = false;
  private dirty = true; private shown = -1; private job = 0; private busy: Promise<void> | null = null; private far = -1; private raf = 0; private ahead = new Map<number, Need[]>(); private cw = 640; private ch = 360; mode: ViewMode = 'plain'; compare: Compare | null = null; only: Id[] | null = null;
  /** 화질 단계 조절 */ pace = new Pace(); auto = true; private win = { t0: 0, drew: 0, cost: 0, /** 그림 장치가 쓴 시간과 끝낸 장수 */ gpu: 0, done: 0 }; private behind = new Map<Id, number>(); stats: Stats = { fps: 0, want: 0, draw: 0, gpu: 0, q: 1, dry: 0, miss: 0, bytes: 0, late: 0 };
  ontime: (T: Tick) => void = () => {}; onstate: () => void = () => {}; onmeter: (m: Meters) => void = () => {}; onerror: (e: string) => void = () => {}; onframe: ((T: Tick) => void) | null = null; /** 제때 풀지 못해 화면이 밀린 원본 */ onheavy: (ids: Id[]) => void = () => {}; private o: PlayerOpt;
  constructor(o: PlayerOpt) { this.o = o; }
  static async open(o: PlayerOpt): Promise<Player> {
    const s = new Player(o); const gpu = await openGpu(o.canvas, o.backend ?? 'auto', o.replace); s.host = new Host(gpu, o.kernel, o.lab, { maxSide: o.maxSide ?? 960, budget: o.budget ?? 3.2e8 }); gpu.budget = (o.budget ?? 3.2e8) * 2.2; s.guard(gpu);
    s.aw = o.files.worker('audio'); const out = new MessageChannel(), lab = new MessageChannel(); s.link = out.port2; lab.port1.onmessage = async e => { const { id, task, input } = e.data; try { const r = await o.lab.run(task, input, bufs(input)); lab.port1.postMessage({ id, out: r }, bufs(r)); } catch (x) { lab.port1.postMessage({ id, err: (x as Error).message }); } };
    s.ready = new Promise((ok, no) => { s.aw.onerror = e => { no(new Error(`소리 작업자를 시작하지 못했습니다: ${e.message}`)); }; s.aw.onmessage = e => { const m = e.data; if (m.t === 'ready') ok(); else s.heard(m); }; }); s.aw.postMessage({ t: 'init', wasm: await o.files.wasm(), out: out.port1, lab: lab.port2 }, [out.port1, lab.port2]); await s.ready; s.raf = requestAnimationFrame(s.tick); return s;
  }
  /** 그림 장치가 끊겼다. 휴대폰에서 앱을 오래 뒤에 두었거나 장치가 되살아났을 때 생긴다 */ onlost: () => void = () => {}; private guard(g: Gpu): void { g.onlost = () => { if (this.host.gpu === g) this.onlost(); }; if (g.lost) queueMicrotask(() => g.onlost?.()); }
  /** 그림 장치를 새로 열어 보던 화면을 잇는다. 원본과 해독기, 분석 자료는 그대로 넘겨받고 그림만 새로 올린다. 소리는 그동안에도 이어진다. */
  async revive(kind?: Backend): Promise<boolean> {
    const o = this.o, old = this.host; if (!o.replace) return false; const gpu = await openGpu(o.replace(), kind ?? o.backend ?? 'auto', o.replace); if (gpu.lost) return false;
    const h = new Host(gpu, o.kernel, o.lab, { maxSide: old.store.maxSide, budget: old.store.budget }); gpu.budget = old.gpu.budget; h.store.adopt(old.store); h.bank.adopt(old.bank); this.host = h; this.job++; this.busy = null; this.sent = []; this.ahead.clear(); this.behind.clear(); this.far = this.shown = -1; this.settled = false; this.dirty = true; this.guard(gpu); return true;
  }
  private link: MessagePort | null = null; /** 아직 화면에 알리지 않은 소리 크기 */ private level: Meters | null = null; private told = 0;
  private heard(m: any): void {
    if (m.t === 'go') { this.heardGen = m.gen; if (m.jump) this.gen = m.gen; } else if (m.t === 'meter') { this.stats.late = m.late; this.level = m; } else if (m.t === 'loop') this.wrap = m.loop; else if (m.key && this.calls.has(m.key)) { const c = this.calls.get(m.key)!; this.calls.delete(m.key); if (m.t === 'err') c[1](new Error(m.e)); else c[0](m.x); } else if (m.t === 'err') this.onerror(m.e);
  }
  private ask<T>(m: any): Promise<T> { return new Promise((ok, no) => { const key = `k${++this.seq}`; this.calls.set(key, [ok, no]); this.aw.postMessage({ ...m, key }); }); }
  /** 손가락이나 마우스로 처음 건드렸을 때 소리 장치를 연다. */
  async unlock(): Promise<boolean> {
    if (!this.ac) { try { const ac = new AudioContext({ sampleRate: SR, latencyHint: 'interactive' }); this.ac = ac; await ac.audioWorklet.addModule(this.o.files.worklet()); this.node = new AudioWorkletNode(ac, 'eight-out', { numberOfInputs: 0, outputChannelCount: [2] }); this.out = ac.createGain(); this.out.gain.value = this.volume; this.node.connect(this.out).connect(ac.destination); this.node.port.onmessage = e => { const m = e.data; this.stats.dry = m.dry ?? this.stats.dry; if (m.ended && this.playing && m.gen >= this.gen) { this.stopAt(this.endT); return; } this.rep = m; }; this.node.port.postMessage({ port: this.link }, [this.link!]); this.link = null; } catch (e) { this.ac = null; this.onerror(`소리 장치를 열지 못해 화면만 재생합니다: ${(e as Error).message}`); this.mute = true; } }
    if (this.ac && this.ac.state !== 'running') await Promise.race([this.ac.resume().catch(() => {}), new Promise(z => setTimeout(z, 400))]); return this.ac?.state === 'running';
  }
  setVolume(v: number): void { this.volume = v; if (this.out && this.ac) this.out.gain.setTargetAtTime(v, this.ac.currentTime, 0.01); }
  /** 문서를 바꾼다. 재생 중이면 소리는 끊기지 않고 이어진다. */
  set(p: Project, q: Seq): void { const snd = p !== this.p || q !== this.q; this.p = p; this.q = q; this.dirty = true; this.ahead.clear(); this.far = -1; if (snd) this.aw.postMessage({ t: 'set', p, q }); if (!this.playing) this.T = Math.max(0, this.T); }
  async attach(a: Asset, s: Source, progress?: (t: string) => void): Promise<string[]> { this.have.set(a.id, s); if (a.audio || a.src.gen) this.aw.postMessage({ t: 'attach', a, src: s.pcm ? { pcm: s.pcm } : { blob: s.blob, name: s.name } }); const w = await this.host.attach(a, s, progress); this.dirty = true; this.ahead.clear(); this.far = -1; return w; }
  detach(id: Id): void { this.have.delete(id); this.host.detach(id); this.aw.postMessage({ t: 'detach', id }); this.dirty = true; }
  source(id: Id): Source | undefined { return this.have.get(id); }
  sources(): Map<Id, Source> { return this.have; }
  /** 원본 소리 조각 */ pcm(id: Id, a: number, n: number): Promise<St> { return this.ask({ t: 'pcm', id, a, n }); }
  /** 파형 그림용 최고값·평균값(10ms마다 두 값) */ peaks(id: Id): Promise<Float32Array> { return this.ask({ t: 'peaks', id }); }
  /** 지금 문서의 소리를 섞어 받는다 */ mix(p: Project, q: Seq, a: number, n: number, limiter = true): Promise<St> { return this.ask({ t: 'mix', p, q, a, n, limiter }); }
  setIr(id: string, pcm: St): void { this.aw.postMessage({ t: 'ir', id, pcm }); }
  touch(): void { this.dirty = true; }
  resize(w: number, h: number): void { w = Math.max(16, Math.round(w)); h = Math.max(16, Math.round(h)); if (w === this.cw && h === this.ch) return; this.cw = w; this.ch = h; this.dirty = true; this.ahead.clear(); this.far = -1; }
  /** 지금 그리는 화면 크기: 표시 크기와 시퀀스 크기 중 작은 쪽에 화질 단계를 곱한다. */
  private dim(part = this.playing ? this.pace.k : 1): [number, number] { const q = this.q, k = Math.min(1, this.cw / q.w, this.ch / q.h) * part; return [Math.max(2, Math.round((q.w * k) / 2) * 2), Math.max(2, Math.round((q.h * k) / 2) * 2)]; }
  get end(): Tick { return seqEnd(this.q); }
  seek(T: Tick, snap = true): void { T = Math.max(0, Math.round(T)); if (snap) T = frameStart(frameAt(T, this.q.rate), this.q.rate); if (this.playing) { this.T = T; this.launch(T); } else if (T !== this.T) { this.T = T; this.ontime(T); } this.dirty = true; }
  step(n: number): void { if (this.playing) this.pause(); const f = Math.max(0, frameAt(this.T, this.q.rate) + n); this.seek(frameStart(f, this.q.rate), false); }
  /** 시작을 기다리는 차례와, 첫 장면들이 풀리기를 기다리는 중인지 */ private turn = 0; private hold = false;
  async play(o: { from?: Tick; to?: Tick; loop?: [Tick, Tick] | null } = {}): Promise<void> { if (o.loop !== undefined) this.loop = o.loop; let T = o.from ?? this.T; const E = o.to ?? this.end; if (this.loop && (T < this.loop[0] || T >= this.loop[1])) T = this.loop[0]; if (!this.loop && T >= E - 1) T = 0; if (E <= 0) return; /* 누른 순간부터 앞 장면들을 풀기 시작한다. 소리 장치를 여는 동안을 놀리지 않고, 소리가 먼저 나가 첫머리에 이웃 장면이 보이는 일도 막는다 */ const turn = ++this.turn; this.endT = E; this.T = T; this.rep = null; this.gen = Infinity; this.base = { T, at: 0 }; this.win = { t0: 0, drew: 0, cost: 0, gpu: 0, done: 0 }; this.ahead.clear(); this.far = -1; this.playing = this.waiting = this.hold = true; this.onstate(); await this.unlock(); await this.primed(turn); if (turn === this.turn && this.playing) { this.launch(this.T); this.onstate(); } }
  /** 처음 다섯 장이 풀릴 때까지 기다린다. 0.3초가 지나면 그냥 시작한다 */
  private async primed(turn: number): Promise<void> { const t0 = performance.now(); while (turn === this.turn && performance.now() - t0 < 300) { const l = [...this.ahead.values()].slice(0, 5); if (l.length === 5 && !this.host.r.missingOf(l.flat()).length) return; await new Promise(z => setTimeout(z, 8)); } }
  private launch(T: Tick): void { this.turn++; this.hold = false; this.T = T; this.waiting = true; this.gen = Infinity; this.rep = null; this.base = { T, at: 0 }; const n = (t: Tick) => Math.round(t / TS / this.speed); if (this.ac && this.ac.state === 'running' && !this.mute) this.aw.postMessage({ t: 'play', n: n(T), rate: this.speed, end: this.loop ? undefined : n(this.endT), loop: this.loop ? [n(this.loop[0]), n(this.loop[1])] : null }); else { this.waiting = false; this.base = { T, at: performance.now() }; } }
  pause(): void { if (!this.playing) return; this.stopAt(this.T); }
  toggle(): Promise<void> | void { return this.playing ? this.pause() : this.play(); }
  private stopAt(T: Tick): void { this.turn++; this.hold = false; this.playing = false; this.waiting = false; this.node?.port.postMessage({ stop: true, gen: this.heardGen }); this.aw.postMessage({ t: 'stop' }); this.T = Math.max(0, Math.min(T, Math.max(this.end, 0))); const f = frameAt(this.T, this.q.rate); this.T = frameStart(f, this.q.rate); this.dirty = true; this.ontime(this.T); this.onstate(); }
  setSpeed(v: number): void { this.speed = v; if (this.playing) this.launch(this.T); }
  setLoop(l: [Tick, Tick] | null): void { this.loop = l; if (this.playing) this.launch(this.T); }
  /** 편집 시각 T의 소리를 장치로 내보낸 순간(소리 시계의 표본 번호). 아직 그 뒤로 나아가지 않았으면 null */
  outAt(T: Tick): number | null { const r = this.rep, n = T / TS / this.speed; return r?.on && r.gen >= this.gen && r.n > n ? r.f - (r.n - n) : null; }
  /** 지금 스피커에서 나오는 소리의 시퀀스 시각. 아직 소리가 시작되지 않았으면 null */
  clock(now = performance.now()): Tick | null {
    if (this.hold) return null; if (this.mute || !this.ac || this.ac.state !== 'running') { if (!this.base.at) this.base = { T: this.T, at: now }; let t = this.base.T + ((now - this.base.at) / 1000) * this.speed * SR * TS; if (this.loop && t >= this.loop[1]) t = this.loop[0] + ((t - this.loop[0]) % (this.loop[1] - this.loop[0])); return t; }
    const r = this.rep; if (!r || !r.on || r.gen < this.gen) return null; const ac = this.ac, o = ac.getOutputTimestamp?.(); let ct = ac.currentTime - (ac.outputLatency || ac.baseLatency || 0); if (o && o.contextTime && o.performanceTime && now - o.performanceTime < 500) { const x = o.contextTime + (now - o.performanceTime) / 1000; if (x <= ac.currentTime + 0.05 && x > ac.currentTime - 0.6) ct = x; } let n = r.n + (ct * SR - r.f) - (this.lag / 1000) * SR; n = Math.max(this.base.T / TS / this.speed, n); if (this.wrap && n >= this.wrap[1]) n = this.wrap[0] + ((n - this.wrap[0]) % (this.wrap[1] - this.wrap[0])); return n * TS * this.speed;
  }
  private tick = (now: number): void => {
    this.raf = requestAnimationFrame(this.tick); if (!this.q) return; try {
      if (this.playing) { const c = this.clock(); if (c !== null) { if (this.waiting) { this.waiting = false; this.win.t0 = now; this.onstate(); } const t = c + 0.012 * SR * TS * this.speed; if (!this.loop && t >= this.endT) { if (this.mute || !this.ac || this.ac.state !== 'running') { this.stopAt(this.endT); return; } this.T = Math.max(0, this.endT - 1); } else this.T = Math.max(0, Math.round(t)); } this.adapt(now); }
      /* 아주 벅찬 기기에서는 몇 장마다 한 장만 풀어 고르게 보여 준다 */ const f0 = frameAt(this.T, this.q.rate); let f = this.playing ? f0 - (f0 % this.pace.skip) : f0; /* 더 걸러 그리게 되는 순간 이미 보인 장보다 앞으로 되돌아가지 않는다(지나간 장면을 다시 풀게 된다) */ if (this.playing && f < this.shown && this.shown <= f0) f = this.shown; this.host.store.brisk = this.playing; this.host.store.thin = this.playing && this.pace.skip > 1; const down = this.host.gpu.lost; if (this.playing && !down) this.fetchAhead(f); /* 앞서 보낸 두 장을 그림 장치가 아직 그리고 있으면 더 보내지 않는다. 쌓아 두면 보이는 화면이 소리보다 늦어지고, 몸 읽기처럼 같은 장치를 쓰는 일이 그 뒤에서 기다린다 */ const lag = this.ease(), draw = (this.dirty || f !== this.shown) && lag < 2 && !down && !(this.hold && this.host.r.missingOf(this.ahead.get(f) ?? []).length);
      /* 재생선과 시각 글자, 소리 크기도 그릴 때마다 화면 전체를 다시 합치게 한다. 그림 장치가 밀려 있으면 그림과 함께만 바꾼다(그래도 1초에 네 번은 바꾼다) */ if (draw || !lag || now - this.told > 250) { this.told = now; if (this.playing && !this.waiting) this.ontime(this.T); if (this.level) { this.onmeter(this.level); this.level = null; } }
      if (draw) this.paint(f);
    } catch (e) { this.onerror((e as Error).message); this.dirty = false; this.shown = frameAt(this.T, this.q.rate); }
  };
  private sent: number[] = []; private freed = 0; private looked = 0;
  /** 그림 장치가 끝낸 장마다 든 시간을 어림해 모으고, 아직 그리고 있는 장수를 돌려준다. 화면 갱신 때만 살펴보므로 그 틈만큼은 뺀다 */
  private ease(): number { const n = this.host.gpu.lag, t = performance.now(), gap = Math.min(40, t - this.looked); this.looked = t; while (this.sent.length > n) { const a = Math.max(this.sent.shift()!, this.freed); this.win.gpu += Math.max(0, t - a - gap); this.win.done++; this.freed = t; } return n; }
  /** 앞으로 보일 프레임을 순서대로 미리 청한다. 지나간 요청은 거둔다. */
  private fetchAhead(f: number): void {
    const N = Math.max(6, Math.min(14, Math.round((fps(this.q.rate) * 0.35) / this.pace.skip))), [W, H] = this.dim(), r = this.host.r, L = this.loop, R = this.q.rate; const la = L ? frameAt(L[0], R) : 0, lb = L ? frameAt(L[1] - 1, R) + 1 : Infinity; const z = this.pace.skip, f1 = f + ((z - (f % z)) % z), at = (k: number) => { const x = f1 + k * z; const y = x >= lb ? la + ((x - la) % (lb - la)) : x; return y - (y % z); }; const list = Array.from({ length: N }, (_, k) => at(k)); for (const k of this.ahead.keys()) if (!list.includes(k)) this.ahead.delete(k); let made = 0; for (const x of list) if (!this.ahead.has(x)) { if (++made > 3) break; this.ahead.set(x, r.collect(this.p, this.q, frameStart(x, R), W, H)); } if (!made && f === this.far) return; this.far = f;
    for (const n of r.missingOf(this.ahead.get(f) ?? [])) if (n.k === 'frame') this.behind.set(n.a, (this.behind.get(n.a) ?? 0) + 1);
    const pins: [Id, number][] = [], keep = new Map<Id, Set<number>>(); const want: Need[] = []; for (const x of list) for (const n of this.ahead.get(x) ?? []) { if (n.k === 'frame') { pins.push([n.a, n.i]); let s = keep.get(n.a); if (!s) keep.set(n.a, (s = new Set())); s.add(n.i); } want.push(n); } this.host.store.pin(pins); for (const [a, s] of keep) this.host.store.keep(a, i => s.has(i)); const ms = r.missingOf(want); this.stats.miss = ms.length; for (const n of ms) void (n.k === 'frame' ? this.host.store.ensure([[n.a, n.i]]) : n.k === 'data' ? this.host.bank.ensure(n.id) : this.host.flows.ensure(n.a, n.i, n.j, n.q)).then(() => { if (!this.playing) this.dirty = true; }, () => {});
  }
  private paint(f: number): void {
    const [W, H] = this.dim(), T = frameStart(f, this.q.rate), r = this.host.r, cmp = this.compare; const job = ++this.job; this.dirty = false; let soon = false; if (!this.playing) { const ns = r.collect(this.p, this.q, T, W, H); const keep = new Map<Id, Set<number>>(); for (const n of ns) if (n.k === 'frame') { let s = keep.get(n.a); if (!s) keep.set(n.a, (s = new Set())); s.add(n.i); } if (cmp) for (const n of r.collect(cmp.p, cmp.q, cmp.t(T), W, H)) { ns.push(n); if (n.k === 'frame') { let s = keep.get(n.a); if (!s) keep.set(n.a, (s = new Set())); s.add(n.i); } } const ms = r.missingOf(ns); if (ms.length) { soon = true; for (const [a, s] of keep) this.host.store.keep(a, i => s.has(i)); const go = async () => { await r.prepare(this.p, this.q, T, W, H, false); if (cmp) await r.prepare(cmp.p, cmp.q, cmp.t(T), W, H, false); }; this.busy = go().then(() => { if (job === this.job) this.dirty = true; }, e => { if (job === this.job && (e as Error).message !== '취소') this.onerror((e as Error).message); }); } }
    const t0 = performance.now(); const G = this.host.gpu; const opt = { lenient: true, ...(this.only ? { only: this.only } : {}), ...(this.playing && this.pace.k < 1 ? { fast: true } : {}) }; const a = r.frame(this.p, this.q, T, W, H, opt); this.stats.miss = r.missing; let b: Tex | null = null; if (cmp) b = r.frame(cmp.p, cmp.q, cmp.t(T), W, H, { lenient: true }); /* 화면판의 크기는 화질 단계가 바뀌어도 그대로 둔다. 바꾸면 그림 장치가 앞의 일을 다 끝낼 때까지 앱이 멈춘다 */ G.resize(...this.dim(1)); this.host.g.into('view', null, [a, b ?? a], { bg: hexLin(this.q.bg).slice(0, 3), split: b ? cmp!.split : 1, mode: VIEW[this.mode], lo: 0.02, hi: 0.96, k: 4 }); G.mark(); r.release(a); if (b) r.release(b); const d = performance.now() - t0; this.sent.push(t0 + d); this.stats.draw = this.stats.draw * 0.9 + d * 0.1; this.stats.bytes = this.host.store.bytes; this.shown = f; this.win.drew++; this.win.cost += d; this.settled = !soon; this.onframe?.(T);
  }
  settled = false;
  /** 지금 장면이 정확한 프레임으로 다 그려질 때까지 기다린다. */
  async settle(): Promise<void> { for (let k = 0; k < 600; k++) { if (this.busy) await this.busy; if (!this.dirty && this.settled && this.shown === frameAt(this.T, this.q.rate)) return; await new Promise(z => requestAnimationFrame(z)); } throw new Error('화면 준비가 끝나지 않았습니다'); }
  /** 밀리면 화질 단계를 낮추고, 여유가 계속되면 되돌린다. */
  private adapt(now: number): void { const w = this.win; if (now - w.t0 < 1000 || this.waiting) return; const got = (w.drew / (now - w.t0)) * 1000, want = Math.min(fps(this.q.rate) * this.speed, 60); this.stats.fps = got; this.stats.want = want / this.pace.skip; if (this.behind.size) { const l = [...this.behind].filter(([, n]) => n > want * 0.25).map(([a]) => a); if (l.length) this.onheavy(l); this.behind.clear(); } this.stats.gpu = w.gpu / Math.max(1, w.done); if (this.auto && this.pace.second(now, got, want, Math.max(w.cost / Math.max(1, w.drew), this.stats.gpu))) { this.ahead.clear(); this.far = -1; } this.stats.q = this.pace.k; w.t0 = now; w.drew = w.cost = w.gpu = w.done = 0; }
  dispose(): void { cancelAnimationFrame(this.raf); this.aw.terminate(); void this.ac?.close(); this.host.gpu.dispose(); }
}
