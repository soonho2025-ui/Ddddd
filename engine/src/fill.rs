//! 지운 자리 메우기. 같은 화면의 다른 자리를 통째로 옮긴 그림 여럿 가운데 둘레와 이어지는 조각을 골라 붙이고(그래프 절단),
//! 조각마다 다른 빛은 이음매에서 펴 준다(푸아송). 거친 화면에서 고른 뒤 또렷한 화면으로 내려가며 다듬는다.
use crate::{lines, sl, slm};

type V3 = [f32; 3];
const NF: usize = 9;
/// 정답(빈 무대) 58문제로 고른 무게: 둘레에 드문 무늬, 아는 둘레와의 이음, 둘레 색과의 거리
const TYP: f32 = 1.5; const RIM: f32 = 2.0; const HUE: f32 = 0.07;
/// 가져올 수 없는 자리를 견줄 때의 벌점과 둘레 색으로만 메우는 벌점
const PEN: f32 = 28.0; const SOFT: f32 = 26.0; const BIG: i32 = 1 << 26; const Q: f32 = 16.0;

struct Pic { /** 색이 바뀌는 모양에 매기는 무게. 둘레가 고를수록 가는 줄 하나도 크게 본다 */ g: f32, w: usize, h: usize, c: Vec<V3>, /** 긴 줄을 걷어 낸 그림. 색은 여기서 옮겨 온다 */ s: Vec<V3>, /** 0 아는 곳, 1–254 남겨도 되는 곳(클수록 지우고 싶다), 255 꼭 지울 곳 */ hole: Vec<u8>, /** 사람이 가린 곳 */ no: Vec<bool>, /** 둘레의 색으로 부드럽게 채운 그림 */ base: Vec<V3>, /** 미리 셈해 둔 모양 */ ft: Vec<[f32; NF]> }
#[inline] fn norm(a: &[f32; NF], b: &[f32; NF]) -> f32 { let mut s = 0.0; for k in 0..NF { let d = a[k] - b[k]; s += d * d; } s.sqrt() }
#[inline] fn far(a: V3, b: V3) -> f32 { ((a[0] - b[0]).powi(2) + (a[1] - b[1]).powi(2) + (a[2] - b[2]).powi(2)).sqrt() }

impl Pic {
    fn half(&self) -> Pic {
        let (w, h) = (self.w / 2, self.h / 2); let mut o = Pic { g: self.g, w, h, c: vec![[0.0; 3]; w * h], s: vec![[0.0; 3]; w * h], hole: vec![0; w * h], no: vec![false; w * h], base: vec![], ft: vec![] };
        for y in 0..h { for x in 0..w { let i = y * w + x; let p = y * 2 * self.w + x * 2; let l = [p, p + 1, p + self.w, p + self.w + 1]; let mut m = 0u32; let mut top = 0u8; for j in l { for k in 0..3 { o.c[i][k] += self.c[j][k] * 0.25; o.s[i][k] += self.s[j][k] * 0.25; } m += self.hole[j] as u32; top = top.max(self.hole[j]); o.no[i] |= self.no[j]; } o.hole[i] = if top == 255 { 255 } else if m == 0 { 0 } else { (m / 4).clamp(1, 254) as u8 }; } }
        o
    }
    #[inline] fn src(&self, x: i32, y: i32) -> Option<usize> { if x < 0 || y < 0 || x >= self.w as i32 || y >= self.h as i32 { return None; } let i = y as usize * self.w + x as usize; if self.hole[i] != 0 || self.no[i] { None } else { Some(i) } }
    /// 색은 조금, 색이 바뀌는 모양은 많이 본다. 빛이 고르지 않은 벽에서도 무늬가 맞는 곳을 고르기 위해서다
    #[inline] fn feat(&self, i: usize) -> [f32; NF] { if self.ft.is_empty() { self.shape(i) } else { self.ft[i] } }
    fn shape(&self, i: usize) -> [f32; NF] {
        let (w, x, y) = (self.w, i % self.w, i / self.w); let (l, r) = (if x > 0 { i - 1 } else { i }, if x + 1 < w { i + 1 } else { i }); let (t, b) = (if y > 0 { i - w } else { i }, if y + 1 < self.h { i + w } else { i });
        let c = &self.c; let g = self.g; [c[i][0] * 0.32, c[i][1] * 0.32, c[i][2] * 0.32, (c[r][0] - c[l][0]) * g, (c[r][1] - c[l][1]) * g, (c[r][2] - c[l][2]) * g, (c[b][0] - c[t][0]) * g, (c[b][1] - c[t][1]) * g, (c[b][2] - c[t][2]) * g]
    }
    /// 아는 곳의 색을 모아 모르는 곳을 부드럽게 채운다
    fn soften(&mut self) {
        let mut l: Vec<(usize, usize, Vec<[f32; 4]>)> = vec![(self.w, self.h, (0..self.w * self.h).map(|i| if self.hole[i] != 0 || self.no[i] { [0.0; 4] } else { [self.s[i][0], self.s[i][1], self.s[i][2], 1.0] }).collect())];
        while l.last().unwrap().0.max(l.last().unwrap().1) > 2 { let (w, h, a) = l.last().unwrap(); let (nw, nh) = (w.div_ceil(2), h.div_ceil(2)); let mut o = vec![[0.0f32; 4]; nw * nh]; for y in 0..*h { for x in 0..*w { let v = a[y * w + x]; let q = &mut o[(y / 2) * nw + x / 2]; for k in 0..4 { q[k] += v[k]; } } } for q in o.iter_mut() { if q[3] > 1.0 { let s = 1.0 / q[3]; for k in 0..4 { q[k] *= s; } } } l.push((nw, nh, o)); }
        for z in (0..l.len() - 1).rev() { let (cw, ch, up) = { let (a, b, c) = &l[z + 1]; (*a, *b, c.clone()) }; let (w, h, a) = &mut l[z]; for y in 0..*h { for x in 0..*w { let v = &mut a[y * *w + x]; if v[3] >= 1.0 { continue; } let (fx, fy) = (((x as f32 + 0.5) * 0.5 - 0.5).max(0.0), ((y as f32 + 0.5) * 0.5 - 0.5).max(0.0)); let (x0, y0) = (fx as usize, fy as usize); let (x1, y1) = ((x0 + 1).min(cw - 1), (y0 + 1).min(ch - 1)); let (u, t) = (fx - x0 as f32, fy - y0 as f32); let mut s = [0.0f32; 4]; for (j, k) in [(y0 * cw + x0, (1.0 - u) * (1.0 - t)), (y0 * cw + x1, u * (1.0 - t)), (y1 * cw + x0, (1.0 - u) * t), (y1 * cw + x1, u * t)] { for q in 0..4 { s[q] += up[j][q] * k; } } if s[3] > 1e-5 { let g = (1.0 - v[3]) / s[3]; for q in 0..3 { v[q] += s[q] * g; } v[3] = 1.0; } } } }
        self.base = l[0].2.iter().map(|v| [v[0], v[1], v[2]]).collect();
    }
    /// 둘레의 흔한 거칠기를 재서 모양의 무게를 정한다
    fn weigh(&mut self, d: &[f32], wide: f32) { self.g = 1.0; let mut l: Vec<f32> = (0..self.w * self.h).filter(|&i| self.hole[i] == 0 && !self.no[i] && d[i] <= wide).map(|i| { let f = self.feat(i); (f[3..].iter().map(|v| v * v).sum::<f32>()).sqrt() }).collect(); if l.len() < 8 { self.g = 0.8; return; } let m = l.len() / 2; let (_, v, _) = l.select_nth_unstable_by(m, |a, b| a.total_cmp(b)); self.g = (9.0 / (*v + 4.0)).clamp(0.6, 1.8); self.ft = (0..self.w * self.h).map(|i| self.shape(i)).collect(); }
    /// 지울 자리까지의 거리(화소)
    fn reach(&self) -> Vec<f32> { let (w, h) = (self.w, self.h); let mut d: Vec<f32> = self.hole.iter().map(|&v| if v != 0 { 0.0 } else { 1e6 }).collect(); for y in 0..h { for x in 0..w { let i = y * w + x; let mut v = d[i]; if x > 0 { v = v.min(d[i - 1] + 1.0); } if y > 0 { v = v.min(d[i - w] + 1.0); if x > 0 { v = v.min(d[i - w - 1] + 1.414); } if x + 1 < w { v = v.min(d[i - w + 1] + 1.414); } } d[i] = v; } } for y in (0..h).rev() { for x in (0..w).rev() { let i = y * w + x; let mut v = d[i]; if x + 1 < w { v = v.min(d[i + 1] + 1.0); } if y + 1 < h { v = v.min(d[i + w] + 1.0); if x > 0 { v = v.min(d[i + w - 1] + 1.414); } if x + 1 < w { v = v.min(d[i + w + 1] + 1.414); } } d[i] = v; } } d }
}

