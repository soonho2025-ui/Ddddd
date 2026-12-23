@@ copy | src | k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { return s_src(uv) * u.k; }
@@ fill | | color:vec4f
fn main(uv: vec2f, px: vec2f) -> vec4f { return u.color; }
@@ yuv_in | ty tu tv | m:mat3x3f prim:mat3x3f off:vec3f trc:f32 scale:vec3f nv:f32 site:vec2f size:vec2f rot:vec4f aa:f32 gain:f32
// 8/10비트 평면 YUV → 선형 Rec.709. site는 색차 표본 위치 보정(휘도 화소), rot는 화면 방향→저장 방향 회전, aa는 축소 배율이다.
fn one(uv: vec2f) -> vec3f { let c = uv + u.site / u.size; let y = s_ty(uv).r; var k = s_tu(c).rg; if (u.nv < 0.5) { k.y = s_tv(c).r; } return u.prim * decode_trc(u.m * (vec3f(y, k) * u.scale - u.off), i32(u.trc)); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = mat2x2f(u.rot.xy, u.rot.zw) * (uv - 0.5) + 0.5; let n = i32(clamp(ceil(u.aa - 0.05), 1.0, 6.0)); if (n == 1) { return vec4f(one(q) * u.gain, 1.0); } var s = vec3f(0.0); for (var j = 0; j < n; j++) { for (var i = 0; i < n; i++) { s += one(q + ((vec2f(f32(i), f32(j)) + 0.5) / f32(n) - 0.5) * u.aa / u.size); } } return vec4f(s / f32(n * n) * u.gain, 1.0); }
@@ rgb_in | src | trc:f32 prim:mat3x3f premul:f32 rot:vec4f aa:f32 gain:f32
fn one(p: vec2f) -> vec4f { let c = s_src(p); var r = c.rgb; if (u.premul > 0.5) { r = unpre(c); } return pre(u.prim * decode_trc(r, i32(u.trc)), c.a); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = mat2x2f(u.rot.xy, u.rot.zw) * (uv - 0.5) + 0.5; let n = i32(clamp(ceil(u.aa - 0.05), 1.0, 6.0)); if (n == 1) { return one(q) * vec4f(vec3f(u.gain), 1.0); } var s = vec4f(0.0); let d = d_src(); for (var j = 0; j < n; j++) { for (var i = 0; i < n; i++) { s += one(q + ((vec2f(f32(i), f32(j)) + 0.5) / f32(n) - 0.5) * u.aa / d); } } return s / f32(n * n) * vec4f(vec3f(u.gain), 1.0); }
@@ show | src | bg:vec3f dither:f32 trc:f32 seed:f32 prim:mat3x3f
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let l = u.prim * (c.rgb + u.bg * (1.0 - c.a)); let e = encode_trc(l, i32(u.trc)); return vec4f(e + (hash1(px + u.seed) - 0.5) * u.dither / 255.0, 1.0); }
@@ yuv_out | src | size:vec2f stride:f32 m:mat3x3f off:vec3f trc:f32 prim:mat3x3f dither:f32 seed:f32 bg:vec3f
// 선형 → I420 평면을 RGBA8에 네 화소씩 채운다. 위쪽 h행은 Y, 그 아래에 U 전체와 V 전체가 절반 간격으로 이어진다(한 줄에 두 행).
fn code(p: vec2f) -> vec3f { let c = l_src(p); return encode_trc(u.prim * (c.rgb + u.bg * (1.0 - c.a)), i32(u.trc)); }
fn yy(p: vec2f) -> f32 { let r = clamp(code(p), vec3f(0.0), vec3f(1.0)); let v = dot(vec3f(u.m[0].x, u.m[1].x, u.m[2].x), r) + u.off.x; return v + (hash1(p + u.seed) - 0.5) * u.dither / 255.0; }
fn cc(q: vec2f, k: i32) -> f32 { let p = q * 2.0; var s = vec3f(0.0); for (var y = 0; y < 2; y++) { for (var x = -1; x < 2; x++) { let w = select(0.25, 0.5, x == 0) * 0.5; s += w * clamp(code(p + vec2f(f32(x), f32(y))), vec3f(0.0), vec3f(1.0)); } }
  if (k == 1) { return dot(vec3f(u.m[0].y, u.m[1].y, u.m[2].y), s) + u.off.y; } return dot(vec3f(u.m[0].z, u.m[1].z, u.m[2].z), s) + u.off.z; }
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let x = px.x * 4.0; if (px.y < u.size.y) { return vec4f(yy(vec2f(x, px.y)), yy(vec2f(x + 1.0, px.y)), yy(vec2f(x + 2.0, px.y)), yy(vec2f(x + 3.0, px.y))); }
  let hc = ceil(ceil(u.size.y * 0.5) * 0.5); let h = u.stride * 0.5; let r = px.y - u.size.y; let k = select(1, 2, r >= hc); let y = (r - select(0.0, hc, r >= hc)) * 2.0 + select(0.0, 1.0, x >= h); let b = select(x, x - h, x >= h);
  return vec4f(cc(vec2f(b, y), k), cc(vec2f(b + 1.0, y), k), cc(vec2f(b + 2.0, y), k), cc(vec2f(b + 3.0, y), k));
}
@@ yuv10_out | src | size:vec2f m:mat3x3f off:vec3f trc:f32 prim:mat3x3f plane:f32 sub:vec2f
// 10/12비트 출력: 선택한 평면 하나의 코드값(0..1)을 네 화소씩 32비트 부동소수점으로 내보낸다.
fn code(p: vec2f) -> vec3f { let c = l_src(p); return clamp(encode_trc(u.prim * c.rgb, i32(u.trc)), vec3f(0.0), vec3f(1.0)); }
fn val(q: vec2f) -> f32 { let k = i32(u.plane); let row = vec3f(u.m[0][k], u.m[1][k], u.m[2][k]); if (k == 0) { return dot(row, code(q)) + u.off.x; }
  let p = q * u.sub; var s = vec3f(0.0); let ny = i32(u.sub.y); for (var y = 0; y < ny; y++) { for (var x = -1; x < 2; x++) { s += select(0.25, 0.5, x == 0) / u.sub.y * code(p + vec2f(f32(x), f32(y))); } } return dot(row, s) + select(u.off.y, u.off.z, k == 2); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let x = px.x * 4.0; return vec4f(val(vec2f(x, px.y)), val(vec2f(x + 1.0, px.y)), val(vec2f(x + 2.0, px.y)), val(vec2f(x + 3.0, px.y))); }
