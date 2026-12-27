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
@@ h_know | m g | k:f32
// 믿고 볼 수 있는 곳: 지울 자리(m)도, 그 앞에 선 사람(g)도 아닌 곳
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = sat(1.0 - 8.0 * s_m(uv).r) * sat(1.0 - 6.0 * s_g(uv).r) * u.k; return vec4f(a, a, a, 1.0); }
@@ h_diff | s a know avail | h:mat3x3f raw:f32
// 둘레에서 본 화면과 무늬를 가져올 곳의 차이. 무게를 곱해 둔다. raw=1이면 화면의 색 그대로
fn main(uv: vec2f, px: vec2f) -> vec4f { let k = s_know(uv).r; let c = s_s(uv).rgb; let t = u.h * vec3f(uv, 1.0); let q = t.xy / t.z; let w = k * mix(s_avail(q).r * inside(q), 1.0, u.raw); return vec4f((c - s_a(q).rgb * (1.0 - u.raw)) * w, w); }
@@ h_down | a | k:f32
// 아는 곳의 값만 모아 반으로 줄인다. 하나라도 알면 그 칸은 아는 칸이 된다
fn main(uv: vec2f, px: vec2f) -> vec4f { let o = px * 2.0 - 1.0; var s = vec4f(0.0); for (var y = 0; y < 4; y++) { let wy = select(1.0, 3.0, y == 1 || y == 2); for (var x = 0; x < 4; x++) { let wx = select(1.0, 3.0, x == 1 || x == 2); s += l_a(o + vec2f(f32(x), f32(y))) * wx * wy; } } s = s * u.k * 0.0625; return s * (min(1.0, s.w) / max(s.w, 1e-6)); }
@@ h_up | a c | k:f32
// 모르는 곳은 더 거친 칸의 값으로 부드럽게 채운다
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = l_a(px); let c = s_c(uv); let g = c.w * u.k; return vec4f(a.rgb + c.rgb / max(g, 1e-5) * (1.0 - a.w), max(a.w, step(1e-5, g))); }
@@ h_fill | s a d soft avail m | h:mat3x3f k:f32
// 가져온 무늬에 둘레와의 차이를 더해 메운다. 가져올 곳이 가려진 데는 둘레의 색으로 채운다. 마스크 0인 곳은 원본과 완전히 같다
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let t = u.h * vec3f(uv, 1.0); let q = t.xy / t.z; let v = s_avail(q).r * inside(q); let f = mix(s_soft(uv).rgb, max(s_a(q).rgb + s_d(uv).rgb, vec3f(0.0)), v); return mix(s, vec4f(f, 1.0) * max(s.a, 1e-6), s_m(uv).r * u.k); }
@@ h_light | s a g | h:mat3x3f
// 메운 그림(a)의 그대로인 둘레와 지금 장이 얼마나 밝고 어떤 빛인지의 비. 사람(g)이 가린 데와 모르는 데는 쓰지 않는다
fn main(uv: vec2f, px: vec2f) -> vec4f { let t = u.h * vec3f(uv, 1.0); let q = t.xy / t.z; let a = s_a(q); let w = inside(q) * sat(1.0 - 10.0 * abs(a.a - 0.502)) * sat(1.0 - 6.0 * s_g(uv).r); let l = log((max(s_s(uv).rgb, vec3f(0.0)) + 0.008) / (a.rgb + 0.008)); return vec4f(clamp(l, vec3f(-4.0), vec3f(4.0)) * w, w); }
@@ h_far | s b d | h:mat3x3f one:vec2f
// 지우기 전의 본래 모습(b)을 지금 장의 자리와 빛으로 옮기고, 지금 화소와 얼마나 다른지를 알파에 적는다. 본래 모습을 모르는 곳은 -1
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let t = u.h * vec3f(uv, 1.0); let q = t.xy / t.z; if (inside(q) < 0.5 || s_b(q).a < 0.5) { return vec4f(0.0, 0.0, 0.0, -1.0); }
  let l = exp(s_d(uv).rgb); let es = to_srgb(max(s_s(uv).rgb, vec3f(0.0))); var o = vec4f(0.0, 0.0, 0.0, 9.0);
  for (var y = -1; y <= 1; y++) { for (var x = -1; x <= 1; x++) { let c = max((s_b(q + vec2f(f32(x), f32(y)) * u.one).rgb + 0.008) * l - 0.008, vec3f(0.0)); let z = abs(to_srgb(c) - es); let r = max(z.x, max(z.y, z.z)) + 0.004 * f32(abs(x) + abs(y)); if (r < o.a) { o = vec4f(c, r); } } }
  return o; }
@@ h_fore | s e g | r:f32
// 본래 배경이 섞이지 않은 것이 확실한 사람의 색만(무게를 곱해 둔다): 저도, 둘레의 어느 화소도 본래 모습(e)과 같지 않은 곳. 압축으로 색이 번지는 두세 화소 안쪽이면 온전히(1), 바로 곁이면 조금 덜(0.6) 믿는다
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let d = d_s(); let g = s_g(uv).r; var n = s_e(uv).a; if (n < 0.0) { n = select(0.0, 1.0, g > 0.98); } var m = n;
  for (var i = 0; i < 8; i++) { let a = f32(i) * 0.7853982; let v = vec2f(cos(a), sin(a)) * u.r / d; let x = s_e(uv + v).a; let y = s_e(uv + v * 2.6).a; n = min(n, select(x, 1.0, x < 0.0)); m = min(m, select(y, 1.0, y < 0.0)); }
  let w = sstep(0.06, 0.13, n) * sstep(0.3, 0.7, g) * mix(0.6, 1.0, sstep(0.05, 0.1, m)); return vec4f(max(s_s(uv).rgb, vec3f(0.0)) * w, w); }
