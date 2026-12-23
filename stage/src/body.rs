//! 인체 모형: MakeHuman 기본 형상(CC0)과 뼈대, 관절 가중치
use crate::math::*; use std::{collections::HashMap, fs, path::Path};
/// 움직임 자료의 관절 이름(CMU BVH). 부모가 먼저 나온다.
pub const J: [&str; 22] = ["Hips", "LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToeBase", "RightUpLeg", "RightLeg", "RightFoot", "RightToeBase", "LowerBack", "Spine", "Spine1", "Neck", "Neck1", "Head", "LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "RightShoulder", "RightArm", "RightForeArm"];
pub const RHAND: usize = 22; pub const NJ: usize = 23;
pub const PARENT: [i32; NJ] = [-1, 0, 1, 2, 3, 0, 5, 6, 7, 0, 9, 10, 11, 12, 13, 11, 15, 16, 17, 11, 19, 20, 21];
/// 관절마다 뼈가 향하는 다음 관절(-1이면 몸통처럼 방향을 맞추지 않는다)
const NEXT: [i32; NJ] = [-1, 2, 3, 4, -2, 6, 7, 8, -2, -1, -1, -1, -1, -1, -1, -1, 17, 18, -2, -1, 21, 22, -2];
pub fn joint(n: &str) -> Option<usize> { if n == "RightHand" { Some(RHAND) } else { J.iter().position(|x| *x == n) } }
/// 모형 뼈 이름 → 관절
fn map(b: &str) -> usize {
    let (s, r) = if let Some(x) = b.strip_suffix(".L") { (x, 0) } else if let Some(x) = b.strip_suffix(".R") { (x, 1) } else { (b, 2) }; let p = |l: usize, rr: usize| if r == 1 { rr } else { l };
    if s.starts_with("upperleg") { p(1, 5) } else if s.starts_with("lowerleg") { p(2, 6) } else if s == "foot" { p(3, 7) } else if s.starts_with("toe") { p(4, 8) } else if s.starts_with("clavicle") || s.starts_with("shoulder") { p(15, 19) } else if s.starts_with("upperarm") { p(16, 20) } else if s.starts_with("lowerarm") { p(17, 21) } else if s.starts_with("wrist") || s.starts_with("metacarpal") || s.starts_with("finger") { p(18, RHAND) }
    else { match s { "root" | "pelvis" => 0, "spine05" | "spine04" => 9, "spine03" => 10, "spine02" | "spine01" | "breast" => 11, "neck01" | "neck02" => 12, "neck03" => 13, _ => 14 } }
}
/// 관절 자리로 쓰는 모형 뼈의 머리
const HEADS: [&str; NJ] = ["root", "upperleg01.L", "lowerleg01.L", "foot.L", "toe2-1.L", "upperleg01.R", "lowerleg01.R", "foot.R", "toe2-1.R", "spine05", "spine03", "spine02", "neck01", "neck03", "head", "clavicle.L", "upperarm01.L", "lowerarm01.L", "wrist.L", "clavicle.R", "upperarm01.R", "lowerarm01.R", "wrist.R"];
#[derive(Clone, Copy, PartialEq, Debug)] pub enum Part { Skin, Suit, Hair, Eye }
pub struct Base { pub v: Vec<V3>, pub tri: Vec<([u32; 3], Part)>, w: Vec<Vec<(u8, f32)>>, joints: Vec<Vec<usize>>, tails: [Vec<usize>; NJ], dir: std::path::PathBuf }
pub struct Body { pub v: Vec<V3>, pub tri: Vec<([u32; 3], Part)>, pub w: Vec<[(u8, f32); 4]>, pub p: [V3; NJ], pub tip: [V3; NJ], pub rest: Vec<V3>, pub h: f32, pub src: Vec<u32>, /** 옷 띠: 0 윗옷 1 바지 2 신발 3 살 */ pub zone: Vec<u8> }
impl Base {
    pub fn load(dir: &Path) -> Base {
        let t = fs::read_to_string(dir.join("3dobjs/base.obj")).expect("base.obj"); let mut v = vec![]; let mut tri = vec![]; let mut part = None;
        for l in t.lines() { let mut i = l.split_ascii_whitespace(); match i.next() { Some("v") => { let f: Vec<f32> = i.map(|x| x.parse().unwrap()).collect(); v.push(v3(f[0], f[1], f[2])); } Some("g") => { part = match i.next().unwrap_or("") { "body" => Some(Part::Skin), "helper-tights" => Some(Part::Suit), "helper-hair" => Some(Part::Hair), "helper-l-eye" | "helper-r-eye" => Some(Part::Eye), _ => None }; } Some("f") => if let Some(p) = part { let f: Vec<u32> = i.map(|x| x.split('/').next().unwrap().parse::<u32>().unwrap() - 1).collect(); for k in 1..f.len() - 1 { tri.push(([f[0], f[k], f[k + 1]], p)); } }, _ => {} } }
        let r: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("rigs/default.mhskel")).unwrap()).unwrap(); let jt = |b: &str, e: &str| -> Vec<usize> { let n = r["bones"][b][e].as_str().unwrap(); r["joints"][n].as_array().unwrap().iter().map(|x| x.as_u64().unwrap() as usize).collect() };
        let joints = HEADS.iter().map(|b| jt(b, "head")).collect(); let tl = |i: usize| match i { 4 => jt("toe2-3.L", "tail"), 8 => jt("toe2-3.R", "tail"), 18 => jt("finger3-1.L", "head"), 22 => jt("finger3-1.R", "head"), 14 => jt("head", "tail"), _ => jt(HEADS[i], "tail") };
        let ww: serde_json::Value = serde_json::from_str(&fs::read_to_string(dir.join("rigs/default_weights.mhw")).unwrap()).unwrap(); let mut w = vec![vec![]; v.len()]; for (b, l) in ww["weights"].as_object().unwrap() { let j = map(b) as u8; for e in l.as_array().unwrap() { let (i, x) = (e[0].as_u64().unwrap() as usize, e[1].as_f64().unwrap() as f32); let q: &mut Vec<(u8, f32)> = &mut w[i]; if let Some(z) = q.iter_mut().find(|z| z.0 == j) { z.1 += x; } else { q.push((j, x)); } } }
        Base { v, tri, w, joints, tails: std::array::from_fn(tl), dir: dir.to_path_buf() }
    }
    fn target(&self, n: &str, k: f32, v: &mut [V3]) { for l in fs::read_to_string(self.dir.join("targets/macrodetails").join(format!("{n}.target"))).expect(n).lines() { if l.starts_with('#') { continue; } let mut i = l.split_ascii_whitespace(); if let Some(a) = i.next() { let a: usize = a.parse().unwrap(); let f: Vec<f32> = i.map(|x| x.parse().unwrap()).collect(); v[a] += v3(f[0], f[1], f[2]) * k; } } }
    /// 체형을 정해 한 사람을 만든다. tall: -1..1, loose: 옷의 넉넉함(m)
    pub fn body(&self, race: &str, sex: &str, tall: f32, slim: f32, loose: f32) -> Body {
        let mut v = self.v.clone(); self.target(&format!("{race}-{sex}-young"), 1.0, &mut v); self.target(&format!("universal-{sex}-young-averagemuscle-averageweight"), 1.0, &mut v); self.target(&format!("universal-{sex}-young-averagemuscle-minweight"), slim, &mut v); self.target(&format!("proportions/{sex}-young-averagemuscle-averageweight-idealproportions"), 0.6, &mut v); self.target(&format!("height/{sex}-young-averagemuscle-averageweight-{}height", if tall > 0.0 { "max" } else { "min" }), tall.abs(), &mut v);
        for p in &mut v { *p = *p * 0.1; } let at = |l: &Vec<usize>| l.iter().fold(v3(0.0, 0.0, 0.0), |a, i| a + v[*i]) * (1.0 / l.len() as f32); let p: [V3; NJ] = std::array::from_fn(|i| at(&self.joints[i])); let tip: [V3; NJ] = std::array::from_fn(|i| at(&self.tails[i]));
        // 옷을 몸에서 띄운다: 바지는 아래로 갈수록 넉넉하게
        let mut n = vec![v3(0.0, 0.0, 0.0); v.len()]; for (t, _) in &self.tri { let [a, b, c] = t.map(|i| v[i as usize]); let m = (b - a).cross(c - a); for i in t { n[*i as usize] += m; } }
        let lo = v.iter().zip(&n).filter(|x| x.1.len() > 0.0).map(|x| x.0.y).fold(f32::MAX, f32::min); let (ankle, knee, hip, waist, elbow) = (p[3].y, p[2].y, p[1].y, (p[9].y + p[1].y) * 0.5 + 0.03, p[17]); let mut is = vec![false; v.len()]; for (t, q) in &self.tri { if *q == Part::Suit { for i in t { is[*i as usize] = true; } } }
        let mut zone = vec![3u8; v.len()]; for i in 0..v.len() { if !is[i] { continue; } let q = v[i]; let main = self.w[i].iter().fold((0u8, 0f32), |a, b| if b.1 > a.1 { *b } else { a }).0 as usize; let arm = matches!(main, 16 | 17 | 18 | 20 | 21 | 22); let (z, o) = if arm { let k = ((q - p[if main < 19 { 16 } else { 20 }]).len() / (elbow - p[16]).len()).min(2.0); if k < 0.92 { (0, loose * (0.8 + 0.5 * k)) } else { (3, -0.004) } } else if q.y < ankle + 0.035 { (2, 0.009) } else if q.y < waist { let k = ((hip - q.y) / (hip - knee)).clamp(0.0, 1.6); (1, loose * (0.55 + 0.65 * k)) } else if q.y > p[12].y - 0.012 && (q.x.abs()) < 0.075 { (3, -0.004) } else { (0, loose * 0.8 + 0.004) }; zone[i] = z; v[i] += n[i].norm() * o; }
        for p in &mut v { p.y -= lo; } let p = p.map(|q| v3(q.x, q.y - lo, q.z)); let tip = tip.map(|q| v3(q.x, q.y - lo, q.z));
        // 옷에 가려지는 살은 그리지 않는다: 머리·목·손·아래팔만 남긴다. 신발과 바지는 옷 쪽에서 나온다.
        let mut tri = vec![]; for (t, q) in &self.tri { let keep = match q { Part::Skin => t.iter().all(|i| { let i = *i as usize; let m = self.w[i].iter().fold((0u8, 0f32), |a, b| if b.1 > a.1 { *b } else { a }).0 as usize; matches!(m, 12 | 13 | 14 | 17 | 18 | 21 | 22) || (matches!(m, 16 | 20) && (v[i] - p[m]).len() > 0.8 * (p[m + 1] - p[m]).len()) || (m == 11 && v[i].y > p[12].y - 0.06 && v[i].x.abs() < 0.12) }), Part::Suit => !t.iter().all(|i| zone[*i as usize] == 3), _ => true }; if keep { tri.push((*t, *q)); } }
        let mut used = vec![u32::MAX; v.len()]; let mut src = vec![]; for (t, _) in &mut tri { for i in t.iter_mut() { if used[*i as usize] == u32::MAX { used[*i as usize] = src.len() as u32; src.push(*i); } *i = used[*i as usize]; } }
        let w = src.iter().map(|i| { let mut q = self.w[*i as usize].clone(); q.sort_by(|a, b| b.1.total_cmp(&a.1)); q.truncate(4); let s: f32 = q.iter().map(|x| x.1).sum(); let mut o = [(0u8, 0f32); 4]; for (k, x) in q.iter().enumerate() { o[k] = (x.0, x.1 / s); } o }).collect(); let vv: Vec<V3> = src.iter().map(|i| v[*i as usize]).collect(); let h = vv.iter().map(|q| q.y).fold(0.0, f32::max); let zone = src.iter().map(|i| zone[*i as usize]).collect();
        Body { rest: vv.clone(), v: vv, tri, w, p, tip, h, src, zone }
    }
}
impl Body { pub fn waist(&self) -> f32 { (self.p[9].y + self.p[1].y) * 0.5 + 0.03 } }
/// 쉬는 자세의 뼈 방향을 움직임 자료의 방향에 맞추는 회전. 팔다리는 위에서부터 이어서 맞춰 비틀림이 생기지 않게 한다.
pub fn align(b: &Body, dirs: &[V3; NJ]) -> [Q; NJ] { let mut o = [Q::I; NJ]; for i in 0..NJ { if NEXT[i] == -1 { continue; } let up = PARENT[i] as usize; let k = if NEXT[up] != -1 { o[up] } else { Q::I }; let d = if NEXT[i] == -2 { b.tip[i] - b.p[i] } else { b.p[NEXT[i] as usize] - b.p[i] }; o[i] = Q::between(k.rot(d), dirs[i]) * k; } o }
pub fn pose(b: &Body, al: &[Q; NJ], root: V3, r: &[Q; NJ]) -> ([V3; NJ], [Q; NJ]) { let mut p = [root; NJ]; let q: [Q; NJ] = std::array::from_fn(|i| r[i] * al[i]); for i in 1..NJ { let u = PARENT[i] as usize; p[i] = p[u] + q[u].rot(b.p[i] - b.p[u]); } (p, q) }
pub fn skin(b: &Body, p: &[V3; NJ], q: &[Q; NJ], out: &mut Vec<V3>) { let m: Vec<([V3; 3], V3)> = (0..NJ).map(|i| { let r = q[i].mat(); let c = b.p[i]; (r, p[i] - (r[0] * c.x + r[1] * c.y + r[2] * c.z)) }).collect(); out.clear(); out.extend(b.v.iter().zip(&b.w).map(|(v, w)| { let mut o = v3(0.0, 0.0, 0.0); for (j, k) in w { if *k > 0.0 { let (r, t) = &m[*j as usize]; o += (r[0] * v.x + r[1] * v.y + r[2] * v.z + *t) * *k; } } o })); }
#[allow(dead_code)] pub fn names() -> HashMap<&'static str, usize> { let mut m: HashMap<_, _> = J.iter().enumerate().map(|(i, n)| (*n, i)).collect(); m.insert("RightHand", RHAND); m }
