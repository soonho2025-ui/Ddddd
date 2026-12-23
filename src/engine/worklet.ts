/** 소리 출력: 작업자가 만든 덩어리를 순서대로 내보내고 지금 몇 번째 표본인지 알려 준다. */
declare const registerProcessor: (n: string, c: any) => void; declare const currentFrame: number; declare class AudioWorkletProcessor { port: MessagePort; constructor(o?: any) }
interface B { n: number; l: Float32Array; r: Float32Array }
registerProcessor('eight-out', class extends AudioWorkletProcessor {
  q: B[] = []; gen = -1; on = false; at = 0; off = 0; src: MessagePort | null = null; dry = 0; g = 0; tick = 0; end = Infinity;
  constructor() { super(); this.port.onmessage = e => { const m = e.data; if (m.port) { this.src = m.port; m.port.onmessage = (x: MessageEvent) => this.take(x.data); } else if (m.stop) { this.on = false; this.gen = m.gen; } }; }
  take(m: any) {
    if (m.gen < this.gen) return; if (m.fresh) { this.gen = m.gen; if (m.jump) { this.q = []; this.at = m.n; this.off = 0; this.on = true; this.g = 0; } this.end = m.end ?? Infinity; } if (m.gen !== this.gen || !m.l) return;
    const i = this.q.findIndex(b => b.n >= m.n), b: B = { n: m.n, l: m.l, r: m.r }; if (i >= 0) { const o = this.q[i]!; if (o.n === m.n && m.fresh) for (let k = 0; k < 256; k++) { const w = k / 256; b.l[k] = o.l[k]! * (1 - w) + b.l[k]! * w; b.r[k] = o.r[k]! * (1 - w) + b.r[k]! * w; } this.q.length = i; } this.q.push(b);
  }
  process(_: any, outs: Float32Array[][]) {
    const [l, r] = outs[0]! as [Float32Array, Float32Array?]; const n = l.length; let w = 0; if (++this.tick % 4 === 0) this.src?.postMessage({ gen: this.gen, n: this.at }); if (this.tick % 6 === 0) this.port.postMessage({ gen: this.gen, n: this.at, f: currentFrame, q: this.q.length, on: this.on, dry: this.dry });
    while (w < n && this.on) { const b = this.q[0]; if (!b) { this.dry++; break; } if (b.n + b.l.length <= this.at) { this.q.shift(); continue; } if (b.n > this.at) { this.at = b.n; } const o = this.at - b.n, m = Math.min(b.l.length - o, n - w); for (let i = 0; i < m; i++) { this.g = Math.min(1, this.g + 1 / 192); l[w + i] = b.l[o + i]! * this.g; if (r) r[w + i] = b.r[o + i]! * this.g; } w += m; this.at += m; if (this.at >= this.end) { this.on = false; this.port.postMessage({ gen: this.gen, n: this.at, f: currentFrame, on: false, ended: true }); } }
    if (!this.on && this.g > 0 && this.q[0]) { const b = this.q[0]!; let o = this.at - b.n; for (let i = w; i < n && this.g > 0; i++, o++) { this.g = Math.max(0, this.g - 1 / 192); if (o >= 0 && o < b.l.length) { l[i] = b.l[o]! * this.g; if (r) r[i] = b.r[o]! * this.g; } } if (this.g <= 0) this.q = []; } return true;
  }
});
