@@ c_gain | src | g:vec3f o:vec3f
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); return vec4f(c.rgb * u.g + u.o * c.a, c.a); }
@@ c_mat | src | m:mat3x3f
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); return vec4f(u.m * c.rgb, c.a); }
@@ c_contrast | src | k:f32 pivot:f32 disp:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); var p = unpre(c); if (u.disp > 0.5) { let q = to_srgb1(u.pivot); p = from_srgb(max(q + (to_srgb(p) - q) * u.k, vec3f(0.0))); } else { p = max(u.pivot + (p - u.pivot) * u.k, vec3f(0.0)); } return pre(p, c.a); }
@@ c_curve | src lut | n:f32 disp:f32 keep:f32
// lut: 가로 n칸, rgb = 채널 곡선, a = 전체 곡선. 1을 넘는 값은 끝 기울기로 잇는다.
fn lk(x: f32, ch: i32) -> f32 { let q = clamp(x, 0.0, 1.0) * (u.n - 1.0); let i = floor(q); let a = l_lut(vec2f(i, 0.0)); let b = l_lut(vec2f(min(i + 1.0, u.n - 1.0), 0.0)); let v = mix(a, b, q - i); let e = l_lut(vec2f(u.n - 1.0, 0.0)); let f = l_lut(vec2f(u.n - 2.0, 0.0)); let ex = max(x - 1.0, 0.0) * (u.n - 1.0); let r = v + (e - f) * ex; return select(select(select(r.r, r.g, ch == 1), r.b, ch == 2), r.a, ch == 3); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); var p = unpre(c); let y0 = luma(p); if (u.disp > 0.5) { p = to_srgb(p); } p = vec3f(lk(lk(p.r, 3), 0), lk(lk(p.g, 3), 1), lk(lk(p.b, 3), 2)); if (u.disp > 0.5) { p = from_srgb(p); } if (u.keep > 0.5) { p *= y0 / max(luma(p), 1e-5); } return pre(p, c.a); }
@@ c_rolloff | src | k:f32 m:f32 mixw:f32
// 무릎 k 위의 휘도를 m에 가까워지도록 눌러 담는다. 색상은 비율로 유지한다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); let y = luma(p); if (y <= u.k) { return c; } let d = y - u.k; let r = max(u.m - u.k, 1e-4); let t = u.k + d / (1.0 + d / r); return pre(mix(p, p * t / y, u.mixw), c.a); }
@@ c_sat | src | s:f32 v:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let y = luma(c.rgb); let mx = max(c.r, max(c.g, c.b)); let mn = min(c.r, min(c.g, c.b)); let q = (mx - mn) / max(mx, 1e-5); let k = u.s * (1.0 + u.v * (1.0 - q)); return vec4f(mix(vec3f(y), c.rgb, k), c.a); }
@@ c_hsl | src | c:f32 w:f32 soft:f32 dh:f32 ds:f32 dl:f32 smin:f32 show:f32
// 고른 색상각만 돌리고(dh) 채도·밝기를 바꾼다. 밝기는 dl이 0이면 유지한다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_src(uv); let p = unpre(s); let e = to_srgb(max(p, vec3f(0.0))); var h = rgb2hsv(e); var d = abs(h.x * 360.0 - u.c); d = min(d, 360.0 - d); let k = sat((u.w - d) / max(u.soft, 1e-3) + 1.0) * sat((h.y - u.smin) / 0.05 + 1.0) * step(1e-4, h.y); if (u.show > 0.5) { return pre(mix(vec3f(luma(p) * 0.3), p, k), s.a); } h.x = fract(h.x + u.dh / 360.0 * k + 1.0); h.y = clamp(h.y * (1.0 + u.ds * k), 0.0, 1.0); var q = from_srgb(hsv2rgb(h)); q *= luma(p) / max(luma(q), 1e-6) * exp2(u.dl * k); return pre(q, s.a); }
@@ c_cst | src | m:mat3x3f a:f32 b:f32 tone:f32 peak:f32
fn tm(x: vec3f, w: f32) -> vec3f { return x * (1.0 + x / (w * w)) / (1.0 + x); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); var p = unpre(c); p = u.m * decode_trc(p, i32(u.a)); if (u.tone > 0.5) { p = tm(max(p, vec3f(0.0)), u.peak); } return pre(encode_trc(p, i32(u.b)), c.a); }
@@ c_lut3 | src lut:3d | n:f32 lo:vec3f hi:vec3f disp:f32 k:f32
// 사면체 보간 3차원 룩업
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); var e = p; if (u.disp > 0.5) { e = to_srgb(max(p, vec3f(0.0))); } let q = clamp((e - u.lo) / (u.hi - u.lo), vec3f(0.0), vec3f(1.0)) * (u.n - 1.0); let i = min(floor(q), vec3f(u.n - 2.0)); let f = q - i; let a = l_lut(i); let z = l_lut(i + 1.0); var o = vec4f(0.0);
  if (f.r >= f.g) { if (f.g >= f.b) { o = a * (1.0 - f.r) + l_lut(i + vec3f(1.0, 0.0, 0.0)) * (f.r - f.g) + l_lut(i + vec3f(1.0, 1.0, 0.0)) * (f.g - f.b) + z * f.b; } else if (f.r >= f.b) { o = a * (1.0 - f.r) + l_lut(i + vec3f(1.0, 0.0, 0.0)) * (f.r - f.b) + l_lut(i + vec3f(1.0, 0.0, 1.0)) * (f.b - f.g) + z * f.g; } else { o = a * (1.0 - f.b) + l_lut(i + vec3f(0.0, 0.0, 1.0)) * (f.b - f.r) + l_lut(i + vec3f(1.0, 0.0, 1.0)) * (f.r - f.g) + z * f.g; } }
  else { if (f.b >= f.g) { o = a * (1.0 - f.b) + l_lut(i + vec3f(0.0, 0.0, 1.0)) * (f.b - f.g) + l_lut(i + vec3f(0.0, 1.0, 1.0)) * (f.g - f.r) + z * f.r; } else if (f.b >= f.r) { o = a * (1.0 - f.g) + l_lut(i + vec3f(0.0, 1.0, 0.0)) * (f.g - f.b) + l_lut(i + vec3f(0.0, 1.0, 1.0)) * (f.b - f.r) + z * f.r; } else { o = a * (1.0 - f.g) + l_lut(i + vec3f(0.0, 1.0, 0.0)) * (f.g - f.r) + l_lut(i + vec3f(1.0, 1.0, 0.0)) * (f.r - f.b) + z * f.b; } }
  var r = o.rgb; if (u.disp > 0.5) { r = from_srgb(r); } return pre(mix(p, r, u.k), c.a); }