/// 최소 절단(보이코프·콜모고로프의 두 나무 기르기). 샘과 하수에서 나무를 하나씩 길러, 맞닿을 때마다 그 길로 흘린다
#[derive(Clone, Copy, Default)] struct Node { first: i32, par: i32, ts: i32, dist: i32, ex: i32, sink: bool, act: bool }
#[derive(Clone, Copy)] struct Arc { to: u32, next: i32, cap: i32 }
const NONE: i32 = -1; const TERM: i32 = -2; const ORPHAN: i32 = -3;
#[derive(Default)]
pub struct Flow { n: Vec<Node>, a: Vec<Arc>, live: std::collections::VecDeque<u32>, lost: std::collections::VecDeque<u32>, time: i32 }
impl Flow {
    pub fn reset(&mut self, n: usize) { self.n.clear(); self.n.resize(n, Node { first: NONE, par: NONE, ..Default::default() }); self.a.clear(); self.live.clear(); self.lost.clear(); self.time = 0; }
    /// 양수면 샘에서 들어올 수 있는 양, 음수면 하수로 나갈 수 있는 양
    pub fn give(&mut self, p: usize, ex: i32) { self.n[p].ex = ex; }
    pub fn edge(&mut self, p: usize, q: usize, c: i32, back: i32) { for (x, y, k) in [(p, q, c), (q, p, back)] { self.a.push(Arc { to: y as u32, next: self.n[x].first, cap: k }); self.n[x].first = self.a.len() as i32 - 1; } }
    #[inline] fn wake(&mut self, i: usize) { if !self.n[i].act { self.n[i].act = true; self.live.push_back(i as u32); } }
    #[inline] fn cap(&self, e: i32) -> i32 { self.a[e as usize].cap }
    #[inline] fn to(&self, e: i32) -> usize { self.a[e as usize].to as usize }
    fn push(&mut self, mid: i32) {
        let (s, t) = (self.to(mid ^ 1), self.to(mid)); let mut f = self.cap(mid); let mut i = s; loop { let a = self.n[i].par; if a == TERM { break; } f = f.min(self.cap(a ^ 1)); i = self.to(a); } f = f.min(self.n[i].ex); i = t; loop { let a = self.n[i].par; if a == TERM { break; } f = f.min(self.cap(a)); i = self.to(a); } f = f.min(-self.n[i].ex);
        self.a[mid as usize].cap -= f; self.a[(mid ^ 1) as usize].cap += f;
        i = s; loop { let a = self.n[i].par; if a == TERM { break; } self.a[a as usize].cap += f; self.a[(a ^ 1) as usize].cap -= f; if self.cap(a ^ 1) == 0 { self.n[i].par = ORPHAN; self.lost.push_front(i as u32); } i = self.to(a); } self.n[i].ex -= f; if self.n[i].ex == 0 { self.n[i].par = ORPHAN; self.lost.push_front(i as u32); }
        i = t; loop { let a = self.n[i].par; if a == TERM { break; } self.a[(a ^ 1) as usize].cap += f; self.a[a as usize].cap -= f; if self.cap(a) == 0 { self.n[i].par = ORPHAN; self.lost.push_front(i as u32); } i = self.to(a); } self.n[i].ex += f; if self.n[i].ex == 0 { self.n[i].par = ORPHAN; self.lost.push_front(i as u32); }
    }
    /// 부모를 잃은 마디에 같은 나무의 새 부모를 찾아 준다. 없으면 나무에서 떼어 낸다
    fn adopt(&mut self, i: usize) {
        let sink = self.n[i].sink; let mut best = (NONE, i32::MAX); let mut e = self.n[i].first;
        while e >= 0 { let open = if sink { self.cap(e) } else { self.cap(e ^ 1) } > 0; let j0 = self.to(e); if open && self.n[j0].sink == sink && self.n[j0].par != NONE { let mut j = j0; let mut d = 0; loop { let v = self.n[j]; if v.ts == self.time { d += v.dist; break; } d += 1; if v.par == TERM { self.n[j].ts = self.time; self.n[j].dist = 1; break; } if v.par == ORPHAN || v.par == NONE { d = i32::MAX; break; } j = self.to(v.par); } if d < i32::MAX { if d < best.1 { best = (e, d); } j = j0; while self.n[j].ts != self.time { self.n[j].ts = self.time; self.n[j].dist = d; d -= 1; j = self.to(self.n[j].par); } } } e = self.a[e as usize].next; }
        self.n[i].par = best.0; if best.0 != NONE { self.n[i].ts = self.time; self.n[i].dist = best.1 + 1; return; }
        let mut e = self.n[i].first; while e >= 0 { let j = self.to(e); let v = self.n[j]; if v.sink == sink && v.par != NONE { if (if sink { self.cap(e) } else { self.cap(e ^ 1) }) > 0 { self.wake(j); } if v.par >= 0 && self.to(v.par) == i { self.n[j].par = ORPHAN; self.lost.push_back(j as u32); } } e = self.a[e as usize].next; }
    }
    /// 끝까지 흘린 뒤, 하수에 닿을 수 있는 쪽을 true로 돌려준다
    pub fn run(&mut self, side: &mut Vec<bool>) {
        for i in 0..self.n.len() { let v = &mut self.n[i]; if v.ex != 0 { v.sink = v.ex < 0; v.par = TERM; v.dist = 1; self.wake(i); } else { v.par = NONE; } } let mut hold: Option<usize> = None;
        loop {
            let i = match hold.take().filter(|&i| self.n[i].par != NONE) { Some(i) => i, None => { let mut g = None; while let Some(p) = self.live.pop_front() { let p = p as usize; self.n[p].act = false; if self.n[p].par != NONE { g = Some(p); break; } } match g { Some(p) => p, None => break } } };
            let me = self.n[i]; let mut e = me.first; let mut meet = NONE; while e >= 0 { if (if me.sink { self.cap(e ^ 1) } else { self.cap(e) }) > 0 { let j = self.to(e); let v = self.n[j]; if v.par == NONE { let q = &mut self.n[j]; q.sink = me.sink; q.par = e ^ 1; q.ts = me.ts; q.dist = me.dist + 1; self.wake(j); } else if v.sink != me.sink { meet = if me.sink { e ^ 1 } else { e }; break; } else if v.ts <= me.ts && v.dist > me.dist && v.par != TERM { let q = &mut self.n[j]; q.par = e ^ 1; q.ts = me.ts; q.dist = me.dist + 1; } } e = self.a[e as usize].next; }
            self.time += 1; if meet != NONE { hold = Some(i); self.push(meet); while let Some(p) = self.lost.pop_front() { self.adopt(p as usize); } }
        }
        side.clear(); side.extend(self.n.iter().map(|v| v.par != NONE && v.sink));
    }
}

