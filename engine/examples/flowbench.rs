//! 움직임 벡터의 정확도와 빠르기: 두 장 건너뛴 사이를 만들어 진짜 가운데 장과 견준다.
//! cargo run --release --example flowbench -- <w> <h> <회색조 원시 파일 …>   (파일마다 이어진 장들)
use eight_engine::flow::*;
use std::time::Instant;
fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect(); let (w, h): (usize, usize) = (a[0].parse().unwrap(), a[1].parse().unwrap()); let n = w * h; let (mut tt, mut tn, mut tm) = (0f64, 0, 0f64);
    for p in &a[2..] { let d = std::fs::read(p).unwrap(); let k = d.len() / n; let (mut e, mut eb, mut em, mut ebm, mut nm, mut c) = (0f64, 0f64, 0f64, 0f64, 0usize, 0); let mut t = 0f64; let mut i = 0; while i + 2 < k { let (x, m, y) = (&d[i * n..][..n], &d[(i + 1) * n..][..n], &d[(i + 2) * n..][..n]); let mut f = vec![0f32; n * 4]; let mut o = vec![0f32; n * 4]; let s = Instant::now(); unsafe { flow2(x.as_ptr(), y.as_ptr(), w, h, 1, 4, 5, f.as_mut_ptr()); } t += s.elapsed().as_secs_f64(); let s = Instant::now(); unsafe { flow_mid(x.as_ptr(), y.as_ptr(), f.as_ptr(), w, h, 0.5, o.as_mut_ptr()); tm += s.elapsed().as_secs_f64(); let (ia, ib) = (Img::from_u8(x.as_ptr(), w, h), Img::from_u8(y.as_ptr(), w, h)); for yy in 0..h { for xx in 0..w { let q = yy * w + xx; let v = ia.bil(xx as f32 - 0.5 * o[q * 4], yy as f32 - 0.5 * o[q * 4 + 1]) * o[q * 4 + 2] + ib.bil(xx as f32 + 0.5 * o[q * 4], yy as f32 + 0.5 * o[q * 4 + 1]) * o[q * 4 + 3]; let z = m[q] as f64; let g = (v as f64 - z).powi(2); let b = ((x[q] as f64 + y[q] as f64) * 0.5 - z).powi(2); e += g; eb += b; if (x[q] as i32 - y[q] as i32).abs() > 20 { em += g; ebm += b; nm += 1; } } } } c += 1; i += 3; }
        let z = (c * n) as f64; println!("{} 쌍 {c} · 한 쌍 {:.0}ms · 오차 {:.3} (섞기 {:.3}) · 움직인 곳 {:.3} (섞기 {:.3})", p.rsplit('/').next().unwrap(), t / c as f64 * 1000.0, (e / z).sqrt(), (eb / z).sqrt(), (em / nm as f64).sqrt(), (ebm / nm as f64).sqrt()); tt += t; tn += c; }
    println!("평균 {:.0}ms · 가운데 장 {:.0}ms", tt / tn as f64 * 1000.0, tm / tn as f64 * 1000.0);
}
