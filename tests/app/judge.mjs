/** 시킨 말 하나를 앱이 어떻게 했는지 적은 줄(said.js)을 보고, 말한 대로 되지 않은 것을 찾는다. 앱 없이도 돌므로 적어 둔 줄을 다시 판정할 수 있다: node tests/app/judge.mjs build/said/rows*.json */
import { readFileSync } from 'node:fs';
/** 사람이 읽을 말에 섞이면 안 되는 것 */ const BROKEN = /undefined|NaN|\[object|\bnull\b|Infinity|TypeError|ReferenceError|Cannot read|is not a |\$\{/;
/** 화면이나 소리가 달라지지 않는 것이 맞는 일: 나누기, 박자표, 표시, 이름, 맞추기, 내보내기 설정 */ const PLAIN = /^(beat\.|mark\.|take\.|sync\.|angle\.(sync|tc|clap)$|people\.(call|me|find)$|cut\.(beat|accent|tight|long|pattern|lead|len|lyric|join)$|split$|cut\.parts$|out\.|hist\.|prac\.|open$|check\.|view\.|play\.|speed\.(sample|interpret)$|edit\.(range|dup)$|last$|text\.(clear|snap)$)/;
/** 바꿀 것이 없었다고 밝힌 말 */ const ALREADY = /없습니다|없어|그대로|이미|거의|않습니다|않은|필요가|때만|곳이 없|뿐입니다/;
const mean = l => l.reduce((s, v) => s + v, 0) / Math.max(1, l.length), looks = r => (Array.isArray(r.look) ? r.look : []), LOUD = -70;
/** 소리가 달라졌는가: 크기, 길이, 또는 앞뒤 소리를 뺀 나머지 */ const heard = r => !!r.sound && typeof r.sound === 'object' && Object.values(r.sound).some(k => k.a.length !== k.b.length || (k.df ?? -120) > -58 || k.a.some((v, i) => Math.abs(v - k.b[i]) > 0.3 && Math.max(v, k.b[i]) > LOUD));
const seen = r => looks(r).some(x => x.d[0] >= 1.5) || (r.close?.[0] ?? 0) >= 1.2, longer = r => Math.abs(r.len[0] - r.len[1]) > 0.02;
export const changed = r => !r.same && (seen(r) || heard(r) || longer(r));
/** 한 가지만 시킨 말이면 방향과 값까지 본다: [무엇, 맞는가] */
const TELLS = {
  'color.bright': (a, r) => (a.ev ? [`밝기 ${a.ev > 0 ? '+' : '−'}`, Math.sign(mean(looks(r).map(x => x.b.l - x.a.l))) === Math.sign(a.ev)] : null),
  'color.sat': (a, r) => (a.s !== undefined && a.s !== 1 ? ['색의 진하기', Math.sign(mean(looks(r).map(x => x.b.s - x.a.s))) === Math.sign(a.s - 1)] : null),
  'color.temp': (a, r) => (a.v ? ['색온도', Math.sign(mean(looks(r).map(x => x.b.w - x.a.w))) === Math.sign(a.v)] : null),
  'color.contrast': (a, r) => (a.k && a.k !== 1 ? ['대비', Math.sign(mean(looks(r).map(x => x.b.c - x.a.c))) === Math.sign(a.k - 1)] : null),
  'fx:bw': (a, r) => (r.cmd[0].range ? null : ['흑백', mean(looks(r).map(x => x.b.s)) < 3]),
  'sound.gain': (a, r) => { const k = { music: 'music', song: 'music', cam: 'cam', voice: 'voice', fx: 'fx' }[a.to] ?? 'all', z = r.sound?.[k]; if (!z || !a.db || a.set) return null; const d = z.a.map((v, i) => (v > LOUD ? (z.b[i] ?? v) - v : null)).filter(v => v !== null && Math.abs(v) > 0.2); return d.length ? ['소리 크기', Math.sign(mean(d)) === Math.sign(a.db)] : null; },
  'sound.mute': (a, r) => { const k = { music: 'music', cam: 'cam', voice: 'voice', all: 'all' }[a.what ?? 'all'], z = r.sound?.[k]; if (!z || r.cmd[0].range || a.keep) return null; return a.on ? ['소리 켜기', Math.max(...z.b) > LOUD] : ['소리 끄기', Math.max(...z.b) < LOUD]; },
  'edit.end': (a, r) => (typeof a.at === 'number' && !a.only ? ['끝나는 때', Math.abs(r.len[1] - a.at) < 0.05] : null),
  'song.fit': (a, r) => (typeof a.to === 'number' ? ['길이', Math.abs(r.len[1] - a.to) < 0.05] : null),
  'speed.set': (a, r) => (typeof a.v === 'number' && !a.rel && r.facts ? ['빠르기', (r.facts.b.speeds ?? r.facts.b.prog.map(c => c[4])).some(v => Math.abs(Math.abs(v) - a.v) < 0.08)] : null),
  'tr.fade': (a, r) => { const l = looks(r); if (l.length < 2 || r.cmd[0].range || (a.type ?? 'black') !== 'black') return null; const o = []; if (a.i !== 0) o.push(l[0].b.l < l[0].a.l * 0.7); if (a.o !== 0) o.push(l.at(-1).b.l < l.at(-1).a.l * 0.9); return ['서서히', o.every(Boolean)]; },
  'out.vertical': (a, r) => (r.facts && !a.kind ? ['화면 모양', a.w ? Math.abs(r.facts.b.w / r.facts.b.h - a.w / a.h) < 0.02 : r.facts.b.h > r.facts.b.w] : null),
  'view.flip': (a, r) => (r.cmd[0].range ? null : ['뒤집힘', looks(r).some(x => x.m?.[3] === 1) || !looks(r).length]),
};
/** 편집본이 아니라 재생하는 방법을 바꾸는 일: 바뀐 뒤의 앱 상태가 말한 대로인가. 바뀌지 않은 상태는 줄에 적히지 않는다 */
const STATES = {
  'prac.count': (a, s) => ['카운트 소리', a.on === false ? s.tally === '0' : Number(s.tally) > 0],
  'prac.loop': (a, s) => ['되풀이', !!s.loop && s.loop !== 'null' && (!a.count || Number(s.tally) > 0)],
  'prac.slow': (a, s) => (a.make ? null : ['느리게 되풀이', !!s.loop && s.loop !== 'null' && Number(s.speed) === (a.v ?? 0.75)]),
};
/** 이 줄에서 말한 대로 되지 않은 것들 */
export function faults(r) {
  if (r.err) return [`오류: ${r.err}`]; const o = [], words = [...(r.says ?? []), ...(r.did ?? []), ...(r.miss ?? []).map(m => m.why ?? '')].map(String), did = (r.did ?? []).length, miss = (r.miss ?? []).length;
  if (r.page?.length) o.push(`쪽 오류: ${r.page}`); if (r.odd?.length || r.refused?.length) o.push(`편집본이 어긋남: ${JSON.stringify([r.odd, r.refused]).slice(0, 200)}`); const b = words.find(w => BROKEN.test(w)); if (b) o.push(`말이 깨짐: ${b}`); if (r.undo === 'bad' && !(r.cmd ?? []).some(c => /^hist\./.test(c.act) || (c.act === 'last' && c.args?.how === 'not'))) o.push('한 번에 되돌려지지 않음'); if (miss && r.miss.some(m => !String(m.why ?? '').trim())) o.push('까닭 없이 못 함');
  if (r.same && !Object.keys(r.state ?? {}).length && !words.length && !r.whose && Math.abs(r.T[0] - r.T[1]) < 1e-6 && !r.playing) o.push('아무 일도, 아무 말도 없음');
  if (!r.same && miss && !did) o.push('못 했다면서 편집본이 바뀜');
  if (!r.same && !miss && !changed(r) && !(r.cmd ?? []).every(c => PLAIN.test(c.act)) && !ALREADY.test(words.join(' '))) o.push('했다는데 화면도 소리도 그대로');
  if (!miss) for (const c of r.cmd ?? []) { const f = STATES[c.act]?.(c.args ?? {}, r.state ?? {}); if (f && !f[1]) o.push(`${f[0]}: 말한 대로가 아님`); }
  if (r.cmd?.length === 1 && !miss && !r.same) { const f = TELLS[r.cmd[0].act]?.(r.cmd[0].args ?? {}, r); if (f && !f[1]) o.push(`${f[0]}이(가) 말한 쪽과 다름`); }
  return o;
}
if (/judge\.mjs$/.test(process.argv[1] ?? '')) { const all = process.argv.slice(2).flatMap(f => JSON.parse(readFileSync(f, 'utf8'))); let n = 0; for (const r of all) { const l = faults(r); if (l.length) { n++; console.log(`✗ ${r.text} → ${(r.cmd ?? []).map(c => c.act + JSON.stringify(c.args ?? {}).slice(0, 70)).join(' + ')} | ${l.join(' / ')} | ${(r.says ?? []).at(-1)?.slice(0, 90) ?? ''} | 큰 그림 ${r.close ?? '-'}`); } } console.log(`${all.length - n}/${all.length}`); }
