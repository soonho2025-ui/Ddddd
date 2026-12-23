@@ luma4 | src | w:f32
// 표시 밝기 네 화소를 한 화소에 담아 빠르게 읽어 온다.
fn y1(x: f32, y: f32) -> f32 { return to_srgb1(clamp(luma(s_src(vec2f(x / u.w, y)).rgb), 0.0, 1.0)); }
fn main(uv: vec2f, px: vec2f) -> vec4f { let x = px.x * 4.0 + 0.5; return vec4f(y1(x, uv.y), y1(x + 1.0, uv.y), y1(x + 2.0, uv.y), y1(x + 3.0, uv.y)); }
@@ rgb8 | src | k:f32
// 분석용 화면: 표시 색, 알파는 1
fn main(uv: vec2f, px: vec2f) -> vec4f { return vec4f(to_srgb(sat3(s_src(uv).rgb)), 1.0); }
@@ interp | a b m | t:f32 k:f32
// 두 프레임 사이 화면. m = (이동 x·y, 앞 무게, 뒤 무게). 주변 벡터 후보 가운데 두 화면이 가장 잘 맞는 것을 고른다.
fn main(uv: vec2f, px: vec2f) -> vec4f {
  let d = d_m(); let p = uv * d - 0.5; let c0 = s_m(uv); var best = 1e9; var o = vec4f(0.0); let bi = floor(p + 0.5);
  for (var q = 0; q < 10; q++) {
    var v = c0; var g = 0.0; if (q < 9) { let c = bi + vec2f(f32(q % 3) - 1.0, f32(q / 3) - 1.0); v = l_m(clamp(c, vec2f(0.0), d - 1.0)); let z = p - c; g = dot(z, z) * 0.006; }
    let ca = s_a(uv - v.xy * u.t); let cb = s_b(uv + v.xy * (1.0 - u.t)); let e = abs(ca - cb); let both = min(v.z, v.w) / max(max(v.z, v.w), 1e-4); let w = v.w / max(v.z + v.w, 1e-6);
    let cost = (e.r + e.g + e.b) * both + (1.0 - both) * 0.05 + g + length(v.xy - c0.xy) * u.k;
    if (cost < best) { best = cost; o = mix(ca, cb, w); }
  }
  return o;
}
@@ flow_view | f | k:f32
// 움직임 벡터를 색으로 보여 준다.
fn main(uv: vec2f, px: vec2f) -> vec4f { let v = s_f(uv).xy * u.k; let m = clamp(length(v), 0.0, 1.0); return vec4f(from_srgb(hsv2rgb(vec3f(fract(atan2(v.y, v.x) / 6.2831853 + 1.0), m, 1.0))), 1.0); }