@@ pad | src | off:vec2f bg:vec4f
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = px - u.off; let d = d_src(); if (q.x < 0.0 || q.y < 0.0 || q.x >= d.x || q.y >= d.y) { return u.bg; } return l_src(q); }
@@ resample | src | r:f32 dir:vec2f wide:f32 kind:f32
// 한 방향 재표본. r = 원본 화소 ÷ 출력 화소, wide = 필터 폭 배율, kind 0 상자(면적 평균) 1 삼각 2 란초스3 3 쌍삼차
fn wt(x0: f32, k: i32) -> f32 { let x = abs(x0); if (k == 1) { return max(0.0, 1.0 - x); } if (k == 2) { if (x < 1e-4) { return 1.0; } if (x >= 3.0) { return 0.0; } let q = 3.14159265 * x; return 3.0 * sin(q) * sin(q / 3.0) / (q * q); } if (x < 1.0) { return (1.5 * x - 2.5) * x * x + 1.0; } if (x < 2.0) { return ((-0.5 * x + 2.5) * x - 4.0) * x + 2.0; } return 0.0; }
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = i32(u.kind); let c = (dot(px, u.dir) + 0.5) * u.r; let base = px * (1.0 - u.dir); var s = vec4f(0.0); var w = 0.0; let sc = max(u.r, 1.0) * u.wide; let rad = select(select(2.0, 3.0, k == 2), select(1.0, 0.5, k == 0), k < 2) * select(sc, u.r * u.wide, k == 0); let a = c - rad; let b = c + rad; let j0 = floor(a);
  for (var i = 0; i < 128; i++) { let j = j0 + f32(i); if (j >= b) { break; } var g = 0.0; if (k == 0) { g = min(j + 1.0, b) - max(j, a); } else { g = wt((j + 0.5 - c) / sc, k); } if (g != 0.0) { s += l_src(base + u.dir * j) * g; w += g; } } return s / w; }
