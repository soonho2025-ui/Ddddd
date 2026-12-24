@@tri limb | | k:f32
// 원통의 옆면: 가운데는 앞을, 가장자리는 옆을 본다. col = (뼈 방향 x·y, 둥근 정도). 면의 방향을 0~1로 옮겨 담는다.
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { let a = clamp(uv.x, -1.0, 1.0) * col.z; let al = clamp((1.0 - abs(uv.x)) * uv.y + 0.5, 0.0, 1.0); let n = vec2f(-col.y, col.x) * a; return vec4f(n * 0.5 + 0.5, sqrt(max(1.0 - a * a, 0.0)), 1.0) * al; }
@@tri orb | | k:f32
fn main(uv: vec2f, px: vec2f, col: vec4f) -> vec4f { let r = length(uv); let al = clamp((1.0 - r) * col.w + 0.5, 0.0, 1.0); let q = uv * min(1.0, 1.0 / max(r, 1e-4)); return vec4f(q * 0.5 + 0.5, sqrt(max(1.0 - dot(q, q), 0.0)), 1.0) * al; }
@@ c_bodylight | s m lim puf | l:vec3f col:vec3f amb:f32 k:f32 wrap:f32 rim:f32 room:f32 pos:vec3f pointl:f32 rng:f32 asp:f32 knee:f32
// 사람: 관절로 세운 둥근 몸과 부풀린 윤곽의 방향으로 빛을 받는다. 무대: 빛이 드는 쪽부터 옅게 밝아진다. 밝은 곳은 날아가지 않게 눌러 담는다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let m = smoothstep(0.3, 0.92, s_m(uv).r); var l = normalize(u.l); var at = 1.0; if (u.pointl > 0.5) { let d = u.pos - vec3f((uv - 0.5) * vec2f(u.asp, 1.0), 0.0); let r = length(d); l = d / max(r, 1e-4); at = 1.0 / (1.0 + (r / max(u.rng, 1e-3)) * (r / max(u.rng, 1e-3)) * 4.0); }
  let a = s_lim(uv); let b = s_puf(uv); let nb = b.rgb / max(b.a, 0.02); let na = vec3f(a.rg / max(a.a, 0.02) * 2.0 - 1.0, a.b / max(a.a, 0.02)); let w = smoothstep(0.05, 0.7, a.a); let n = normalize(vec3f(0.0, 0.0, 1e-3) + nb * (1.0 - 0.72 * w) + na * 0.95 * w); let f = max((dot(n, l) + u.wrap) / (1.0 + u.wrap), 0.0); let side = max(dot(normalize(n.xy + vec2f(1e-5, 0.0)), normalize(l.xy + vec2f(1e-5, 0.0))), 0.0); let edge = pow(clamp(1.0 - n.z, 0.0, 1.0), 1.6) * side * u.rim;
  let far = clamp(select(1.0 - uv.x, uv.x, l.x < 0.0), 0.0, 1.0); let wall = u.room * mix(max(l.z, 0.0), 1.15 * (1.0 - far) * (1.0 - far) + 0.1, clamp(abs(l.x) * 1.2, 0.0, 1.0)); let g = vec3f(u.amb) + u.col * (at * u.k * mix(wall, f + edge, m)); let o = s.rgb * g; let hi = max(o.r, max(o.g, o.b)); if (u.knee <= 0.0 || hi <= u.knee) { return vec4f(o, s.a); } let was = max(s.r, max(s.g, s.b)); let top = max(1.0, was); let c = u.knee + (top - u.knee) * (1.0 - exp(-(hi - u.knee) / max(top - u.knee, 1e-3))); return vec4f(o * (max(c, min(was, hi)) / hi), s.a); }
