/** 나만의 효과 본보기: 베껴서 고쳐 쓰는 출발점 */
export interface Sample { id: string; say: string; src: string }
export const SAMPLES: Sample[] = [
  { id: 'wave', say: '박 첫머리에 화면이 출렁입니다', src: `// @이름 박자 물결
// @조절1 출렁임 0.4
// @조절2 촘촘함 0.3
let 흔들림 = sin(uv.y * mix(6, 60, p2) + t * 6) * hit * p1 * 0.08
return tex(uv + vec2f(흔들림, 0))` },
  { id: 'flash', say: '여덟 박 가운데 하나와 다섯에 색이 번쩍입니다', src: `// @이름 하나·다섯 번쩍
// @조절1 세기 0.7
// @색1 빛깔 #ff8468
var c = tex(uv).rgb
if (count == 1 || count == 5) { c += c1 * hit * p1 }
return c` },
  { id: 'kaleido', say: '화면을 접어 만화경을 만듭니다', src: `// @이름 만화경
// @조절1 조각 수 0.35
// @조절2 도는 빠르기 0.3
let q = (uv - 0.5) * vec2f(size.x / size.y, 1)
let 조각 = 6.2832 / floor(mix(3, 13, p1))
var a = atan2(q.y, q.x) + t * p2
a = abs(a % 조각 - 조각 * 0.5)
let r = length(q)
let z = vec2f(cos(a), sin(a)) * r
return tex(vec2f(z.x / size.x * size.y, z.y) + 0.5)` },
  { id: 'heat', say: '밝기를 온도처럼 칠합니다', src: `// @이름 열화상
// @조절1 진하기 1
let c = tex(uv).rgb
let k = saturate(luma(c) * 1.15)
let 온도 = hsv(vec3f(0.72 - k * 0.72, 0.9, 0.25 + k * 0.9))
return mix(c, 온도, p1)` },
  { id: 'alone', say: '사람만 색을 남기고 뒤는 잿빛으로 가라앉힙니다', src: `// @이름 나만 또렷하게
// @조절1 뒤 어둡게 0.45
// @조절2 테두리 빛 0.6
// @색1 테두리 #68dac7
let c = tex(uv).rgb
let m = body(uv)
let 뒤 = vec3f(luma(c)) * (1 - p1)
let 곁 = body(uv + vec2f(4, 0) / size) + body(uv - vec2f(4, 0) / size) + body(uv + vec2f(0, 4) / size) + body(uv - vec2f(0, 4) / size)
let 선 = saturate(곁 * 0.5) * (1 - m)
return mix(뒤, c, m) + c1 * 선 * p2` },
  { id: 'ghost', say: '조금 전 움직임이 빛으로 남습니다', src: `// @이름 빛 잔상
// @조절1 남는 정도 0.7
// @색1 빛깔 #7fb2ff
// @잔상 0.16
let c = tex(uv).rgb
let 전 = old(uv).rgb
let 지난 = max(전 - c, vec3f(0))
return c + 지난 * mix(vec3f(1), c1 * 2, 0.7) * p1` },
  { id: 'halftone', say: '굵은 점으로 찍은 잡지처럼 만듭니다', src: `// @이름 잡지 망점
// @조절1 점 크기 0.35
// @색1 종이 #fff4e2
let 칸 = mix(6, 40, p1)
let q = rot(uv * size, 0.5) / 칸
let k = luma(tex(rot((floor(q) + 0.5) * 칸, -0.5) / size).rgb)
let d = length(fract(q) - 0.5)
let 점 = smoothstep(0.02, -0.02, d - (1 - k) * 0.72)
return mix(c1, tex(uv).rgb * 0.35, 점)` },
  { id: 'swirl', say: '한 점을 가운데로 화면이 휘감깁니다', src: `// @이름 소용돌이
// @조절1 감기는 정도 0.5
// @조절2 넓이 0.6
let q = (uv - 0.5) * vec2f(size.x / size.y, 1)
let r = length(q)
let 힘 = smoothstep(mix(0.1, 0.9, p2), 0, r)
let z = rot(q, 힘 * (p1 - 0.5) * 8 * (0.6 + hit * 0.4))
return tex(vec2f(z.x * size.y / size.x, z.y) + 0.5)` },
  { id: 'blocks', say: '박마다 다른 조각이 어긋납니다', src: `// @이름 박자 조각
// @조절1 어긋남 0.4
// @조절2 조각 크기 0.5
let 칸 = floor(uv * mix(24, 4, p2))
let 제비뽑기 = rand(칸 + floor(t * 2) * 7 + count)
var q = uv
if (제비뽑기 > 0.7) { q.x += (rand(칸 + 3) - 0.5) * p1 * 0.4 * hit }
let c = tex(q)
return vec4f(tex(q + vec2f(p1 * hit * 0.012, 0)).r, c.g, tex(q - vec2f(p1 * hit * 0.012, 0)).b, c.a)` },
  { id: 'blur', say: '가운데에서 밖으로 빛이 뻗어 나갑니다', src: `// @이름 뻗는 빛
// @조절1 길이 0.45
// @조절2 문턱 0.55
var 빛 = vec3f(0)
for (var i = 0; i < 24; i++) {
  let 색 = tex(mix(uv, vec2f(0.5, 0.45), i / 24 * p1)).rgb
  빛 += 색 * smoothstep(p2, 1, luma(색)) * (1 - i / 24)
}
return tex(uv).rgb + 빛 / 9` },
];