@@ place | src | inv:mat3x3f op:f32 crop:vec4f edge:f32 aa:f32 mir:f32 kernel:f32
// 출력 화소 → 원본 uv 역변환으로 배치한다. 축소 배율(aa)이 1보다 크면 상자 평균으로 앨리어싱을 막는다.
fn cub(x: f32) -> f32 { let a = abs(x); if (a < 1.0) { return (1.5 * a - 2.5) * a * a + 1.0; } if (a < 2.0) { return ((-0.5 * a + 2.5) * a - 4.0) * a + 2.0; } return 0.0; }
fn bic(p: vec2f) -> vec4f { let d = d_src(); let q = p * d - 0.5; let f = floor(q); let t = q - f; var s = vec4f(0.0); var lo = vec4f(1e9); var hi = vec4f(-1e9);
  for (var j = -1; j < 3; j++) { for (var i = -1; i < 3; i++) { let c = l_src(f + vec2f(f32(i), f32(j))); s += c * cub(f32(i) - t.x) * cub(f32(j) - t.y); if (i >= 0 && i < 2 && j >= 0 && j < 2) { lo = min(lo, c); hi = max(hi, c); } } } return clamp(s, lo, hi); }
fn at(q: vec2f) -> vec4f { let h = u.inv * vec3f(q, 1.0); if (h.z <= 1e-6) { return vec4f(0.0); } var p = h.xy / h.z; let d = d_src(); var k = 1.0;
  if (u.mir > 0.5) { p = mirror(p); } else { let e = max(u.edge, 1e-4); let a = (p - u.crop.xy) * d; let b = (u.crop.zw - p) * d; let g = clamp(min(a, b) / e + 0.5, vec2f(0.0), vec2f(1.0)); k = g.x * g.y; if (k <= 0.0) { return vec4f(0.0); } p = clamp(p, u.crop.xy + 0.5 / d, u.crop.zw - 0.5 / d); }
  if (u.kernel > 0.5) { return bic(p) * k; } return s_src(p) * k; }
fn main(uv: vec2f, px: vec2f) -> vec4f { let n = i32(clamp(ceil(u.aa), 1.0, 8.0)); var s = vec4f(0.0); for (var j = 0; j < n; j++) { for (var i = 0; i < n; i++) { s += at(px + (vec2f(f32(i), f32(j)) + 0.5) / f32(n)); } } return s / f32(n * n) * u.op; }
@@ over | dst src | mode:f32 op:f32
// 미리 곱한 알파의 합성. 섞기 식은 두 층이 겹친 부분에만 적용한다(W3C 합성식과 같은 구조).
fn hard1(a: f32, b: f32) -> f32 { return select(1.0 - 2.0 * (1.0 - a) * (1.0 - b), 2.0 * a * b, b <= 0.5); }
fn soft1(a: f32, b: f32) -> f32 { let d = select(sqrt(max(a, 0.0)), ((16.0 * a - 12.0) * a + 4.0) * a, a <= 0.25); return select(a + (2.0 * b - 1.0) * (d - a), a - (1.0 - 2.0 * b) * a * (1.0 - a), b <= 0.5); }
fn blend(d: vec3f, s: vec3f, m: i32) -> vec3f {
  switch (m) {
    case 1: { return d + s; } case 2: { return d + s - d * s; } case 3: { return d * s; }
    case 4: { return vec3f(hard1(s.r, d.r), hard1(s.g, d.g), hard1(s.b, d.b)); }
    case 5: { return vec3f(soft1(d.r, s.r), soft1(d.g, s.g), soft1(d.b, s.b)); }
    case 6: { return vec3f(hard1(d.r, s.r), hard1(d.g, s.g), hard1(d.b, s.b)); }
    case 7: { return min(d, s); } case 8: { return max(d, s); } case 9: { return abs(d - s); } case 10: { return d + s - 2.0 * d * s; }
    case 11: { return min(d / max(1.0 - s, vec3f(1e-4)), vec3f(1.0)); } case 12: { return 1.0 - min((1.0 - d) / max(s, vec3f(1e-4)), vec3f(1.0)); }
    case 13: { return max(d - s, vec3f(0.0)); }
    case 14: { let y = luma(d); return d * (luma(s) / max(y, 1e-5)); } case 15: { let y = luma(s); return s * (luma(d) / max(y, 1e-5)); }
    default: { return s; }
  }
}
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = s_dst(uv); let s = s_src(uv) * u.op; let m = i32(u.mode); if (m == 0) { return s + d * (1.0 - s.a); }
  let b = blend(unpre(d), unpre(s), m); return vec4f(s.rgb * (1.0 - d.a) + d.rgb * (1.0 - s.a) + b * s.a * d.a, s.a + d.a - s.a * d.a); }
