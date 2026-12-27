//! 8COUNT 엔진 핵심 연산. 브라우저에서는 C 규약의 내보내기 함수로, 시험에서는 일반 러스트 함수로 쓴다.
#![allow(clippy::missing_safety_doc, clippy::too_many_arguments, clippy::needless_range_loop)]
pub mod audio; pub mod flow; pub mod solve; mod track;
pub mod beat;
pub mod fft;
pub mod fill; pub mod lines;
pub mod gif;
pub mod loud; pub mod matte;
pub mod plane;
pub mod prores;
pub mod stft;
pub mod sync;

use std::alloc::{alloc as sys_alloc, dealloc as sys_dealloc, Layout};
#[no_mangle]
pub extern "C" fn mem_alloc(n: usize) -> *mut u8 { unsafe { sys_alloc(Layout::from_size_align_unchecked(n.max(16), 16)) } }
#[no_mangle]
pub unsafe extern "C" fn mem_free(p: *mut u8, n: usize) { sys_dealloc(p, Layout::from_size_align_unchecked(n.max(16), 16)) }
#[inline] pub unsafe fn sl<'a, T>(p: *const T, n: usize) -> &'a [T] { if n == 0 { &[] } else { std::slice::from_raw_parts(p, n) } }
#[inline] pub unsafe fn slm<'a, T>(p: *mut T, n: usize) -> &'a mut [T] { if n == 0 { &mut [] } else { std::slice::from_raw_parts_mut(p, n) } }

/// 결정적 난수(시험·디더용)
pub struct Rng(pub u64);
impl Rng {
    pub fn u(&mut self) -> u64 { self.0 ^= self.0 << 13; self.0 ^= self.0 >> 7; self.0 ^= self.0 << 17; self.0 }
    pub fn f(&mut self) -> f32 { (self.u() >> 40) as f32 / (1u64 << 24) as f32 }
    pub fn n(&mut self) -> f32 { let a = self.f().max(1e-9); let b = self.f(); (-2.0 * a.ln()).sqrt() * (std::f32::consts::TAU * b).cos() }
}
