/** 말로 한 수 읽기: 하나·두·스물, 십오·백이십팔, 반 */
const NAT: Record<string, number> = { 하나: 1, 한: 1, 둘: 2, 두: 2, 셋: 3, 세: 3, 석: 3, 넷: 4, 네: 4, 넉: 4, 다섯: 5, 여섯: 6, 일곱: 7, 여덟: 8, 여덜: 8, 아홉: 9, 열: 10, 열한: 11, 열두: 12, 열여섯: 16, 스무: 20, 스물: 20, 서른: 30 }; const DIG = '영일이삼사오육칠팔구';
/** 한자어 수: 십오 → 15, 백이십팔 → 128 */ export function sino(s: string): number | null { if (!s || /[^영일이삼사오육칠팔구십백천]/.test(s)) return null; let t = 0, d = 0, any = false; for (const c of s) { const i = DIG.indexOf(c); if (i >= 0) { if (d) return null; d = i; any = true; } else { const u = c === '십' ? 10 : c === '백' ? 100 : 1000; t += (d || 1) * u; d = 0; any = true; } } return any ? t + d : null; }
export const KN = `(?:\\d+(?:\\.\\d+)?|${Object.keys(NAT).sort((a, b) => b.length - a.length).join('|')}|[일이삼사오육칠팔구십백천]+|반|절반)`;
export const numOf = (s: string): number | null => (/^\d/.test(s) ? +s : s === '반' || s === '절반' ? 0.5 : NAT[s] ?? sino(s));
