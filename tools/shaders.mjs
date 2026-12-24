// shaders/*.wgsl → src/gpu/shaders.gen.ts
// 한 벌의 WGSL에서 WebGPU용 모듈과, naga로 번역한 WebGL2용 GLSL ES 3.00을 함께 만든다.
//   @@ 이름 | 텍스처 이름들(:3d 가능) | 유니폼 이름:형식 …        (전체 화면 조각 셰이더)
//   @@tri 이름 | …                                              (정점 색·uv를 받는 삼각형 셰이더)
import { readFileSync, readdirSync, writeFileSync, mkdirSync, existsSync } from 'node:fs';
import { execFileSync, spawnSync } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { cpus, homedir } from 'node:os';
import { createHash } from 'node:crypto';

const root = join(dirname(fileURLToPath(import.meta.url)), '..'), dir = join(root, 'shaders'), out = join(root, 'src/gpu/shaders.gen.ts'), tmp = join(root, 'build/sh');
const T = { f32: [4, 4, 1], vec2f: [8, 8, 2], vec3f: [16, 12, 3], vec4f: [16, 16, 4], mat3x3f: [16, 48, 9] };

export function layout(unis) {
  let o = 0; const r = {};
  for (const [name, type, n] of unis) {
    const t = T[type]; if (!t) throw new Error(`알 수 없는 유니폼 형식 ${type}`);
    if (n && type !== 'vec4f') throw new Error('배열은 vec4f만 쓸 수 있습니다');
    o = Math.ceil(o / t[0]) * t[0]; r[name] = [o / 4, type, n || 0]; o += n ? 16 * n : t[1];
  }
  return { size: Math.max(16, Math.ceil(o / 16) * 16), at: r };
}
const items = src => { // 최상위 선언(fn/const/struct)을 이름별로 나눈다
  const m = new Map(); let i = 0; const re = /(?:^|\n)(?:const\s+(\w+)[^;]*;|(?:fn|struct)\s+(\w+)[^{]*\{)/g; let k;
  while ((k = re.exec(src))) { const name = k[1] ?? k[2]; let e = re.lastIndex; if (!k[1]) { let d = 1; while (d) { const c = src[e++]; if (c === '{') d++; else if (c === '}') d--; } } m.set(name, src.slice(k.index, e).trim()); re.lastIndex = e; }
  return m;
};
const closure = (code, lib) => { const use = new Set(); const go = s => { for (const w of new Set(s.match(/\b[A-Za-z_]\w*\b/g) ?? [])) if (lib.has(w) && !use.has(w)) { use.add(w); go(lib.get(w)); } }; go(code); return [...lib].filter(([n]) => use.has(n)).map(([, s]) => s).join('\n'); };

export function build() {
  const files = readdirSync(dir).filter(f => f.endsWith('.wgsl') && f !== 'lib.wgsl').sort(); const lib = items(readFileSync(join(dir, 'lib.wgsl'), 'utf8')); const defs = [];
  for (const f of files) {
    const parts = readFileSync(join(dir, f), 'utf8').split(/^@@/m).slice(1);
    for (const p of parts) {
      const nl = p.indexOf('\n'), head = p.slice(0, nl), body = p.slice(nl + 1); const tri = head.startsWith('tri '); const [n, t = '', u = ''] = head.replace(/^tri /, '').split('|').map(s => s.trim());
      const tex = t.split(/\s+/).filter(Boolean).map(s => s.split(':')), unis = u.split(/\s+/).filter(Boolean).map(s => { const m = /^(\w+):(\w+)(?:\[(\d+)\])?$/.exec(s); if (!m) throw new Error(`${f} ${n}: 유니폼 ${s}`); return [m[1], m[2], m[3] ? +m[3] : 0]; });
      const L = layout(unis); let src = '';
      if (unis.length) src += `struct U { ${unis.map(([a, b, c]) => `${a}: ${c ? `array<vec4f, ${c}>` : b}`).join(', ')} }\n@group(0) @binding(0) var<uniform> u: U;\n`;
      if (tex.length) src += '@group(0) @binding(1) var smp: sampler;\n';
      tex.forEach(([a, d], i) => { src += `@group(0) @binding(${i + 2}) var ${a}: texture_${d === '3d' ? '3d' : '2d'}<f32>;\n`; if (d === '3d') { if (new RegExp(`\\bs_${a}\\b`).test(body)) src += `fn s_${a}(p: vec3f) -> vec4f { return textureSampleLevel(${a}, smp, p, 0.0); }\n`; if (new RegExp(`\\bl_${a}\\b`).test(body)) src += `fn l_${a}(p: vec3f) -> vec4f { let d = vec3i(textureDimensions(${a})); return textureLoad(${a}, clamp(vec3i(floor(p)), vec3i(0), d - 1), 0); }\n`; } else { for (const [k, code] of [[`s_${a}`, `(p: vec2f) -> vec4f { return textureSampleLevel(${a}, smp, p, 0.0); }`], [`l_${a}`, `(p: vec2f) -> vec4f { let d = vec2i(textureDimensions(${a})); return textureLoad(${a}, clamp(vec2i(floor(p)), vec2i(0), d - 1), 0); }`], [`d_${a}`, `() -> vec2f { return vec2f(textureDimensions(${a})); }`]]) if (new RegExp(`\\b${k}\\b`).test(body)) src += `fn ${k}${code}\n`; } });
      src += closure(body, lib) + '\n' + body.trim() + '\n';
      src += tri ? '@fragment fn fs(@builtin(position) pos: vec4f, @location(0) uv: vec2f, @location(1) col: vec4f) -> @location(0) vec4f { return main(uv, floor(pos.xy), col); }\n' : '@fragment fn fs(@builtin(position) pos: vec4f, @location(0) uv: vec2f) -> @location(0) vec4f { return main(uv, floor(pos.xy)); }\n';
      if (defs.some(d => d.name === n)) throw new Error(`셰이더 이름 중복 ${n}`); defs.push({ name: n, file: f, tri, tex, L, src });
    }
  }
  mkdirSync(tmp, { recursive: true }); const naga = [join(homedir(), '.cargo/bin/naga'), 'naga'].find(p => p === 'naga' || existsSync(p));
  /* 번역기(naga)가 없는 컴퓨터: 저장소에 든 번역본의 원본이 지금 셰이더와 똑같으면 그대로 쓴다 */ if (spawnSync(naga, ['--version']).status !== 0) { const old = existsSync(out) ? readFileSync(out, 'utf8') : ''; const lost = defs.filter(d => !old.includes(`wgsl: ${JSON.stringify(d.src)}, glsl: `)); if (lost.length) throw new Error(`셰이더 번역기 naga가 필요합니다(cargo install naga-cli). 바뀐 셰이더: ${lost.map(d => d.name).join(', ')}`); return defs.length; }
  for (const d of defs) {
    const h = createHash('sha1').update(d.src).digest('hex').slice(0, 16), a = join(tmp, `${d.name}.wgsl`), b = join(tmp, `${d.name}.${h}.frag`);
    if (!existsSync(b)) { writeFileSync(a, d.src); try { execFileSync(naga, ['--profile', 'es300', '--entry-point', 'fs', '--compact', a, b], { stdio: 'pipe' }); } catch (e) { console.error(`\n[셰이더 오류] ${d.file} · ${d.name}\n${e.stderr}`); process.exit(1); } }
    d.glsl = readFileSync(b, 'utf8').replace(/\n\s+/g, '\n').replace(/\n{2,}/g, '\n');
  }
  const js = `// tools/shaders.mjs가 생성한 파일입니다. 직접 고치지 마세요.\nexport interface ShaderDef { tri: boolean; tex: readonly string[]; dim3: number; size: number; at: Record<string, readonly [number, string, number]>; wgsl: string; glsl: string }\nexport const SHADERS: Record<string, ShaderDef> = {\n${defs.map(d => `  ${JSON.stringify(d.name)}: { tri: ${d.tri}, tex: ${JSON.stringify(d.tex.map(t => t[0]))}, dim3: ${d.tex.reduce((m, t, i) => m | (t[1] === '3d' ? 1 << i : 0), 0)}, size: ${d.L.size}, at: ${JSON.stringify(d.L.at)}, wgsl: ${JSON.stringify(d.src)}, glsl: ${JSON.stringify(d.glsl)} },`).join('\n')}\n};\n`;
  if (!existsSync(out) || readFileSync(out, 'utf8') !== js) writeFileSync(out, js); return defs.length;
}
if (process.argv[1] === fileURLToPath(import.meta.url)) { const t = Date.now(); console.log(`셰이더 ${build()}개 · ${Date.now() - t}ms · 코어 ${cpus().length}`); }
