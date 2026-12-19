# batch214d 중간 비교 (입력별, batch214c 대비)

| 입력 | batch214d 실행(EXECUTED+ANALYSIS_ONLY) | batch214c 실행 | 늘어남 | 줄어듦 |
|---|---|---|---|---|
| mono_pitch | 4,207 | 3,930 | 307 | 30 |
| speech_denoise | 4,216 | 3,929 | 319 | 32 |
| drums_bpm_tone | 4,194 | 3,892 | 328 | 26 |
| percussion | 4,185 | 3,887 | 321 | 23 |
| drums_protect | 4,194 | 3,889 | 329 | 24 |
| environmental | 4,204 | 3,909 | 324 | 29 |
| noisy_mp3 | 4,208 | 3,928 | 309 | 29 |
| surround51 | 4,241 | 3,926 | 335 | 20 |
| surround714 | 4,247 | 3,928 | 341 | 22 |
| hires96 | 4,209 | 3,928 | 308 | 27 |
| stems | 4,247 | 3,782 | 487 | 22 |
| nodrums_bpm | 4,188 | 3,884 | 330 | 26 |

- 줄어든 30개는 두 입력에 공통이며 m10ab214/README_KO.md의 설명과 같습니다(28개 저장소·추적 차이, 2개 모듈 시간 한도).
- speech_denoise에만 있는 2개(LT02406, LT02407): 새 저장소(store5b)가 고른 추적 호출이 패키지 batch190.py 자체의 벽시계 마감(BudgetStop)에 걸렸습니다. batch214c는 다른 추적 호출로 실행됐습니다. 상태는 고치지 않고 그대로 둡니다.
- 비교 방법: cmp_input.py <입력> (batch214c 원장은 evidence/batch214/<입력>/legacy_records.jsonl.gz).
- drums_bpm_tone에만 있는 4개(LT01650, LT01749, LT02970, LT04812): 모두 batch214c와 다른 추적 호출로 재생됐습니다(저장소 차이). 배치가 끝나면 옛 엔진과 새 엔진을 같은 store5b로 돌려 원인을 확인합니다.
- percussion의 줄어든 23개는 모두 앞 세 입력에서 이미 나온 기술입니다(새 원인 없음).
- drums_protect의 줄어든 24개도 모두 앞 입력에서 이미 나온 기술입니다(새 원인 없음).
- environmental: 줄어든 29개 중 앞 입력에 없던 기술 LT04973, LT04974.
- environmental의 LT04973, LT04974: LT04974는 다른 다섯 입력에서 21~24초 걸려 실행됐는데, environmental에서는 호출 시간 한도(_Timeout)에 걸렸고 LT04973은 그 안에서 실행되는 기술입니다. 저장소 차이가 아니라 시간 한도 문제로 보이며, 배치가 끝나면 이 두 기술만 environmental에서 다시 돌려 확인합니다.
- noisy_mp3: 줄어든 29개 중 앞 입력에 없던 기술 없음(새 원인 없음).
- surround51: 줄어든 20개 중 앞 입력에 없던 기술 LT01060.
- surround714: 줄어든 22개 중 앞 입력에 없던 기술 없음(새 원인 없음).
- hires96: 줄어든 27개 중 앞 입력에 없던 기술 없음(새 원인 없음).
- stems: 줄어든 22개 중 앞 입력에 없던 기술 LT02180, LT02283, LT02368, LT04651.
- nodrums_bpm: 줄어든 26개 중 앞 입력에 없던 기술 없음(새 원인 없음).
