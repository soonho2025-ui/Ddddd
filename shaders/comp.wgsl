@@ k_layer | s lay m | k:f32
// u 층을 s 위에 얹되, 앞쪽 대상(m)이 있는 곳은 s가 다시 덮는다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let a = s_lay(uv); return mix(a + s * (1.0 - a.a), s, s_m(uv).r * u.k); }
@@ k_layer2 | s lay m | k:f32
// 매트 밖(뒤쪽)에만 u를 얹는다. m의 알파 채널을 쓴다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let a = s_lay(uv) * (1.0 - s_m(uv).a * u.k); return a + s * (1.0 - a.a); }
@@ k_under | s lay | k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); return s + s_lay(uv) * (1.0 - s.a) * u.k; }
@@ k_plate | s pl m | k:f32
// 지정 영역만 빈 무대 화면으로 바꾼다. 매트 0인 곳은 원본과 완전히 같다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let w = s_m(uv).r * u.k; return mix(s, vec4f(s_pl(uv).rgb, 1.0) * max(s.a, 1e-6), w); }
@@ k_shadow | a b | gy:f32 k:vec2f col:vec4f soft:f32 far:f32
// 바닥선 gy 아래로 드리운 그림자. 높이 h의 점은 (h·kx, h·ky)만큼 떨어진 바닥에 맺힌다. b는 흐린 윤곽.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_a(); let p = px + 0.5; let ky = select(u.k.y, 1e-3 * sign(u.k.y + 1e-9), abs(u.k.y) < 1e-3); let h = (p.y - u.gy) / ky; if (h < 0.0) { return vec4f(0.0); } let q = vec2f(p.x - h * u.k.x, u.gy - h) / d; let n = clamp(h / max(u.soft, 1.0), 0.0, 1.0); let a = mix(s_a(q).a, s_b(q).a, n) * inside(q) * (1.0 - clamp(h / u.far, 0.0, 1.0) * 0.7); return vec4f(u.col.rgb, 1.0) * u.col.a * a; }
@@ k_reflect | s b | axis:f32 k:f32 fade:f32 comp:f32 blur:f32 wav:f32 t:f32
// 수평축 아래에 뒤집힌 화면. 축에서 멀수록 흐리고 옅다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_s(); let y = px.y + 0.5; let r = (y - u.axis) / u.comp; if (r <= 0.0) { return vec4f(0.0); } let w = sin(y * 0.11 + u.t * 3.0) * u.wav * r * 0.01; let q = vec2f((px.x + 0.5 + w) / d.x, (u.axis - r) / d.y); if (q.y < 0.0) { return vec4f(0.0); } let n = clamp(r / max(u.fade, 1.0), 0.0, 1.0); return mix(s_s(q), s_b(q), clamp(n * u.blur, 0.0, 1.0)) * u.k * (1.0 - n); }
@@ k_wrap | s back sd | w:f32 k:f32
// 안쪽 거리 w까지 배경 빛이 스며든다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let q = clamp(1.0 - s_sd(uv).r / max(u.w, 0.01), 0.0, 1.0); let b = s_back(uv).rgb; return vec4f(mix(s.rgb, max(b, vec3f(0.0)) * s.a, q * q * u.k), s.a); }
@@ k_inside | s b | c:vec2f r:vec2f a:f32 soft:f32
// 타원 안쪽만 b로 바꾼다(포털 안 풍경).
fn main(uv: vec2f, px: vec2f) -> vec4f { let p = rot2((px + 0.5 - u.c), -u.a) / u.r; let d = (1.0 - length(p)) * min(u.r.x, u.r.y); return mix(s_s(uv), s_b(uv), clamp(d / max(u.soft, 0.5) + 0.5, 0.0, 1.0)); }
@@ k_parallax | s z | f:f32 d:vec2f lo:f32 hi:f32 fill:f32
// 깊이마다 다르게 민다. 목적지에서 거꾸로 찾아 가장 가까운 면을 고르고, 드러난 틈은 먼 쪽 화면으로 채운다.
fn zd(p: vec2f) -> f32 { return u.lo + s_z(clamp(p, vec2f(0.0), vec2f(1.0))).r * (u.hi - u.lo); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_s(); let m0 = u.f * u.d / u.lo / d; let m1 = u.f * u.d / u.hi / d; var best = 1e9; var p = uv - m1; for (var i = 0; i < 24; i++) { let t = (f32(i) + 0.5) / 24.0; let q = uv - mix(m0, m1, t); let z = zd(q); let e = length((q + u.f * u.d / z / d - uv) * d); let c = e + z / u.hi * 0.4; if (e < 1.5 + length((m0 - m1) * d) / 24.0 && c < best) { best = c; p = q; } }
  if (best > 1e8) { let dv = (m0 - m1) * 1.15 / 16.0; let far = (u.lo + u.hi) * 0.5; for (var i = 1; i < 17; i++) { let a = uv - m1 + dv * f32(i); let b = uv - m1 - dv * f32(i); if (zd(b) > far) { return s_s(b); } if (zd(a) > far) { return s_s(a); } } return s_s(p) * inside(p); } for (var i = 0; i < 4; i++) { p = mix(p, uv - u.f * u.d / zd(p) / d, 0.6); } return s_s(p) * inside(p); }
@@ k_dilate | m | r:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_m(); var a = 0.0; for (var i = 0; i < 16; i++) { let t = f32(i) * 0.3926991; a = max(a, s_m(uv + vec2f(cos(t), sin(t)) * u.r * d).r); a = max(a, s_m(uv + vec2f(cos(t), sin(t)) * u.r * 0.5 * d).r); } return vec4f(max(a, s_m(uv).r)); }
@@ k_alpha | s | k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_s(uv).a; return vec4f(a, a, a, 1.0); }
@@ k_rim | s sd | w:f32 g:f32 col:vec4f k:f32 inner:f32
// 사람 윤곽에서의 거리로 테두리 선과 번지는 빛을 만든다. 안쪽은 inner만큼만 물든다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let d = s_sd(uv).r; let line = clamp(0.5 - (abs(d + u.w * 0.5) - u.w * 0.5), 0.0, 1.0); let o = select(exp(d / max(u.g, 0.5)), exp(-d / max(u.g * 0.6, 0.5)) * u.inner, d > 0.0) * step(0.01, u.g); let c = u.col.rgb * (line + o * 0.9) * u.col.a * u.k; let a = clamp(line * u.col.a * u.k, 0.0, 1.0); return vec4f(s.rgb * (1.0 - a * 0.85) + c, max(s.a, clamp(line + o, 0.0, 1.0) * u.col.a)); }