@@ h_bare | s e g | r:f32
// 사람 영역(g)이 잘못 나뉘어 덮은 배경을 걷어 낸다: 저와 곁의 화소가 무늬나 뚜렷한 색까지 본래 모습(e) 그대로인 곳. 색만으로 가를 때는 곁의 평균까지 같아야 한다
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let g = s_g(uv).r; let e = s_e(uv); if (g < 0.01 || e.a < 0.0 || e.a > 0.08) { return vec4f(g); }
  let d = d_s(); let eb = to_srgb(e.rgb); var n = 1.0; var drift = e.a; var m = 1.0; var lean = to_srgb(max(s_s(uv).rgb, vec3f(0.0))) - eb; var lo = luma(eb); var hi = lo;
  for (var i = 0; i < 24; i++) { let j = f32(i / 8); let z = 0.7853982 * f32(i % 8) + 0.39 * j; let p = uv + vec2f(cos(z), sin(z)) * u.r * (1.0 + j * (1.0 + 0.42 * j)) / d; let b = s_e(p); if (b.a < 0.0) { continue; }
    let w = 1.0 / (1.0 + j); n += w; drift += w * min(b.a, 0.25); if (b.a < 0.12) { let v = to_srgb(b.rgb); m += w; lean += w * (to_srgb(max(s_s(p).rgb, vec3f(0.0))) - v); if (b.a < 0.08) { let y = luma(v); lo = min(lo, y); hi = max(hi, y); } } }
  let off = abs(lean) / m; let vivid = sstep(0.16, 0.26, max(eb.r, max(eb.g, eb.b)) - min(eb.r, min(eb.g, eb.b))) * (1.0 - sstep(0.018, 0.035, max(off.r, max(off.g, off.b))));
  return vec4f(g * (1.0 - max(sstep(0.1, 0.22, hi - lo), vivid) * (1.0 - sstep(0.07, 0.11, drift / n)) * (1.0 - sstep(0.05, 0.08, e.a)))); }
@@ h_swap | s a e d q g o m | h:mat3x3f k:f32 r:f32
// 앞에 사람이 선 자리의 메우기. 지우기 전의 본래 모습(e)을 알므로, 화소마다 사람의 색과 본래 배경의 색이 얼마씩 섞였는지를 풀어 배경의 몫만 메운 색으로 바꾼다.
// q: 확실한 사람의 색, g: 사람 영역, o: 그것을 넓게 흐린 것. 배경이 곁에 보이지 않는 몸 안쪽은 건드리지 않는다
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let s = s_s(uv); let t = u.h * vec3f(uv, 1.0); let w = t.xy / t.z; let a = s_a(w); let on = s_m(uv).r * u.k * inside(w) * sat(a.a * 2.04 - 1.04); if (on <= 0.0) { return s; }
  let n = max((a.rgb + 0.008) * exp(s_d(uv).rgb) - 0.008, vec3f(0.0)); let e = s_e(uv); let g = s_g(uv).r; let wide = s_o(uv).r; let c = max(s.rgb, vec3f(0.0)); if (e.a < 0.0) { return mix(s, vec4f(mix(n, c, g), 1.0) * max(s.a, 1e-6), on); }
  if (wide < 0.004) { return mix(s, vec4f(n, 1.0) * max(s.a, 1e-6), on); }
  let d = d_s(); let ec = to_srgb(c); let eb = to_srgb(e.rgb);
  /* 본래 배경이 얼마나 가까이 보이는가(몇 번째 고리), 곁의 여덟 화소 가운데 배경이 몇인가 */ var ring = 6.0; var close = 0.0; for (var i = 0; i < 48; i++) { let j = f32(i / 8); if (j > ring) { break; } let z = 0.7853982 * f32(i % 8) + 0.39 * j; let b = s_e(uv + vec2f(cos(z), sin(z)) * u.r * (1.0 + j * (1.0 + 0.42 * j)) / d).a; if (b >= 0.0 && b < 0.05) { ring = min(ring, j); if (i < 8) { close += 1.0; } } }
  /* 곁의 사람 색마다, 그 색과 본래 배경의 색을 얼마씩 섞으면 지금 색이 되는지 풀어 본다. 곁의 색도 이미 섞였을 수 있으니, 비슷하게 맞으면 배경에서 더 먼 색을 믿는다. 배경이 멀면 섞이지 않았다고 보는 쪽이 낫다 */
  var best = 9.0; var cost = 9.0; var man = 1.0; var fc = c;
  for (var i = 0; i < 48; i++) { let j = f32(i / 8); let z = 0.7853982 * f32(i % 8) + 0.39 * j; let f4 = s_q(uv + vec2f(cos(z), sin(z)) * u.r * (1.0 + j * (1.0 + 0.42 * j)) / d); if (f4.a < 0.5) { continue; } let f = f4.rgb / f4.a; let ax = f - e.rgb; if (length(to_srgb(f) - eb) < 0.08) { continue; }
    let v = sat(dot(c - e.rgb, ax) / max(dot(ax, ax), 1e-6)); let off = length(to_srgb(e.rgb + ax * v) - ec); let sum = off + 0.1 * v + 0.002 * j + 0.12 * (1.0 - min(f4.a, 1.0)) + 0.04 * (1.0 - v) * max(0.0, ring - 1.0); if (sum < best) { best = sum; cost = off; man = v; fc = f; } }
  let near = 1.0 - sstep(1.0, 3.0, ring); var clean = 0.0; if (cost > 8.0) { man = max(sstep(0.05, 0.14, e.a), sstep(0.4, 0.8, g)); } else {
    /* 압축으로 색만 번진 화소는 섞인 비율로 설명되지 않는다. 배경 쪽으로 물든 것이면 곁의 사람 색으로 다시 칠한다 */ let ef = to_srgb(fc); let cf = (ec - luma(ec)) - (ef - luma(ef)); let bf = (eb - luma(eb)) - (ef - luma(ef)); let spill = sstep(0.7, 0.9, dot(cf, bf) / max(length(cf) * length(bf), 1e-4)) * sstep(0.02, 0.06, length(cf)) * (1.0 - sstep(0.28, 0.4, cost)); clean = near * max(spill, sstep(0.015, 0.05, cost) * (1.0 - sstep(0.08, 0.15, cost)));
    man = mix(man, max(man, sstep(0.05, 0.14, e.a)), sstep(0.06, 0.15, cost) * (1.0 - clean)); man = mix(1.0, man, 1.0 - sstep(4.5, 5.5, ring)); }
  /* 영역 안쪽 깊은 곳은 사람이다. 영역 바깥에서는 뚜렷이 다를 때만 사람으로 본다 */ let deep = sstep(0.94, 0.995, wide); man = max(man * mix(sstep(0.05, 0.13, e.a), 1.0, sstep(0.3, 0.7, g)), deep);
  /* 사람 영역 바깥에 외딴 점으로 남은 차이는 무늬의 가는 선이 조금 어긋난 것이다 */ man *= sstep(0.004, 0.05, wide) * (1.0 - sstep(5.0, 7.0, close) * (1.0 - sstep(0.1, 0.4, g)));
  let own = max(c + (n - e.rgb) * (1.0 - man), vec3f(0.0)); return mix(s, vec4f(mix(n, mix(own, mix(n, fc, man), clean * (1.0 - deep)), sstep(0.02, 0.2, man)), 1.0) * max(s.a, 1e-6), on); }
