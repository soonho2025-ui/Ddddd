//! 벡터, 사원수, 행렬
use std::ops::*;
#[derive(Clone, Copy, Debug, Default, PartialEq)] pub struct V3 { pub x: f32, pub y: f32, pub z: f32 }
pub const fn v3(x: f32, y: f32, z: f32) -> V3 { V3 { x, y, z } }
impl Add for V3 { type Output = V3; fn add(self, o: V3) -> V3 { v3(self.x + o.x, self.y + o.y, self.z + o.z) } }
impl Sub for V3 { type Output = V3; fn sub(self, o: V3) -> V3 { v3(self.x - o.x, self.y - o.y, self.z - o.z) } }
impl Mul<f32> for V3 { type Output = V3; fn mul(self, k: f32) -> V3 { v3(self.x * k, self.y * k, self.z * k) } }
impl Mul<V3> for V3 { type Output = V3; fn mul(self, o: V3) -> V3 { v3(self.x * o.x, self.y * o.y, self.z * o.z) } }
impl Neg for V3 { type Output = V3; fn neg(self) -> V3 { self * -1.0 } }
impl AddAssign for V3 { fn add_assign(&mut self, o: V3) { *self = *self + o; } }
impl V3 { pub fn dot(self, o: V3) -> f32 { self.x * o.x + self.y * o.y + self.z * o.z } pub fn cross(self, o: V3) -> V3 { v3(self.y * o.z - self.z * o.y, self.z * o.x - self.x * o.z, self.x * o.y - self.y * o.x) } pub fn len(self) -> f32 { self.dot(self).sqrt() } pub fn norm(self) -> V3 { let l = self.len(); if l > 1e-12 { self * (1.0 / l) } else { v3(0.0, 1.0, 0.0) } } pub fn lerp(self, o: V3, k: f32) -> V3 { self + (o - self) * k } }
#[derive(Clone, Copy, Debug)] pub struct Q { pub w: f32, pub x: f32, pub y: f32, pub z: f32 }
impl Q {
    pub const I: Q = Q { w: 1.0, x: 0.0, y: 0.0, z: 0.0 };
    pub fn axis(a: V3, r: f32) -> Q { let (s, c) = (r * 0.5).sin_cos(); let a = a.norm(); Q { w: c, x: a.x * s, y: a.y * s, z: a.z * s } }
    /// a 방향을 b 방향으로 돌리는 가장 작은 회전
    pub fn between(a: V3, b: V3) -> Q { let (a, b) = (a.norm(), b.norm()); let d = a.dot(b); if d < -0.9999 { return Q::axis(if a.x.abs() < 0.8 { a.cross(v3(1.0, 0.0, 0.0)) } else { a.cross(v3(0.0, 1.0, 0.0)) }, std::f32::consts::PI); } let c = a.cross(b); Q { w: 1.0 + d, x: c.x, y: c.y, z: c.z }.unit() }
    pub fn unit(self) -> Q { let l = (self.w * self.w + self.x * self.x + self.y * self.y + self.z * self.z).sqrt(); Q { w: self.w / l, x: self.x / l, y: self.y / l, z: self.z / l } }
    pub fn conj(self) -> Q { Q { w: self.w, x: -self.x, y: -self.y, z: -self.z } }
    pub fn rot(self, v: V3) -> V3 { let u = v3(self.x, self.y, self.z); let t = u.cross(v) * 2.0; v + t * self.w + u.cross(t) }
    pub fn slerp(self, o: Q, k: f32) -> Q { let mut d = self.w * o.w + self.x * o.x + self.y * o.y + self.z * o.z; let mut o = o; if d < 0.0 { d = -d; o = Q { w: -o.w, x: -o.x, y: -o.y, z: -o.z }; } let (a, b) = if d > 0.9995 { (1.0 - k, k) } else { let t = d.acos(); let s = t.sin(); (((1.0 - k) * t).sin() / s, (k * t).sin() / s) }; Q { w: self.w * a + o.w * b, x: self.x * a + o.x * b, y: self.y * a + o.y * b, z: self.z * a + o.z * b }.unit() }
    pub fn mat(self) -> [V3; 3] { [self.rot(v3(1.0, 0.0, 0.0)), self.rot(v3(0.0, 1.0, 0.0)), self.rot(v3(0.0, 0.0, 1.0))] }
}
impl Mul for Q { type Output = Q; fn mul(self, o: Q) -> Q { Q { w: self.w * o.w - self.x * o.x - self.y * o.y - self.z * o.z, x: self.w * o.x + self.x * o.w + self.y * o.z - self.z * o.y, y: self.w * o.y - self.x * o.z + self.y * o.w + self.z * o.x, z: self.w * o.z + self.x * o.y - self.y * o.x + self.z * o.w } } }
pub fn smooth(k: f32) -> f32 { let k = k.clamp(0.0, 1.0); k * k * (3.0 - 2.0 * k) }
pub fn hash(mut x: u32) -> f32 { x ^= x >> 16; x = x.wrapping_mul(0x7feb352d); x ^= x >> 15; x = x.wrapping_mul(0x846ca68b); x ^= x >> 16; (x & 0xffffff) as f32 / 16777216.0 }
/// 부드러운 값 잡음
pub fn noise(x: f32, y: f32, s: u32) -> f32 { let (i, j) = (x.floor(), y.floor()); let (u, v) = (smooth(x - i), smooth(y - j)); let h = |a: f32, b: f32| hash((a as i32 as u32).wrapping_mul(73856093) ^ (b as i32 as u32).wrapping_mul(19349663) ^ s.wrapping_mul(83492791)); (h(i, j) * (1.0 - u) + h(i + 1.0, j) * u) * (1.0 - v) + (h(i, j + 1.0) * (1.0 - u) + h(i + 1.0, j + 1.0) * u) * v }