@@ mixab | a b | w:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { return mix(s_a(uv), s_b(uv), u.w); }
@@ mixmask | a b m | w:f32 inv:f32 ch:f32
// 마스크 값만큼 b로 바꾼다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = s_m(uv); var k = select(q.r, q.a, u.ch > 0.5); k = mix(k, 1.0 - k, u.inv); return mix(s_a(uv), s_b(uv), clamp(k * u.w, 0.0, 1.0)); }
@@ cutmask | src m | inv:f32 k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = s_m(uv).r; return s_src(uv) * mix(1.0, mix(q, 1.0 - q, u.inv), u.k); }
@@ gauss | src | dir:vec2f sigma:f32 rad:f32
// 두 화소를 한 번에 읽는 가우시안. 가중치 합을 다시 나눠 균일한 면의 밝기를 지킨다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = -0.5 / max(u.sigma * u.sigma, 1e-6); var s = s_src(uv); var w = 1.0; let n = i32(u.rad);
  for (var i = 1; i <= n; i += 2) { let a = f32(i); let b = a + 1.0; let wa = exp(k * a * a); let wb = select(0.0, exp(k * b * b), i < n); let ww = wa + wb; let o = u.dir * (a + wb / max(ww, 1e-9)); s += (s_src(uv + o) + s_src(uv - o)) * ww; w += 2.0 * ww; } return s / w; }