@@ h_lay | s a d m | h:mat3x3f k:f32
// 메운 그림을 지금 장의 빛에 맞춰 얹는다. 칠한 자리라도 그대로 두기로 한 둘레와 앞에 선 사람은 원본과 완전히 같다
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let t = u.h * vec3f(uv, 1.0); let q = t.xy / t.z; let a = s_a(q); let f = max((a.rgb + 0.008) * exp(s_d(uv).rgb) - 0.008, vec3f(0.0)); return mix(s, vec4f(f, 1.0) * max(s.a, 1e-6), s_m(uv).r * u.k * inside(q) * sat(a.a * 2.04 - 1.04)); }
@@ k_shadow | a b | gy:f32 k:vec2f col:vec4f soft:f32 far:f32
// 바닥선 gy 아래로 드리운 그림자. 높이 h의 점은 (h·kx, h·ky)만큼 떨어진 바닥에 맺힌다. b는 흐린 윤곽.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_a(); let p = px + 0.5; let ky = select(u.k.y, 1e-3 * sign(u.k.y + 1e-9), abs(u.k.y) < 1e-3); let h = (p.y - u.gy) / ky; if (h < 0.0) { return vec4f(0.0); } let q = vec2f(p.x - h * u.k.x, u.gy - h) / d; let n = clamp(h / max(u.soft, 1.0), 0.0, 1.0); let a = mix(s_a(q).a, s_b(q).a, n) * inside(q) * (1.0 - clamp(h / u.far, 0.0, 1.0) * 0.7); return vec4f(u.col.rgb, 1.0) * u.col.a * a; }
@@ k_reflect | s b | axis:f32 k:f32 fade:f32 comp:f32 blur:f32 wav:f32 t:f32
// 수평축 아래에 뒤집힌 화면. 축에서 멀수록 흐리고 옅다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_s(); let y = px.y + 0.5; let r = (y - u.axis) / u.comp; if (r <= 0.0) { return vec4f(0.0); } let w = sin(y * 0.11 + u.t * 3.0) * u.wav * r * 0.01; let q = vec2f((px.x + 0.5 + w) / d.x, (u.axis - r) / d.y); if (q.y < 0.0) { return vec4f(0.0); } let n = clamp(r / max(u.fade, 1.0), 0.0, 1.0); return mix(s_s(q), s_b(q), clamp(n * u.blur, 0.0, 1.0)) * u.k * (1.0 - n); }
@@ k_wrap | s back sd | w:f32 k:f32 n:f32
// 안쪽 거리 w까지 배경 빛이 스며든다. 가장 세게 걸어도 몸의 색이 3분의 1은 남아 가장자리가 배경에 녹아 없어지지 않는다. n=1이면 back은 사람을 뺀 화면을 흐린 것이라, 남은 배경의 몫(알파)으로 나눠 제 밝기로 되돌린다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let q = clamp(1.0 - s_sd(uv).r / max(u.w, 0.01), 0.0, 1.0); let g = s_back(uv); let b = mix(g.rgb, g.rgb / max(g.a, 1e-3), u.n); let e = clamp(q * q * u.k, 0.0, 1.0) * 0.65 * mix(1.0, smoothstep(0.0, 0.08, g.a), u.n); return vec4f(mix(s.rgb, max(b, vec3f(0.0)) * s.a, e), s.a); }
@@ k_cut | s m | k:f32
// 사람(m)이 있는 곳만 떼어 낸다.
fn main(uv: vec2f, px: vec2f) -> vec4f { return s_s(uv) * clamp(s_m(uv).r * u.k, 0.0, 1.0); }
@@ k_as | m | k:f32
// 매트를 알파로 옮긴다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = clamp(s_m(uv).r, 0.0, 1.0); return vec4f(a, a, a, a); }
@@ k_floor | s sh m | col:vec4f
// 바닥에 드리운 그림자(sh의 알파가 덮인 정도)를 사람(m) 아래에 깐다. 여러 사람의 그림자가 겹쳐도 한 번만 어두워진다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let a = s_sh(uv).a * u.col.a * (1.0 - clamp(s_m(uv).r, 0.0, 1.0)); return vec4f(mix(s.rgb, u.col.rgb * s.a, a), s.a); }
@@ k_inside | s b | c:vec2f r:vec2f a:f32 soft:f32
// 타원 안쪽만 b로 바꾼다(포털 안 풍경).
fn main(uv: vec2f, px: vec2f) -> vec4f { let p = rot2((px + 0.5 - u.c), -u.a) / u.r; let d = (1.0 - length(p)) * min(u.r.x, u.r.y); return mix(s_s(uv), s_b(uv), clamp(d / max(u.soft, 0.5) + 0.5, 0.0, 1.0)); }
@@ k_parallax | s z | f:f32 d:vec2f lo:f32 hi:f32 zoom:f32
// 깊이마다 다르게 민다. 목적지에서 거꾸로 찾아 가장 가까운 면을 고르고, 드러난 틈은 먼 쪽 화면으로 채운다. zoom만큼 가운데를 키워 가장자리에 빈 곳이 없게 한다.
fn zd(p: vec2f) -> f32 { return u.lo + s_z(clamp(p, vec2f(0.0), vec2f(1.0))).r * (u.hi - u.lo); }
fn main(at: vec2f, px: vec2f) -> vec4f { let uv = (at - 0.5) / u.zoom + 0.5; let d = d_s(); let m0 = u.f * u.d / u.lo / d; let m1 = u.f * u.d / u.hi / d; var best = 1e9; var p = uv - m1; for (var i = 0; i < 24; i++) { let t = (f32(i) + 0.5) / 24.0; let q = uv - mix(m0, m1, t); let z = zd(q); let e = length((q + u.f * u.d / z / d - uv) * d); let c = e + z / u.hi * 0.4; if (e < 1.5 + length((m0 - m1) * d) / 24.0 && c < best) { best = c; p = q; } }
  if (best > 1e8) { let dv = (m0 - m1) * 1.15 / 16.0; let far = (u.lo + u.hi) * 0.5; for (var i = 1; i < 17; i++) { let a = uv - m1 + dv * f32(i); let b = uv - m1 - dv * f32(i); if (zd(b) > far) { return s_s(b); } if (zd(a) > far) { return s_s(a); } } return s_s(p) * inside(p); } for (var i = 0; i < 4; i++) { p = mix(p, uv - u.f * u.d / zd(p) / d, 0.6); } return s_s(p) * inside(p); }
