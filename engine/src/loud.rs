//! ITU-R BS.1770 음량(통합·순간·단기·범위)과 4배 과표본 트루 피크. 48 kHz 기준.
use crate::{audio::Sinc, sl, slm};
fn biquad(x: &[f32], b: [f64; 3], a: [f64; 2]) -> Vec<f32> { let (mut z1, mut z2) = (0f64, 0f64); x.iter().map(|&v| { let v = v as f64; let y = b[0] * v + z1; z1 = b[1] * v - a[0] * y + z2; z2 = b[2] * v - a[1] * y; y as f32 }).collect() }
fn kweight(x: &[f32]) -> Vec<f32> { let a = biquad(x, [1.53512485958697, -2.69169618940638, 1.19839281085285], [-1.69065929318241, 0.73248077421585]); biquad(&a, [1.0, -2.0, 1.0], [-1.99004745483398, 0.99007225036621]) }
pub fn true_peak(x: &[f32]) -> f32 { let s = Sinc::new(16, 4, 1.0); let mut p = 0f32; for i in 0..x.len() { let v = x[i].abs(); p = p.max(v); if v > 0.02 { for k in 1..4 { p = p.max(s.at(x, i as f64 + k as f64 * 0.25).abs()); if i > 0 { p = p.max(s.at(x, i as f64 - k as f64 * 0.25).abs()); } } } } p }
/// out: [통합 LUFS, LRA, 트루 피크 dBTP, 표본 피크 dBFS, 최대 순간, 최대 단기]. mom에는 100ms 간격 순간 음량을 채운다.
#[no_mangle]
pub unsafe extern "C" fn loudness(x: *const f32, n: usize, ch: usize, out: *mut f64, mom: *mut f32) -> usize {
    let x = sl(x, n * ch); let hop = 4800; let m = n / hop; let mut e = vec![0f64; m]; let (mut tp, mut sp) = (0f32, 0f32);
    for c in 0..ch { let s = &x[c * n..(c + 1) * n]; let k = kweight(s); for i in 0..m { e[i] += k[i * hop..(i + 1) * hop].iter().map(|v| (*v as f64) * (*v as f64)).sum::<f64>() / hop as f64; } tp = tp.max(true_peak(s)); sp = s.iter().fold(sp, |a, v| a.max(v.abs())); }
    let l = |p: f64| if p > 0.0 { -0.691 + 10.0 * p.log10() } else { -120.0 }; let win = |w: usize| -> Vec<f64> { if m < w { return vec![]; } (0..=m - w).map(|i| e[i..i + w].iter().sum::<f64>() / w as f64).collect() };
    let gate = |v: &[f64], rel: f64| -> (f64, Vec<f64>) { let a: Vec<f64> = v.iter().copied().filter(|p| l(*p) > -70.0).collect(); if a.is_empty() { return (-120.0, vec![]); } let g = l(a.iter().sum::<f64>() / a.len() as f64) + rel; let b: Vec<f64> = a.into_iter().filter(|p| l(*p) > g).collect(); if b.is_empty() { return (-120.0, vec![]); } (l(b.iter().sum::<f64>() / b.len() as f64), b) };
    let w4 = win(4); let w30 = win(30); let (i, _) = gate(&w4, -10.0); let (_, mut s) = gate(&w30, -20.0); s.sort_by(|a, b| a.total_cmp(b)); let lra = if s.len() > 1 { l(s[((s.len() - 1) as f64 * 0.95).round() as usize]) - l(s[((s.len() - 1) as f64 * 0.10).round() as usize]) } else { 0.0 };
    let db = |v: f32| if v > 0.0 { 20.0 * (v as f64).log10() } else { -120.0 }; let mx = |v: &[f64]| v.iter().copied().map(l).fold(-120.0, f64::max); slm(out, 6).copy_from_slice(&[i, lra, db(tp), db(sp), mx(&w4), mx(&w30)]); if !mom.is_null() { let o = slm(mom, m); for (j, v) in w4.iter().enumerate() { o[j] = l(*v) as f32; } } w4.len()
}
#[cfg(test)]
mod t {
    use super::*; use std::f64::consts::PI;
    fn meter(x: &[f32], ch: usize) -> [f64; 6] { let mut o = [0f64; 6]; unsafe { loudness(x.as_ptr(), x.len() / ch, ch, o.as_mut_ptr(), std::ptr::null_mut()); } o }
    #[test] fn ebu_reference() { let n = 48000 * 20; let a = 10f64.powf(-23.0 / 20.0); let s: Vec<f32> = (0..n).map(|i| (a * (2.0 * PI * 1000.0 * i as f64 / 48000.0).sin()) as f32).collect(); let x = [s.clone(), s].concat(); let m = meter(&x, 2); assert!((m[0] + 23.0).abs() < 0.1, "{:?}", m); }
    #[test] fn intersample() { let x: Vec<f32> = (0..48000).map(|i| (PI / 4.0 + PI / 2.0 * i as f64).sin() as f32 * 0.7071).collect(); let m = meter(&x, 1); assert!((m[3] + 6.02).abs() < 0.05 && (m[2] + 3.01).abs() < 0.12, "{:?}", m); }
}
