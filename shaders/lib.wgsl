const PI: f32 = 3.14159265358979;
const TAU: f32 = 6.28318530717959;
fn luma(c: vec3f) -> f32 { return dot(c, vec3f(0.2126, 0.7152, 0.0722)); }
fn sat(x: f32) -> f32 { return clamp(x, 0.0, 1.0); }
fn sat3(x: vec3f) -> vec3f { return clamp(x, vec3f(0.0), vec3f(1.0)); }
fn unpre(c: vec4f) -> vec3f { return select(vec3f(0.0), c.rgb / max(c.a, 1e-6), c.a > 1e-6); }
fn pre(c: vec3f, a: f32) -> vec4f { return vec4f(c * a, a); }
fn to_srgb1(x: f32) -> f32 { let a = abs(x); return sign(x) * select(1.055 * pow(max(a, 1e-9), 1.0 / 2.4) - 0.055, a * 12.92, a <= 0.0031308); }
fn from_srgb1(x: f32) -> f32 { let a = abs(x); return sign(x) * select(pow((a + 0.055) / 1.055, 2.4), a / 12.92, a <= 0.04045); }
fn to_srgb(c: vec3f) -> vec3f { return vec3f(to_srgb1(c.r), to_srgb1(c.g), to_srgb1(c.b)); }
fn from_srgb(c: vec3f) -> vec3f { return vec3f(from_srgb1(c.r), from_srgb1(c.g), from_srgb1(c.b)); }
fn pq_oetf1(x: f32) -> f32 { let y = pow(max(x, 0.0), 0.1593017578125); return pow((0.8359375 + 18.8515625 * y) / (1.0 + 18.6875 * y), 78.84375); }
fn pq_eotf1(x: f32) -> f32 { let p = pow(max(x, 0.0), 1.0 / 78.84375); return pow(max(p - 0.8359375, 0.0) / (18.8515625 - 18.6875 * p), 1.0 / 0.1593017578125); }
fn hlg_oetf1(x: f32) -> f32 { let e = max(x, 0.0); return select(0.17883277 * log(12.0 * max(e, 0.08) - 0.28466892) + 0.55991073, sqrt(3.0 * e), e <= 1.0 / 12.0); }
fn hlg_inv1(x: f32) -> f32 { let v = max(x, 0.0); return select((exp((v - 0.55991073) / 0.17883277) + 0.28466892) / 12.0, v * v / 3.0, v <= 0.5); }
fn bt709_oetf1(x: f32) -> f32 { let a = abs(x); return sign(x) * select(1.099296826809443 * pow(max(a, 1e-9), 0.45) - 0.099296826809443, 4.5 * a, a < 0.018053968510807); }
fn bt709_inv1(x: f32) -> f32 { let a = abs(x); return sign(x) * select(pow((a + 0.099296826809443) / 1.099296826809443, 1.0 / 0.45), a / 4.5, a < 0.081242858298635); }
// 전달함수 번호: 0 선형, 1 sRGB, 2 BT.709 카메라, 3 감마 2.2, 4 감마 2.4, 5 PQ(기준 흰색 203nit=1), 6 HLG(1000nit, 203nit=1), 7 ACEScct
fn dec1(x: f32, k: i32) -> f32 {
  if (k == 1) { return from_srgb1(x); } if (k == 2) { return bt709_inv1(x); }
  if (k == 3) { return sign(x) * pow(abs(x), 2.2); } if (k == 4) { return sign(x) * pow(abs(x), 2.4); }
  if (k == 5) { return pq_eotf1(x) * 10000.0 / 203.0; }
  if (k == 7) { return select(exp2(x * 17.52 - 9.72), (x - 0.0729055341958355) / 10.5402377416545, x <= 0.155251141552511); }
  return x;
}
fn enc1(x: f32, k: i32) -> f32 {
  if (k == 1) { return to_srgb1(x); } if (k == 2) { return bt709_oetf1(x); }
  if (k == 3) { return sign(x) * pow(abs(x), 1.0 / 2.2); } if (k == 4) { return sign(x) * pow(abs(x), 1.0 / 2.4); }
  if (k == 5) { return pq_oetf1(x * 203.0 / 10000.0); }
  if (k == 7) { return select((log2(max(x, 1e-9)) + 9.72) / 17.52, 10.5402377416545 * x + 0.0729055341958355, x <= 0.0078125); }
  return x;
}
// HLG는 휘도에 시스템 감마(1000nit에서 1.2)가 걸리므로 세 채널을 함께 다룬다. 원색은 BT.2020 휘도 계수.
fn decode_trc(c: vec3f, k: i32) -> vec3f {
  if (k == 6) { let s = vec3f(hlg_inv1(c.r), hlg_inv1(c.g), hlg_inv1(c.b)); let y = dot(s, vec3f(0.2627, 0.678, 0.0593)); return s * pow(max(y, 1e-6), 0.2) * (1000.0 / 203.0); }
  return vec3f(dec1(c.r, k), dec1(c.g, k), dec1(c.b, k));
}
fn encode_trc(c: vec3f, k: i32) -> vec3f {
  if (k == 6) { let d = max(c, vec3f(0.0)) * (203.0 / 1000.0); let y = dot(d, vec3f(0.2627, 0.678, 0.0593)); let s = d * pow(max(y, 1e-6), -0.2 / 1.2); return vec3f(hlg_oetf1(s.r), hlg_oetf1(s.g), hlg_oetf1(s.b)); }
  return vec3f(enc1(c.r, k), enc1(c.g, k), enc1(c.b, k));
}
fn hash1(p: vec2f) -> f32 { var q = fract(vec3f(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
fn hash3(p: vec3f) -> f32 { var q = fract(p * 0.1031); q += dot(q, q.zyx + 31.32); return fract((q.x + q.y) * q.z); }
fn hash2(p: vec2f) -> vec2f { var q = fract(vec3f(p.xyx) * vec3f(0.1031, 0.1030, 0.0973)); q += dot(q, q.yzx + 33.33); return fract((q.xx + q.yz) * q.zy); }
fn vnoise(p: vec2f) -> f32 { let i = floor(p); let f = fract(p); let w = f * f * (3.0 - 2.0 * f); return mix(mix(hash1(i), hash1(i + vec2f(1.0, 0.0)), w.x), mix(hash1(i + vec2f(0.0, 1.0)), hash1(i + vec2f(1.0, 1.0)), w.x), w.y); }
fn vnoise3(p: vec3f) -> f32 { let i = floor(p); let f = fract(p); let w = f * f * (3.0 - 2.0 * f);
  let a = mix(mix(hash3(i), hash3(i + vec3f(1.0, 0.0, 0.0)), w.x), mix(hash3(i + vec3f(0.0, 1.0, 0.0)), hash3(i + vec3f(1.0, 1.0, 0.0)), w.x), w.y);
  let b = mix(mix(hash3(i + vec3f(0.0, 0.0, 1.0)), hash3(i + vec3f(1.0, 0.0, 1.0)), w.x), mix(hash3(i + vec3f(0.0, 1.0, 1.0)), hash3(i + vec3f(1.0, 1.0, 1.0)), w.x), w.y); return mix(a, b, w.z); }
fn fbm(p0: vec2f) -> f32 { var p = p0; var a = 0.5; var s = 0.0; for (var i = 0; i < 5; i++) { s += a * vnoise(p); p = p * 2.03 + vec2f(17.1, 9.2); a *= 0.5; } return s / 0.96875; }
fn rgb2hsv(c: vec3f) -> vec3f { let mx = max(c.r, max(c.g, c.b)); let mn = min(c.r, min(c.g, c.b)); let d = mx - mn; var h = 0.0;
  if (d > 1e-7) { if (mx == c.r) { h = (c.g - c.b) / d; } else if (mx == c.g) { h = 2.0 + (c.b - c.r) / d; } else { h = 4.0 + (c.r - c.g) / d; } h = fract(h / 6.0 + 1.0); } return vec3f(h, select(0.0, d / mx, mx > 1e-7), mx); }
fn hsv2rgb(c: vec3f) -> vec3f { let k = abs(fract(c.xxx + vec3f(1.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0); return c.z * mix(vec3f(1.0), sat3(k - 1.0), c.y); }
fn rot2(v: vec2f, a: f32) -> vec2f { let c = cos(a); let s = sin(a); return vec2f(c * v.x - s * v.y, s * v.x + c * v.y); }
fn sstep(a: f32, b: f32, x: f32) -> f32 { if (b <= a) { return select(0.0, 1.0, x >= b); } let t = clamp((x - a) / (b - a), 0.0, 1.0); return t; }
fn inside(p: vec2f) -> f32 { return select(0.0, 1.0, p.x >= 0.0 && p.y >= 0.0 && p.x <= 1.0 && p.y <= 1.0); }
fn mirror(p: vec2f) -> vec2f { return 1.0 - abs(1.0 - (p - 2.0 * floor(p * 0.5))); }
fn med3(a: vec3f, b: vec3f, c: vec3f) -> vec3f { return max(min(a, b), min(max(a, b), c)); }
fn to_oklab(c: vec3f) -> vec3f { let l = 0.4122214708 * c.r + 0.5363325363 * c.g + 0.0514459929 * c.b; let m = 0.2119034982 * c.r + 0.6806995451 * c.g + 0.1073969566 * c.b; let s = 0.0883024619 * c.r + 0.2817188376 * c.g + 0.6299787005 * c.b;
  let q = sign(vec3f(l, m, s)) * pow(abs(vec3f(l, m, s)), vec3f(1.0 / 3.0)); return vec3f(0.2104542553 * q.x + 0.793617785 * q.y - 0.0040720468 * q.z, 1.9779984951 * q.x - 2.428592205 * q.y + 0.4505937099 * q.z, 0.0259040371 * q.x + 0.7827717662 * q.y - 0.808675766 * q.z); }
fn from_oklab(c: vec3f) -> vec3f { let a = c.x + 0.3963377774 * c.y + 0.2158037573 * c.z; let b = c.x - 0.1055613458 * c.y - 0.0638541728 * c.z; let d = c.x - 0.0894841775 * c.y - 1.291485548 * c.z; let l = a * a * a; let m = b * b * b; let s = d * d * d;
  return vec3f(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s); }
