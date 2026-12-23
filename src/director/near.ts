/** 비슷한 말 찾기: 문장을 자모로 풀어 이어진 조각의 무게(드문 조각일수록 큼)로 견준다. 활용이 달라도(느리게·느려지게) 같은 줄기를 알아본다. */
const L = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ', V = 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ', T = ' ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ';
export const jamo = (s: string): string => { let o = ''; for (const c of s) { const i = c.charCodeAt(0) - 0xac00; if (i < 0 || i > 11171) { o += c; continue; } const l = L[Math.floor(i / 588)]!, v = V[Math.floor((i % 588) / 28)]!, t = i % 28; o += (l === 'ㅇ' ? '' : l) + v + (t ? T[t] : ''); } return o; };
/** 뜻에 보탬이 되지 않는 말끝과 군말을 덜어 낸다. */
export const strip = (s: string): string => s.normalize('NFC').toLowerCase().replace(/["“”'‘’「『][^"“”'‘’」』]*["“”'‘’」』]/g, '〃').replace(/\d+(\.\d+)?/g, '0').replace(/[^가-힣a-z0〃\s%]/g, ' ').replace(/(^|\s)(좀|그냥|제발|막|한번|이제|일단|혹시|네가|니가|진짜|근데|그럼|약간|너무|그|저|거|것|수|있어|있을까|같아|같은데|보여)(?=\s|$)/g, '$1').replace(/(해|하|시켜|만들어|바꿔|넣어|잡아|맞춰|살려|올려|줄여|보여|그려)?\s?(줘요|줘|주세요|줄래요?|주라|주면\s?좋겠\S*|줄\s?수\s?있\S*|달라\S*|했으면\s?(좋겠\S*|해\S*)|봐|봐줘|할래요?|할게요?|하자|하고\s?싶\S*|부탁\S*|해요|해|하게|되게)(?=\s|$)/g, (_m, a?: string) => (a && !/^(해|하|시켜)$/.test(a) ? a : '')).replace(/\s+/g, ' ').trim();
const grams = (s: string): Map<string, number> => { const m = new Map<string, number>(), add = (k: string) => m.set(k, (m.get(k) ?? 0) + 1); for (const w of strip(s).split(' ')) { const j = `^${jamo(w)}`; for (let n = 3; n <= 5; n++) for (let i = 0; i + n <= j.length; i++) add(j.slice(i, i + n)); if (j.length < 4) add(j); } return m; };
export class Near {
  private idf = new Map<string, number>(); private docs: { v: Map<string, number>; n: number }[] = []; private def = 1;
  constructor(list: string[]) { const g = list.map(grams), df = new Map<string, number>(); for (const m of g) for (const k of m.keys()) df.set(k, (df.get(k) ?? 0) + 1); this.def = Math.log(list.length + 1); for (const [k, c] of df) this.idf.set(k, Math.log((list.length + 1) / (c + 0.5))); this.docs = g.map(m => this.vec(m)); }
  private vec(m: Map<string, number>): { v: Map<string, number>; n: number } { const v = new Map<string, number>(); let n = 0; for (const [k, c] of m) { const w = (1 + Math.log(c)) * (this.idf.get(k) ?? this.def * 0.6); v.set(k, w); n += w * w; } return { v, n: Math.sqrt(n) || 1 }; }
  /** 비슷한 순서대로 [번호, 비슷함 0–1] */
  find(q: string, skip = -1): [number, number][] { const a = this.vec(grams(q)), o: [number, number][] = []; this.docs.forEach((d, i) => { if (i === skip) return; let s = 0; for (const [k, w] of a.v) { const x = d.v.get(k); if (x) s += w * x; } if (s > 0) o.push([i, s / (a.n * d.n)]); }); return o.sort((x, y) => y[1] - x[1]); }
}