@@ g_puff | a b1 b2 b3 | k:f32
// 인물 영역을 부풀린 높이로 보고 법선을 만든다. 사람 밖은 0이라 빛을 받지 않는다.
fn ht(p: vec2f) -> f32 { let h = s_b1(p).r * 0.25 + s_b2(p).r * 0.45 + s_b3(p).r * 0.8; return sqrt(clamp((h - 0.55) * 1.1, 0.0, 1.2)) * s_a(p).r; }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_a(); let x = ht(uv + vec2f(d.x, 0.0)) - ht(uv - vec2f(d.x, 0.0)); let y = ht(uv + vec2f(0.0, d.y)) - ht(uv - vec2f(0.0, d.y)); let a = s_a(uv).r; return vec4f(normalize(vec3f(-x * u.k, -y * u.k, 1.0)) * a, a); }
@@ g_normal | z | k:f32
// 깊이 자료는 0이 가까움, 1이 멂이다. 가까울수록 높은 언덕으로 보고 그 기울기를 면의 방향으로 바꾼다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_z(); let x = s_z(uv + vec2f(d.x, 0.0)).r - s_z(uv - vec2f(d.x, 0.0)).r; let y = s_z(uv + vec2f(0.0, d.y)).r - s_z(uv - vec2f(0.0, d.y)).r; return vec4f(normalize(vec3f(x * u.k, y * u.k, 1.0)), 1.0 - s_z(uv).r); }
@@ b_dir | src | d:vec2f n:f32 g:f32
// 한 방향 번짐. g>0이면 가운데에 무게를 둔다.
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec4f(0.0); var w = 0.0; let n = i32(u.n); for (var i = 0; i < n; i++) { let t = (f32(i) + 0.5) / u.n - 0.5; let k = exp(-t * t * 8.0 * u.g); s += s_src(uv + u.d * t) * k; w += k; } return s / w; }
@@ b_zoom | src | c:vec2f k:f32 n:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec4f(0.0); let n = i32(u.n); let j = hash1(px) - 0.5; for (var i = 0; i < n; i++) { let t = (f32(i) + 0.5 + j * 0.0) / u.n - 0.5; s += s_src(u.c + (uv - u.c) * (1.0 + u.k * t)); } return s / u.n; }
@@ b_spin | src | c:vec2f a:f32 n:f32 asp:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec4f(0.0); let n = i32(u.n); let q = (uv - u.c) * vec2f(u.asp, 1.0); for (var i = 0; i < n; i++) { let t = (f32(i) + 0.5) / u.n - 0.5; s += s_src(u.c + rot2(q, u.a * t) / vec2f(u.asp, 1.0)); } return s / u.n; }
@@ b_tile | flow | n:f32
// 칸마다 가장 큰 움직임 벡터
fn main(uv: vec2f, px: vec2f) -> vec4f { var b = vec2f(0.0); var m = -1.0; let n = i32(u.n); let d = d_flow(); for (var j = 0; j < n; j++) { for (var i = 0; i < n; i++) { let v = l_flow(px * u.n + vec2f(f32(i), f32(j))).xy; let l = length(v * d); if (l > m) { m = l; b = v; } } } return vec4f(b, 0.0, 1.0); }
@@ b_vec | src flow tile | k:f32 n:f32
// 움직이는 피사체가 멈춘 배경 위로 번지도록, 이웃의 가장 큰 움직임을 따라 모으고 각 표본이 닿는 거리로 무게를 정한다.
fn cone(d: f32, l: f32) -> f32 { return clamp(1.0 - d / max(l, 1e-3), 0.0, 1.0); }
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let d = d_src(); let td = d_tile(); let t0 = floor(uv * td); var vn = vec2f(0.0); var m = 0.0; for (var j = -1; j < 2; j++) { for (var i = -1; i < 2; i++) { let v = l_tile(t0 + vec2f(f32(i), f32(j))).xy * u.k; let l = length(v * d); if (l > m) { m = l; vn = v; } } }
  let c = s_src(uv); if (m < 0.5) { return c; } let lx = max(length(s_flow(uv).xy * u.k * d) * 0.5, 0.5); var w = 1.0 / lx; var s = c * w; let n = i32(u.n); let j0 = hash1(px) - 0.5;
  for (var i = 0; i < n; i++) { let t = (f32(i) + 0.5 + j0 * 0.9) / u.n - 0.5; let q = uv + vn * t; let r = abs(t) * m; let ly = max(length(s_flow(q).xy * u.k * d) * 0.5, 0.5); let g = (cone(r, ly) + cone(r, lx) * step(0.75, lx)) / ly * (m / u.n); s += s_src(q) * g; w += g; }
  return s / w;
}
@@ e_split | src | r:vec2f g:vec2f b:vec2f
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_src(uv - u.r); let c = s_src(uv - u.g); let d = s_src(uv - u.b); return vec4f(a.r, c.g, d.b, max(a.a, max(c.a, d.a))); }
@@ e_glitch | src | seed:f32 prob:f32 amt:f32 rows:f32 rgb:f32 block:f32
// 띠마다 같은 번호에서 늘 같은 어긋남이 나온다. 확률 0이면 원본 그대로다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let y = uv.y * u.rows; let row = floor(y + (vnoise(vec2f(y * 0.7, u.seed)) - 0.5) * 2.0); let h = hash2(vec2f(row, u.seed)); let on = step(h.x, u.prob) * step(1e-6, u.prob); let o = (h.y - 0.5) * 2.0 * u.amt * on; let cell = floor(uv * vec2f(8.0, 5.0)); let hb = hash2(cell + u.seed * 1.7); let ob = step(hb.x, u.prob * 0.25 * u.block) * step(1e-6, u.prob); let q = vec2f(uv.x + o, uv.y) + (hb - 0.5) * 0.25 * ob; let e = u.rgb * on; let a = s_src(mirror(q + vec2f(e, 0.0))); let b = s_src(mirror(q)); let c = s_src(mirror(q - vec2f(e, 0.0))); return vec4f(a.r, b.g, c.b, b.a); }
@@ e_mosh | src d | k:f32
// 누적한 이동량 d(원본 비율)만큼 과거 화면을 끌어온다.
fn main(uv: vec2f, px: vec2f) -> vec4f { return s_src(uv - s_d(uv).xy * u.k); }
@@ e_acc | d f | keep:f32
// 이동량 누적: 새 이동 f를 지난 위치의 누적값에 더한다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let v = s_f(uv).xy; return vec4f(s_d(uv - v).xy * u.keep + v, 0.0, 1.0); }
@@ e_vhs | src | delay:f32 bleed:f32 tear:f32 band:f32 noise:f32 seed:f32 line:f32 soft:f32
// 색차만 늦게 번지고, 화면 아래 띠에서만 줄이 어긋난다.
fn yc(c: vec3f) -> vec3f { let e = to_srgb(max(c, vec3f(0.0))); let y = dot(e, vec3f(0.2126, 0.7152, 0.0722)); return vec3f(y, (e.b - y) / 1.8556, (e.r - y) / 1.5748); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_src(); var q = uv; let b = step(1.0 - u.band, uv.y) * step(1e-5, u.band); let r = hash1(vec2f(floor(uv.y * 240.0), u.seed)) - 0.5; q.x += b * u.tear * d.x * (r + (uv.y - 1.0 + u.band) / max(u.band, 1e-4) * 0.6); let a = s_src(q); var y = yc(unpre(a)).x; if (u.soft > 0.01) { y = mix(y, (yc(unpre(s_src(q + vec2f(d.x * u.soft, 0.0)))).x + yc(unpre(s_src(q - vec2f(d.x * u.soft, 0.0)))).x) * 0.5, 0.5); } var c = vec2f(0.0); var w = 0.0; let n = select(1, 9, u.bleed > 0.01); for (var i = 0; i < n; i++) { let t = f32(i) / max(f32(n - 1), 1.0); let k = 1.0 - t * 0.8; c += yc(unpre(s_src(q - vec2f((u.delay + t * u.bleed) * d.x, 0.0)))).yz * k; w += k; } c /= w; y += (hash1(px + u.seed * 7.0) - 0.5) * u.noise + b * (hash1(vec2f(floor(px.x * 0.25), floor(px.y) + u.seed)) - 0.5) * u.noise * 4.0; y *= 1.0 - u.line * step(0.5, fract(px.y * 0.25)); let e = vec3f(y + 1.5748 * c.y, y - 0.1873 * c.x - 0.4681 * c.y, y + 1.8556 * c.x); return pre(from_srgb(max(e, vec3f(0.0))), a.a); }
@@ e_grain | src | sd:f32 seed:f32 size:f32 mono:f32 shape:f32
// 화면 밝기 기준 정규분포 잡음. 큰 입자는 격자 보간 뒤 분산을 다시 맞춘다.
fn ga(p: vec2f) -> vec3f { let a = hash2(p + 0.13); let b = hash2(p + 7.77); let r = sqrt(-2.0 * log(max(a.x, 1e-6))); let s = sqrt(-2.0 * log(max(b.x, 1e-6))); return vec3f(r * cos(TAU * a.y), r * sin(TAU * a.y), s * cos(TAU * b.y)); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); let sh = vec2f(u.seed * 17.0, u.seed * 31.0); var n = vec3f(0.0); if (u.size <= 1.01) { n = ga(px + sh); } else { let q = px / u.size; let i = floor(q); let f = q - i; let w = f * f * (3.0 - 2.0 * f); let w0 = (1.0 - w.x) * (1.0 - w.y); let w1 = w.x * (1.0 - w.y); let w2 = (1.0 - w.x) * w.y; let w3 = w.x * w.y; n = (ga(i + sh) * w0 + ga(i + vec2f(1.0, 0.0) + sh) * w1 + ga(i + vec2f(0.0, 1.0) + sh) * w2 + ga(i + 1.0 + sh) * w3) / sqrt(w0 * w0 + w1 * w1 + w2 * w2 + w3 * w3); } n = mix(n, vec3f(n.x), u.mono); let e = to_srgb(max(p, vec3f(0.0))); let y = sat(dot(e, vec3f(0.2126, 0.7152, 0.0722))); let k = mix(1.0, 4.0 * y * (1.0 - y) * 0.8 + 0.2, u.shape); return pre(from_srgb(max(e + n * u.sd * k, vec3f(0.0))), c.a); }
@@ e_mirror | src | c:vec2f mode:f32
// 0 왼쪽 유지 1 오른쪽 유지 2 위 유지 3 아래 유지 4 네 귀퉁이
fn main(uv: vec2f, px: vec2f) -> vec4f { let m = i32(u.mode); var q = uv; if (m == 0 || m == 4) { q.x = select(uv.x, 2.0 * u.c.x - uv.x, uv.x > u.c.x); } if (m == 1) { q.x = select(uv.x, 2.0 * u.c.x - uv.x, uv.x < u.c.x); } if (m == 2 || m == 4) { q.y = select(uv.y, 2.0 * u.c.y - uv.y, uv.y > u.c.y); } if (m == 3) { q.y = select(uv.y, 2.0 * u.c.y - uv.y, uv.y < u.c.y); } return s_src(mirror(q)); }
@@ e_kaleido | src | c:vec2f n:f32 rot:f32 asp:f32 mir:f32 z:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = (uv - u.c) * vec2f(u.asp, 1.0); let r = length(q) / u.z; let s = TAU / u.n; var a = atan2(q.y, q.x) - u.rot; let i = floor(a / s); a = a - i * s; if (u.mir > 0.5 && (i32(abs(i)) % 2) == 1) { a = s - a; } let p = vec2f(cos(a + u.rot), sin(a + u.rot)) * r; return s_src(mirror(u.c + p / vec2f(u.asp, 1.0))); }
@@ e_edge | src | thr:f32 wid:f32 col:vec4f bg:f32 k:f32
fn g(p: vec2f) -> f32 { return to_srgb1(luma(max(s_src(p).rgb, vec3f(0.0)))); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = u.wid / d_src(); let a = g(uv + vec2f(-d.x, -d.y)); let b = g(uv + vec2f(0.0, -d.y)); let c = g(uv + vec2f(d.x, -d.y)); let e = g(uv + vec2f(-d.x, 0.0)); let f = g(uv + vec2f(d.x, 0.0)); let h = g(uv + vec2f(-d.x, d.y)); let i = g(uv + vec2f(0.0, d.y)); let j = g(uv + vec2f(d.x, d.y)); let gx = c + 2.0 * f + j - a - 2.0 * e - h; let gy = h + 2.0 * i + j - a - 2.0 * b - c; let m = length(vec2f(gx, gy)) * 0.25; let k = smoothstep(u.thr, u.thr * 1.6 + 0.02, m) * u.k; let s = s_src(uv); let base = vec4f(s.rgb * u.bg, mix(k * u.col.a, s.a, step(1e-4, u.bg))); return vec4f(mix(base.rgb, u.col.rgb, k * u.col.a), max(base.a, k * u.col.a)); }
@@ e_poster | src | n:f32 disp:f32 k:f32 hue:f32
// hue=1: 밝기만 단계로 나누고 색감은 지킨다. 어두운 옷이나 방이 통째로 잿빛이 되지 않는다. 무채색은 두 방식의 결과가 같다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); var e = p; if (u.disp > 0.5) { e = to_srgb(max(p, vec3f(0.0))); } let m = u.n - 1.0; let q = clamp(floor(e * m + 0.5) / m, vec3f(0.0), vec3f(1.0)); let y = dot(e, vec3f(0.2126, 0.7152, 0.0722)); let t = clamp(floor(y * m + 0.5) / m, 0.0, 1.0); let d = e - y; let f = m * 3.0; let r = clamp(t + floor(d * f + 0.5) / f * mix(1.0, 1.35, smoothstep(0.02, 0.2, max(abs(d.r), max(abs(d.g), abs(d.b))))), vec3f(0.0), vec3f(1.0)); e = mix(q, r, u.hue); if (u.disp > 0.5) { e = from_srgb(e); } return pre(mix(p, e, u.k), c.a); }
@@ e_half | src | cell:f32 ang:f32 paper:vec3f ink:vec3f colr:f32
fn dotk(uv: vec2f, px: vec2f, a: f32) -> vec4f { let d = d_src(); let r = rot2(px + 0.5, -a) / u.cell; let g = floor(r) + 0.5; let ctr = rot2(g * u.cell, a); let c = s_src(clamp(ctr / d, vec2f(0.0), vec2f(1.0))); let y = to_srgb1(luma(unpre(c))); let rad = sqrt(max(1.0 - y, 0.0)) * 0.72; let q = length(r - g); let aa = 0.7 / u.cell; return vec4f(unpre(c), smoothstep(rad + aa, rad - aa, q) * step(0.004, 1.0 - y)); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = dotk(uv, px, u.ang); let a = s_src(uv).a; let i = mix(u.ink, k.rgb, u.colr); return pre(mix(u.paper, i, k.a), a); }
@@ e_pixel | src | n:vec2f
fn main(uv: vec2f, px: vec2f) -> vec4f { return s_src((floor(uv * u.n) + 0.5) / u.n); }
@@ d_wave | src | c:vec2f r:f32 w:f32 amt:f32 asp:f32 ca:f32 lit:f32 sq:f32 col:vec3f
// 반지름 r의 고리에서만 밀려나는 충격파. sq: 세로 비율(1이면 둥근 고리, 0.3쯤이면 바닥에 깔린 고리)
fn main(uv: vec2f, px: vec2f) -> vec4f { let g = vec2f(u.asp, 1.0 / max(u.sq, 0.02)); let q = (uv - u.c) * g; let d = length(q); let x = (d - u.r) / max(u.w, 1e-5); if (abs(x) >= 1.0 || (u.amt == 0.0 && u.lit == 0.0)) { return s_src(uv); } let k = cos(x * PI * 0.5); let f = k * k * x * 2.0; let n = q / max(d, 1e-5) / g; let o = n * f * u.amt; let a = s_src(uv - o * (1.0 + u.ca)); let b = s_src(uv - o); let c = s_src(uv - o * (1.0 - u.ca)); let e = smoothstep(1.0, 0.55, abs(x + 0.25)) * smoothstep(-1.0, 0.2, x); return vec4f(vec3f(a.r, b.g, c.b) + u.col * (b.a * u.lit * (k * k * 0.35 + e * e * 0.9)), b.a); }
@@ d_ripple | src | amp:vec2f frq:vec2f ph:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { return s_src(mirror(uv + vec2f(sin(uv.y * u.frq.y + u.ph) * u.amp.x, sin(uv.x * u.frq.x + u.ph * 1.3) * u.amp.y))); }
@@ d_bulge | src | c:vec2f r:f32 k:f32 asp:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = (uv - u.c) * vec2f(u.asp, 1.0); let d = length(q) / u.r; if (d >= 1.0) { return s_src(uv); } let s = pow(d, u.k); return s_src(u.c + q / max(d, 1e-5) * s / vec2f(u.asp, 1.0)); }
@@ e_flash | src | col:vec3f k:f32 inv:f32
// 번쩍임: 정한 색으로 덮거나 색을 뒤집는다. 투명한 곳은 그대로 둔다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let t = s_src(uv); let w = mix(u.col * t.a, vec3f(t.a) - t.rgb, u.inv); return vec4f(mix(t.rgb, w, u.k), t.a); }