@@ k_keep | s m | k:f32
// 사람(m)이 아닌 곳만 무게와 함께 남긴다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let w = clamp(1.0 - s_m(uv).r * u.k, 0.0, 1.0); return vec4f(s_s(uv).rgb * w, w); }
@@ k_refill | s m pl a b | e:f32
// 사람이 있던 자리를 빈 무대로 채운다. 둘레 밝기(a: 지금 화면, b: 빈 무대)를 견주어 조명 변화와 그림자를 맞춘다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let g = clamp((s_a(uv).rgb + u.e) / (s_b(uv).rgb + u.e), vec3f(0.2), vec3f(5.0)); return vec4f(mix(s.rgb, s_pl(uv).rgb * g, s_m(uv).r), 1.0); }
@@ k_smear | s m a b c | k:f32
// 빈 무대 화면이 없을 때: 가까운 둘레 색부터 차례로 채운다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let a = s_a(uv); let b = s_b(uv); let c = s_c(uv); var f = c.rgb / max(c.a, 1e-4); f = mix(f, b.rgb / max(b.a, 1e-4), smoothstep(0.01, 0.12, b.a)); f = mix(f, a.rgb / max(a.a, 1e-4), smoothstep(0.04, 0.3, a.a)); return vec4f(mix(s.rgb, f, s_m(uv).r * u.k), 1.0); }
@@ k_lift | s bg z a w | f:f32 d:vec2f lo:f32 hi:f32 zoom:f32 n:f32 za:vec4f zb:vec4f b0:vec4f b1:vec4f b2:vec4f b3:vec4f b4:vec4f b5:vec4f b6:vec4f b7:vec4f
// 무대는 거리대로 밀고, 사람은 저마다 한 장의 층으로 통째로 민다(먼 사람부터). 앞사람 뒤에 가려진 몸은 가장 가까운 화소로 잇는다. 걷어 낸 무대(bg)와 다른 것은 모두 사람과 함께 움직인다(머리카락, 빠른 손끝). b0~b7은 층마다 놓인 상자로, 닿지 않는 화소를 건너뛴다.
fn zd(p: vec2f) -> f32 { return u.lo + s_z(clamp(p, vec2f(0.0), vec2f(1.0))).r * (u.hi - u.lo); }
fn main(at: vec2f, px: vec2f) -> vec4f { let uv = (at - 0.5) / u.zoom + 0.5; let k = u.f * u.d / d_s(); var q = uv - k / u.hi; for (var i = 0; i < 6; i++) { q = uv - k / zd(q); } var o = s_bg(q) * inside(q); let ds = d_w(); var bb = array<vec4f, 8>(u.b0, u.b1, u.b2, u.b3, u.b4, u.b5, u.b6, u.b7);
  for (var i = 0; i < 8; i++) { if (f32(i) >= u.n) { break; } let zz = select(u.zb, u.za, i < 4); let j = i % 4; let z = select(select(zz.w, zz.z, j == 2), select(zz.y, zz.x, j == 0), j < 2); let p = uv - k / z; let bx = bb[i]; if (p.x < bx.x || p.y < bx.y || p.x > bx.z || p.y > bx.w) { continue; } let g = p * ds - 0.5; let c = floor(g); let t = g - c; var own = 0.0; var und = 0.0; var off = vec2f(0.0); for (var v = 0; v < 4; v++) { let e = vec2f(f32(v % 2), f32(v / 2)); let m = l_w(c + e) * 255.0; let h = mix(1.0 - t.x, t.x, e.x) * mix(1.0 - t.y, t.y, e.y); if (abs(m.x - f32(i) - 1.0) < 0.5) { own += h; } else if (abs(m.y - f32(i) - 1.0) < 0.5) { und += h; off += h * (m.zw - 128.0); } }
    if (own + und < 0.004) { continue; } let ok = inside(p); let y = s_s(p); let bk = s_bg(p).rgb; let df = abs(sqrt(max(y.rgb, vec3f(0.0))) - sqrt(max(bk, vec3f(0.0)))); let al = max(s_a(p).r, smoothstep(0.03, 0.1, max(df.x, max(df.y, df.z)))); let edge = max(y.rgb - bk * (1.0 - al), vec3f(0.0)); var col = vec4f(edge, al) * own; if (und > 0.004) { col += vec4f(s_s(p + off / und / ds * 1.15).rgb, 1.0) * und; } col *= ok; o = col + o * (1.0 - col.a); }
  return o; }