@@ c_grade | src | lift:vec3f gamma:vec3f gain:vec3f sh:vec3f mi:vec3f hi:vec3f split:f32 keep:f32
// 전체 바퀴(lift·gamma·gain)와 어두운 곳·중간·밝은 곳별 색 더하기(화면 부호값 기준)
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); var e = to_srgb(max(p, vec3f(0.0))); e = e * u.gain + u.lift * (1.0 - e); e = pow(max(e, vec3f(0.0)), 1.0 / max(u.gamma, vec3f(0.01))); let y = sat(to_srgb1(luma(p))); let a = 1.0 - smoothstep(0.0, u.split + 0.15, y); let b = smoothstep(u.split - 0.15, 1.0, y); let m = 1.0 - max(a, b) ; e += u.sh * a + u.mi * m + u.hi * b; var r = from_srgb(max(e, vec3f(0.0))); if (u.keep > 0.5) { r *= luma(p) / max(luma(r), 1e-6); } return pre(r, c.a); }
@@ c_split | src | a:vec3f b:vec3f bal:f32 k:f32
// 색차만 더하고 휘도는 그대로 둔다: 더하는 색에서 휘도 성분을 뺀다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let p = unpre(c); let y = luma(p); let e = to_srgb1(y); let t = smoothstep(0.0, 1.0, sat(e + u.bal)); let ta = u.a - luma(u.a); let tb = u.b - luma(u.b); let w = (ta * (1.0 - t) * (1.0 - t) + tb * t * t) * u.k * (0.06 + y); var q = p + w; let mn = min(q.r, min(q.g, q.b)); if (mn < 0.0) { let s = y / max(y - mn, 1e-6); q = y + (q - y) * s; } return pre(q, c.a); }
@@ c_vig | src | c:vec2f r:vec2f soft:f32 ev:f32 round:f32 asp:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_src(uv); let q = abs(uv - u.c) / max(u.r, vec2f(1e-4)); let p = mix(2.0, 8.0, u.round); let d = pow(pow(q.x, p) + pow(q.y, p), 1.0 / p); let k = smoothstep(1.0, 1.0 + max(u.soft, 1e-3), d); return vec4f(s.rgb * exp2(u.ev * k), s.a); }
@@ c_relight | src nrm | l:vec3f col:vec3f amb:f32 k:f32 wrap:f32 pos:vec3f pointl:f32 rng:f32 asp:f32
// nrm.rgb: 법선(-1..1), nrm.a: 깊이. 법선과 빛 방향이 마주 보는 면만 밝힌다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let s = s_src(uv); let n = s_nrm(uv); var l = normalize(u.l); var at = 1.0; if (u.pointl > 0.5) { let d = u.pos - vec3f((uv - 0.5) * vec2f(u.asp, 1.0), n.a); let r = length(d); l = d / max(r, 1e-4); at = 1.0 / (1.0 + (r / max(u.rng, 1e-3)) * (r / max(u.rng, 1e-3)) * 4.0); } let m = max(length(n.rgb), 1e-4); let f = max((dot(n.rgb / m, l) + u.wrap) / (1.0 + u.wrap), 0.0); return vec4f(s.rgb * (u.amb + u.col * f * at * u.k), s.a); }
@@ c_bright | src | thr:f32 soft:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let y = luma(c.rgb); let k = max(y - u.thr, 0.0); let s = clamp(y - u.thr + u.soft, 0.0, 2.0 * u.soft); let q = max(k, s * s / (4.0 * u.soft + 1e-5)); return vec4f(c.rgb * q / max(y, 1e-5), 0.0); }
@@ c_add | a b | k:vec3f
fn main(uv: vec2f, px: vec2f) -> vec4f { let a = s_a(uv); return vec4f(a.rgb + s_b(uv).rgb * u.k, a.a); }
@@ c_hal | src b0 b1 | k:f32 tint:vec3f
// 밝은 면에서 번진 빛 중 원래 빛보다 많은 몫만 붉게 더한다. 고른 면에서는 차이가 0이다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let y = luma(c.rgb); let d = max(luma(s_b0(uv).rgb) - y, 0.0) * 0.6 + max(luma(s_b1(uv).rgb) - y, 0.0) * 0.4; return vec4f(c.rgb + u.tint * d * u.k, c.a); }
@@ c_bw | src | w:vec3f tint:vec3f
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let y = max(dot(c.rgb, u.w), 0.0); return vec4f(vec3f(y) * u.tint, c.a); }
@@ c_wheel | src | m:mat3x3f e:f32
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); return vec4f(max(u.m * c.rgb, vec3f(0.0)) * u.e, c.a); }
@@ c_look | src | fade:f32 warm:f32 teal:f32 sat:f32 con:f32 ev:f32
// 즉시 룩: 대비·바랜 검정·따뜻함·청록 그림자를 한 번에
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); var p = unpre(c) * exp2(u.ev); let y = luma(p); p = max(mix(vec3f(y), p, u.sat), vec3f(0.0)); var e = to_srgb(p); let q = sat(to_srgb1(y)); e = 0.435 + (e - 0.435) * u.con; e = e * (1.0 - u.fade) + u.fade * 0.55 * vec3f(0.9, 0.98, 1.05); e += vec3f(0.06, 0.012, -0.05) * u.warm * smoothstep(0.25, 0.9, q); e += vec3f(-0.05, 0.012, 0.045) * u.teal * (1.0 - smoothstep(0.1, 0.65, q)); return pre(from_srgb(clamp(e, vec3f(0.0), vec3f(1.5))), c.a); }
@@ c_ev | src m | ev:f32 inv:f32
// 마스크 값만큼 노출값(EV) 자체를 줄여, 같은 영역의 +1과 −1이 정확히 상쇄된다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let c = s_src(uv); let q = s_m(uv).r; return vec4f(c.rgb * exp2(u.ev * mix(q, 1.0 - q, u.inv)), c.a); }