/// 옮길 거리들. 0번은 '그대로 두기', 1번은 '둘레 색으로'
type Shifts = Vec<(i32, i32)>;
struct Job<'a> { p: &'a Pic, s: &'a Shifts, typ: &'a [f32] }
impl Job<'_> {
    #[inline] fn from(&self, i: usize, a: usize) -> Option<usize> { let (dx, dy) = self.s[a]; self.p.src((i % self.p.w) as i32 + dx, (i / self.p.w) as i32 + dy) }
    #[inline] fn feat(&self, i: usize, a: usize) -> Option<[f32; NF]> { match a { 0 => if self.p.no[i] { None } else { Some(self.p.feat(i)) }, 1 => { let b = self.p.base[i]; Some([b[0] * 0.32, b[1] * 0.32, b[2] * 0.32, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]) } _ => self.from(i, a).map(|q| self.p.feat(q)) } }
    #[inline] fn diff(&self, i: usize, a: usize, b: usize) -> f32 { if a == b { return 0.0; } match (self.feat(i, a), self.feat(i, b)) { (Some(x), Some(y)) => norm(&x, &y), (None, None) => 0.0, _ => PEN } }
    #[inline] fn seam(&self, i: usize, j: usize, a: usize, b: usize) -> f32 { self.diff(i, a, b) + self.diff(j, a, b) }
    #[inline] fn around(&self, i: usize) -> [Option<usize>; 4] { let (w, x, y) = (self.p.w, i % self.p.w, i / self.p.w); [if x > 0 { Some(i - 1) } else { None }, if x + 1 < w { Some(i + 1) } else { None }, if y > 0 { Some(i - w) } else { None }, if y + 1 < self.p.h { Some(i + w) } else { None }] }
    /// 이 점을 a에서 가져올 때의 값. 쓸 수 없으면 None
    fn one(&self, i: usize, a: usize) -> Option<f32> {
        let p = self.p; let mut v = match a { 0 => { if p.hole[i] == 255 || p.no[i] { return None; } return Some(0.3 + 1.7 * (p.hole[i] as f32 / 254.0)); } 1 => SOFT, _ => { let q = self.from(i, a)?; let (dx, dy) = self.s[a]; TYP * self.typ.get(q).copied().unwrap_or(0.0) + HUE * far(p.s[q], p.base[i]).min(70.0) + 1.2 * ((dx * dx + dy * dy) as f32).sqrt() / (p.w + p.h) as f32 } };
        for r in self.around(i).into_iter().flatten() { if p.hole[r] != 0 || p.no[r] { continue; } v += RIM * self.diff(r, a, 0); } Some(v)
    }
    /// 고를 점들(nodes)만 바꾸어 가며 이음매가 가장 덜 보이는 조각 배치를 찾는다
    fn cut(&self, nodes: &[u32], lab: &mut [u16], tries: usize, f: &mut Flow) {
        let k = self.s.len(); let n = nodes.len(); if n == 0 { return; } let mut at = vec![-1i32; self.p.w * self.p.h]; for (z, &i) in nodes.iter().enumerate() { at[i as usize] = z as i32; } let mut un = vec![f32::INFINITY; n * k]; for (z, &i) in nodes.iter().enumerate() { for a in 0..k { if let Some(v) = self.one(i as usize, a) { un[z * k + a] = v; } } }
        for (z, &i) in nodes.iter().enumerate() { let i = i as usize; if !un[z * k + lab[i] as usize].is_finite() { let mut b = 1; for a in 0..k { if un[z * k + a] < un[z * k + b] { b = a; } } lab[i] = b as u16; } }
        let mut side = vec![]; let mut idle = 0; let mut u = vec![0.0f32; n]; for _ in 0..tries { for a in 0..k {
            if idle >= k { return; } if !(0..n).any(|z| un[z * k + a].is_finite() && lab[nodes[z] as usize] as usize != a) { idle += 1; continue; } f.reset(n); u.fill(0.0);
            for (z, &i) in nodes.iter().enumerate() { let i = i as usize; let l = lab[i] as usize; u[z] += if un[z * k + a].is_finite() { un[z * k + a] - un[z * k + l] } else { 1e6 };
                for (e, r) in self.around(i).into_iter().enumerate() { let Some(r) = r else { continue }; if self.p.hole[r] == 0 { continue; } let m = lab[r] as usize; if at[r] < 0 { /* 이미 정해진 이웃 */ u[z] += self.seam(i, r, a, m) - self.seam(i, r, l, m); continue; } if e % 2 == 0 { continue; } let y = at[r] as usize; let (aa, b, c) = (self.seam(i, r, l, m), self.seam(i, r, l, a), self.seam(i, r, a, m)); u[z] += c - aa; u[y] -= c; let w = ((b + c - aa).max(0.0) * Q) as i32; if w > 0 { f.edge(z, y, w, 0); } } }
            for z in 0..n { f.give(z, ((u[z] * Q) as i32).clamp(-BIG, BIG)); } f.run(&mut side); let mut c = 0; for z in 0..n { let i = nodes[z] as usize; if side[z] && lab[i] as usize != a && un[z * k + a].is_finite() { lab[i] = a as u16; c += 1; } } if c == 0 { idle += 1; } else { idle = 0; }
        } }
    }
}