@@ k_dilate | m | r:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_m(); var a = 0.0; for (var i = 0; i < 16; i++) { let t = f32(i) * 0.3926991; a = max(a, s_m(uv + vec2f(cos(t), sin(t)) * u.r * d).r); a = max(a, s_m(uv + vec2f(cos(t), sin(t)) * u.r * 0.5 * d).r); } return vec4f(max(a, s_m(uv).r)); }
@@ k_alpha | s | k:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_s(uv).a; return vec4f(a, a, a, 1.0); }
@@ k_rim | s sd | w:f32 g:f32 col:vec4f k:f32 inner:f32
// 사람 윤곽에서의 거리로 테두리 선과 번지는 빛을 만든다. 안쪽은 inner만큼만 물든다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let d = s_sd(uv).r; let line = clamp(0.5 - (abs(d + u.w * 0.5) - u.w * 0.5), 0.0, 1.0); let o = select(exp(d / max(u.g, 0.5)), exp(-d / max(u.g * 0.6, 0.5)) * u.inner, d > 0.0) * step(0.01, u.g); let c = u.col.rgb * (line + o * 0.9) * u.col.a * u.k; let a = clamp(line * u.col.a * u.k, 0.0, 1.0); return vec4f(s.rgb * (1.0 - a * 0.85) + c, max(s.a, clamp(line + o, 0.0, 1.0) * u.col.a)); }
@@ k_cutbg | s m | k:f32
// 사람을 뺀 배경만 남긴다(알파 = 배경 비율).
fn main(uv: vec2f, px: vec2f) -> vec4f { let w = (1.0 - s_m(uv).r) * u.k; return vec4f(s_s(uv).rgb * w, w); }
@@ k_bokeh | b | r:f32 hi:f32 n:f32 rot:f32
// 사람을 뺀 배경만 조리개 모양으로 고르게 모은다. 사람 색이 배경으로 번지지 않는다. 알파는 모인 배경이 있는지다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_b(); var c = vec4f(0.0); for (var i = 0; i < 80; i++) { let t = f32(i) * 2.39996323; var q = sqrt((f32(i) + 0.5) / 80.0) * u.r; if (u.n > 2.5) { let g = TAU / u.n; let f = t + u.rot; let h = f - g * floor(f / g) - g * 0.5; q *= cos(g * 0.5) / cos(h); } let v = s_b(uv + vec2f(cos(t), sin(t)) * q * d); let l = luma(v.rgb / max(v.a, 1e-4)); c += v * (1.0 + u.hi * max(l - 0.55, 0.0) * 6.0); } let k = clamp(c.a * 4.0, 0.0, 1.0); return vec4f(c.rgb / max(c.a, 1e-4) * k, k); }
@@ k_onbg | s b m | k:f32
// 흐린 배경(1/k 크기) 위에 또렷한 사람을 올린다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let a = s_m(uv).r; let b = s_b((px + 0.5) / (d_b() * u.k)); let bg = select(s.rgb, b.rgb / max(b.a, 1e-3), b.a > 2e-3); return vec4f(mix(bg * s.a, s.rgb, a), s.a); }
@@ k_dof | s z | r:f32 f:f32 w:f32 hi:f32
// 깊이로 흐림 크기를 정한다. 앞에 있는 또렷한 것 위로 뒤쪽 흐림이 넘어오지 않는다.
fn coc(z: f32) -> f32 { return u.r * clamp((abs(z - u.f) - u.w) / max(0.02, 0.5 - u.w * 0.5), 0.0, 1.0); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let z0 = s_z(uv).r; let c0 = coc(z0); let d = 1.0 / d_s(); var c = s; var w = 1.0; for (var i = 1; i < 90; i++) { let t = f32(i) * 2.39996323; let q = sqrt(f32(i) / 90.0) * u.r; let p = uv + vec2f(cos(t), sin(t)) * q * d; let z = s_z(p).r; var k = coc(z); if (z > z0) { k = min(k, c0 * 2.0); } let e = clamp(k - q + 1.0, 0.0, 1.0) * min(k, 1.0); if (e > 0.0) { let v = s_s(p); let g = e * (1.0 + u.hi * max(luma(v.rgb) - 0.55, 0.0) * 6.0); c += v * g; w += g; } } return c / w; }
@@ k_dofin | s z | r:f32 f:f32 w:f32
// 초점 맞추기의 반 크기 재료: 또렷한 화소의 색이 흐린 곳에 섞이지 않도록 네 화소를 흐릴 만큼의 무게로 모은다.
fn coc(z: f32) -> f32 { return u.r * clamp((abs(z - u.f) - u.w) / max(0.02, 0.5 - u.w * 0.5), 0.0, 1.0); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_s(); let o = (px * 2.0 + 1.0) * d; var c = vec4f(0.0); var w = 0.0; for (var i = 0; i < 4; i++) { let p = o + (vec2f(f32(i % 2), f32(i / 2)) - 0.5) * d; let g = coc(s_z(p).r) + 1e-3; c += s_s(p) * g; w += g; } return c / w; }
@@ k_dofz | s z | r:f32 f:f32 w:f32
// 그 네 화소 가운데 가장 흐릴 화소의 깊이
fn coc(z: f32) -> f32 { return u.r * clamp((abs(z - u.f) - u.w) / max(0.02, 0.5 - u.w * 0.5), 0.0, 1.0); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = 1.0 / d_s(); let o = (px * 2.0 + 1.0) * d; var b = -1.0; var r = 0.0; for (var i = 0; i < 4; i++) { let z = s_z(o + (vec2f(f32(i % 2), f32(i / 2)) - 0.5) * d).r; let k = coc(z); if (k > b) { b = k; r = z; } } return vec4f(r, 0.0, 0.0, 1.0); }
@@ k_dofgo | s z | r:f32 f:f32 w:f32 hi:f32
// 반 크기에서 모으기. rgb는 모인 빛의 평균, 알파는 모인 양(자기 자신을 1로 본 무게)이다.
fn coc(z: f32) -> f32 { return u.r * clamp((abs(z - u.f) - u.w) / max(0.02, 0.5 - u.w * 0.5), 0.0, 1.0); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let z0 = s_z(uv).r; let c0 = coc(z0); let d = 1.0 / d_s(); var c = s_s(uv) * 1e-3; var w = 0.0; for (var i = 1; i < 90; i++) { let t = f32(i) * 2.39996323; let q = sqrt(f32(i) / 90.0) * u.r; let p = uv + vec2f(cos(t), sin(t)) * q * d; let z = s_z(p).r; var k = coc(z); if (z > z0) { k = min(k, c0 * 2.0); } let e = clamp(k - q + 1.0, 0.0, 1.0) * min(k, 1.0); if (e > 0.0) { let v = s_s(p); let g = e * (1.0 + u.hi * max(luma(v.rgb) - 0.55, 0.0) * 6.0); c += v * g; w += g; } } return vec4f(c.rgb / max(c.a, 1e-4), w); }
@@ k_dofon | s z b y | r:f32 f:f32 w:f32
// 반 크기 흐림을 제 크기에 얹는다. 깊이가 다른 이웃은 빼서 윤곽이 새지 않게 하고, 앞쪽의 흐린 것만 또렷한 것 위로 넘어온다.
fn coc(z: f32) -> f32 { return u.r * clamp((abs(z - u.f) - u.w) / max(0.02, 0.5 - u.w * 0.5), 0.0, 1.0); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_s(uv); let z0 = s_z(uv).r; let c0 = coc(z0); let p = (px + 0.5) * 0.5 - 0.5; let i0 = floor(p); let fr = p - i0; let m = d_b() - 1.0; var c = vec3f(0.0); var w = 0.0; var n = 0.0; for (var i = 0; i < 4; i++) { let o = vec2f(f32(i % 2), f32(i / 2)); let q = clamp(i0 + o, vec2f(0.0), m); let b = l_b(q); let y = l_y(q).r; let k = mix(1.0 - fr.x, fr.x, o.x) * mix(1.0 - fr.y, fr.y, o.y); let g = k * select(1.0, exp(-abs(y - z0) * 60.0), y > z0 || coc(y) < c0 * 0.5); c += b.rgb * b.a * g; w += b.a * g; n += g; } let W = w / max(n, 0.02); return vec4f(mix(s.rgb, c / max(w, 1e-4) * s.a, W / (1.0 + W)), s.a); }
@@ k_beams | s m | n:f32 t:f32 k:f32 pool:f32 haze:f32 top:f32 gy:f32 w:f32 sweep:f32 occ:f32 dim:f32 a:vec4f b:vec4f beat:f32 pat:f32
// 천장 조명: 빛줄기 n개가 박자에 맞춰 움직이고, 안개에 비치며 바닥에 빛 웅덩이를 만든다. 사람(m)은 빛줄기를 가린다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_s(); let ar = d.x / d.y; let s = s_s(uv); let p = vec2f(uv.x * ar, uv.y); let person = s_m(uv).r; var add = vec3f(0.0); var lit = vec3f(0.0); let n = i32(u.n); for (var i = 0; i < 12; i++) { if (i >= n) { break; } let f = (f32(i) + 0.5) / u.n; let o = vec2f(f * ar, u.top); let ph = f32(i) * 1.7; let st = floor(u.beat) + f32(i); var on = 1.0; if (u.pat > 0.5 && u.pat < 1.5) { on = select(0.12, 1.0, (i32(floor(u.beat)) + i) % 2 == 0); } if (u.pat > 1.5 && u.pat < 2.5) { on = select(0.08, 1.0, i32(floor(u.beat)) % n == i); } if (u.pat > 2.5) { on = 0.35 + 0.65 * exp(-fract(u.beat) * 4.0); } let sw = sin(u.t * 0.9 + ph) * 0.6 + sin(st * 2.4) * 0.4; let tx = (f + (0.5 - f) * 0.35 + sw * u.sweep * 0.5) * ar; let g = vec2f(tx, u.gy); let ax = normalize(g - o); let r = p - o; let al = dot(r, ax); let ac = abs(r.x * ax.y - r.y * ax.x); let L = length(g - o); let wd = 0.006 + u.w * al / L; let c = mix(u.a.rgb, u.b.rgb, 0.5 + 0.5 * sin(ph * 2.1 + floor(u.beat * 0.25) * 1.3));
    if (al > 0.0) { let core = exp(-ac * ac / (wd * wd)) / (0.35 + al * 1.6); let end = 1.0 - smoothstep(L * 0.96, L * 1.03, al); let hz = mix(1.0, fbm(vec2f(p.x * 3.0 - u.t * 0.12, p.y * 3.0 + u.t * 0.05)) * 1.7, u.haze); add += c * core * end * on * hz * 0.55; } let e = vec2f((p.x - g.x) / (u.w * 1.25 + 0.01), (p.y - g.y) / (u.w * 0.42 + 0.004)); let pl = exp(-dot(e, e) * 1.4) * on; lit += c * pl * u.pool; let bx = abs(p.x - mix(o.x, g.x, clamp((p.y - o.y) / max(1e-3, g.y - o.y), 0.0, 1.0))); lit += c * person * exp(-bx * bx / (u.w * u.w * 1.6 + 1e-4)) * on * 0.8; }
  let base = s.rgb * (1.0 - u.dim * (1.0 - person * 0.35)); return vec4f(base * (1.0 + lit * u.k * 1.6) + (add * (1.0 - person * u.occ) + lit * 0.05) * u.k * s.a, s.a); }
