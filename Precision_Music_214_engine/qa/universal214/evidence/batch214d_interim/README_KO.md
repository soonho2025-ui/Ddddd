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
| vocal | 4,198 | 3,914 | 313 | 29 |
| stereo_music | 4,200 | 3,913 | 316 | 29 |
| long_20min | 4,168 | 3,823 | 371 | 26 |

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
- vocal: 줄어든 29개 중 앞 입력에 없던 기술 없음(새 원인 없음).
- stereo_music: 줄어든 29개 중 앞 입력에 없던 기술 없음(새 원인 없음).
- long_20min: 줄어든 26개 중 앞 입력에 없던 기술 LT01605, LT04966.

## 15개 입력 합계 (실행 기록 기준, 기계 수준 증거 제외)
- 하나 이상의 입력에서 실행된 기술: batch214c 4,017 → batch214d 4,332
- 지표 10(15개 입력 모두 상태·이유가 있고, 하나 이상에서 실행, 어느 입력에서도 FAILED/UNSUPPORTED/BLOCKED/UNVERIFIED 없음): batch214c 3,670 → batch214d 4,122
- batch214d에서 새로 지표 10을 채운 기술 479개, batch214c에서는 채웠지만 이번에 빠진 기술 27개(m10_batch214d_vs_c.json)
- 빠진 27개의 원인은 옛 엔진과 새 엔진을 같은 store5b로 돌려 확인합니다(evidence/m10ab214).

## Phase 4 증거를 원장에 합친 결과 (phase4_applied.json)
batch214d를 돌릴 때는 운영 엔진에 evidence/cli214(문서에 적힌 명령의 실행 증거), evidence/vst214, evidence/tests214가 아직 없어서, 레거시 실행 끝에 이 증거를 합치는 세 단계(legacy_bridge._apply_documented, _apply_vst, _apply_tests)가 모든 입력에서 "evidence: false"로 지나갔습니다. 핸드오프 7절 F의 순서(최종 수집 → batch214d)와 달랐던 것은 제 실수입니다.
- 이 세 단계는 입력을 쓰지 않습니다. NOT_APPLICABLE, 입력에 대해 아무것도 말하지 않는 UNSUPPORTED, 빌드됐지만 계수되지 않은 네이티브 UNVERIFIED만 바꾸고, FAILED·BLOCKED와 입력에 대해 무언가를 말하는 결과는 그대로 둔 채 주석만 붙입니다.
- 그래서 배치를 다시 돌리는 대신, 같은 함수로 배치가 끝난 원장의 사본(batch214d_p4)에 적용했습니다(tools/apply_phase4_214.py). 원래 batch214d 원장은 바꾸지 않았고, 바뀐 기록마다 원래 결과(direct_attempt)와 applied_after_batch 표시가 남습니다.
- 입력마다 약 1,300개 기록이 바뀌어 실행된 기술이 4,168~4,247개에서 5,487~5,550개가 됐습니다. 바뀐 것은 모두 input_level none(입력과 무관한 실행)입니다.
- 지표 10: 배치 그대로 4,122 → Phase 4 증거를 합친 뒤 5,378. 최종 보고서에는 두 값을 함께 적고, 입력과 무관한 실행은 따로 셉니다.