/// 둘레에 흔한 무늬일수록 0에 가깝고, 둘레에서 볼 수 없는 무늬일수록 크다. 벽의 포스터를 지운 자리에 창문을 옮겨 오지 않게 한다
fn typical(p: &Pic, d: &[f32], size: f32) -> Vec<f32> {
    let (w, h) = (p.w, p.h); let r = (size / 9.0).clamp(1.5, 6.0).round() as usize; let ok = |i: usize| p.hole[i] == 0 && !p.no[i]; let mut g = vec![[0.0f64; 7]; (w + 1) * (h + 1)];
    for y in 0..h { let mut row = [0.0f64; 7]; for x in 0..w { let i = y * w + x; if ok(i) { let f = p.feat(i); let gx = (f[3].abs() + f[4].abs() + f[5].abs()) / 3.0; let gy = (f[6].abs() + f[7].abs() + f[8].abs()) / 3.0; row[0] += gx as f64; row[1] += gy as f64; row[2] += (gx * gx + gy * gy) as f64; row[3] += 1.0; for k in 0..3 { row[4 + k] += p.c[i][k] as f64; } } for k in 0..7 { g[(y + 1) * (w + 1) + x + 1][k] = g[y * (w + 1) + x + 1][k] + row[k]; } } }
    let desc = |i: usize| -> [f32; 6] { let (x, y) = (i % w, i / w); let (x0, y0, x1, y1) = (x.saturating_sub(r), y.saturating_sub(r), (x + r + 1).min(w), (y + r + 1).min(h)); let mut s = [0.0f64; 7]; for k in 0..7 { s[k] = g[y1 * (w + 1) + x1][k] - g[y0 * (w + 1) + x1][k] - g[y1 * (w + 1) + x0][k] + g[y0 * (w + 1) + x0][k]; } let n = s[3].max(1.0); [(s[0] / n) as f32, (s[1] / n) as f32, (s[2] / n).sqrt() as f32, (s[4] / n) as f32, (s[5] / n) as f32, (s[6] / n) as f32] };
    let near: Vec<usize> = (0..w * h).filter(|&i| ok(i) && d[i] <= (size * 0.45).max(5.0)).collect(); if near.len() < 12 { return vec![0.0; w * h]; } let m = near.len().min(260); let l: Vec<[f32; 6]> = (0..m).map(|k| desc(near[(k * 2 + 1) * near.len() / (2 * m)])).collect();
    (0..w * h).map(|i| { if !ok(i) { return 0.0; } let a = desc(i); let mut s = 0.0; for b in &l { let mut e = 0.0; for k in 0..3 { let t = 2.4 * p.g + 0.4 * a[k].max(b[k]); e += ((a[k] - b[k]) / t).powi(2) + ((a[k + 3] - b[k + 3]) / 34.0).powi(2); } s += 1.0 / (1.0 + e * e); } -((0.02 + s / m as f32) / 1.02).ln() }).collect()
}