@@ k_fog | s m b | k:f32 gy:f32 h:f32 front:f32 t:f32 z:f32 drift:f32 lit:f32 col:vec4f
// 바닥에 깔리는 안개: 덩이져 흐르며 위로 갈수록 옅다. 사람(m)은 안개 앞에 서고 발목께만 묻힌다. 무대의 빛(b, 크게 흐린 화면)을 받아 물든다.
fn cloud(p: vec2f, t: f32) -> f32 { let w = vec2f(vnoise3(vec3f(p * 0.9, t * 0.21)), vnoise3(vec3f(p * 0.9 + vec2f(7.3, 2.1), t * 0.19))) - 0.5; let q = p + w * 1.3; return 0.5 * vnoise3(vec3f(q, t * 0.25)) + 0.27 * vnoise3(vec3f(q * 2.1 + 3.1, t * 0.4)) + 0.15 * vnoise3(vec3f(q * 4.3 + 9.7, t * 0.6)) + 0.08 * vnoise3(vec3f(q * 8.7 + 1.9, t * 0.8)); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = d_s(); let ar = d.x / d.y; let s = s_s(uv); let H = max(0.02, u.h); let e = (uv.y - (u.gy - H)) / H; if (e < -0.6) { return s; }
  let near = clamp((uv.y - (u.gy - H)) / max(0.05, 1.0 - (u.gy - H)), 0.0, 1.0); let g = mix(3.6, 1.7, near) / max(0.2, u.z); let p = vec2f((uv.x - 0.5) * ar * g + u.t * u.drift * 0.16, uv.y * 5.2 / max(0.2, u.z) - u.t * u.drift * 0.03); let n = clamp((cloud(p, u.t) - 0.5) * 2.0 + 0.5, 0.0, 1.0);
  let a = smoothstep(0.0, 0.85, e + (n - 0.5) * 1.1); let low = smoothstep(u.gy - H * 0.45, u.gy + 0.01, uv.y + (n - 0.5) * H * 0.35); let D = clamp(a * (0.42 + 0.85 * n) * u.k * mix(1.0, low * u.front, s_m(uv).r), 0.0, 1.0);
  let amb = s_b(uv).rgb; let c = u.col.rgb * mix(vec3f(1.0), amb * 2.2 + 0.2, u.lit) * mix(0.5, 1.45, n * n * (3.0 - 2.0 * n)); return vec4f(s.rgb * (1.0 - D) + c * D * s.a, s.a); }
