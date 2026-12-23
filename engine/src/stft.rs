//! 단시간 스펙트럼 기반 처리: 스템 분리, 목소리 분리, 소음·잔향 제거. 20~30초 덩어리 단위로 부른다.
use crate::{fft::Rfft, sl, slm};
use std::f64::consts::PI;
pub struct Stft { pub w: usize, pub hop: usize, pub k: usize, pub t: usize, pub re: Vec<f32>, pub im: Vec<f32> }
fn hann(w: usize) -> Vec<f32> { (0..w).map(|i| (0.5 - 0.5 * (2.0 * PI * i as f64 / w as f64).cos()) as f32).collect() }
impl Stft {
    pub fn new(x: &[f32], w: usize, hop: usize) -> Self {
        let k = w / 2 + 1; let t = x.len().div_ceil(hop) + 1; let mut f = Rfft::new(w); let win = hann(w); let (mut re, mut im) = (vec![0f32; t * k], vec![0f32; t * k]); let mut b = vec![0f32; w];
        for i in 0..t { let s = (i * hop) as isize - (w / 2) as isize; for j in 0..w { let q = s + j as isize; b[j] = if q >= 0 && (q as usize) < x.len() { x[q as usize] * win[j] } else { 0.0 }; } f.fwd(&b, &mut re[i * k..(i + 1) * k], &mut im[i * k..(i + 1) * k]); }
        Stft { w, hop, k, t, re, im }
    }
    pub fn mag(&self) -> Vec<f32> { self.re.iter().zip(&self.im).map(|(a, b)| (a * a + b * b).sqrt()).collect() }
    /// 마스크를 곱해 시간 신호로 되돌린다.
    pub fn synth(&self, mask: Option<&[f32]>, n: usize) -> Vec<f32> {
        let (w, k) = (self.w, self.k); let mut f = Rfft::new(w); let win = hann(w); let mut y = vec![0f32; n + w]; let mut nm = vec![0f32; n + w]; let mut b = vec![0f32; w]; let (mut r, mut i) = (vec![0f32; k], vec![0f32; k]);
        for t in 0..self.t { for q in 0..k { let m = mask.map_or(1.0, |m| m[t * k + q]); r[q] = self.re[t * k + q] * m; i[q] = self.im[t * k + q] * m; } f.inv(&r, &i, &mut b); let o = t * self.hop; for j in 0..w { if o + j < n + w { y[o + j] += b[j] * win[j]; nm[o + j] += win[j] * win[j]; } } }
        (0..n).map(|q| y[q + w / 2] / nm[q + w / 2].max(1e-4)).collect()
    }
}
fn median_of(v: &mut [f32]) -> f32 { let m = v.len() / 2; *v.select_nth_unstable_by(m, |a, b| a.total_cmp(b)).1 }
/// 시간 방향(길이 wt)과 주파수 방향(길이 wf) 중앙값
fn med_time(m: &[f32], t: usize, k: usize, w: usize) -> Vec<f32> { let h = w / 2; let mut o = vec![0f32; m.len()]; let mut b = Vec::with_capacity(w); for q in 0..k { for i in 0..t { b.clear(); for j in i.saturating_sub(h)..(i + h + 1).min(t) { b.push(m[j * k + q]); } o[i * k + q] = median_of(&mut b); } } o }
fn med_freq(m: &[f32], t: usize, k: usize, w: usize) -> Vec<f32> { let h = w / 2; let mut o = vec![0f32; m.len()]; let mut b = Vec::with_capacity(w); for i in 0..t { let r = &m[i * k..(i + 1) * k]; for q in 0..k { b.clear(); b.extend_from_slice(&r[q.saturating_sub(h)..(q + h + 1).min(k)]); o[i * k + q] = median_of(&mut b); } } o }

