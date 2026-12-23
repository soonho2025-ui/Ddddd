//! 두 녹음의 전체 길이를 맞대어 시작 차이와 시계 밀림을 구한다.
use crate::{fft::{Fft, Rfft}, sl, slm};
/// 5ms 간격 에너지 증가량
fn envelope(x: &[f32], hop: usize) -> Vec<f32> { let mut p = 0f32; let mut d = 0f32; let mut e: Vec<f32> = x.chunks(hop).map(|c| { let mut s = 0f32; for &v in c { let h = v - p; p = v; s += h * h; } let l = (s / c.len() as f32 + 1e-10).ln(); let r = (l - d).max(0.0); d = l; r }).collect(); if let Some(f) = e.first_mut() { *f = 0.0; } let m = e.iter().sum::<f32>() / e.len().max(1) as f32; e.iter_mut().for_each(|v| *v -= m); e }
/// b를 얼마나 뒤로 옮기면 a와 맞는지: 결과 lag는 a[i] ≈ b[i - lag] (표본, 양수면 b가 늦게 놓여야 함)
fn xcorr_best(a: &[f32], b: &[f32], phat: bool, lo: isize, hi: isize) -> (f64, f64, f64) {
    let n = (a.len() + b.len()).next_power_of_two(); let mut f = Fft::new(n); let (mut ar, mut ai, mut br, mut bi) = (vec![0f32; n], vec![0f32; n], vec![0f32; n], vec![0f32; n]); ar[..a.len()].copy_from_slice(a); br[..b.len()].copy_from_slice(b); f.run(&mut ar, &mut ai); f.run(&mut br, &mut bi);
    for k in 0..n { let (r, i) = (ar[k] * br[k] + ai[k] * bi[k], ai[k] * br[k] - ar[k] * bi[k]); let g = if phat { 1.0 / (r * r + i * i).sqrt().max(1e-12) } else { 1.0 }; ar[k] = r * g; ai[k] = -i * g; } f.run(&mut ar, &mut ai);
    let at = |l: isize| ar[l.rem_euclid(n as isize) as usize]; let (mut bl, mut bv) = (0isize, f32::MIN); for l in lo.max(-(b.len() as isize) + 1)..=hi.min(a.len() as isize - 1) { let v = at(l); if v > bv { bv = v; bl = l; } } let mut sec = f32::MIN; let gap = if phat { 48 } else { 20 }; for l in lo.max(-(b.len() as isize) + 1)..=hi.min(a.len() as isize - 1) { if (l - bl).abs() > gap { sec = sec.max(at(l)); } }
    let (p, q, r) = (at(bl - 1) as f64, bv as f64, at(bl + 1) as f64); let den = p - 2.0 * q + r; let fr = if den.abs() > 1e-12 { (0.5 * (p - r) / den).clamp(-0.5, 0.5) } else { 0.0 }; let scale = if phat { 1.0 / n as f64 } else { let (ea, eb): (f64, f64) = (a.iter().map(|v| (*v as f64).powi(2)).sum(), b.iter().map(|v| (*v as f64).powi(2)).sum()); 1.0 / (n as f64 * (ea * eb).sqrt() + 1e-20) * n as f64 }; (bl as f64 + fr, q * scale, if sec > 0.0 { (bv / sec) as f64 } else { 99.0 })
}
/// out: [offset(표본), ratio, 신뢰도 0..1, 잔차 RMS(표본), 사용 구간 수, 첫 구간 위치, 마지막 구간 위치]
/// a의 시각 t에 b의 시각 (t - offset)/ratio 가 대응한다.
#[no_mangle]
pub unsafe extern "C" fn sync_audio(a: *const f32, na: usize, b: *const f32, nb: usize, out: *mut f64) {
    let (a, b, out) = (sl(a, na), sl(b, nb), slm(out, 7)); let hop = 240; let (ea, eb) = (envelope(a, hop), envelope(b, hop)); let (cl, cv, cr) = xcorr_best(&ea, &eb, false, isize::MIN / 4, isize::MAX / 4); let coarse = cl * hop as f64;
    // 겹치는 구간 곳곳에서 정밀 지연을 잰다.
    let w = 65536usize.min(na.min(nb)); let s0 = coarse.max(0.0) as usize; let s1 = ((nb as f64 + coarse).min(na as f64)) as usize; let mut pts: Vec<(f64, f64, f64)> = vec![]; let mut f = Rfft::new(2 * w.next_power_of_two()); let _ = &mut f;
    if s1 > s0 + w / 2 { let span = s1 - s0; let cnt = (span / w).clamp(1, 24); for q in 0..cnt { let o = s0 + if cnt > 1 { (span.saturating_sub(w)) * q / (cnt - 1) } else { 0 }; let e = (o + w).min(na); let bo = (o as f64 - coarse).round() as isize; let pad = 3600isize; let bs = (bo - pad).max(0) as usize; let be = ((bo + (e - o) as isize + pad).max(0) as usize).min(nb); if be <= bs + 4096 { continue; } let aw = &a[o..e]; let en: f32 = aw.iter().map(|v| v * v).sum::<f32>() / aw.len() as f32; if en < 1e-8 { continue; } let base = bs as f64 - bo as f64; let c = (base) as isize; let (l, v, r) = xcorr_best(aw, &b[bs..be], true, c - 2400, c + 2400); let lag = l + o as f64 - bs as f64; pts.push((o as f64 + w as f64 / 2.0, lag, v * r.min(3.0))); } }
    if pts.is_empty() { out.copy_from_slice(&[coarse, 1.0, (cv.max(0.0)).min(0.3), 0.0, 0.0, 0.0, 0.0]); return; }
    // 강건 직선 적합: 신뢰가 높은 점에서 시작해 어긋난 점을 뺀다.
    let mut best = (0usize, 0.0f64, pts[0].1); for i in 0..pts.len() { for j in i..pts.len() { let m = if j > i { (pts[j].1 - pts[i].1) / (pts[j].0 - pts[i].0) } else { 0.0 }; if m.abs() > 0.004 { continue; } let k = pts[i].1 - m * pts[i].0; let n = pts.iter().filter(|p| (p.1 - (k + m * p.0)).abs() < 3.0).count(); if n > best.0 || (n == best.0 && m.abs() < best.1.abs()) { best = (n, m, k); } } }
    let inl: Vec<_> = pts.iter().filter(|p| (p.1 - (best.2 + best.1 * p.0)).abs() < 3.0).collect(); let (mut sw, mut sx, mut sy, mut sxx, mut sxy) = (0.0, 0.0, 0.0, 0.0, 0.0); for p in &inl { let w = p.2.max(1e-3); sw += w; sx += w * p.0; sy += w * p.1; sxx += w * p.0 * p.0; sxy += w * p.0 * p.1; } let d = sw * sxx - sx * sx; let far = inl.len() > 2 && inl[inl.len() - 1].0 - inl[0].0 > 48000.0 * 20.0; let m = if far && d > 1e-6 { (sw * sxy - sx * sy) / d } else { 0.0 }; let k = (sy - m * sx) / sw; let rms = (inl.iter().map(|p| (p.1 - k - m * p.0).powi(2)).sum::<f64>() / inl.len() as f64).sqrt();
    let conf = (inl.len() as f64 / pts.len() as f64) * (cr / 1.6).min(1.0).max(0.3) * (inl.iter().map(|p| p.2).sum::<f64>() / inl.len() as f64 * 8.0).min(1.0); let ratio = 1.0 / (1.0 - m); out.copy_from_slice(&[k * ratio, ratio, conf, rms, inl.len() as f64, inl[0].0, inl[inl.len() - 1].0]);
}
#[cfg(test)]
mod t {
    use super::*; use crate::{Rng, stft::t::{drums, shout}};
    fn go(a: &[f32], b: &[f32]) -> [f64; 7] { let mut o = [0f64; 7]; unsafe { sync_audio(a.as_ptr(), a.len(), b.as_ptr(), b.len(), o.as_mut_ptr()); } o }
    /// [D03-04] 4800표본 늦춘 사본: −100ms, 잔차 1표본 이하
    #[test] fn d03_04() { let n = 48000 * 12; let mut r = Rng(4); let mut e = 0f32; let a: Vec<f32> = (0..n).map(|i| { if i % 9000 == 0 { e = r.f(); } e *= 0.9997; r.n() * 0.2 * e }).collect(); let mut b = vec![0f32; 4800]; b.extend_from_slice(&a[..n - 4800]); let o = go(&a, &b); println!("{o:?}"); assert!((o[0] + 4800.0).abs() <= 1.0 && o[1] == 1.0 && o[2] > 0.5); }
    /// 서로 다른 방의 휴대폰 녹음 + 잡음 + 다른 시작점 + 100ppm 시계 차이
    #[test] fn phones_with_drift() { let n = 48000 * 90; let mut r = Rng(8); let mut at = vec![]; let mut t = 0.7; while t < 88.0 { at.push((t, 0.3 + 0.3 * r.f() as f64)); t += 1.1 + 1.7 * r.f() as f64; } let v = shout(n, &at); let d = drums(n, 118.0); let src: Vec<f32> = (0..n).map(|i| d[i] * 0.5 + v[i]).collect(); let a: Vec<f32> = src.iter().map(|x| x + 0.03 * r.n()).collect(); let true_ratio = 1.0001; let shift = 5.237 * 48000.0; let m = 48000 * 70; let mut b = vec![0f32; m]; unsafe { crate::audio::resample(src.as_ptr(), n, shift, true_ratio, b.as_mut_ptr(), m); } let mut lp = 0f32; for x in b.iter_mut() { lp += 0.5 * (*x - lp); *x = lp * 0.6 + 0.03 * r.n(); } let o = go(&a, &b); println!("{o:?}"); let at = |t: f64| o[0] + t * o[1]; for q in [0.0, 35.0 * 48000.0, 69.0 * 48000.0] { let e = at(q) - (shift + q * true_ratio); assert!(e.abs() < 24.0, "{q} {e}"); } }
}