@@ g_drop | s | kind:f32 a:vec4f b:vec4f c:vec4f t:f32 beat:f32 n:f32 rot:f32 p:vec2f k:f32
// 배경 화면: 0 단색→두 색 기울기, 1 가운데 빛, 2 퍼지는 햇살, 3 원근 격자, 4 박자 물결, 5 흐르는 색구름, 6 큰 점무늬, 7 빗금
fn main(uv: vec2f, px: vec2f) -> vec4f { let d = u.p; let ar = d.x / d.y; let q = vec2f((uv.x - 0.5) * ar, uv.y - 0.5); let r = rot2(q, u.rot); let K = i32(u.kind + 0.5); let pl = exp(-fract(u.beat) * 3.5) * u.k; var c = mix(u.a.rgb, u.b.rgb, clamp(r.y + 0.5, 0.0, 1.0)); if (K == 1) { c = mix(u.b.rgb, u.a.rgb, exp(-dot(q, q) * (5.0 - pl * 1.5))); } if (K == 2) { let g = atan2(q.y, q.x) + u.rot + u.t * 0.15; let f = fract(g / TAU * u.n); let e = fwidth_(length(q) * TAU / u.n * d.y); let w = smoothstep(0.0, e, f) * (1.0 - smoothstep(0.5, 0.5 + e, f)); c = mix(u.b.rgb, u.a.rgb, w); c = mix(u.c.rgb, c, smoothstep(0.02, 0.12 + pl * 0.12, length(q))); }
  if (K == 3) { let hz = -0.02; if (q.y > hz) { let z = 0.28 / (q.y - hz + 1e-3); let x = q.x * z * u.n * 0.5; let y = z * u.n * 0.35 + u.t * 1.2; let lw = z * 0.02 + 0.02; let gx = abs(fract(x) - 0.5); let gy = abs(fract(y) - 0.5); let l = max(smoothstep(0.5 - lw, 0.5, 0.5 - gx + 0.0) , smoothstep(0.5 - lw, 0.5, 0.5 - gy)); let fd = exp(-z * 0.16); c = mix(u.b.rgb, u.a.rgb, l * fd * (0.6 + pl)); } else { let sun = length(q - vec2f(0.0, -0.13)); let bars = step(0.35, fract(q.y * 26.0)) + step(q.y, -0.13); c = mix(u.b.rgb, u.c.rgb, smoothstep(0.171, 0.168, sun) * clamp(bars, 0.0, 1.0)); c += u.a.rgb * exp(-abs(q.y - hz) * 16.0) * 0.5; } }
  if (K == 4) { let l = length(q); let w = sin((l * u.n - fract(u.beat)) * TAU); c = mix(u.b.rgb, u.a.rgb, smoothstep(-0.2, 0.2, w) * (0.55 + pl * 0.45)); } if (K == 5) { let f = fbm(r * 2.2 + vec2f(u.t * 0.08, -u.t * 0.05)); let g = fbm(r * 3.1 + vec2f(4.0 + f * 1.5, u.t * 0.07)); c = mix(mix(u.b.rgb, u.a.rgb, smoothstep(0.25, 0.7, f)), u.c.rgb, smoothstep(0.45, 0.85, g) * (0.7 + pl * 0.3)); } if (K == 6) { let z = r * u.n; let i = floor(z); let f = fract(z) - 0.5; let e = 0.34 + 0.1 * pl * step(0.5, fract((i.x + i.y) * 0.5 + 0.25)); let aa = u.n / d.y * 1.2; c = mix(u.b.rgb, u.a.rgb, 1.0 - smoothstep(e - aa, e + aa, length(f))); } if (K == 7) { let f = fract((r.x + r.y) * u.n * 0.5 + u.t * 0.2); let aa = u.n / d.y; c = mix(u.b.rgb, u.a.rgb, smoothstep(0.0, aa, f) * (1.0 - smoothstep(0.5, 0.5 + aa, f))); } return vec4f(c, 1.0); }
fn fwidth_(x: f32) -> f32 { return clamp(1.5 / max(x, 1e-3), 0.0, 0.5); }
