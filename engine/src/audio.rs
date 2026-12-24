//! 표본 변환, 시간 늘이기, 합성곱, 파형 요약.
use crate::{fft::Rfft, sl, slm};
use std::f64::consts::PI;

fn bessel(x: f64) -> f64 { let (mut s, mut t, mut k) = (1.0, 1.0, 1.0); while t > 1e-12 * s { t *= (x / 2.0 / k) * (x / 2.0 / k); s += t; k += 1.0; } s }
/// 카이저 창 sinc 표. 위상 phases개, 한쪽 half개의 계수.
pub struct Sinc { pub half: usize, pub phases: usize, tab: Vec<f32> }
impl Sinc {
    pub fn new(half: usize, phases: usize, cut: f64) -> Self {
        let b = 9.0; let i0 = bessel(b); let w = 2 * half; let mut tab = vec![0f32; (phases + 1) * w];
        for p in 0..=phases { let f = p as f64 / phases as f64; let mut s = 0.0; let r = &mut tab[p * w..(p + 1) * w]; for k in 0..w { let x = k as f64 - (half as f64 - 1.0) - f; let u = x / half as f64; let g = if u.abs() < 1.0 { bessel(b * (1.0 - u * u).sqrt()) / i0 } else { 0.0 }; let a = PI * x * cut; let v = cut * if a.abs() < 1e-9 { 1.0 } else { a.sin() / a } * g; r[k] = v as f32; s += v; } for v in r.iter_mut() { *v /= s as f32; } }
        Sinc { half, phases, tab }
    }
    #[inline] pub fn at(&self, x: &[f32], pos: f64) -> f32 {
        let i = pos.floor(); let f = (pos - i) * self.phases as f64; let p = f as usize; let m = (f - p as f64) as f32; let w = 2 * self.half; let s = i as isize - (self.half as isize - 1); let (a, b) = (&self.tab[p * w..(p + 1) * w], &self.tab[(p + 1).min(self.phases) * w..][..w]);
        let mut o = 0f32; if s >= 0 && s as usize + w <= x.len() { let y = &x[s as usize..][..w]; for k in 0..w { o += y[k] * (a[k] + (b[k] - a[k]) * m); } } else { for k in 0..w { let j = s + k as isize; if j >= 0 && (j as usize) < x.len() { o += x[j as usize] * (a[k] + (b[k] - a[k]) * m); } } } o
    }
}
thread_local! { static TABS: std::cell::RefCell<Vec<(u32, std::rc::Rc<Sinc>)>> = const { std::cell::RefCell::new(vec![]) }; }
/// 속도에 맞는 계수표. 한 번 만든 표는 다시 쓴다.
fn table(step: f64) -> std::rc::Rc<Sinc> { let c = if step.abs() > 1.0 { 0.97 / step.abs() } else { 0.97 }; let q = ((c * 256.0) as u32).max(6); TABS.with(|t| { let mut t = t.borrow_mut(); if let Some(e) = t.iter().find(|e| e.0 == q) { return e.1.clone(); } let s = std::rc::Rc::new(Sinc::new(32, 512, q as f64 / 256.0)); if t.len() > 40 { t.remove(0); } t.push((q, s.clone())); s }) }
/// 입력 위치 start+i*step에서 읽어 n개를 만든다(변속·표본율 변환 공용).
#[no_mangle]
pub unsafe extern "C" fn resample(x: *const f32, nx: usize, start: f64, step: f64, y: *mut f32, ny: usize) {
    let s = table(step); let (x, y) = (sl(x, nx), slm(y, ny)); for i in 0..ny { y[i] = s.at(x, start + i as f64 * step); }
}
/// 매듭(sub 표본마다)으로 준 입력 위치를 따라 읽는다. 속도가 계속 바뀌는 구간과 역재생에 쓴다.
#[no_mangle]
pub unsafe extern "C" fn vari(x: *const f32, nx: usize, ch: usize, pos: *const f64, sub: usize, y: *mut f32, ny: usize) {
    let np = ny.div_ceil(sub) + 1; let (x, pos, y) = (sl(x, nx * ch), sl(pos, np), slm(y, ny * ch)); for k in 0..np - 1 { let st = (pos[k + 1] - pos[k]) / sub as f64; let s = table(st); for c in 0..ch { let v = &x[c * nx..(c + 1) * nx]; for i in k * sub..((k + 1) * sub).min(ny) { y[c * ny + i] = s.at(v, pos[k] + (i - k * sub) as f64 * st); } } }
}
/// 구간별 최소·최대·실효값 파형 요약(화면 표시용)
#[no_mangle]
pub unsafe extern "C" fn peaks(x: *const f32, n: usize, hop: usize, out: *mut f32) -> usize {
    let x = sl(x, n); let m = n.div_ceil(hop); let o = slm(out, m * 3); for i in 0..m { let c = &x[i * hop..((i + 1) * hop).min(n)]; /* 여덟 줄로 나눠 한꺼번에 센다 */ let (mut la, mut lb, mut ls) = ([f32::MAX; 8], [f32::MIN; 8], [0f32; 8]); let q = c.chunks_exact(8); let rest = q.remainder(); for z in q { for k in 0..8 { let v = z[k]; la[k] = if v < la[k] { v } else { la[k] }; lb[k] = if v > lb[k] { v } else { lb[k] }; ls[k] += v * v; } } let (mut a, mut b, mut s) = (f32::MAX, f32::MIN, 0f32); for k in 0..8 { a = a.min(la[k]); b = b.max(lb[k]); s += ls[k]; } for &v in rest { a = a.min(v); b = b.max(v); s += v * v; } o[i * 3] = a; o[i * 3 + 1] = b; o[i * 3 + 2] = (s / c.len() as f32).sqrt(); } m
}
/// 음높이를 지키는 시간 늘이기. pos[i]는 i번째 합성 홉(hop 표본)의 입력 위치(표본)이며 어떤 속도 곡선도 표현한다.
/// 위상 고정 보코더에 타격 구간 위상 초기화를 더했다.
#[no_mangle]
pub unsafe extern "C" fn stretch(x: *const f32, n: usize, ch: usize, pos: *const f64, hops: usize, hop: usize, y: *mut f32, ny: usize) {
    let x = sl(x, n * ch); let pos = sl(pos, hops); let y = slm(y, ny * ch); let w = hop * 4; let h = w / 2; let mut f = Rfft::new(w);
    let win: Vec<f32> = (0..w).map(|i| (0.5 - 0.5 * (2.0 * PI * i as f64 / w as f64).cos()) as f32).collect();
    let k = h + 1; let (mut re, mut im, mut pr, mut pi) = (vec![vec![0f32; k]; ch], vec![vec![0f32; k]; ch], vec![vec![0f32; k]; ch], vec![vec![0f32; k]; ch]); let mut phase = vec![vec![0f64; k]; ch]; let (mut buf, mut out) = (vec![0f32; w], vec![0f32; w]); let mut mag = vec![0f32; k]; let mut norm = vec![0f32; ny + w]; let mut acc = vec![0f32; (ny + w) * ch]; let mut e0 = 0f32; let omega = 2.0 * PI * hop as f64 / w as f64;
    let mut frame = |c: usize, p: f64, r: &mut Vec<f32>, i: &mut Vec<f32>, buf: &mut Vec<f32>| { let b = p.floor() as isize - h as isize; let fr = (p - p.floor()) as f32; for q in 0..w { let g = |j: isize| if j >= 0 && (j as usize) < n { x[c * n + j as usize] } else { 0.0 }; let j = b + q as isize; buf[q] = (g(j) + (g(j + 1) - g(j)) * fr) * win[q]; } f.fwd(buf, r, i); };
    let mut last_v = 1.0f64;
    for t in 0..hops {
        let p = pos[t]; let v = if t + 1 < hops { (pos[t + 1] - p) / hop as f64 } else { last_v }; last_v = v; let mut e = 0f32;
        for c in 0..ch { let (mut a, mut b) = (std::mem::take(&mut re[c]), std::mem::take(&mut im[c])); frame(c, p, &mut a, &mut b, &mut buf); for q in k / 8..k { e += (a[q] * a[q] + b[q] * b[q]).sqrt(); } let (mut u, mut z) = (std::mem::take(&mut pr[c]), std::mem::take(&mut pi[c])); frame(c, p - hop as f64, &mut u, &mut z, &mut buf); re[c] = a; im[c] = b; pr[c] = u; pi[c] = z; }
        let mut ep = 0f32; for c in 0..ch { for q in k / 8..k { ep += (pr[c][q] * pr[c][q] + pi[c][q] * pi[c][q]).sqrt(); } }
        let hit = t == 0 || (e > 1.8 * ep + 1e-3 && e > 1.3 * e0) || (v - 1.0).abs() < 1e-9 && t > 0 && (pos[t] - pos[t - 1] - hop as f64).abs() > 1e-6; e0 = e; let natural = (v - 1.0).abs() < 1e-9;
        for q in 0..k { mag[q] = (0..ch).map(|c| re[c][q] * re[c][q] + im[c][q] * im[c][q]).sum::<f32>(); }
        for c in 0..ch {
            if hit || (natural && t > 0 && (pos[t] - pos[t - 1] - hop as f64).abs() < 1e-6 && false) { for q in 0..k { phase[c][q] = (im[c][q] as f64).atan2(re[c][q] as f64); } }
            else {
                // 봉우리의 순간 주파수로 위상을 밀고 주변 칸은 봉우리와의 위상차를 유지한다.
                let mut peaks: Vec<usize> = vec![]; for q in 0..k { let m = mag[q]; let l = q.saturating_sub(2); let r = (q + 2).min(k - 1); if (l..=r).all(|j| mag[j] <= m) && m > 0.0 { peaks.push(q); } } if peaks.is_empty() { peaks.push(0); }
                let old = phase[c].clone(); let mut lo = 0; for (j, &pk) in peaks.iter().enumerate() { let hi = if j + 1 < peaks.len() { let nx = peaks[j + 1]; let mut mi = pk; for q in pk..=nx { if mag[q] < mag[mi] { mi = q; } } mi } else { k - 1 }; let a1 = (im[c][pk] as f64).atan2(re[c][pk] as f64); let a0 = (pi[c][pk] as f64).atan2(pr[c][pk] as f64); let mut d = a1 - a0 - omega * pk as f64; d -= 2.0 * PI * (d / (2.0 * PI)).round(); let np = old[pk] + omega * pk as f64 + d; for q in lo..=hi { let a = (im[c][q] as f64).atan2(re[c][q] as f64); phase[c][q] = np + a - a1; } lo = hi + 1; if lo >= k { break; } }
            }
            let (mut a, mut b) = (vec![0f32; k], vec![0f32; k]); for q in 0..k { let m = (re[c][q] * re[c][q] + im[c][q] * im[c][q]).sqrt(); a[q] = m * phase[c][q].cos() as f32; b[q] = m * phase[c][q].sin() as f32; } b[0] = 0.0; b[k - 1] = 0.0; let mut ff = Rfft::new(w); ff.inv(&a, &b, &mut out); let o = t * hop; for q in 0..w { if o + q < ny + w { acc[c * (ny + w) + o + q] += out[q] * win[q]; } }
        }
        let o = t * hop; for q in 0..w { if o + q < ny + w { norm[o + q] += win[q] * win[q]; } }
    }
    for c in 0..ch { for i in 0..ny { y[c * ny + i] = acc[c * (ny + w) + i + h] / norm[i + h].max(1e-3); } }
}
/// 균등 분할 합성곱(잔향). 상태를 유지하는 처리기.
pub struct Conv { b: usize, parts: Vec<(Vec<f32>, Vec<f32>)>, hist: Vec<(Vec<f32>, Vec<f32>)>, at: usize, inb: Vec<f32>, f: Rfft }
#[no_mangle]
pub unsafe extern "C" fn conv_new(ir: *const f32, n: usize, block: usize) -> *mut Conv {
    let ir = sl(ir, n); let b = block; let mut f = Rfft::new(2 * b); let np = n.div_ceil(b).max(1); let mut parts = vec![]; for p in 0..np { let mut t = vec![0f32; 2 * b]; let s = &ir[(p * b).min(n)..((p + 1) * b).min(n)]; t[..s.len()].copy_from_slice(s); let (mut r, mut i) = (vec![0f32; b + 1], vec![0f32; b + 1]); f.fwd(&t, &mut r, &mut i); parts.push((r, i)); }
    Box::into_raw(Box::new(Conv { b, hist: vec![(vec![0.0; b + 1], vec![0.0; b + 1]); np], parts, at: 0, inb: vec![0.0; 2 * b], f }))
}
#[no_mangle]
pub unsafe extern "C" fn conv_run(c: *mut Conv, x: *const f32, y: *mut f32) {
    let c = &mut *c; let b = c.b; c.inb.copy_within(b.., 0); c.inb[b..].copy_from_slice(sl(x, b)); let np = c.parts.len(); c.at = (c.at + np - 1) % np; let (mut hr, mut hi) = std::mem::take(&mut c.hist[c.at]); c.f.fwd(&c.inb, &mut hr, &mut hi); c.hist[c.at] = (hr, hi);
    let (mut r, mut i) = (vec![0f32; b + 1], vec![0f32; b + 1]); for p in 0..np { let (a, d) = (&c.hist[(c.at + p) % np], &c.parts[p]); for k in 0..=b { r[k] += a.0[k] * d.0[k] - a.1[k] * d.1[k]; i[k] += a.0[k] * d.1[k] + a.1[k] * d.0[k]; } } let mut o = vec![0f32; 2 * b]; c.f.inv(&r, &i, &mut o); slm(y, b).copy_from_slice(&o[b..]);
}
#[no_mangle]
pub unsafe extern "C" fn conv_free(c: *mut Conv) { drop(Box::from_raw(c)); }

