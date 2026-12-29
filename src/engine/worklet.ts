/** 소리 출력: 작업자가 만든 덩어리를 순서대로 내보내고 지금 몇 번째 표본인지 알려 준다. */
export {}; declare const registerProcessor: (n: string, c: any) => void; declare const currentFrame: number; declare class AudioWorkletProcessor { port: MessagePort; constructor(o?: any) }
interface B { n: number; l: Float32Array; r: Float32Array }
registerProcessor('eight-out', class extends AudioWorkletProcessor {
  q: B[] = []; gen = -1; /** 이보다 앞선 차례의 소리는 받지 않는다. 멈춘 뒤에 뒤늦게 닿은 소리가 나오지 않게 한다 */ dead = 0; on = false; at = 0; off = 0; src: MessagePort | null = null; dry = 0; g = 0; tick = 0; end = Infinity; /** 재생 중에 자리를 옮기면 듣던 소리를 짧게 줄여 새 소리와 겹친다 */ rest: { l: Float32Array; r: Float32Array; i: number } | null = null;
  constructor() { super(); this.port.onmessage = e => { const m = e.data; if (m.port) { this.src = m.port; m.port.onmessage = (x: MessageEvent) => this.take(x.data); } else if (m.stop) { this.on = false; this.dead = m.id; } }; }
  take(m: any) {
    if (m.gen < this.gen || m.id < this.dead) return; if (m.fresh) { this.gen = m.gen; if (m.jump) { if (this.g > 0) this.rest = this.tail(); this.q = []; this.at = m.n; this.off = 0; this.on = true; this.g = 0; } this.end = m.end ?? Infinity; } if (m.gen !== this.gen || !m.l) return;
    const i = this.q.findIndex(b => b.n >= m.n), b: B = { n: m.n, l: m.l, r: m.r }; if (i >= 0) { const o = this.q[i]!; if (o.n === m.n && m.fresh) for (let k = 0; k < 256; k++) { const w = k / 256; b.l[k] = o.l[k]! * (1 - w) + b.l[k]! * w; b.r[k] = o.r[k]! * (1 - w) + b.r[k]! * w; } this.q.length = i; } this.q.push(b);
  }
  /** 지금 자리부터 192표본(4ms)에 걸쳐 0으로 줄어드는 소리. 덩어리의 경계를 넘어서도 이어진다 */
  tail(): { l: Float32Array; r: Float32Array; i: number } { const l = new Float32Array(192), r = new Float32Array(192); let i = 0, at = this.at; for (const b of this.q) { if (this.g <= 0 || i >= 192) break; for (let o = at - b.n; o >= 0 && o < b.l.length && i < 192 && this.g > 0; o++, i++, at++) { this.g = Math.max(0, this.g - 1 / 192); l[i] = b.l[o]! * this.g; r[i] = b.r[o]! * this.g; } } this.g = 0; return { l, r, i: 0 }; }
  process(_: any, outs: Float32Array[][]) {
    const [l, r] = outs[0]! as [Float32Array, Float32Array?]; const n = l.length; let w = 0; if (++this.tick % 4 === 0) this.src?.postMessage({ gen: this.gen, n: this.at }); if (this.tick % 6 === 0) this.port.postMessage({ gen: this.gen, n: this.at, f: currentFrame, q: this.q.length, on: this.on, dry: this.dry });
    while (w < n && this.on) { const b = this.q[0]; if (!b) { this.dry++; break; } if (b.n + b.l.length <= this.at) { this.q.shift(); continue; } if (b.n > this.at) { this.at = b.n; } const o = this.at - b.n, m = Math.min(b.l.length - o, n - w); for (let i = 0; i < m; i++) { this.g = Math.min(1, this.g + 1 / 192); l[w + i] = b.l[o + i]! * this.g; if (r) r[w + i] = b.r[o + i]! * this.g; } w += m; this.at += m; if (this.at >= this.end) { this.on = false; this.port.postMessage({ gen: this.gen, n: this.at, f: currentFrame, on: false, ended: true }); } }
    if (!this.on && this.g > 0) { this.rest = this.tail(); this.q = []; } else w = 0;
    if (this.rest) { const t = this.rest; for (let i = w; i < n && t.i < 192; i++, t.i++) { l[i]! += t.l[t.i]!; if (r) r[i]! += t.r[t.i]!; } if (t.i >= 192) this.rest = null; } return true;
  }
});