/// 둘레를 여덟 쪽으로 나누어, 쪽마다 가장 잘 이어지는 거리와 둘레 전체에 잘 맞는 거리를 고른다
fn shifts(p: &Pic, d: &[f32], typ: &[f32], size: f32) -> Shifts {
    let (w, h) = (p.w as i32, p.h as i32); let ring: Vec<usize> = (0..p.w * p.h).filter(|&i| p.hole[i] == 0 && !p.no[i] && d[i] <= (size * 0.22).clamp(2.5, 9.0)).collect(); let inn: Vec<usize> = (0..p.w * p.h).filter(|&i| p.hole[i] != 0).collect(); let (mut cx, mut cy) = (0.0, 0.0); for &i in &inn { cx += (i % p.w) as f32 / inn.len() as f32; cy += (i / p.w) as f32 / inn.len() as f32; }
    let mut part: Vec<Vec<usize>> = vec![vec![]; 8]; for &i in &ring { let a = ((i / p.w) as f32 - cy).atan2((i % p.w) as f32 - cx); part[(((a + std::f32::consts::PI) / std::f32::consts::TAU * 8.0) as usize).min(7)].push(i); }
    let pick = |l: &Vec<usize>, n: usize| -> Vec<(i32, i32, V3, usize)> { let m = l.len().min(n); (0..m).map(|k| { let i = l[(k * 2 + 1) * l.len() / (2 * m)]; ((i % p.w) as i32, (i / p.w) as i32, p.c[i], i) }).collect() }; let edge = |i: usize| -> f32 { let f = p.feat(i); f[3..].iter().map(|v| v * v).sum::<f32>().sqrt() }; let parts: Vec<Vec<(i32, i32, V3, usize)>> = part.iter().map(|l| { let mut o = pick(l, 34); let mut e = l.clone(); e.sort_by(|a, b| edge(*b).total_cmp(&edge(*a))); e.truncate((l.len() / 6).max(1)); o.extend(pick(&e, 14)); o }).collect(); let core = pick(&inn, 60);
    let mut best: Vec<Vec<(f32, i32, i32)>> = vec![vec![]; 9]; let gap = ((size * 0.06) as i32).max(1); let put = |l: &mut Vec<(f32, i32, i32)>, v: f32, dx: i32, dy: i32, many: usize| { if l.len() >= many && v >= l[l.len() - 1].0 { return; } if let Some(o) = l.iter().position(|q| (q.1 - dx).abs() <= gap && (q.2 - dy).abs() <= gap) { if l[o].0 <= v { return; } l.remove(o); } let z = l.partition_point(|q| q.0 < v); l.insert(z, (v, dx, dy)); l.truncate(many); };
    let (rx, ry) = ((w * 4) / 5, (h * 4) / 5); for dy in -ry..=ry { for dx in -rx..=rx { if dx * dx + dy * dy < 4 { continue; }
        /* 지울 자리의 절반은 채울 수 있어야 후보다 */ let mut got = 0; let mut ty = 0.0; for q in &core { if let Some(j) = p.src(q.0 + dx, q.1 + dy) { got += 1; ty += typ[j]; } } if got * 10 < core.len() * 3 { continue; } let ty = ty / got as f32;
        let mut all = 0.0; let mut cnt = 0; let mut miss = 0; for (z, l) in parts.iter().enumerate() { if l.len() < 5 { continue; } let (mut n, mut s, mut m) = (0.0f32, 0.0f32, [0.0f32; 3]); for q in l { let Some(j) = p.src(q.0 + dx, q.1 + dy) else { continue }; let c = p.c[j]; for k in 0..3 { let e = q.2[k] - c[k]; m[k] += e; s += e * e; } n += 1.0; } if n < l.len() as f32 * 0.8 { miss += 1; continue; } let mean = (m[0] * m[0] + m[1] * m[1] + m[2] * m[2]) / (n * n); let v = ((s / n - mean).max(0.0) + 0.12 * mean).sqrt() * p.g; all += v; cnt += 1; put(&mut best[z], v + 2.0 * ty, dx, dy, 6); }
        if cnt >= 4 && miss <= 2 { put(&mut best[8], all / cnt as f32 + 2.0 * ty + miss as f32, dx, dy, 14); } } }
    let mut o: Shifts = vec![(0, 0), (0, 0)]; let mut add = |q: &(f32, i32, i32)| { if !o.iter().skip(2).any(|s| (s.0 - q.1).abs() + (s.1 - q.2).abs() <= 1) { o.push((q.1, q.2)); } }; for q in best[8].iter().take(6) { add(q); } for k in 0..6 { for b in &best[..8] { if let Some(q) = b.get(k) { add(q); } } } for q in best[8].iter().skip(6) { add(q); } o
}