#[cfg(test)]
mod t {
    #[test] fn vari_plays_reverse_and_ramp() { let x: Vec<f32> = (0..9600).map(|i| (2.0 * PI * 500.0 * i as f64 / 48000.0).sin() as f32).collect(); let pos: Vec<f64> = (0..=50).map(|k| 9000.0 - k as f64 * 64.0).collect(); let mut y = vec![0f32; 3200]; unsafe { super::vari(x.as_ptr(), 9600, 1, pos.as_ptr(), 64, y.as_mut_ptr(), 3200) }; for i in 0..3200 { assert!((y[i] - x[9000 - i]).abs() < 2e-3, "{i}"); } }
    use super::*;
    fn sine(f: f64, n: usize) -> Vec<f32> { (0..n).map(|i| (2.0 * PI * f * i as f64 / 48000.0).sin() as f32 * 0.5).collect() }
    pub fn freq(x: &[f32]) -> f64 { let mut z = vec![]; for i in 1..x.len() { if x[i - 1] < 0.0 && x[i] >= 0.0 { z.push(i as f64 - 1.0 + (-x[i - 1] / (x[i] - x[i - 1])) as f64); } } 48000.0 * (z.len() - 1) as f64 / (z[z.len() - 1] - z[0]) }
    #[test] fn resample_441_to_48() { let x: Vec<f32> = (0..44100).map(|i| (2.0 * PI * 1000.0 * i as f64 / 44100.0).sin() as f32).collect(); let mut y = vec![0f32; 48000]; unsafe { resample(x.as_ptr(), x.len(), 0.0, 44100.0 / 48000.0, y.as_mut_ptr(), y.len()); } let mut e = 0f64; for i in 200..47800 { let d = y[i] as f64 - (2.0 * PI * 1000.0 * i as f64 / 48000.0).sin(); e = e.max(d.abs()); } assert!(e < 1e-4, "{e}"); }
    /// [D14-07] 2초 440Hz를 0.5배로: 192000표본, 440±1Hz
    #[test] fn d14_07_stretch() { let x = sine(440.0, 96000); let ny = 192000; let hop = 512; let hops = ny / hop + 5; let pos: Vec<f64> = (0..hops).map(|t| t as f64 * hop as f64 * 0.5).collect(); let mut y = vec![0f32; ny]; unsafe { stretch(x.as_ptr(), x.len(), 1, pos.as_ptr(), hops, hop, y.as_mut_ptr(), ny); } let f = freq(&y[8000..184000]); assert!((f - 440.0).abs() < 1.0, "{f}"); let p = y[20000..170000].iter().fold(0f32, |a, v| a.max(v.abs())); assert!((p - 0.5).abs() < 0.03, "{p}"); }
    #[test] fn conv_matches() { let mut r = crate::Rng(5); let ir: Vec<f32> = (0..700).map(|_| r.n() * 0.1).collect(); let x: Vec<f32> = (0..2048).map(|_| r.n()).collect(); let mut y = vec![0f32; 2048]; unsafe { let c = conv_new(ir.as_ptr(), ir.len(), 256); for b in 0..8 { conv_run(c, x[b * 256..].as_ptr(), y[b * 256..].as_mut_ptr()); } conv_free(c); } for i in 0..2048 { let mut s = 0f32; for k in 0..=i.min(699) { s += ir[k] * x[i - k]; } assert!((s - y[i]).abs() < 1e-3); } }
}
