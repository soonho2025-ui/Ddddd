/** 낱말과 시각: 지금 낱말 찾기, 화면에 나오는 줄로 묶기 */
export interface Cue { a: number; b: number; text: string }
/** 지금 강조할 낱말 번호. 경계 시각은 뒤 낱말에 속한다. */
export function cueAt(ws: readonly Cue[], t: number): number { let r = -1; for (let i = 0; i < ws.length; i++) { if (ws[i]!.a <= t) r = i; else break; } return r >= 0 && t < ws[r]!.b ? r : -1; }
/** 낱말을 줄로 묶는다: 줄바꿈 표시, 긴 쉼, 글자 수 한도 */
export function cueLines(ws: readonly Cue[], maxChars = 18, gap = Infinity): { a: number; b: number; ws: Cue[] }[] { const o: { a: number; b: number; ws: Cue[] }[] = []; let cur: Cue[] = [], n = 0; const flush = () => { if (cur.length) o.push({ a: cur[0]!.a, b: cur[cur.length - 1]!.b, ws: cur }); cur = []; n = 0; }; for (const w of ws) { const p = cur[cur.length - 1]; if (p && (w.a - p.b > gap || n + w.text.trim().length > maxChars || /\n$/.test(p.text))) flush(); cur.push(w); n += w.text.trim().length + 1; } flush(); return o; }