/// 반복 배경 추정(REPET-SIM): 비슷한 프레임들의 중앙값이 반주, 남는 부분이 목소리다.
fn repeat_bg(m: &[f32], t: usize, k: usize, near: usize, take: usize) -> Vec<f32> {
    // 닮음 비교는 대역을 묶은 로그 특징으로 한다.
    let nb = 48; let edge: Vec<usize> = (0..=nb).map(|b| ((k as f64).powf(b as f64 / nb as f64) as usize).max(b).min(k)).collect(); let mut ft = vec![0f32; t * nb];
    for i in 0..t { let mut s = 0f32; for b in 0..nb { let (a, e) = (edge[b], edge[b + 1].max(edge[b] + 1).min(k)); let v = (m[i * k + a.min(k - 1)..i * k + e.max(a + 1).min(k)].iter().sum::<f32>() / (e - a).max(1) as f32 + 1e-6).ln(); ft[i * nb + b] = v; s += v; } s /= nb as f32; let mut z = 0f32; for b in 0..nb { ft[i * nb + b] -= s; z += ft[i * nb + b] * ft[i * nb + b]; } z = z.sqrt().max(1e-9); for b in 0..nb { ft[i * nb + b] /= z; } }
    let mut o = vec![0f32; m.len()]; let mut sc: Vec<(f32, usize)> = Vec::with_capacity(t); let mut b = Vec::with_capacity(take);
    for i in 0..t {
        sc.clear(); let a = &ft[i * nb..(i + 1) * nb]; for j in 0..t { if (j as isize - i as isize).unsigned_abs() < near && j != i { continue; } let c = &ft[j * nb..(j + 1) * nb]; let mut s = 0f32; for q in 0..nb { s += a[q] * c[q]; } sc.push((s, j)); }
        sc.sort_unstable_by(|a, b| b.0.total_cmp(&a.0)); let mut pick: Vec<usize> = vec![]; for &(_, j) in sc.iter() { if pick.iter().all(|p| (*p as isize - j as isize).unsigned_abs() >= near) { pick.push(j); if pick.len() >= take { break; } } }
        for q in 0..k { b.clear(); for &j in &pick { b.push(m[j * k + q]); } o[i * k + q] = median_of(&mut b).min(m[i * k + q]); }
    } o
}
/// 스템 4종. out은 [드럼, 베이스, 보컬, 기타] × ch × n. 네 결과의 합은 입력과 같다.
#[no_mangle]
pub unsafe extern "C" fn stems(x: *const f32, n: usize, ch: usize, out: *mut f32) {
    let x = sl(x, n * ch); let out = slm(out, n * ch * 4); let (w, hop) = (2048, 512); let hz = 48000.0 / w as f32;
    let s: Vec<Stft> = (0..ch).map(|c| Stft::new(&x[c * n..(c + 1) * n], w, hop)).collect(); let (t, k) = (s[0].t, s[0].k); let mags: Vec<Vec<f32>> = s.iter().map(|q| q.mag()).collect(); let mut m = vec![0f32; t * k]; for g in &mags { for i in 0..m.len() { m[i] += g[i] / ch as f32; } }
    let h = med_time(&m, t, k, 17); let p = med_freq(&m, t, k, 25); let bg = repeat_bg(&m, t, k, 24, 12);
    // 스테레오이면 가운데 성분일수록 보컬 가능성을 높인다.
    let mut mk = vec![vec![0f32; t * k]; 4];
    for i in 0..t { for q in 0..k { let a = i * k + q; let f = q as f32 * hz; let (h2, p2) = (h[a] * h[a], p[a] * p[a]); let perc = p2 * p2 / (h2 * h2 + p2 * p2 + 1e-20); let resid = (m[a] - bg[a]).max(0.0); let mut voc = resid * resid / (resid * resid + bg[a] * bg[a] + 1e-20); if ch == 2 { let c = (s[0].re[a] * s[1].re[a] + s[0].im[a] * s[1].im[a]) / (0.5 * (mags[0][a] * mags[0][a] + mags[1][a] * mags[1][a]) + 1e-20); voc *= c.clamp(0.0, 1.0); }
        let band = ((f - 90.0) / 60.0).clamp(0.0, 1.0) * ((12000.0 - f) / 4000.0).clamp(0.0, 1.0); voc *= band; let har = 1.0 - perc; let bass = ((260.0 - f) / 120.0).clamp(0.0, 1.0); mk[0][a] = perc; mk[2][a] = har * voc; mk[1][a] = har * (1.0 - voc) * bass; mk[3][a] = har * (1.0 - voc) * (1.0 - bass); } }
    for j in 0..4 { for c in 0..ch { let y = s[c].synth(Some(&mk[j]), n); out[(j * ch + c) * n..(j * ch + c + 1) * n].copy_from_slice(&y); } }
}
/// 목소리와 반주 분리. out은 [목소리, 반주] × ch × n이며 두 결과의 합은 입력과 같다. amount는 0..1.
#[no_mangle]
pub unsafe extern "C" fn voice(x: *const f32, n: usize, ch: usize, amount: f32, out: *mut f32) {
    let x = sl(x, n * ch); let out = slm(out, n * ch * 2); let (w, hop) = (2048, 512); let hz = 48000.0 / w as f32; let s: Vec<Stft> = (0..ch).map(|c| Stft::new(&x[c * n..(c + 1) * n], w, hop)).collect(); let (t, k) = (s[0].t, s[0].k);
    let mut m = vec![0f32; t * k]; for q in &s { for (a, b) in m.iter_mut().zip(q.mag()) { *a += b / ch as f32; } } let bg = repeat_bg(&m, t, k, 24, 14);
    let mut mk = vec![0f32; t * k]; for i in 0..t { for q in 0..k { let a = i * k + q; let f = q as f32 * hz; let r = (m[a] - bg[a]).max(0.0); let g = r * r / (r * r + bg[a] * bg[a] + 1e-20); let band = ((f - 70.0) / 50.0).clamp(0.0, 1.0); mk[a] = (g * band).powf(0.5 + amount); } }
    // 시간·주파수로 살짝 고르게 해 음악 소음(뾰족한 잡음)을 줄인다.
    let sm: Vec<f32> = (0..t * k).map(|a| { let (i, q) = (a / k, a % k); let mut v = 0f32; let mut c = 0f32; for di in -1i32..=1 { for dq in -1i32..=1 { let (u, z) = (i as i32 + di, q as i32 + dq); if u >= 0 && (u as usize) < t && z >= 0 && (z as usize) < k { let g = if di == 0 && dq == 0 { 2.0 } else { 1.0 }; v += mk[u as usize * k + z as usize] * g; c += g; } } } v / c }).collect();
    let inv: Vec<f32> = sm.iter().map(|v| 1.0 - v).collect(); for c in 0..ch { out[c * n..(c + 1) * n].copy_from_slice(&s[c].synth(Some(&sm), n)); out[(ch + c) * n..(ch + c + 1) * n].copy_from_slice(&s[c].synth(Some(&inv), n)); }
}
/// 소음 스펙트럼 추정: [a,b) 표본 구간의 평균 세기(구간이 비면 조용한 하위 분위수). prof 길이 1025.
#[no_mangle]
pub unsafe extern "C" fn noise_profile(x: *const f32, n: usize, a: usize, b: usize, prof: *mut f32) {
    let x = sl(x, n); let p = slm(prof, 1025); if b > a + 2048 { let s = Stft::new(&x[a..b.min(n)], 2048, 512); let m = s.mag(); for q in 0..s.k { p[q] = ((1..s.t - 1).map(|i| m[i * s.k + q].powi(2)).sum::<f32>() / (s.t.max(3) - 2) as f32).sqrt(); } }
    else { let s = Stft::new(x, 2048, 512); let m = s.mag(); let mut v = Vec::new(); for q in 0..s.k { v.clear(); for i in 0..s.t { v.push(m[i * s.k + q]); } let i = v.len() / 5; p[q] = *v.select_nth_unstable_by(i, |a, b| a.total_cmp(b)).1 * 1.45; } }
}
/// 위너 필터 소음 제거. red는 최대 감쇠(dB), 조용한 구간일수록 더 줄이고 목소리는 지킨다.
#[no_mangle]
pub unsafe extern "C" fn denoise(x: *const f32, n: usize, ch: usize, prof: *const f32, red: f32, sens: f32, out: *mut f32) {
    let x = sl(x, n * ch); let pf = sl(prof, 1025); let out = slm(out, n * ch); let floor = 10f32.powf(-red / 20.0);
    for c in 0..ch { let s = Stft::new(&x[c * n..(c + 1) * n], 2048, 512); let k = s.k; let mut g = vec![1f32; s.t * k]; let mut prev = vec![1f32; k];
        for i in 0..s.t { let mut row = vec![0f32; k]; for q in 0..k { let a = i * k + q; let p2 = s.re[a] * s.re[a] + s.im[a] * s.im[a]; let nn = (pf[q] * sens).powi(2) + 1e-20; let post = p2 / nn; let prio = 0.96 * prev[q] + 0.04 * (post - 1.0).max(0.0); let h = prio / (1.0 + prio); row[q] = h; prev[q] = h * h * post; }
            for q in 0..k { let a = q.saturating_sub(2); let b = (q + 3).min(k); let v = row[a..b].iter().sum::<f32>() / (b - a) as f32; g[i * k + q] = v.max(row[q] * 0.8).clamp(floor, 1.0); } }
        out[c * n..(c + 1) * n].copy_from_slice(&s.synth(Some(&g), n)); }
}
/// 잔향 제거: 지수 감쇠 모형으로 늦은 잔향의 세기를 예측해 뺀다. t60은 초, amount 0..1.
#[no_mangle]
pub unsafe extern "C" fn dereverb(x: *const f32, n: usize, ch: usize, t60: f32, amount: f32, out: *mut f32) {
    let x = sl(x, n * ch); let out = slm(out, n * ch); let hop = 256; let d = (0.05 * 48000.0 / hop as f32).round() as usize; let decay = (-2.0 * 3.0 * std::f32::consts::LN_10 / t60 * (d * hop) as f32 / 48000.0).exp();
    for c in 0..ch { let s = Stft::new(&x[c * n..(c + 1) * n], 1024, hop); let k = s.k; let mut sm = vec![0f32; s.t * k]; for i in 0..s.t { for q in 0..k { let a = i * k + q; let p = s.re[a] * s.re[a] + s.im[a] * s.im[a]; sm[a] = if i > 0 { 0.5 * sm[a - k] + 0.5 * p } else { p }; } }
        // 직접음 대비 잔향 비율: 소리가 끊긴 뒤 d프레임의 세기가 모형 예측의 몇 배인지로 추정한다.
        let tot: Vec<f32> = (0..s.t).map(|i| sm[i * k..(i + 1) * k].iter().sum::<f32>()).collect(); let pk = tot.iter().fold(0f32, |a, b| a.max(*b)); let mut rs: Vec<f32> = (d..s.t).filter(|i| tot[*i - d] > 0.02 * pk && tot[*i] < tot[*i - d] * decay * 1.6).map(|i| tot[i] / (tot[i - d] * decay)).collect(); rs.sort_by(|a, b| a.total_cmp(b)); let kap = if rs.is_empty() { 0.8 } else { rs[rs.len() / 2].clamp(0.15, 1.3) };
        let mut g = vec![1f32; s.t * k]; for i in d..s.t { for q in 0..k { let a = i * k + q; let late = sm[a - d * k] * decay; let r = (late * kap / sm[a].max(1e-20)).min(1.0); let v = (1.0 - r.powf(1.5) * amount).max(0.0); let v = v.max(0.06 + 0.3 * (1.0 - amount)); g[a] = if v > g[a - k] { 0.1 * g[a - k] + 0.9 * v } else { 0.4 * g[a - k] + 0.6 * v }; } }
        out[c * n..(c + 1) * n].copy_from_slice(&s.synth(Some(&g), n)); }
}
/// 말 끝의 감쇠 기울기에서 잔향 시간(T60)을 추정한다.
#[no_mangle]
pub unsafe extern "C" fn estimate_t60(x: *const f32, n: usize) -> f64 {
    let x = sl(x, n); let h = 480; let e: Vec<f32> = x.chunks(h).map(|c| 10.0 * (c.iter().map(|v| v * v).sum::<f32>() / c.len() as f32 + 1e-12).log10()).collect(); let mut r = vec![]; let mut i = 0;
    while i + 12 < e.len() { let mut j = i; while j + 1 < e.len() && e[j + 1] < e[j] + 0.5 && e[i] - e[j] < 30.0 { j += 1; } if j - i >= 10 && e[i] - e[j] > 9.0 && e[i] > -45.0 { let m = (j - i + 1) as f32; let (mut sx, mut sy, mut sxx, mut sxy) = (0.0, 0.0, 0.0, 0.0); for q in i..=j { let u = (q - i) as f32; sx += u; sy += e[q]; sxx += u * u; sxy += u * e[q]; } let b = (m * sxy - sx * sy) / (m * sxx - sx * sx); if b < -0.05 { r.push((-60.0 / b * 0.01) as f64); } } i = j.max(i + 1); }
    if r.is_empty() { return 0.4; } r.sort_by(|a, b| a.total_cmp(b)); r[r.len() / 2].clamp(0.15, 3.0)
}
#[cfg(test)]
pub mod t {
    use super::*; use crate::Rng;
    pub fn sisdr(e: &[f32], s: &[f32]) -> f64 { let d: f64 = e.iter().zip(s).map(|(a, b)| *a as f64 * *b as f64).sum(); let q: f64 = s.iter().map(|v| (*v as f64).powi(2)).sum(); let a = d / q; let (mut u, mut v) = (0f64, 0f64); for (x, y) in e.iter().zip(s) { let t = a * *y as f64; u += t * t; v += (*x as f64 - t).powi(2); } 10.0 * (u / v).log10() }
    /// 킥·스네어·하이햇 한 마디 반복
    pub fn drums(n: usize, bpm: f64) -> Vec<f32> { let mut y = vec![0f32; n]; let mut r = Rng(9); let b = 48000.0 * 60.0 / bpm; let mut i = 0; while ((i as f64) * b / 2.0) < n as f64 { let o = (i as f64 * b / 2.0) as usize; let k = i % 8; for j in 0..14000.min(n - o) { let t = j as f32 / 48000.0; if k == 0 || k == 4 { y[o + j] += 0.7 * (2.0 * std::f32::consts::PI * (50.0 * t + 4.0 * (1.0 - (-t * 40.0).exp()))).sin() * (-t * 14.0).exp(); } if k == 2 || k == 6 { y[o + j] += 0.35 * r.n() * (-t * 28.0).exp(); } y[o + j] += 0.08 * r.n() * (-t * 90.0).exp(); } i += 1; } y }
    /// 음높이가 흐르는 모음 + 마찰음으로 만든 구령
    pub fn shout(n: usize, at: &[(f64, f64)]) -> Vec<f32> { let mut y = vec![0f32; n]; let mut r = Rng(21); for (c, &(t0, d)) in at.iter().enumerate() { let o = (t0 * 48000.0) as usize; let m = (d * 48000.0) as usize; let mut ph = 0f64; let form = [[730.0, 1090.0, 2440.0], [270.0, 2290.0, 3010.0], [530.0, 1840.0, 2480.0], [570.0, 840.0, 2410.0]][c % 4]; for j in 0..m { if o + j >= n { break; } let t = j as f64 / 48000.0; let f0 = 190.0 + 50.0 * (t / d * 3.0 + c as f64).sin(); ph += f0 / 48000.0; let env = ((t / 0.02).min(1.0) * ((d - t) / 0.06).min(1.0)) as f32; let mut s = 0f64; for h in 1..32 { let f = f0 * h as f64; let g: f64 = form.iter().map(|z| 1.0 / (1.0 + ((f - z) / 130.0).powi(2))).sum(); s += g * (2.0 * PI * ph * h as f64).sin(); } y[o + j] += env * 0.16 * s as f32 + if t < 0.05 { r.n() * 0.05 * env } else { 0.0 }; } } y }
    fn chords(n: usize) -> Vec<f32> { let mut y = vec![0f32; n]; let pr = [[220.0, 277.2, 329.6], [196.0, 246.9, 293.7]]; for i in 0..n { let t = i as f64 / 48000.0; let b = (t / 2.0) as usize % 2; y[i] = pr[b].iter().map(|f| (2.0 * PI * f * t).sin() + 0.4 * (4.0 * PI * f * t).sin()).sum::<f64>() as f32 * 0.09; } y }
    fn rms(x: &[f32]) -> f32 { (x.iter().map(|v| v * v).sum::<f32>() / x.len() as f32).sqrt() }
    /// [D12-03] 드럼 SI-SDR +3dB 이상, 길이 동일
    #[test] fn d12_03_drum_stem() { let n = 48000 * 12; let d = drums(n, 120.0); let v = shout(n, &(0..12).map(|i| (i as f64 + 0.2, 0.55)).collect::<Vec<_>>()); let c = chords(n); let x: Vec<f32> = (0..n).map(|i| d[i] + v[i] + c[i]).collect(); let mut o = vec![0f32; n * 4]; unsafe { stems(x.as_ptr(), n, 1, o.as_mut_ptr()); } let (a, b) = (sisdr(&x, &d), sisdr(&o[..n], &d)); println!("드럼 SI-SDR {a:.2} → {b:.2}"); assert!(b - a >= 3.0); for i in 0..n { assert!((o[i] + o[n + i] + o[2 * n + i] + o[3 * n + i] - x[i]).abs() < 2e-3); } }
    /// [D12-04] 구령 SI-SDR +3dB 이상, 첫 음절 보존
    #[test] fn d12_04_voice() { let n = 48000 * 16; let at: Vec<(f64, f64)> = vec![(0.6, 0.4), (3.1, 0.5), (5.4, 0.35), (8.2, 0.6), (11.3, 0.4), (13.7, 0.5)]; let v = shout(n, &at); let d = drums(n, 120.0); let c = chords(n); let mut m: Vec<f32> = (0..n).map(|i| d[i] + c[i]).collect(); let g = rms(&v) / rms(&m); m.iter_mut().for_each(|q| *q *= g); let x: Vec<f32> = (0..n).map(|i| v[i] + m[i]).collect(); let mut o = vec![0f32; 2 * n]; unsafe { voice(x.as_ptr(), n, 1, 0.5, o.as_mut_ptr()); } let (a, b) = (sisdr(&x, &v), sisdr(&o[..n], &v)); let (s, e) = (28800, 28800 + 4800); let keep = 20.0 * (rms(&o[s..e]) / rms(&v[s..e])).log10(); println!("구령 SI-SDR {a:.2} → {b:.2}, 첫 100ms {keep:.2}dB"); assert!(b - a >= 3.0); assert!(keep > -4.0); }
    /// [D12-05] 구령 사이 잡음 −6dB 이상, 구령 레벨 변화 2dB 이하
    #[test] fn d12_05_denoise() { let n = 48000 * 10; let v = shout(n, &[(1.5, 0.5), (4.0, 0.6), (7.0, 0.5)]); let mut r = Rng(3); let mut lp = 0f32; let x: Vec<f32> = (0..n).map(|i| { lp += 0.15 * (r.n() - lp); v[i] + 0.05 * lp + 0.008 * (2.0 * std::f32::consts::PI * 120.0 * i as f32 / 48000.0).sin() }).collect(); let mut p = vec![0f32; 1025]; let mut o = vec![0f32; n]; unsafe { noise_profile(x.as_ptr(), n, 0, 48000, p.as_mut_ptr()); denoise(x.as_ptr(), n, 1, p.as_ptr(), 24.0, 1.5, o.as_mut_ptr()); } let q = |x: &[f32], a: f64, b: f64| 20.0 * rms(&x[(a * 48000.0) as usize..(b * 48000.0) as usize]).log10(); let nr = q(&x, 5.2, 6.8) - q(&o, 5.2, 6.8); let vc = q(&o, 4.05, 4.5) - q(&x, 4.05, 4.5); println!("잡음 −{nr:.1}dB, 구령 {vc:.2}dB"); assert!(nr >= 6.0 && vc.abs() <= 2.0); let mut p2 = vec![0f32; 1025]; unsafe { noise_profile(x.as_ptr(), n, 0, 0, p2.as_mut_ptr()); } let e: f32 = (4..200).map(|i| (p2[i] / p[i]).ln().abs()).sum::<f32>() / 196.0; println!("자동 소음 추정 편차 {e:.2}"); assert!(e < 0.7); }
    /// [D12-06] 말 끝 100~400ms 잔향 −3dB 이상, 직접음 변화 1dB 이하
    #[test] fn d12_06_dereverb() { let n = 48000 * 8; let at = [(0.5, 0.4), (3.0, 0.5), (5.5, 0.4)]; let v = shout(n, &at); let mut r = Rng(17); let t60 = 0.8; let ir: Vec<f32> = (0..48000).map(|i| if i == 0 { 1.0 } else if i < 1200 { 0.0 } else { r.n() * 0.035 * (-6.907 * i as f32 / 48000.0 / t60).exp() }).collect(); let mut x = vec![0f32; n]; unsafe { let c = crate::audio::conv_new(ir.as_ptr(), ir.len(), 512); for b in 0..n / 512 { crate::audio::conv_run(c, v[b * 512..].as_ptr(), x[b * 512..].as_mut_ptr()); } crate::audio::conv_free(c); } let mut o = vec![0f32; n]; let est = unsafe { estimate_t60(x.as_ptr(), n) }; unsafe { dereverb(x.as_ptr(), n, 1, est as f32, 0.9, o.as_mut_ptr()); } let q = |x: &[f32], a: f64, b: f64| 20.0 * rms(&x[(a * 48000.0) as usize..(b * 48000.0) as usize]).log10(); let mut worst = 99f32; let mut dir = 0f32; for (a, d) in at { worst = worst.min(q(&x, a + d + 0.1, a + d + 0.4) - q(&o, a + d + 0.1, a + d + 0.4)); let (i, j) = (((a + 0.0) * 48000.0) as usize, ((a + 0.15) * 48000.0) as usize); let pj = |y: &[f32]| y[i..j].iter().zip(&v[i..j]).map(|(p, q)| p * q).sum::<f32>() / v[i..j].iter().map(|q| q * q).sum::<f32>(); dir = dir.max((20.0 * (pj(&o) / pj(&x)).log10()).abs()); } println!("T60 추정 {est:.2}s(정답 {t60}), 잔향 −{worst:.1}dB, 직접음 {dir:.2}dB"); assert!(worst >= 3.0 && dir <= 1.0); }
}
