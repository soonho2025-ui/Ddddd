@@ panecut | src | box:vec4f r:f32
// 둥근 모서리 사각형 칸으로 자르기
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = u.box.xy + u.box.zw * 0.5; let q = abs(px + 0.5 - c) - u.box.zw * 0.5 + u.r; let d = length(max(q, vec2f(0.0))) + min(max(q.x, q.y), 0.0) - u.r; return s_src(uv) * sat(0.5 - d); }
@@ m_op | a b | mode:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_a(uv).r; let b = s_b(uv).r; let m = i32(u.mode); var r = 1.0 - (1.0 - a) * (1.0 - b); if (m == 1) { r = a * (1.0 - b); } else if (m == 2) { r = a * b; } else if (m == 3) { r = max(a, b); } return vec4f(r, r, r, 1.0); }
@@ m_inv | a | inv:f32 k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_a(uv).r; let r = mix(a, 1.0 - a, u.inv) * u.k; return vec4f(r, r, r, 1.0); }
@@ m_shape | | kind:f32 c:vec2f r:vec2f rot:vec2f round:f32 grow:f32 feather:f32
// 0 타원 1 사각형 2 직선 경계 3 마름모. 안쪽이 +인 거리로 경계를 만든다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = px + 0.5 - u.c; let p = vec2f(q.x * u.rot.x + q.y * u.rot.y, -q.x * u.rot.y + q.y * u.rot.x); var d = 0.0; let k = i32(u.kind);
  if (k == 0) { let e = p / u.r; let a = length(e); let b = length(e / u.r); d = select(-a * (a - 1.0) / max(b, 1e-6), min(u.r.x, u.r.y), a < 1e-4); }
  else if (k == 1) { let w = abs(p) - u.r + u.round; d = -(length(max(w, vec2f(0.0))) + min(max(w.x, w.y), 0.0) - u.round); }
  else if (k == 2) { d = p.x; } else { let w = abs(p); d = (u.r.x * u.r.y - w.x * u.r.y - w.y * u.r.x) / length(u.r); }
  let a = sat(0.5 + (d + u.grow) / (2.0 * max(u.feather, 0.5))); return vec4f(a, a, a, 1.0); }
