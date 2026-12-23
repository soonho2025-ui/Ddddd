//! 분리 복소수 배열의 스톡햄 기수-4 FFT와 실수 FFT.
use std::f64::consts::TAU;
pub struct Fft { pub n: usize, c: Vec<f32>, s: Vec<f32>, br: Vec<f32>, bi: Vec<f32> }
impl Fft {
    pub fn new(n: usize) -> Self {
        assert!(n.is_power_of_two()); let c = (0..n).map(|i| (TAU * i as f64 / n as f64).cos() as f32).collect(); let s = (0..n).map(|i| (-TAU * i as f64 / n as f64).sin() as f32).collect();
        Fft { n, c, s, br: vec![0.0; n], bi: vec![0.0; n] }
    }
    /// 정방향 변환(제자리)
    pub fn run(&mut self, re: &mut [f32], im: &mut [f32]) {
        let nn = self.n; if nn == 1 { return; } let (mut n, mut s, mut flip) = (nn, 1usize, false);
        while n > 1 {
            let (xr, xi, yr, yi): (&[f32], &[f32], &mut [f32], &mut [f32]) = if !flip { (&re[..nn], &im[..nn], &mut self.br[..nn], &mut self.bi[..nn]) } else { (&self.br[..nn], &self.bi[..nn], &mut re[..nn], &mut im[..nn]) };
            if n >= 4 {
                let m = n / 4;
                for p in 0..m {
                    let (w1r, w1i, w2r, w2i, w3r, w3i) = (self.c[p * s], self.s[p * s], self.c[2 * p * s], self.s[2 * p * s], self.c[3 * p * s], self.s[3 * p * s]);
                    let (ar, br, cr, dr) = (&xr[s * p..][..s], &xr[s * (p + m)..][..s], &xr[s * (p + 2 * m)..][..s], &xr[s * (p + 3 * m)..][..s]);
                    let (ai, bi, ci, di) = (&xi[s * p..][..s], &xi[s * (p + m)..][..s], &xi[s * (p + 2 * m)..][..s], &xi[s * (p + 3 * m)..][..s]);
                    let (y0r, t) = yr[4 * p * s..][..4 * s].split_at_mut(s); let (y1r, t) = t.split_at_mut(s); let (y2r, y3r) = t.split_at_mut(s);
                    let (y0i, t) = yi[4 * p * s..][..4 * s].split_at_mut(s); let (y1i, t) = t.split_at_mut(s); let (y2i, y3i) = t.split_at_mut(s);
                    for q in 0..s {
                        let (pr, pi, mr, mi) = (ar[q] + cr[q], ai[q] + ci[q], ar[q] - cr[q], ai[q] - ci[q]);
                        let (qr, qi, jr, ji) = (br[q] + dr[q], bi[q] + di[q], -(bi[q] - di[q]), br[q] - dr[q]);
                        y0r[q] = pr + qr; y0i[q] = pi + qi;
                        let (a, b) = (mr - jr, mi - ji); y1r[q] = a * w1r - b * w1i; y1i[q] = a * w1i + b * w1r;
                        let (a, b) = (pr - qr, pi - qi); y2r[q] = a * w2r - b * w2i; y2i[q] = a * w2i + b * w2r;
                        let (a, b) = (mr + jr, mi + ji); y3r[q] = a * w3r - b * w3i; y3i[q] = a * w3i + b * w3r;
                    }
                }
                n /= 4; s *= 4;
            } else { let h = nn / 2; for q in 0..h { yr[q] = xr[q] + xr[q + h]; yi[q] = xi[q] + xi[q + h]; yr[q + h] = xr[q] - xr[q + h]; yi[q + h] = xi[q] - xi[q + h]; } n = 1; s *= 2; }
            flip = !flip;
        }
        if flip { re[..nn].copy_from_slice(&self.br); im[..nn].copy_from_slice(&self.bi); }
    }
}
/// 길이 n 실수 신호 ↔ n/2+1 복소 스펙트럼
pub struct Rfft { pub n: usize, f: Fft, c: Vec<f32>, s: Vec<f32>, zr: Vec<f32>, zi: Vec<f32> }
impl Rfft {
    pub fn new(n: usize) -> Self { let h = n / 2; Rfft { n, f: Fft::new(h), c: (0..=h).map(|k| (TAU * k as f64 / n as f64).cos() as f32).collect(), s: (0..=h).map(|k| (TAU * k as f64 / n as f64).sin() as f32).collect(), zr: vec![0.0; h], zi: vec![0.0; h] } }
    pub fn fwd(&mut self, x: &[f32], re: &mut [f32], im: &mut [f32]) {
        let h = self.n / 2; for i in 0..h { self.zr[i] = x[2 * i]; self.zi[i] = x[2 * i + 1]; } self.f.run(&mut self.zr, &mut self.zi);
        for k in 0..=h { let (a, b) = (k % h, (h - k) % h); let (ar, ai, br, bi) = (self.zr[a], self.zi[a], self.zr[b], -self.zi[b]); let (er, ei, or, oi) = (0.5 * (ar + br), 0.5 * (ai + bi), 0.5 * (ai - bi), -0.5 * (ar - br)); let (c, s) = (self.c[k], -self.s[k]); re[k] = er + or * c - oi * s; im[k] = ei + or * s + oi * c; }
    }
    /// fwd의 역(배율 포함)
    pub fn inv(&mut self, re: &[f32], im: &[f32], x: &mut [f32]) {
        let h = self.n / 2; let g = 1.0 / h as f32;
        for k in 0..h { let (ar, ai, br, bi) = (re[k], im[k], re[h - k], -im[h - k]); let (er, ei, dr, di) = (0.5 * (ar + br), 0.5 * (ai + bi), 0.5 * (ar - br), 0.5 * (ai - bi)); let (c, s) = (self.c[k], self.s[k]); let (or, oi) = (dr * c - di * s, dr * s + di * c); self.zr[k] = er - oi; self.zi[k] = -(ei + or); }
        self.f.run(&mut self.zr, &mut self.zi); for i in 0..h { x[2 * i] = self.zr[i] * g; x[2 * i + 1] = -self.zi[i] * g; }
    }
}
#[cfg(test)]
mod t {
    use super::*;
    #[test] fn matches_dft() { for n in [2usize, 4, 8, 32, 128, 512] { let mut r = crate::Rng(7 + n as u64); let x: Vec<f32> = (0..n).map(|_| r.n()).collect(); let y: Vec<f32> = (0..n).map(|_| r.n()).collect(); let (mut a, mut b) = (x.clone(), y.clone()); Fft::new(n).run(&mut a, &mut b); for k in 0..n { let (mut u, mut v) = (0f64, 0f64); for i in 0..n { let t = -TAU * (i * k % n) as f64 / n as f64; u += x[i] as f64 * t.cos() - y[i] as f64 * t.sin(); v += x[i] as f64 * t.sin() + y[i] as f64 * t.cos(); } assert!((u - a[k] as f64).abs() < 1e-3 && (v - b[k] as f64).abs() < 1e-3, "{n} {k}"); } } }
    #[test] fn real_roundtrip() { let n = 1024; let mut r = crate::Rng(3); let x: Vec<f32> = (0..n).map(|_| r.n()).collect(); let mut f = Rfft::new(n); let (mut a, mut b) = (vec![0.0; n / 2 + 1], vec![0.0; n / 2 + 1]); f.fwd(&x, &mut a, &mut b); let s: f64 = (0..n).map(|i| x[i] as f64 * (-TAU * (i * 5) as f64 / n as f64).cos()).sum(); assert!((s - a[5] as f64).abs() < 1e-2); let mut y = vec![0.0; n]; f.inv(&a, &b, &mut y); for i in 0..n { assert!((x[i] - y[i]).abs() < 1e-4); } }
}
