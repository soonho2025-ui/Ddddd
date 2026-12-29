/** 재생할 소리를 이어 만든다. 섞는 자리는 내보내기와 똑같이 512의 배수를 지키고, 거기서 필요한 만큼 잘라 내준다. 그래서 되풀이하는 구간의 앞뒤 끝은 아무 표본이나 될 수 있다.
    되풀이할 때는 다음 바퀴의 첫머리를 둘째 섞개로 미리 맞춰 두었다가, 구간이 끝나기 5ms 전부터 겹쳐 넘어간다. 겹침을 끝 쪽에 두어 첫 박의 세기는 그대로 남는다. */
import { breather } from '../core/breath.ts'; import { type Project, type Seq, AUD, XF, newTrack, seqEnd } from '../core/model.ts'; import { SR } from '../core/time.ts'; import { BLOCK, type St } from '../audio/fx.ts'; import type { Mixer } from '../audio/mixer.ts';
/** 이음매에서 겹치는 길이(5ms) */ export const SEAM = 240;
/** 한 바퀴의 가장 짧은 길이(43ms) */ export const SHORTEST = 2048;
/** 틀기 전에 꼭 올려 둘 길이, 틀면서 미리 올려 둘 길이, 다시 살피는 간격, 다음 바퀴를 맞추기 시작하는 때 */ const FIRST = BLOCK * 24, FAR = SR * 4, STEP = BLOCK * 32, SOON = SR * 8;
/** 연습 속도: 완성된 소리를 음높이 그대로 늘이거나 줄여 들려준다. */
export function practice(p: Project, q: Seq, v: number): Seq { const d = Math.round(seqEnd(q) / v); return { ...q, id: `${q.id}@${v}`, markers: [], holds: [], afx: [], gain: 0, tracks: [newTrack('audio', '연습', 'music', [{ id: `pr${v}`, kind: 'seq', seq: q.id, start: 0, map: [{ d, s: 0, v0: v, v1: v }], on: true, tf: XF, blend: 'normal', fx: [], aud: { ...AUD, pitch: 'keep' } }])] }; }
const down = (n: number): number => Math.floor(n / BLOCK) * BLOCK, up = (n: number): number => Math.ceil(n / BLOCK) * BLOCK, pair = (n = BLOCK): St => [new Float32Array(n), new Float32Array(n)];
/** 섞개 하나. 512의 배수 자리에서 한 덩어리씩 차례로 섞고, 아무 자리에서나 잘라 내준다. */
class Strand {
  readonly mx: Mixer; on = false; private buf = pair(); /** 다음에 섞을 자리(buf에는 바로 앞 덩어리가 있다) */ private at = 0; /** 앞 소리의 울림을 맞추는 끝자리 */ private goal = 0; /** 넘지 않을 자리 */ private lim = 0; /** 여기까지는 올라와 있다 */ private got = 0; private next = 0; private jobs: { to: number; p: Promise<void> }[] = []; private turn = 0; private fail: (e: unknown) => void;
  constructor(mx: Mixer, fail: (e: unknown) => void) { this.mx = mx; this.fail = fail; }
  /** n부터 내줄 수 있게 맞추기 시작한다. 앞 소리는 most초보다 앞에서부터는 섞지 않는다 */
  begin(n: number, lim: number, most?: number): void { this.turn++; this.on = true; this.mx.reset(); this.goal = down(n); this.at = this.got = this.next = this.mx.runup(this.goal, most); this.lim = up(lim); this.jobs = []; this.fetch(Math.min(this.goal + FIRST, this.lim)); this.reach(); }
  /** 다 썼다 */ end(): void { this.turn++; this.on = false; this.jobs = []; }
  /** 올려 둔 것이 그사이 밀려났을 수 있으니 처음부터 다시 살핀다 */ again(): void { this.got = this.next = this.at; this.jobs = []; this.fetch(Math.min(Math.max(this.at, this.goal) + FIRST, this.lim)); this.reach(); }
  private fetch(to: number): void { const my = this.turn, j = { to, p: Promise.resolve() }; j.p = this.mx.prepare(this.at, to - this.at).catch(e => { /* 한 소리를 읽지 못해도 나머지는 들려준다 */ if (my === this.turn) this.fail(e); }).then(() => { if (my !== this.turn) return; this.got = Math.max(this.got, to); this.jobs = this.jobs.filter(x => x !== j); }); this.jobs.push(j); }
  /** 앞으로 쓸 소리를 뒤에서 올려 둔다. 이미 올린 것도 다시 불러 두어, 다른 일이 밀어내지 못하게 한다 */
  private reach(): void { if (this.at < this.next) return; const to = Math.min(Math.max(this.at, this.goal) + FAR, this.lim); this.next = this.at + STEP; if (to > this.at) this.fetch(to); }
  has(n: number): boolean { return this.at >= this.goal && this.got >= Math.min(up(n), this.lim); }
  /** n까지 올라오기를 기다린다 */
  async until(n: number): Promise<void> { const my = this.turn, to = Math.min(up(n), this.lim); while (this.got < to && my === this.turn) { let j = this.jobs.find(x => x.to >= to); if (!j) { this.fetch(to); j = this.jobs[this.jobs.length - 1]!; } await j.p; } }
  private one(): void { this.mx.block(this.at, this.buf); this.at += BLOCK; }
  /** 앞 소리의 울림을 한 덩어리만큼 맞춘다. 할 일이 없거나 아직 올라오지 않았으면 false */
  warm(): boolean { if (this.at >= this.goal || this.got < this.at + BLOCK) return false; this.one(); return true; }
  /** 맞추기를 마저 끝낸다 */
  async settle(): Promise<void> { const my = this.turn, rest = breather(); while (this.at < this.goal) { if (this.got < this.at + BLOCK) await this.until(this.goal); await rest(); if (my !== this.turn) return; this.one(); } }
  /** [n, n + m)을 d의 o 자리에 적는다. 앞에서 뒤로만 부른다 */
  pull(n: number, m: number, d: St, o: number): void { while (m > 0) { if (n >= this.at) { this.one(); continue; } const i = n - this.at + BLOCK, k = Math.min(m, BLOCK - i); for (const c of [0, 1] as const) d[c].set(this.buf[c].subarray(i, i + k), o); n += k; o += k; m -= k; } this.reach(); }
}
export class Reel {
  /** 되풀이하는 구간(표본). 끝은 들어가지 않는다 */ loop: [number, number] | null = null; /** 다음에 내줄 번호. 되풀이해도 계속 늘어난다 */ pos = 0; /** 소리가 제때 올라오지 않아 멈춰 기다린 횟수 */ waits = 0; /** 소리를 읽지 못했다 */ onfail: (e: unknown) => void = () => {};
  private a: Strand; private b: Strand | null = null; private make: () => Mixer; private doc: [Project, Seq] | null = null; private turn = 0; /** 맞춰 두고 아직 틀지 않은 자리 */ private set0: { key: string; p: Promise<boolean> } | null = null;
  constructor(first: Mixer, make: () => Mixer) { this.a = new Strand(first, e => this.onfail(e)); this.make = make; }
  /** 지금 소리를 내는 섞개 */ get mixer(): Mixer { return this.a.mx; }
  get late(): number { return this.a.mx.late + (this.b?.mx.late ?? 0); }
  set(p: Project, q: Seq): void { this.doc = [p, q]; this.stop(); this.a.mx.set(p, q); this.b?.mx.set(p, q); }
  /** 하던 준비를 그만둔다. 원본이 바뀌어 맞춰 둔 것을 쓸 수 없을 때도 부른다 */ stop(): void { this.turn++; this.set0 = null; this.a.end(); this.b?.end(); }
  /** 번호를 시퀀스의 자리로 바꾼다 */ fold(n: number): number { const L = this.loop; return L && n >= L[1] ? L[0] + ((n - L[0]) % (L[1] - L[0])) : n; }
  /** 다음 바퀴의 첫머리를 맞추기 시작한다. 울림을 맞추려고 구간보다 더 긴 앞을 섞지는 않는다: 아주 짧은 구간에서 일이 몇십 배로 늘지 않게 한다 */
  private lead(L: [number, number]): Strand { if (!this.b) { const m = this.make(); m.metering = this.a.mx.metering; if (this.doc) m.set(...this.doc); this.b = new Strand(m, e => this.onfail(e)); } if (!this.b.on) this.b.begin(L[0] - SEAM, L[1], Math.max(0.35, (L[1] - L[0]) / SR)); return this.b; }
  /** 번호 n부터 낼 수 있게 맞춘다. 같은 자리를 미리 맞춰 두었으면 바로 끝난다. 그사이 다른 자리로 옮겼으면 false */
  open(n: number): Promise<boolean> { const key = `${n} ${this.loop ?? ''}`, old = this.set0?.key === key ? this.set0.p : null, my = old ? this.turn : ++this.turn; const p = old ? this.reopen(old, my) : this.ready(n, my); this.set0 = { key, p }; return p; }
  private async reopen(old: Promise<boolean>, my: number): Promise<boolean> { if (!(await old) || my !== this.turn) return false; this.a.again(); if (this.b?.on) this.b.again(); await this.a.until(this.fold(this.pos) + FIRST); return my === this.turn; }
  private async ready(n: number, my: number): Promise<boolean> {
    this.pos = n; this.b?.end(); const f = this.fold(n), L = this.loop, t = performance.now(); this.a.begin(f, L ? L[1] : Infinity); await this.a.settle(); await this.a.until(f + FIRST); if (my !== this.turn) return false;
    /* 여기까지 올리는 데 걸린 만큼은 더 앞까지 올려 두고 시작한다. 늘여 듣는 소리처럼 만드는 데 오래 걸리는 것이 곧바로 모자라지 않게 한다 */ const more = f + Math.min(FAR, Math.round(((performance.now() - t) * 1.5 * SR) / 1000)); await this.a.until(more); if (my === this.turn && L && more > L[1]) await this.lead(L).until(L[0] + Math.min(more - L[1], L[1] - L[0])); return my === this.turn;
  }
  /** 다음 512표본. 그사이 자리를 옮겼으면 null */
  async next(): Promise<St | null> {
    const my = this.turn, d = pair(); this.set0 = null; let i = 0;
    while (i < BLOCK) {
      const L = this.loop, f = this.fold(this.pos + i), cut = L ? L[1] - SEAM : Infinity; if (f < cut) { const m = Math.min(BLOCK - i, cut - f); if (!this.a.has(f + m)) { this.waits++; await this.a.settle(); await this.a.until(f + m); if (my !== this.turn) return null; } this.a.pull(f, m, d, i); i += m; continue; }
      /* 이음매: 끝나 가는 바퀴를 줄이면서 다음 바퀴를 키운다. 두 무게를 더하면 늘 1이다 */ const D = L![1] - L![0], m = Math.min(BLOCK - i, L![1] - f), b = this.lead(L!), u = pair(m), v = pair(m); if (!this.a.has(f + m) || !b.has(f - D + m)) { this.waits++; await this.a.settle(); await b.settle(); await Promise.all([this.a.until(f + m), b.until(f - D + m)]); if (my !== this.turn) return null; }
      this.a.pull(f, m, u, 0); b.pull(f - D, m, v, 0); for (const c of [0, 1] as const) for (let j = 0; j < m; j++) d[c][i + j] = u[c][j]! + (v[c][j]! - u[c][j]!) * ((f - cut + j + 0.5) / SEAM); i += m; if (f + m === L![1]) { this.a.end(); this.b = this.a; this.a = b; }
    }
    this.pos += BLOCK; return d;
  }
  /** 남는 틈에 다음 바퀴의 첫머리를 한 덩어리 맞춘다. 한 일이 있으면 true */
  idle(): boolean { const L = this.loop; return !!L && L[1] - SEAM - this.fold(this.pos) <= SOON && this.lead(L).warm(); }
}