@@ jfa0 | m | far:f32
// 경계 화소에 화소보다 세밀한 경계까지의 상대 위치를 심는다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = l_m(px).r; let l = l_m(px - vec2f(1.0, 0.0)).r; let r = l_m(px + vec2f(1.0, 0.0)).r; let t = l_m(px - vec2f(0.0, 1.0)).r; let b = l_m(px + vec2f(0.0, 1.0)).r; let s = c - 0.5; let cross = min(min(s * (l - 0.5), s * (r - 0.5)), min(s * (t - 0.5), s * (b - 0.5))); if (cross > 0.0 && abs(s) > 1e-4) { return vec4f(u.far, u.far, 0.0, 1.0); } var g = vec2f(r - l, b - t) * 0.5; let n = dot(g, g); if (n < 1e-8) { return vec4f(0.0, 0.0, 0.0, 1.0); } let o = -s * g / n; let m = length(o); return vec4f(select(o, o * 0.71 / m, m > 0.71), 0.0, 1.0); }
@@ jfa1 | t | step:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { var b = l_t(px).xy; var bd = dot(b, b); for (var j = -1; j < 2; j++) { for (var i = -1; i < 2; i++) { let o = vec2f(f32(i), f32(j)) * u.step; let q = px + o; let d = d_t(); if (q.x < 0.0 || q.y < 0.0 || q.x >= d.x || q.y >= d.y) { continue; } let v = l_t(q).xy; if (v.x > 2000.0) { continue; } let w = v + o; let dd = dot(w, w); if (dd < bd) { bd = dd; b = w; } } } return vec4f(b, 0.0, 1.0); }
@@ jfa2 | t m | k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let v = l_t(px).xy; let d = min(length(v), 4096.0); let s = select(-d, d, l_m(px).r >= 0.5); return vec4f(s, s, s, 1.0); }
@@ m_edge | s | grow:f32 feather:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = sat(0.5 + (l_s(px).r + u.grow) / (2.0 * u.feather)); return vec4f(a, a, a, 1.0); }
@@ matte | src m | luma:f32 inv:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let q = s_m(uv); let a = mix(q.a, luma(q.rgb), u.luma); return s_src(uv) * mix(sat(a), 1.0 - sat(a), u.inv); }
@@ m_luma | src | lo:f32 hi:f32 soft:f32 disp:f32
// 밝기 범위. disp=1이면 화면 부호값(감마) 기준.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); var y = luma(unpre(c)); y = mix(y, to_srgb1(y), u.disp); let s = max(u.soft, 1e-5); let a = sat((y - u.lo) / s + 0.5 * step(1e-4, u.soft) + step(u.soft, 1e-4)) * sat((u.hi - y) / s + 1.0); let r = select(a * c.a, select(0.0, c.a, y >= u.lo && y <= u.hi), u.soft < 1e-4); return vec4f(r, r, r, 1.0); }
@@ m_grad | src | a:vec2f b:vec2f
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = u.b - u.a; let t = sat(dot(px + 0.5 - u.a, d) / max(dot(d, d), 1e-6)); return vec4f(t, t, t, 1.0); }
@@ m_range | src | lo:f32 hi:f32 soft:f32
// 값 텍스처(깊이 등)의 범위 선택
fn main(uv: vec2f, px: vec2f) -> vec4f { let y = s_src(uv).r; let s = max(u.soft, 1e-4); let a = sat((y - u.lo) / s + 0.5) * sat((u.hi - y) / s + 0.5); return vec4f(a, a, a, 1.0); }
@@ m_key | src | key:vec3f lo:f32 hi:f32 lum:f32 clean:f32
// 색차 평면 거리로 배경색을 지운다. 어두운 곳은 거리 기준을 낮춰 그림자까지 정리한다.
fn cc(c: vec3f) -> vec2f { let g = to_srgb(max(c, vec3f(0.0))); return vec2f(-0.1146 * g.r - 0.3854 * g.g + 0.5 * g.b, 0.5 * g.r - 0.4542 * g.g - 0.0458 * g.b); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); let k = cc(u.key); let v = cc(p); let kl = max(length(k), 1e-4); let d = k / kl; let along = dot(v, d); let side = abs(v.x * d.y - v.y * d.x); let lk = to_srgb1(luma(u.key)); let ly = to_srgb1(luma(p)); let sc = mix(1.0, clamp(ly / max(lk, 0.05), 0.25, 1.0), u.lum); let e = length(vec2f(max(kl * sc - along, 0.0), side * 1.3)) / kl; let a = sstep(u.lo, max(u.hi, u.lo + 1e-3), e); let r = sat((a - u.clean) / max(1.0 - 2.0 * u.clean, 1e-3)) * c.a; return vec4f(r, r, r, 1.0); }
@@ despill | src | key:vec3f k:f32
// 배경색이 비친 부분에서 그 색만 이웃 채널 수준으로 낮추고 밝기를 되돌린다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); var p = unpre(c); let y0 = luma(p); if (u.key.g >= u.key.b && u.key.g >= u.key.r) { p.g -= max(p.g - (p.r + p.b) * 0.5, 0.0) * u.k; } else if (u.key.b >= u.key.r) { p.b -= max(p.b - (p.r + p.g) * 0.5, 0.0) * u.k; } else { p.r -= max(p.r - (p.g + p.b) * 0.5, 0.0) * u.k; } p += (y0 - luma(p)) * 0.6; return pre(max(p, vec3f(0.0)), c.a); }
@@ m_guide | m src | r:f32 eps:f32
// 유도 필터 1단계: 밝기를 안내로 마스크 경계를 다듬는다(평균·상관).
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec4f(0.0); let n = i32(u.r); for (var j = -n; j <= n; j++) { for (var i = -n; i <= n; i++) { let q = px + vec2f(f32(i), f32(j)); let g = to_srgb1(luma(l_src(q).rgb)); let m = l_m(q).r; s += vec4f(g, m, g * g, g * m); } } s /= f32((2 * n + 1) * (2 * n + 1)); let a = (s.w - s.x * s.y) / (s.z - s.x * s.x + u.eps); return vec4f(a, s.y - a * s.x, 0.0, 1.0); }
@@ m_guide2 | ab src | r:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec2f(0.0); let n = i32(u.r); for (var j = -n; j <= n; j++) { for (var i = -n; i <= n; i++) { s += l_ab(px + vec2f(f32(i), f32(j))).xy; } } s /= f32((2 * n + 1) * (2 * n + 1)); let v = sat(s.x * to_srgb1(luma(l_src(px).rgb)) + s.y); return vec4f(v, v, v, 1.0); }
@@ m_hsl | src | c:vec2f w:vec2f soft:f32 sat:vec2f lum:vec2f
// 색상각 범위(중심 c.x, 반폭 w.x, 도)와 채도·밝기 범위
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_src(uv); let h = rgb2hsv(to_srgb(clamp(unpre(s), vec3f(0.0), vec3f(1.0)))); var d = abs(h.x * 360.0 - u.c.x); d = min(d, 360.0 - d); let f = max(u.soft, 1e-3); let a = sat((u.w.x - d) / f + 1.0) * sat((h.y - u.sat.x) / 0.04 + 1.0) * sat((u.sat.y - h.y) / 0.04 + 1.0) * sat((h.z - u.lum.x) / 0.04 + 1.0) * sat((u.lum.y - h.z) / 0.04 + 1.0) * step(1e-4, h.y); let r = a * s.a; return vec4f(r, r, r, 1.0); }
@@ m_up | ab src | k:f32
// 작은 유도 필터 계수를 원본 크기 밝기에 적용해 윤곽을 원본 해상도로 되살린다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_ab(uv).xy; let v = sat((c.x * to_srgb1(luma(s_src(uv).rgb)) + c.y - 0.5) * u.k + 0.5); return vec4f(v, v, v, 1.0); }
@@ m_box2 | ab | r:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { var s = vec2f(0.0); let n = i32(u.r); for (var j = -n; j <= n; j++) { for (var i = -n; i <= n; i++) { s += l_ab(px + vec2f(f32(i), f32(j))).xy; } } return vec4f(s / f32((2 * n + 1) * (2 * n + 1)), 0.0, 1.0); }
@@ m_track | m | o:vec2f
fn main(uv: vec2f, px: vec2f) -> vec4f { let v = s_m(uv - u.o).r * inside(uv - u.o); return vec4f(v, v, v, 1.0); }
@@ m_sel | src | id:f32
// 사람 번호 텍스처에서 한 사람만 고른다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let v = select(0.0, 1.0, abs(l_src(px).r * 255.0 - u.id) < 0.5); return vec4f(v, v, v, 1.0); }
