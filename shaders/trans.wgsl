@@ t_map | a b m | p:f32 soft:f32
// 순서표 m(0..1)이 작은 곳부터 b로 바뀐다. 양 끝에서는 정확히 a와 b가 된다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = max(u.soft, 1e-4); let k = sat((u.p * (1.0 + s) - s_m(uv).r) / s); let w = select(k, step(l_m(px).r, u.p) * step(1e-6, u.p), u.soft < 1e-3); return mix(s_a(uv), s_b(uv), w); }
@@ t_order | a b | kind:f32 dir:vec2f c:vec2f asp:f32 n:f32 seed:f32
// 전환 순서표: 0 직선 1 원형 2 사각 3 시계 4 가운데 분할 5 밝기(밝은 순) 6 잉크 7 격자 8 가로띠 9 하트 10 별
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = i32(u.kind); let q = (uv - u.c) * vec2f(u.asp, 1.0); let far = length(max(u.c, 1.0 - u.c) * vec2f(u.asp, 1.0)); var m = 0.0;
  if (k == 0) { let d = u.dir; let r = abs(d.x) + abs(d.y); m = (dot(uv - 0.5, d) / max(r, 1e-6)) + 0.5; }
  else if (k == 1) { m = length(q) / far; } else if (k == 2) { let e = max(abs(uv.x - u.c.x) / max(u.c.x, 1.0 - u.c.x), abs(uv.y - u.c.y) / max(u.c.y, 1.0 - u.c.y)); m = e; }
  else if (k == 3) { m = fract(atan2(q.x, -q.y) / TAU + 1.0); }
  else if (k == 4) { m = abs(dot(uv - u.c, u.dir)) * 2.0; }
  else if (k == 5) { m = 1.0 - sat(luma(unpre(s_a(uv)))); }
  else if (k == 6) { let w = vec2f(fbm(q * 3.0 + u.seed), fbm(q * 3.0 + u.seed + 17.3)); m = sat(length(q + (w - 0.5) * 0.55) / far * 0.72 + (fbm(q * 9.0 + w * 2.0 + u.seed) - 0.5) * 0.42 + 0.06); }
  else if (k == 7) { let c = floor(uv * vec2f(u.n * u.asp, u.n)); m = hash1(c + u.seed); }
  else if (k == 8) { m = fract(dot(uv, abs(u.dir)) * u.n); }
  else if (k == 9) { let p = vec2f(q.x, -q.y) / far * 1.7 + vec2f(0.0, 0.25); let a = abs(p.x); m = sat(length(vec2f(p.x, p.y - sqrt(a) * 0.75)) / 1.6); }
  else { let an = atan2(q.x, -q.y); let s = TAU / 5.0; let f = abs(fract(an / s + 0.5) - 0.5) * s; m = sat(length(q) / far * mix(1.0, 1.9, f / (s * 0.5)) / 1.9); }
  return vec4f(m, m, m, 1.0); }
@@ t_pan | a b | p:f32 dir:vec2f blur:f32 n:f32
// 두 화면이 같은 방향으로 흐르며 가운데에서 가장 길게 번진다. 가장자리는 거울로 잇는다.
fn at(q: vec2f) -> vec4f { let f = mirror(q); if (u.p < 0.5) { return s_a(f); } return s_b(f); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let e = select(2.0 * u.p * u.p, -2.0 * (1.0 - u.p) * (1.0 - u.p), u.p >= 0.5); let o = -u.dir * e * 1.4; var s = vec4f(0.0); let n = i32(u.n); for (var i = 0; i < n; i++) { s += at(uv + o + u.dir * u.blur * ((f32(i) + 0.5) / u.n - 0.5)); } return s / u.n; }
@@ t_push | a b | p:f32 dir:vec2f
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = uv - u.dir * u.p; let i = q.x >= 0.0 && q.x < 1.0 && q.y >= 0.0 && q.y < 1.0; let r = q + u.dir; return select(s_b(r), s_a(q), i); }
@@ t_zoom | a b | p:f32 z:f32 c:vec2f blur:f32 n:f32 mixw:f32
// a는 1→z배, b는 1/z→1배 대신 z→1로 이어 중점에서 두 화면의 배율이 같다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = 1.0 - abs(u.p * 2.0 - 1.0); let sc = pow(u.z, k); var s = vec4f(0.0); let n = i32(u.n); for (var i = 0; i < n; i++) { let t = 1.0 + u.blur * ((f32(i) + 0.5) / u.n - 0.5); let q = mirror(u.c + (uv - u.c) / sc * t); s += mix(s_a(q), s_b(q), u.mixw); } return s / u.n; }
@@ t_spin | a b | a0:f32 a1:f32 asp:f32 blur:f32 n:f32 w:f32 z:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec4f(0.0); let n = i32(u.n); let q = (uv - 0.5) * vec2f(u.asp, 1.0) / u.z; for (var i = 0; i < n; i++) { let d = u.blur * ((f32(i) + 0.5) / u.n - 0.5); let ra = rot2(q, -(u.a0 + d)) / vec2f(u.asp, 1.0) + 0.5; let rb = rot2(q, -(u.a1 + d)) / vec2f(u.asp, 1.0) + 0.5; s += mix(s_a(mirror(ra)), s_b(mirror(rb)), u.w); } return s / u.n; }
@@ t_burn | a b m | p:f32 soft:f32 glow:f32 tint:vec3f edge:f32
// 불규칙한 순서표를 따라 타들어 가며 경계에 주황빛이 번진다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = max(u.soft, 1e-4); let m = s_m(uv).r; let k = sat((u.p * (1.0 + s) - m) / s); let c = mix(s_a(uv), s_b(uv), k); let d = (u.p * (1.0 + s) - m - s * 0.5) / max(u.edge, 1e-3); let e = exp(-d * d) * u.glow * step(1e-5, u.p) * step(u.p, 0.99999) * smoothstep(0.0, 0.08, u.p) * smoothstep(1.0, 0.92, u.p); return vec4f(c.rgb + u.tint * e * c.a, c.a); }
@@ t_keep | base fg m | k:f32
// 전경 매트 안쪽은 fg를 그대로 남긴다.
fn main(uv: vec2f, px: vec2f) -> vec4f { return mix(s_base(uv), s_fg(uv), sat(s_m(uv).r) * u.k); }
@@ t_glitch | a b | p:f32 seed:f32 amt:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = 1.0 - abs(u.p * 2.0 - 1.0); let row = floor(uv.y * 24.0); let r = hash2(vec2f(row, u.seed)); let o = select(0.0, (r.x - 0.5) * u.amt * k, r.y < k); let q = mirror(uv + vec2f(o, 0.0)); let t = o * 0.35; let useb = select(0.0, 1.0, hash1(vec2f(row, u.seed + 3.0)) < smoothstep(0.35, 0.65, u.p)); let c0 = mix(s_a(q), s_b(q), useb); let c1 = mix(s_a(mirror(q + vec2f(t, 0.0))), s_b(mirror(q + vec2f(t, 0.0))), useb); let c2 = mix(s_a(mirror(q - vec2f(t, 0.0))), s_b(mirror(q - vec2f(t, 0.0))), useb); return vec4f(c1.r, c0.g, c2.b, c0.a); }
