/** 앞말의 끝소리에 맞는 토씨를 붙인다. jo('영상', '을/를') → '영상을' */
const LAT = 'lmnr', DIG = '013678';
/** 0 받침 없음, 1 받침 있음, 2 ㄹ 받침 */
export function tailOf(w: string): 0 | 1 | 2 { /* 괄호 안의 풀이는 읽지 않고 그 앞말에 맞춘다: "5초(4박)를" */ const n = w.normalize('NFC'), s = (n.replace(/\s*\([^()]*\)$/, '') || n).replace(/[^\p{L}\p{N}]+$/u, ''), c = s[s.length - 1]; if (!c) return 0; const i = c.charCodeAt(0) - 0xac00; if (i >= 0 && i <= 11171) { const t = i % 28; return t === 0 ? 0 : t === 8 ? 2 : 1; } if (/\d/.test(c)) return DIG.includes(c) ? ('178'.includes(c) ? 2 : 1) : 0; const l = c.toLowerCase(); return LAT.includes(l) ? ('lr'.includes(l) ? 2 : 1) : 0; }
/** pair: '이/가', '을/를', '은/는', '과/와', '으로/로', '이라는/라는' */
/** 토씨만. 따옴표로 싼 낱말 뒤에 붙일 때 쓴다 */ export const josa = (w: string, pair: string): string => jo(`‘${w}`, pair).slice(w.length + 1);
export function jo(w: string, pair: string): string { /* 나+가는 내가다 */ if (w === '나' && pair === '이/가') return '내가'; const [a, b] = pair.split('/') as [string, string], t = tailOf(w); return w + (t === 0 || (t === 2 && a === '으로') ? b : a); }