/// 조각마다 다른 빛을 이음매에서 펴 준다. e = 메운 색 − 옮겨 온 색
fn level(j: &Job, lab: &[u16], e: &mut [V3], turns: usize) {
    let p = j.p; let inn: Vec<usize> = (0..p.w * p.h).filter(|&i| p.hole[i] != 0 && lab[i] != 0).collect(); let col = |i: usize, a: usize| -> Option<V3> { if a == 1 { Some(p.base[i]) } else if a == 0 { Some(p.c[i]) } else { j.from(i, a).map(|q| p.s[q]) } };
    /* 이웃마다 (무게, 더할 값, 풀어야 할 이웃인가) */ let mut eq: Vec<([f32; 4], [V3; 4], [u32; 4])> = Vec::with_capacity(inn.len());
    for &i in &inn { let a = lab[i] as usize; let mine = col(i, a).unwrap_or(p.base[i]); let mut q = ([0.0f32; 4], [[0.0f32; 3]; 4], [u32::MAX; 4]); for (z, r) in j.around(i).into_iter().enumerate() { let Some(r) = r else { continue }; if p.hole[r] != 0 && lab[r] != 0 { let b = lab[r] as usize; q.0[z] = 1.0; q.2[z] = r as u32; if a == b { continue; } let your = col(r, b).unwrap_or(p.base[r]); let mut g = [0.0f32; 3]; let mut n = 0.0; for l in [a, b] { if let (Some(x), Some(y)) = (col(i, l), col(r, l)) { for k in 0..3 { g[k] += x[k] - y[k]; } n += 1.0; } } for k in 0..3 { q.1[z][k] = if n > 0.0 { g[k] / n } else { 0.0 } - (mine[k] - your[k]); } }
            else if !p.no[r] { let k0 = if p.hole[r] == 0 { p.s[r] } else { p.c[r] }; let (w, t) = match col(r, a) { Some(t) => (1.0, t), None => (0.15, mine) }; q.0[z] = w; for k in 0..3 { q.1[z][k] = k0[k] - t[k]; } } } eq.push(q); }
    calm(p, &inn, lab, &mut eq);
    /* 옆에 붙은 다른 물건의 색은 번지지 않게 한다. 둘레 대부분이 말하는 빛의 차이에서 멀리 벗어난 점은 거의 믿지 않는다 */ let mut l: [Vec<f32>; 3] = Default::default(); for q in &eq { for n in 0..4 { if q.0[n] == 1.0 && q.2[n] == u32::MAX { for k in 0..3 { l[k].push(q.1[n][k]); } } } }
    if l[0].len() >= 8 { let mid = |v: &mut Vec<f32>| -> f32 { let m = v.len() / 2; *v.select_nth_unstable_by(m, |a, b| a.total_cmp(b)).1 }; let c = [mid(&mut l[0]), mid(&mut l[1]), mid(&mut l[2])]; let mut d: Vec<f32> = eq.iter().flat_map(|q| (0..4).filter(|&n| q.0[n] == 1.0 && q.2[n] == u32::MAX).map(|n| far(q.1[n], c)).collect::<Vec<_>>()).collect(); let wide = 2.0 * (1.5 * mid(&mut d) + 7.0); for q in eq.iter_mut() { for n in 0..4 { if q.0[n] > 0.0 { let t = if q.2[n] == u32::MAX { far(q.1[n], c) } else { 0.6 * far(q.1[n], [0.0; 3]) }; q.0[n] *= (1.0 / (1.0 + (t / wide).powi(4))).max(1e-4); } } } }
    solve(p, &inn, &eq, e, turns);
}
/// 빛의 차이는 이음매를 따라 천천히 바뀐다. 가는 줄이 이음매에서 끝나는 점 하나가 둘레로 번지지 않게, 같은 두 조각이 만나는 가까운 점들의 가운데 값을 쓴다
fn calm(p: &Pic, inn: &[usize], lab: &[u16], eq: &mut [([f32; 4], [V3; 4], [u32; 4])]) {
    let mut at = vec![0u32; p.w * p.h]; for (z, &i) in inn.iter().enumerate() { at[i] = z as u32 + 1; } let old: Vec<([f32; 4], [V3; 4], [u32; 4])> = eq.to_vec(); let mut l: [Vec<f32>; 3] = Default::default();
    for (z, &i) in inn.iter().enumerate() { for n in 0..4 { let q = &old[z]; if q.0[n] == 0.0 { continue; } let out = q.2[n] == u32::MAX; let other = if out { u16::MAX } else { lab[q.2[n] as usize] }; if !out && other == lab[i] { continue; } for v in l.iter_mut() { v.clear(); }
        let (x, y) = ((i % p.w) as i32, (i / p.w) as i32); for v in (y - 6).max(0)..=(y + 6).min(p.h as i32 - 1) { for u in (x - 6).max(0)..=(x + 6).min(p.w as i32 - 1) { let j = v as usize * p.w + u as usize; if at[j] == 0 || lab[j] != lab[i] { continue; } let o = &old[at[j] as usize - 1]; for m in 0..4 { if o.0[m] != q.0[n] || (o.2[m] == u32::MAX) != out || (!out && lab[o.2[m] as usize] != other) { continue; } for k in 0..3 { l[k].push(o.1[m][k]); } } } }
        let m = l[0].len(); if m < 3 { continue; } for k in 0..3 { let v = &mut l[k]; v.sort_unstable_by(|a, b| a.total_cmp(b)); eq[z].1[n][k] = (v[(m - 1) / 2] + v[m / 2]) * 0.5; }
    } }
}
fn solve(p: &Pic, inn: &[usize], eq: &[([f32; 4], [V3; 4], [u32; 4])], e: &mut [V3], turns: usize) {
    for t in 0..turns { let om = if t < 4 { 1.0 } else { 1.88 }; for red in 0..2 { for (z, &i) in inn.iter().enumerate() { if (i % p.w + i / p.w) % 2 != red { continue; } let q = &eq[z]; let s = q.0[0] + q.0[1] + q.0[2] + q.0[3]; if s <= 0.0 { continue; } let mut v = [0.0f32; 3]; for n in 0..4 { if q.0[n] == 0.0 { continue; } let o = if q.2[n] != u32::MAX { e[q.2[n] as usize] } else { [0.0; 3] }; for k in 0..3 { v[k] += q.0[n] * (o[k] + q.1[n][k]); } } for k in 0..3 { e[i][k] += om * (v[k] / s - e[i][k]); } } } }
}