@@ box | src | n:vec2f
// 정수배 상자 평균 축소
fn main(uv: vec2f, px: vec2f) -> vec4f { let nx = i32(u.n.x); let ny = i32(u.n.y); var s = vec4f(0.0); let o = px * u.n; for (var y = 0; y < ny; y++) { for (var x = 0; x < nx; x++) { s += l_src(o + vec2f(f32(x), f32(y))); } } return s / f32(nx * ny); }
@@tri solid | | k:f32
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { return col * u.k; }
@@tri soft | | k:f32
// uv(-1..1) 안의 둥근 점: 가장자리로 갈수록 부드럽게 옅어진다.
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { let r = dot(uv, uv); if (r > 1.0) { discard; } let a = (1.0 - r) * (1.0 - r); return col * a * u.k; }
@@tri line | | k:f32
// uv.x: 폭 방향 -1..1, uv.y: 화소 단위 반폭. 가장자리 1화소를 부드럽게 한다.
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { let a = clamp((1.0 - abs(uv.x)) * uv.y + 0.5, 0.0, 1.0); return col * a * u.k; }
@@tri textured | src | k:f32
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { return s_src(uv) * col * u.k; }
@@ g_move | src | o:vec2f
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = uv - u.o; return s_src(q) * inside(q); }
@@ half | src | k:f32
// [1 3 3 1] 축소: 어느 위치의 화소든 무게중심이 그대로 남는다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_src(); let o = (px + 0.5) * 2.0 * d; let e = d * 0.75 * u.k; return (s_src(o + vec2f(e.x, e.y)) + s_src(o + vec2f(-e.x, e.y)) + s_src(o + vec2f(e.x, -e.y)) + s_src(o - e)) * 0.25; }
@@ up | src | s:vec2f
// 정수배로 줄였던 화면을 3차 B-스플라인으로 어긋남 없이 되돌린다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_src(); let p = uv * u.s * d - 0.5; let i = floor(p); let f = p - i; let g = 1.0 - f; let w0 = g * g * g / 6.0; let w1 = (4.0 + 3.0 * f * f * f - 6.0 * f * f) / 6.0; let w2 = (4.0 + 3.0 * g * g * g - 6.0 * g * g) / 6.0; let w3 = f * f * f / 6.0; let a = w0 + w1; let b = w2 + w3; let x = (i - 0.5 + w1 / a) / d; let y = (i + 1.5 + w3 / b) / d; return (s_src(x) * a.x + s_src(vec2f(y.x, x.y)) * b.x) * a.y + (s_src(vec2f(x.x, y.y)) * a.x + s_src(y) * b.x) * b.y; }
@@tri glyph | src | k:f32
// 글자 알파에 정점 색을 입힌다.
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { return col * s_src(uv).a * u.k; }
@@tri emoji | src | k:f32
// 색 글자(그림 문자)는 제 색을 그대로 쓴다.
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { let c = s_src(uv); return vec4f(from_srgb(c.rgb) * c.a, c.a) * col.a * u.k; }
@@tri disc | | k:f32
// 가장자리가 또렷한 원. uv는 -1..1
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { let r = length(uv); let w = fwidth(r); return col * clamp((1.0 - r) / max(w, 1e-4), 0.0, 1.0) * u.k; }
@@ c_shade | src | col:vec3f k:f32
// 모양(알파)만 남기고 한 색으로 칠한다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_src(uv).a * u.k; return vec4f(u.col * a, a); }
@@ view | a b | bg:vec3f split:f32 mode:f32 lo:f32 hi:f32 k:f32
// 모니터 표시. mode 0 그대로, 1 과다 노출 줄무늬, 2 노출 색 지도, 3 초점 가장자리, 4 색 채널 차이. split 오른쪽에는 b를 보인다.
fn heat(v: f32) -> vec3f { if (v < 0.02) { return vec3f(0.35, 0.0, 0.55); } if (v < 0.1) { return vec3f(0.05, 0.2, 0.85); } if (v < 0.38) { return vec3f(v); } if (v < 0.44) { return vec3f(0.1, 0.65, 0.2); } if (v < 0.52) { return vec3f(v); } if (v < 0.58) { return vec3f(0.95, 0.55, 0.65); } if (v < 0.9) { return vec3f(v); } if (v < 0.98) { return vec3f(0.95, 0.85, 0.1); } return vec3f(0.95, 0.1, 0.1); }
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let other = uv.x >= u.split; let c = select(s_a(uv), s_b(uv), other); let l = c.rgb + u.bg * (1.0 - c.a); var e = encode_trc(l, 1); let y = dot(l, vec3f(0.2126, 0.7152, 0.0722)); let v = encode_trc(vec3f(y), 1).x; let m = i32(u.mode);
  if (m == 1) { let st = fract((px.x + px.y) / 9.0) < 0.5; if (v >= u.hi && st) { e = vec3f(0.95, 0.15, 0.1); } if (v <= u.lo && st) { e = vec3f(0.1, 0.35, 0.95); } }
  if (m == 2) { e = heat(v); }
  if (m == 3) { let d = 1.0 / d_a(); let gx = dot(s_a(uv + vec2f(d.x, 0.0)).rgb - s_a(uv - vec2f(d.x, 0.0)).rgb, vec3f(0.33)); let gy = dot(s_a(uv + vec2f(0.0, d.y)).rgb - s_a(uv - vec2f(0.0, d.y)).rgb, vec3f(0.33)); let g = length(vec2f(gx, gy)) / (y + 0.05); e = mix(vec3f(v * 0.6), vec3f(1.0, 0.35, 0.2), smoothstep(0.25, 0.6, g)); }
  if (m == 4) { let o = s_b(uv); let q = encode_trc(o.rgb + u.bg * (1.0 - o.a), 1); let z = encode_trc(s_a(uv).rgb + u.bg * (1.0 - s_a(uv).a), 1); e = clamp(abs(z - q) * u.k, vec3f(0.0), vec3f(1.0)); }
  if (u.split > 0.0 && u.split < 1.0 && abs(uv.x - u.split) * d_a().x < 1.0) { e = vec3f(1.0); }
  return vec4f(e, 1.0);
}
