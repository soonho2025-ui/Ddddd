/** 넣어 둔 것을 도로 빼는 말(N21). "자막 지워 줘", "뼈대 이제 없애", "박자마다 번쩍이는 거 빼 줘"가 무엇을 가리키는지와, 그것이 문서에 어떤 갈래로 놓이는지를 적은 표.
 *  갈래 이름은 src/core/off.ts의 것과 같다: fx:종류(그림 효과) · gn:종류(글자·도형처럼 만들어 넣은 클립) · mk:종류(오려 내는 마스크) · tr(전환) · ax:종류(소리 효과) · au:종류(소리 손질) · sfx:이름(효과음) · nm:이름(클립의 이름) · ov(겹쳐 놓은 영상) · tf(카메라 움직임) · pane(나눈 칸) · mark:종류(표시). 끝이 *면 앞이 같은 것 모두. */
export interface Off { id: string; /** 이것을 가리키는 말(빈칸 없이) */ w: string; n: string; has: string[]; /** 없으면 대신 찾아볼 것 */ else?: string; /** 이미 있는 동작으로 뺀다 */ do?: [string, Record<string, unknown>?]; /** 이 말은 다른 일을 뜻하기도 한다(흔들림 없애 줘 = 넣은 흔들림을 빼거나, 찍힌 흔들림을 바로잡거나). 넣어 둔 것이 있을 때만 뺀다 */ maybe?: true; /** "원래대로·다시 보이게"라고도 하는 것 */ back?: string }
const WORDS = ['gn:title', 'gn:lyrics', 'gn:lower', 'gn:count', 'gn:write'];
/** 앞에 있을수록 먼저 알아듣는다. */
export const OFFS: Off[] = [
  // 글자와 그림
  { id: 'name', w: '이름(?:표|자막|들)?|소개자막|로워서드|네임(?:택|텍)', n: '이름표', has: ['nm:이름표', 'gn:lower'] },
  { id: 'cap', w: '자막|가사(?!람)|캡션', n: '자막', has: ['gn:lyrics', 'gn:title.cap'], else: 'text' },
  { id: 'title', w: '제목|타이틀', n: '제목', has: ['gn:title.big'], else: 'text' },
  { id: 'count', w: '카운트|박자?숫자|숫자|원투쓰리', n: '박자 숫자', has: ['gn:count'] },
  { id: 'write', w: '손글씨|손으로쓴(?:거|글씨)?', n: '손글씨', has: ['gn:write'] },
  { id: 'draw', w: '낙서|그린(?:거|그림)|필기|판서|그림(?!자)', n: '그림', has: ['gn:draw'] },
  { id: 'bar', w: '진행(?:바|막대|률|상황)|프로그레스(?:바)?|남은시간', n: '진행 막대', has: ['gn:progress'] },
  { id: 'wave', w: '파형|비주얼라이저|스펙트럼|(?:소리|음악)막대|막대', n: '음악 막대', has: ['gn:bars'] },
  { id: 'arrow', w: '화살표|설명선|콜아웃|말풍선|설명(?!서)', n: '설명 화살표', has: ['gn:callout'] },
  { id: 'shape', w: '도형|별|동그라미|하트|네모|고리|스티커|이모지', n: '도형', has: ['gn:shape'] },
  { id: 'text', w: '글자|글씨|텍스트|문구|문장|글(?=을|은|도|만|다|전부|모두|싹|지|없|빼|꺼)', n: '글자', has: WORDS },
  // 춤 표시
  { id: 'bones', w: '뼈대|스켈레톤|관절|골격', n: '뼈대', has: ['gn:bones'] },
  { id: 'steps', w: '발자국|발번호|스텝(?:번호|순서|표시)|디딘(?:자리|곳)', n: '발 디딘 자리', has: ['gn:steps'] },
  { id: 'path', w: '동선|발자취|이동(?:경로|선)|걸어간(?:길|선)', n: '걸어간 길', has: ['gn:path'] },
  { id: 'plan', w: '대형(?:도|그림|표)?|포메이션(?:그림|표)?|위에서본(?:거|그림)?', n: '대형도', has: ['gn:plan'] },
  { id: 'trail', w: '네온(?:선|줄|라인|궤적)|빛줄기|(?:손끝|발끝|손|발)?궤적|라이트페인팅|(?:손|발)끝(?:빛|선)|꼬리', n: '빛줄기', has: ['fx:trail'] },
  { id: 'twin', w: '분신|클론|도플갱어|복제(?:인간|한사람)', n: '분신', has: ['fx:clones', 'nm:분신'] },
  { id: 'rim', w: '후광|아우라|오라|림라이트|(?:사람|테두리|외곽)(?:에)?(?:빛|네온)|테두리', n: '테두리 빛', has: ['fx:rim', 'fx:outline'] },
  { id: 'spot', w: '스포트라이트|스포트|핀(?:조명|라이트)', n: '스포트라이트', has: ['fx:exposure@ellipse', 'fx:exposure@ellipse!'] },
  { id: 'beams', w: '무대조명|레이저|빔(?:조명)?|조명빔', n: '무대 조명', has: ['fx:beams'] },
  { id: 'mosaic', w: '모자이크|얼굴가린(?:거|것)|얼굴가리개', n: '모자이크', has: ['fx:pixelate@face', 'fx:gaussian@face'], else: 'pixel', back: '얼굴(?:들)?' },
  { id: 'pixel', w: '도트|픽셀(?:효과)?', n: '도트 효과', has: ['fx:pixelate'] },
  { id: 'bg', w: '배경(?:효과|흐림|블러|흐린(?:거|것)|흐리게한(?:거|것)|바꾼(?:거|것)|색|그림)|아웃포커스|아웃포커싱|보케', n: '배경 효과', has: ['fx:bokeh', 'fx:dof', 'gn:backdrop', 'gn:solid', 'nm:새 배경', 'fx:exposure@person!', 'fx:gaussian@person!', 'mk:person'], back: '배경' },
  { id: 'gone', w: '(?:지운|없앤|가린)(?:사람|멤버|댄서)', n: '사람 지우기', has: ['fx:plate.gone', 'fx:plate.only', 'fx:gaussian@person', 'fx:exposure@person'], back: '(?:지운|없앤|가린|나머지|다른)?(?:사람|멤버|댄서|친구)(?:들)?' },
  // 화면 효과
  { id: 'flash', w: '번쩍(?:임|이는(?:거|것|효과)?|거리는(?:거|것)?|번쩍|효과)|플래시|섬광|반짝임', n: '번쩍임', has: ['fx:flash'] },
  { id: 'shake', w: '흔들림(?:효과)?|흔들리는(?:거|것|효과)|흔드는(?:거|것|효과)|셰이크|진동', n: '흔들림', has: ['fx:shake'], maybe: true },
  { id: 'punch', w: '줌펀치|펀치(?:줌)?|(?:박자|비트)줌|커졌다(?:작아)?지는(?:거|것)|커지는(?:거|것|효과)|튀는(?:거|것|효과)', n: '박자 줌', has: ['fx:punch'] },
  { id: 'bounce', w: '바운스|들썩(?:임|이는(?:거|것))', n: '들썩임', has: ['fx:bounce'] },
  { id: 'echo', w: '잔상(?:효과)?|모션에코', n: '잔상', has: ['fx:echo', 'fx:strobe'] },
  { id: 'shadow', w: '그림자', n: '그림자', has: ['fx:shadow'] },
  { id: 'reflect', w: '(?:바닥)?(?:반사|비친(?:거|것|모습)|비침)', n: '바닥에 비친 모습', has: ['fx:reflect'] },
  { id: 'glow', w: '글로우|빛번짐|뽀샤시|블룸|몽환(?:효과)?', n: '빛 번짐', has: ['fx:glow', 'fx:halation'] },
  { id: 'glitch', w: '글리치', n: '글리치', has: ['fx:glitch', 'fx:rgbsplit', 'fx:datamosh'] },
  { id: 'vhs', w: 'vhs|비디오테이프(?:효과)?|캠코더(?:효과)?|레트로(?:효과)?', n: '옛날 비디오 효과', has: ['fx:vhs'] },
  { id: 'vignette', w: '비네(?:트|팅)|가장자리(?:그늘|어두운(?:거|것)|어둠)', n: '가장자리 어둠', has: ['fx:vignette'] },
  { id: 'grain', w: '(?:필름)?그레인|필름(?:알갱이|입자)', n: '필름 알갱이', has: ['fx:grain'] },
  { id: 'party', w: '불꽃|스파크|파티클|입자|반짝이|색종이|꽃가루|콘페티|폭죽|꽃잎|벚꽃|눈(?:꽃|송이|내리는(?:거|것))', n: '입자', has: ['fx:particles'] },
  { id: 'fog', w: '안개|연기|스모그|포그|드라이아이스|스모크', n: '안개', has: ['fx:fog'] },
  { id: 'wavefx', w: '충격파|파동|파장', n: '충격파', has: ['fx:shockwave'] },
  { id: 'lines', w: '스피드라인|속도선|집중선', n: '속도선', has: ['fx:speedlines'] },
  { id: 'fold', w: '만화경|거울효과|데칼코마니', n: '거울 효과', has: ['fx:kaleido', 'fx:mirror'] },
  { id: 'print', w: '망점|만화(?:효과|느낌)|팝아트|포스터효과', n: '그림체 효과', has: ['fx:halftone', 'fx:posterize'] },
  { id: 'ripple', w: '물결|일렁임|일렁이는(?:거|것)', n: '물결', has: ['fx:ripple'] },
  { id: 'mblur', w: '모션블러|블러|흐림(?:효과)?', n: '흐림', has: ['fx:motionblur', 'fx:dirblur', 'fx:zoomblur', 'fx:spinblur', 'fx:gaussian', 'fx:bokeh', 'fx:dof'] },
  { id: 'dim', w: '(?:흐린|흐려진|뿌연)(?:거|것|효과)', n: '흐림', has: ['fx:motionblur', 'fx:dirblur', 'fx:zoomblur', 'fx:spinblur', 'fx:gaussian', 'fx:bokeh', 'fx:dof'], maybe: true },
  { id: 'bw', w: '흑백(?:효과|필터)?|무채색', n: '흑백', has: ['fx:bw', 'fx:bw@person!'] },
  { id: 'outline', w: '윤곽선|스케치(?:효과)?', n: '윤곽선', has: ['fx:outline'] },
  { id: 'look', w: '필터|(?<!얼)룩(?:업테이블)?|\\blut\\b|색표|색감(?:효과)?|영화(?:느낌|톤|색감)|네온색|노을(?:빛)?|빈티지(?:느낌)?', n: '분위기 색', has: ['fx:look', 'fx:lut'], else: 'style' },
  { id: 'style', w: '(?:꾸민|꾸밈)효과', n: '꾸민 효과', has: ['fx:bw', 'fx:vhs', 'fx:halftone', 'fx:posterize', 'fx:pixelate', 'fx:outline', 'fx:glitch', 'fx:rgbsplit', 'fx:datamosh', 'fx:kaleido', 'fx:mirror', 'fx:grain', 'fx:splittone', 'fx:glow', 'fx:halation'] },
  { id: 'relight', w: '(?:옆|추가|넣은|가상)?조명(?:효과)?', n: '넣은 조명', has: ['fx:relight', 'fx:beams', 'fx:exposure@ellipse', 'fx:exposure@ellipse!'] },
  { id: 'light', w: '빛(?:효과)?|불빛|네온(?:효과|사인)?', n: '빛 효과', has: ['fx:rim', 'fx:trail', 'fx:glow', 'fx:halation', 'fx:beams', 'fx:relight', 'fx:flash'], else: 'look' },
  { id: 'steady', w: '흔들림보정|손떨림보정|안정화|스태빌라이저', n: '흔들림 보정', has: ['fx:stab', 'fx:stabsim', 'fx:stabpersp', 'fx:stabgyro', 'fx:camlock'] },
  { id: 'key', w: '크로마키', n: '크로마키', has: ['mk:chroma', 'fx:chroma'] },
  { id: 'mask', w: '마스크|오려낸(?:거|것)|누끼', n: '마스크', has: ['mk:*'], do: ['mask.off'] },
  // 빠르기 (말끝을 고르면 멈춘 → 멈춰, 느린 → 느리, 빨라진 → 빠르진이 된다)
  { id: 'freeze', w: '정지(?:화면|장면|된(?:화면|장면|거|것|데|곳|부분|구간)|시킨(?:화면|장면|거|것|데|곳|부분|구간))|멈[춘춰](?:화면|장면|거|것|데|곳|부분|구간)|멈춰(?:둔|놓은|있는)(?:화면|장면|거|것|데|곳|부분|구간)|멈춤(?:화면|효과)?|프리즈(?:프레임)?', n: '멈춘 장면', has: ['time:freeze'], do: ['speed.plain', { what: 'freeze' }], back: '정지(?:화면|장면|된(?:화면|장면|거|것|데|곳|부분|구간)|시킨(?:화면|장면|거|것|데|곳|부분|구간))|멈[춘춰](?:화면|장면|거|것|데|곳|부분|구간)|멈춰(?:둔|놓은|있는)(?:화면|장면|거|것|데|곳|부분|구간)' },
  { id: 'slow', w: '슬로우?(?:모션)?(?:효과|구간|부분|장면)?|느(?:린|리)(?:화면|장면|거|것|데|곳|부분|구간)|느리게(?:한|해둔|해놓은|만든)(?:화면|장면|거|것|데|곳|부분|구간)|느(?:려|리)진(?:화면|장면|거|것|데|곳|부분|구간)|늦[춘춰](?:화면|장면|거|것|데|곳|부분|구간)|느린속도', n: '느린 구간', has: ['time:slow'], do: ['speed.plain', { what: 'slow' }], back: '슬로우?(?:모션)?(?:효과|구간|부분|장면)?|느(?:린|리)(?:화면|장면|거|것|데|곳|부분|구간)|느리게(?:한|해둔|해놓은|만든)(?:화면|장면|거|것|데|곳|부분|구간)|느(?:려|리)진(?:화면|장면|거|것|데|곳|부분|구간)|늦[춘춰](?:화면|장면|거|것|데|곳|부분|구간)' },
  { id: 'fast', w: '빨리감기|패스트(?:모션)?|빠(?:른|르)(?:화면|장면|거|것|데|곳|부분|구간)|빠르게(?:한|해둔|해놓은|만든)(?:화면|장면|거|것|데|곳|부분|구간)|(?:빨라|빠르)진(?:화면|장면|거|것|데|곳|부분|구간)', n: '빠른 구간', has: ['time:fast'], do: ['speed.plain', { what: 'fast' }], back: '빠(?:른|르)(?:화면|장면|거|것|데|곳|부분|구간)|빠르게(?:한|해둔|해놓은|만든)(?:화면|장면|거|것|데|곳|부분|구간)|(?:빨라|빠르)진(?:화면|장면|거|것|데|곳|부분|구간)' },
  { id: 'pace', w: '배속(?:효과)?|속도(?:조절|변화|효과|변경|바꾼(?:거|것))|빠르기(?:변화|조절|바꾼(?:거|것))|스피드램프|램핑', n: '바꾼 빠르기', has: ['time:*'], do: ['speed.set', { v: 1 }], back: '배속(?:효과)?' },
  // 카메라와 배치
  { id: 'cam', w: '카메라(?:움직임|효과|워크|무빙)|줌(?:인|아웃)?(?:효과|들어가는(?:거|것|효과)|되는(?:거|것))?|(?:줌|확대|줌인|줌아웃)하는(?:거|것|효과)|확대(?:한(?:거|것))?|(?:화면|영상)?움직임|따라가는(?:거|것)|패닝', n: '카메라 움직임', has: ['tf', 'fx:punch', 'fx:cam25', 'fx:dollyzoom', 'fx:bodylock'] },
  { id: 'split', w: '화면(?:분할|나[눈눠](?:거|것)|나[누눠]기)|나[눈눠]진?(?:화면|칸)|칸나[눈눠](?:거|것)|분할(?:화면)?|비디오월|바둑판', n: '나눈 화면', has: ['pane'] },
  { id: 'pip', w: '작은(?:화면|창|영상)|구석(?:화면|창|영상)|피아이피|\\bpip\\b', n: '작은 화면', has: ['pip'], else: 'over' },
  { id: 'over', w: '이중노출|겹(?:친|쳐놓은)(?:화면|영상|거|것)', n: '겹친 화면', has: ['ov'] },
  { id: 'fill', w: '흐린배경|배경채우기|채운(?:배경|여백)', n: '여백을 채운 흐린 화면', has: ['ov:backdrop'] },
  // 소리
  { id: 'steps_snd', w: '발소리|발자국소리|스텝소리', n: '발소리', has: ['sfx:step'] },
  { id: 'clap', w: '박수(?:소리)?|함성(?:소리)?|환호(?:소리)?|관객소리', n: '박수와 함성', has: ['sfx:applause', 'sfx:crowd'] },
  { id: 'whoosh', w: '(?:휙|휘익|슉|쉭|휘리릭)(?:하는|거리는|하고나는)?소리|바람가르는소리', n: '휙 소리', has: ['sfx:whoosh', 'sfx:swish', 'sfx:bigwhoosh'] },
  { id: 'impact', w: '(?:쿵|쾅|펑|빵|퍽)(?:하는|거리는)?소리|타격음|임팩트소리', n: '쿵 소리', has: ['sfx:impact', 'sfx:stomp'] },
  { id: 'riser', w: '(?:점점)?차오르는소리|라이저|긴장되는소리', n: '차오르는 소리', has: ['sfx:riser'] },
  { id: 'sfx', w: '효과음(?:들)?(?:소리)?', n: '효과음', has: ['sfx:*'], do: ['sfx.off'] },
  { id: 'eq', w: '이퀄라이저|이큐|\\beq\\b', n: '이퀄라이저', has: ['ax:eq'] },
  { id: 'reverb', w: '에코|메아리|울림(?:효과)?|리버브|잔향(?:효과)?', n: '울림 효과', has: ['ax:echo', 'ax:reverb'], maybe: true },
  { id: 'comp', w: '컴프레서|컴프|압축기', n: '컴프레서', has: ['ax:comp', 'ax:limiter'] },
  { id: 'ax', w: '소리효과|음향효과|사운드효과|오디오효과', n: '소리 효과', has: ['ax:*', 'au:*'], do: ['sound.plain'] },
  // 표시
  { id: 'mark', w: '마커|표시(?:한(?:거|것|곳))?|북마크', n: '표시', has: ['mark:mark', 'mark:beat', 'mark:hit', 'mark:action', 'mark:note', 'mark:music'] },
  // 묶음
  { id: 'fadein', w: '(?:(?:처음|시작|앞)(?:에|에서|부분)?(?:의)?)?페이드인(?:효과)?|(?:처음|시작|앞)(?:에|에서|부분)?(?:의)?페이드(?:효과)?|(?:(?:처음|시작|앞)(?:에|에서)?)?서서히(?:밝아지|나타나|열리|켜지|시작하|시작되)는(?:거|것)', n: '페이드인', has: ['tr.in'], do: ['tr.off', { what: 'in' }] },
  { id: 'fadeout', w: '(?:(?:끝|마지막|뒤)(?:에|에서|부분)?(?:의)?)?페이드아웃(?:효과)?|(?:끝|마지막|뒤)(?:에|에서|부분)?(?:의)?페이드(?:효과)?|(?:(?:끝|마지막)(?:에|에서)?)?서서히(?:어두워지|사라지|꺼지|닫히|끝나)는(?:거|것)', n: '페이드아웃', has: ['tr.out'], do: ['tr.off', { what: 'out' }] },
  { id: 'fade', w: '페이드(?:효과|전환)?', n: '페이드', has: ['tr.in', 'tr.out'], do: ['tr.off', { what: 'fade' }] },
  { id: 'tr', w: '전환(?:효과)?(?:들)?', n: '전환', has: ['tr', 'tr.in', 'tr.out'], do: ['tr.off'] },
  { id: 'grade', w: '색(?:보정)|보정(?!값)', n: '색보정', has: ['fx:*'], do: ['color.off', { all: true }] },
  { id: 'fx', w: '(?<=^|에서|에서는|에선|부터|까지|동안|이제|그냥|모든|전체|화면|영상|넣은|클립|컷|때|는|은|의|다|전부|지금까지|넣어둔)(?:효과|이펙트)(?:들)?', n: '효과', has: ['fx:*'], do: ['fx.off', { all: true }] },
];
/** 빼 달라는 말 */ const VERB = '지워|없애|빼(?!고(?:는|선)?(?:다|전부|모두|나머지))|꺼(?!내)|취소|제거|떼|치워|삭제|걷어|해제|풀어|날려|버려|그만|안보이|안나오|안들리|없게|없이|필요없|사라지';
/** 도로 돌려 달라는 말 */ const BACK = '원래대로|원래속도|정상속도|보통속도|제속도|원래빠르기|보통빠르기|평소속도|되돌|다시(?:보이|나오|보여|돌려)|원상복구';
const MID = '(?:(?:이|가|을|를)?(?:날리|떨어지|나오|내리|쏟아지|흩날리|보이|있|돌아가|도|뜨|터지|움직이|깔리|깔려있|흐르|흔들리|켜지|들리)는(?:거|것|걸|게))?(?:효과|표시|그린(?:거|것)|넣은(?:거|것)|들어간(?:거|것))?(?:들)?(?:을|를|은|는|이|가|도|만)?(?:이제|좀)?(?:싹)?(?:다|전부|모두|싹|몽땅|죄다|통째로|그만)?(?:이제|좀)?';
const RE = OFFS.map(o => new RegExp(`(?:${o.w})${MID}(?:${VERB})${o.back ? `|(?:${o.back})(?:을|를|은|는|이|가|도)?(?:${BACK})` : ''}`, 'i'));
/** 말끝을 고른 글(빈칸 없음)에서 무엇을 빼라는지 찾는다. 가장 앞에 나온 것을, 같은 자리면 표에서 먼저 나온 것을 고른다 */
export const offOf = (t: string): Off | undefined => { let best: { i: number; k: number } | undefined; for (let k = 0; k < RE.length; k++) { const m = RE[k]!.exec(t); if (m && (!best || m.index < best.i)) best = { i: m.index, k }; } return best && OFFS[best.k]; };
/** 여럿 가운데 어느 것인지: "이 자막"은 고른 것(없으면 재생 위치의 것), "마지막 자막"은 맨 뒤의 것 */ export const offPick = (t: string): Record<string, unknown> => { const o = offOf(t); if (!o) return {}; const m = new RegExp(`(이|요|그|저|고른|선택한|방금넣은|방금|지금나오는|지금보이는|마지막|맨뒤의?|첫|첫번째|맨앞의?|맨처음|두번째|세번째|네번째|다섯번째)(?:${o.w})`).exec(t)?.[1]; if (!m) return {}; return /마지막|맨뒤/.test(m) ? { nth: -1 } : /첫|맨앞|맨처음/.test(m) ? { nth: 1 } : /두번/.test(m) ? { nth: 2 } : /세번/.test(m) ? { nth: 3 } : /네번/.test(m) ? { nth: 4 } : /다섯/.test(m) ? { nth: 5 } : { one: true }; };
/** "자막은 후렴에서만 남겨 줘": 그 구간 밖에서만 뺀다 */ export const offKeep = (t: string): Off | undefined => { if (!/(에서|에|때|동안|까지|초)만(\S*(남[겨기]|놔두|놔둬|살려)|두|나오게|보이게)/.test(t)) return undefined; const l = OFFS.filter(o => !o.do && !o.maybe && !/^(gone|mask|key)$/.test(o.id) && new RegExp(`(?:${o.w})`, 'i').test(t)); return l[0]; };
export const offBy = (id: string): Off | undefined => OFFS.find(o => o.id === id);
/** "자막 빼고 음악 줄여 줘"처럼 빼는 일과 다른 일을 이은 말을 나눈다 */ export const offFirst = (s: string): string => s.replace(OFF_AND, '$1\u0003');
const OFF_AND = new RegExp(`((?:^|\\s)(?:${OFFS.filter(o => !o.maybe).map(o => o.w).join('|')})(?:을|를|은|는|도)?\\s?(?:다|전부|모두|싹|좀)?\\s?(?:빼|지우|없애|끄|떼)고)\\s(?!(?:다|전부|모두|나머지|\\S*만)(?:\\s|$))`, 'g');
/** 표에 없는 것을 빼 달라는 말: 그 이름을 돌려준다 */ export const offWord = (t: string): string | undefined => { const m = new RegExp(`^(?:(?:이제|방금|아까)?(?:넣은|건|걸었던|붙인|추가한)?)?([^\\s〃]{1,14}?)(?:효과)?(?:을|를|은|는|이|가|도)?(?:좀|이제)?(?:다|전부|모두|싹|몽땅)?(?:좀)?(?:${VERB})(?:해|하게|게해|해도돼|시켜)*(?:줘|돼|고)?$`).exec(t); return m?.[1]; };