/// 화면 px(RGBA)에서 hole을 메운다. out: 메운 화면(RGBA, 알파 255 = 바꾼 곳, 128 = 그대로인 아는 곳, 0 = 사람이 가려 모르는 곳).
/// 돌려주는 값은 이음매 한 점의 평균 어긋남(0–255), 가져올 데가 없으면 음수. info: [조각 수, 둘레 색으로 메운 비율, 바꾼 점의 수]
pub fn fill(px: &[u8], w: usize, h: usize, hole: &[u8], no: &[u8], out: &mut [u8], info: &mut [f32]) -> f32 {
    let c0: Vec<V3> = (0..w * h).map(|i| [px[i * 4] as f32, px[i * 4 + 1] as f32, px[i * 4 + 2] as f32]).collect(); let ok: Vec<bool> = (0..w * h).map(|i| hole[i] == 0 && no[i] == 0).collect(); let mut long = lines::find(&c0, &ok, w, h); /* 벽돌·타일처럼 촘촘한 줄은 무늬다: 조각을 옮기면 저절로 이어진다 */ let den = lines::dense(&long, &ok, hole, w, h); if den > 0.022 && lines::even(&long) > 0.7 { long.clear(); }
    let mut l = vec![Pic { g: 0.8, w, h, s: lines::lift(&long, &c0, &ok, w, h), c: c0, hole: hole[..w * h].to_vec(), no: no[..w * h].iter().map(|&v| v != 0).collect(), base: vec![], ft: vec![] }];
    for i in 0..w * h { out[i * 4..i * 4 + 3].copy_from_slice(&px[i * 4..i * 4 + 3]); out[i * 4 + 3] = if no[i] != 0 { 0 } else { 128 }; } let count = |p: &Pic| p.hole.iter().filter(|&&v| v != 0).count(); if count(&l[0]) == 0 { return -1.0; }
    while count(l.last().unwrap()) > 3400 && l.last().unwrap().w.min(l.last().unwrap().h) >= 48 { let n = l.last().unwrap().half(); l.push(n); } for p in l.iter_mut() { p.soften(); let d = p.reach(); let n = (count(p) as f32).sqrt(); p.weigh(&d, (n * 0.3).max(4.0)); }
    let mut f = Flow::default(); let top = l.len() - 1; let (mut s, mut lab, mut e): (Shifts, Vec<u16>, Vec<V3>);
    { let p = &l[top]; let (mut x0, mut y0, mut x1, mut y1) = (p.w, p.h, 0, 0); for i in 0..p.w * p.h { if p.hole[i] != 0 { let (x, y) = (i % p.w, i / p.w); x0 = x0.min(x); x1 = x1.max(x); y0 = y0.min(y); y1 = y1.max(y); } } let size = ((x1 - x0 + 1) as f32 * (y1 - y0 + 1) as f32).sqrt(); let d = p.reach(); let typ = typical(p, &d, size); s = shifts(p, &d, &typ, size); let j = Job { p, s: &s, typ: &typ }; lab = vec![0u16; p.w * p.h]; let nodes: Vec<u32> = (0..p.w * p.h).filter(|&i| p.hole[i] != 0).map(|i| i as u32).collect(); /* 처음에는 저마다 가장 싼 조각 */ for &i in &nodes { lab[i as usize] = u16::MAX.min(1); } j.cut(&nodes, &mut lab, 4, &mut f); e = vec![[0.0; 3]; p.w * p.h]; level(&j, &lab, &mut e, 260); }
    for z in (0..top).rev() {
        let p = &l[z]; let q = &l[z + 1]; let up = |i: usize| -> usize { let (x, y) = (i % p.w, i / p.w); (y / 2).min(q.h - 1) * q.w + (x / 2).min(q.w - 1) };
        /* 쓰는 조각만 남긴다. 처음 내려올 때는 좋은 후보 스물도 데려와 통째로 다시 고른다. 가는 줄은 이 화면에서야 보인다 */ let again = z + 1 == top && count(p) <= 14000; let mut used: Vec<bool> = (0..s.len()).map(|a| again && a < 22).collect(); used[0] = true; used[1] = true; for i in 0..q.w * q.h { if q.hole[i] != 0 { used[lab[i] as usize] = true; } } let mut to = vec![0u16; s.len()]; let mut n: Shifts = vec![]; for a in 0..s.len() { if used[a] { to[a] = n.len() as u16; n.push((s[a].0 * 2, s[a].1 * 2)); } }
        let mut fine = vec![0u16; p.w * p.h]; let mut ne = vec![[0.0f32; 3]; p.w * p.h]; for i in 0..p.w * p.h { if p.hole[i] != 0 { fine[i] = to[lab[up(i)] as usize]; ne[i] = e[up(i)]; } }
        /* 거리를 한 화소씩 다듬는다: 아는 둘레에 닿은 조각부터, 그다음 이웃 조각에 맞춰서 */ let d = p.reach(); let mut ring: Vec<Vec<usize>> = vec![vec![]; n.len()]; let mut seam: Vec<Vec<(usize, u16)>> = vec![vec![]; n.len()]; { let t = Job { p, s: &n, typ: &[] }; for i in 0..p.w * p.h { if p.hole[i] == 0 { if d[i] <= 3.0 && !p.no[i] { let (x, y) = ((i % p.w) as i32, (i / p.w) as i32); let mut b = 0u16; let mut m = 9.0f32; for dy in -3i32..=3 { for dx in -3i32..=3 { let (u, v) = (x + dx, y + dy); if u < 0 || v < 0 || u >= p.w as i32 || v >= p.h as i32 { continue; } let k = v as usize * p.w + u as usize; if p.hole[k] != 0 && ((dx * dx + dy * dy) as f32) < m { m = (dx * dx + dy * dy) as f32; b = fine[k]; } } } if b > 1 { ring[b as usize].push(i); } } continue; } for r in t.around(i).into_iter().flatten() { if p.hole[r] != 0 && fine[r] != fine[i] && fine[i] > 1 && fine[r] != 1 { seam[fine[i] as usize].push((i, fine[r])); } } } }
        let mut order: Vec<usize> = (2..n.len()).collect(); order.sort_by_key(|&a| std::cmp::Reverse(ring[a].len())); let mut done = vec![false; n.len()]; done[0] = true;
        for a in order { let s0 = n[a]; let st = (ring[a].len() / 500).max(1); let mut best = (f32::INFINITY, s0); for dy in -1..=1 { for dx in -1..=1 { let mut t = n.clone(); t[a] = (s0.0 + dx, s0.1 + dy); let jb = Job { p, s: &t, typ: &[] }; let (mut v, mut c) = (0.0, 0.0f32); for &i in ring[a].iter().step_by(st) { v += jb.diff(i, a, 0); c += 1.0; } if c < 12.0 { for &(i, b) in seam[a].iter().take(600) { if done[b as usize] { v += jb.diff(i, a, b as usize); c += 1.0; } } } if c < 6.0 { continue; } v = v / c + 0.02 * (dx * dx + dy * dy) as f32; if v < best.0 { best = (v, t[a]); } } } n[a] = best.1; done[a] = true; }
        /* 이음매 가까이만 다시 고른다 */ let j = Job { p, s: &n, typ: &[] }; let mut near = vec![false; p.w * p.h]; let wide = if z == 0 { 2i32 } else { 3 }; for i in 0..p.w * p.h { if p.hole[i] == 0 { continue; } let bad = match fine[i] { 0 => p.hole[i] == 255 || p.no[i], 1 => false, a => j.from(i, a as usize).is_none() }; let edge = bad || j.around(i).into_iter().flatten().any(|r| p.hole[r] == 0 || fine[r] != fine[i]); if !edge { continue; } let (x, y) = ((i % p.w) as i32, (i / p.w) as i32); for v in (y - wide).max(0)..=(y + wide).min(p.h as i32 - 1) { for u in (x - wide).max(0)..=(x + wide).min(p.w as i32 - 1) { near[v as usize * p.w + u as usize] = true; } } }
        let nodes: Vec<u32> = (0..p.w * p.h).filter(|&i| p.hole[i] != 0 && (again || near[i])).map(|i| i as u32).collect(); let ty = if again { let n = (count(p) as f32).sqrt(); typical(p, &d, n) } else { vec![] }; Job { p, s: &n, typ: &ty }.cut(&nodes, &mut fine, 2, &mut f); level(&j, &fine, &mut ne, 60); s = n; lab = fine; e = ne;
    }
    let p = &l[0]; let j = Job { p, s: &s, typ: &[] }; let (mut sum, mut n, mut soft, mut all) = (0.0f64, 0.0f64, 0usize, 0usize); let mut used = vec![false; s.len()]; let mut pic = p.c.clone(); let mut put = vec![false; w * h];
    for i in 0..w * h { if p.hole[i] == 0 { continue; } let a = lab[i] as usize; if a == 0 { continue; } all += 1; used[a] = true; if a == 1 { soft += 1; } let c = if a == 1 { p.base[i] } else { j.from(i, a).map(|q| p.s[q]).unwrap_or(p.base[i]) }; for k in 0..3 { pic[i][k] = (c[k] + e[i][k]).clamp(0.0, 255.0); } put[i] = true; for r in j.around(i).into_iter().flatten() { if p.hole[r] == 0 { if !p.no[r] { sum += j.diff(r, a, 0) as f64; n += 1.0; } } else if lab[r] as usize != a { sum += 0.5 * j.seam(i, r, a, lab[r] as usize) as f64; n += 1.0; } } }
    /* 양쪽 끝이 맞는 긴 줄을 다시 잇는다 */ lines::draw(&long, &p.c, &ok, &p.hole, w, h, &put, &mut pic); for i in 0..w * h { if put[i] { for k in 0..3 { out[i * 4 + k] = pic[i][k].round() as u8; } out[i * 4 + 3] = 255; } }
    if info.len() >= 3 { info[0] = used.iter().filter(|&&v| v).count() as f32; info[1] = soft as f32 / all.max(1) as f32; info[2] = all as f32; } if n > 0.0 { (sum / n) as f32 } else { 0.0 }
}
#[no_mangle] pub unsafe extern "C" fn fill_in(px: *const u8, w: usize, h: usize, hole: *const u8, no: *const u8, out: *mut u8, info: *mut f32) -> f32 { fill(sl(px, w * h * 4), w, h, sl(hole, w * h), sl(no, w * h), slm(out, w * h * 4), slm(info, 3)) }

