//! 해독한 화면의 밝기·색 면을 넓이 평균으로 줄인다. 가벼운 편집용 사본을 만들 때 색을 바꾸지 않고 크기만 줄인다.
use crate::{sl, slm};
struct Span { a: usize, b: usize, wa: f32, wm: f32, wb: f32 }
/// 출력 칸마다 덮는 입력 범위와 양 끝 비중. shift는 입력 칸 단위의 밀림(색 면의 자리 맞춤)
fn spans(n: usize, m: usize, shift: f64) -> Vec<Span> {
    let s = n as f64 / m as f64; (0..m).map(|i| { let x = (i as f64 * s + shift).clamp(0.0, n as f64 - 1.0); let y = ((i + 1) as f64 * s + shift).clamp(x + 0.5f64.min(s), n as f64); let a = (x + 1e-6).floor() as usize; let b = (((y - 1e-6).ceil() as usize).max(1) - 1).clamp(a, n - 1); let w = 1.0 / (y - x); if a == b { Span { a, b, wa: 1.0, wm: 0.0, wb: 0.0 } } else { Span { a, b, wa: ((a as f64 + 1.0 - x) * w) as f32, wm: w as f32, wb: ((y - b as f64) * w) as f32 } } }).collect()
}
/// ch: 섞여 있는 채널 수(NV12의 색 면은 2). bits가 8을 넘으면 16비트 자료로 읽고 흩뿌려 8비트로 낮춘다.
pub fn shrink(src: &[u8], sw: usize, sh: usize, stride: usize, ch: usize, bits: usize, dst: &mut [u8], dw: usize, dh: usize, shift: f64) {
    let n = sw * ch; let mut acc = vec![0f32; n]; let (ys, xs) = (spans(sh, dh, 0.0), spans(sw, dw, shift)); let g = if bits > 8 { 1.0 / (1u32 << (bits - 8)) as f32 } else { 1.0 };
    const BAYER: [f32; 16] = [0.0, 8.0, 2.0, 10.0, 12.0, 4.0, 14.0, 6.0, 3.0, 11.0, 1.0, 9.0, 15.0, 7.0, 13.0, 5.0];
    for (y, s) in ys.iter().enumerate() {
        acc.fill(0.0);
        for j in s.a..=s.b {
            let w = g * if j == s.a { s.wa } else if j == s.b { s.wb } else { s.wm };
            if bits > 8 { let r = &src[j * stride..j * stride + n * 2]; for (o, v) in acc.iter_mut().zip(r.chunks_exact(2)) { *o += u16::from_le_bytes([v[0], v[1]]) as f32 * w; } }
            else { let r = &src[j * stride..j * stride + n]; for (o, v) in acc.iter_mut().zip(r) { *o += *v as f32 * w; } }
        }
        let out = &mut dst[y * dw * ch..(y + 1) * dw * ch];
        for (x, p) in xs.iter().enumerate() { for c in 0..ch {
            let mut t = acc[p.a * ch + c] * p.wa; if p.b > p.a { let mut m = 0.0; for i in p.a + 1..p.b { m += acc[i * ch + c]; } t += m * p.wm + acc[p.b * ch + c] * p.wb; }
            let d = if bits > 8 { (BAYER[(y & 3) * 4 + (x & 3)] + 0.5) / 16.0 } else { 0.5 }; out[x * ch + c] = (t + d).clamp(0.0, 255.0) as u8;
        } }
    }
}
#[no_mangle]
pub unsafe extern "C" fn plane_shrink(src: *const u8, len: usize, sw: usize, sh: usize, stride: usize, ch: usize, bits: usize, dst: *mut u8, dw: usize, dh: usize, shift: f32) { shrink(sl(src, len), sw, sh, stride, ch, bits, slm(dst, dw * dh * ch), dw, dh, shift as f64); }

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn keeps_flat_and_mean() {
        let (w, h, s) = (97, 61, 101); let mut a = vec![0u8; s * h]; for y in 0..h { for x in 0..w { a[y * s + x] = 77; } } let mut o = vec![0u8; 31 * 17]; shrink(&a, w, h, s, 1, 8, &mut o, 31, 17, 0.0); assert!(o.iter().all(|v| *v == 77), "고른 면은 그대로");
        let mut r = crate::Rng(7); for v in a.iter_mut() { *v = (r.f() * 255.0) as u8; } shrink(&a, w, h, s, 1, 8, &mut o, 31, 17, 0.0); let m: f64 = (0..h).flat_map(|y| a[y * s..y * s + w].iter()).map(|v| *v as f64).sum::<f64>() / (w * h) as f64; let q: f64 = o.iter().map(|v| *v as f64).sum::<f64>() / o.len() as f64; assert!((m - q).abs() < 0.6, "평균 {m} {q}");
    }
    #[test] fn exact_thirds_and_pairs() {
        let (w, h) = (12, 6); let a: Vec<u8> = (0..w * h).map(|i| ((i * 37) % 251) as u8).collect(); let mut o = vec![0u8; 4 * 2]; shrink(&a, w, h, w, 1, 8, &mut o, 4, 2, 0.0); for y in 0..2 { for x in 0..4 { let mut s = 0u32; for j in 0..3 { for i in 0..3 { s += a[(y * 3 + j) * w + x * 3 + i] as u32; } } assert!((o[y * 4 + x] as f32 - s as f32 / 9.0).abs() <= 0.51); } }
        let b: Vec<u8> = (0..w * h * 2).map(|i| if i % 2 == 0 { 40 } else { 200 }).collect(); let mut p = vec![0u8; 4 * 2 * 2]; shrink(&b, w, h, w * 2, 2, 8, &mut p, 4, 2, -0.5); assert!(p.chunks(2).all(|v| v == [40, 200]), "두 색을 섞지 않는다");
    }
    #[test] fn ten_bit_keeps_fine_steps() {
        let (w, h) = (64, 64); let v = 501u16; let mut a = vec![0u8; w * h * 2]; for c in a.chunks_exact_mut(2) { c.copy_from_slice(&v.to_le_bytes()); } let mut o = vec![0u8; 32 * 32]; shrink(&a, w, h, w * 2, 1, 10, &mut o, 32, 32, 0.0); let m = o.iter().map(|x| *x as f32).sum::<f32>() / 1024.0; assert!((m - v as f32 / 4.0 ).abs() < 0.05, "흩뿌려 평균을 지킨다 {m}");
    }
}