#[cfg(test)]
mod tests {
    use super::*; use crate::Rng;
    /// 작은 그물에서는 모든 나눔을 다 해 본 것과 같아야 한다
    #[test] fn cut_is_least() { let mut r = Rng(7); for t in 0..1500 { let n = 3 + t % 9; let mut f = Flow::default(); f.reset(n); let ex: Vec<i32> = (0..n).map(|_| (r.u() % 41) as i32 - 20).collect(); let mut l = vec![]; for p in 0..n { for q in p + 1..n { if r.u() % 3 == 0 { let (a, b) = ((r.u() % 15) as i32, (r.u() % 15) as i32); l.push((p, q, a, b)); f.edge(p, q, a, b); } } } for (p, &v) in ex.iter().enumerate() { f.give(p, v); } let mut s = vec![]; f.run(&mut s); let cost = |s: &dyn Fn(usize) -> bool| -> i32 { let mut v = 0; for p in 0..n { if s(p) { v += ex[p].max(0); } else { v += (-ex[p]).max(0); } } for &(p, q, a, b) in &l { if !s(p) && s(q) { v += a; } if s(p) && !s(q) { v += b; } } v }; let mine = cost(&|p| s[p]); let best = (0..1usize << n).map(|m| cost(&|p| m >> p & 1 == 1)).min().unwrap(); assert_eq!(mine, best, "{t}"); } }
    #[test] fn wall_with_window() { /* 밝기가 바뀌는 벽의 포스터를 지운다. 옆의 창문을 옮겨 오면 안 된다 */ let (w, h) = (320, 180); let mut r = Rng(3); let wall = |x: usize, y: usize| -> [f32; 3] { let l = 0.7 + 0.5 * x as f32 / 320.0; let seam = if x % 46 < 2 { 0.55 } else { 1.0 }; [90.0 * l * seam, (70.0 + y as f32 * 0.1) * l * seam, 130.0 * l * seam] }; let mut px = vec![255u8; w * h * 4]; let mut hole = vec![0u8; w * h]; for y in 0..h { for x in 0..w { let mut c = wall(x, y); if (120..165).contains(&x) && (50..100).contains(&y) { c = [240.0, 230.0, 60.0]; } if (240..300).contains(&x) && (40..110).contains(&y) { let g = (x - 240) % 20 < 2 || (y - 40) % 18 < 2; c = if g { [30.0; 3] } else { [150.0, 170.0, 175.0] }; } for k in 0..3 { px[(y * w + x) * 4 + k] = (c[k] + r.n() * 1.5).clamp(0.0, 255.0) as u8; } if (112..173).contains(&x) && (42..108).contains(&y) { hole[y * w + x] = if (118..167).contains(&x) && (48..102).contains(&y) { 255 } else { 120 }; } } }
        let mut out = vec![0u8; w * h * 4]; let mut info = [0.0f32; 3]; let e = fill(&px, w, h, &hole, &vec![0; w * h], &mut out, &mut info); let (mut s, mut n) = (0.0, 0.0); for y in 42..108 { for x in 112..173 { let t = wall(x, y); for k in 0..3 { s += (out[(y * w + x) * 4 + k] as f32 - t[k]).abs(); n += 1.0; } } } println!("이음매 {e:.2} 조각 {} 벽과의 차이 {:.2}", info[0], s / n); assert!(s / n < 4.0, "{}", s / n); assert!(info[1] < 0.05); }
}
