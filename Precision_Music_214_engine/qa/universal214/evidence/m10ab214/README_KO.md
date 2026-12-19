# 지표 10 수정 a–e: 운영본 대 DEV 작은 부분 집합 비교 (중간본, 2026-12-18)

같은 추적 저장소(m10gap/devstore, 부분 저장소: 320,692 기록)를 양쪽에 썼으므로 비교는 공정함.
cmp.py는 양쪽에 공통인 기술만 비교함. "newly ran"은 운영본에서 실행 안 됨 → DEV에서 실행(EXECUTED/ANALYSIS_ONLY), "lost"는 그 반대 또는 상태 악화.

| 쌍 | 입력 | 수정 | 새로 실행 | 나빠짐 | 비고 |
|---|---|---|---|---|---|
| a_prod_raw / a_dev_scaled | stems | a 피크 여유 | 140 | 4 | LT04837은 기하 후보 추가로 해결(v 쌍). LT05146·LT05262·LT05451은 NOT_APPLICABLE→FAILED: 클립된 입력이 앞단 가드에 먼저 걸려 가려졌던 패키지 자체 실패(batch214c에서 다른 13~14개 입력 모두 FAILED). 보고서에 따로 적음 |
| c_prod / c_dev2 | drums | c 가드 정규화 | 3 | 0 | |
| d_prod / d_dev | vocal | d 내부 클래스(desktop212) | 34 | 0 | |
| v_prod_scene / v_dev_scene | vocal | 기하 후보(scene202) | 3 | 0 | |
| e_prod / e_dev | vocal | d 콜백 6개 파일 | 11 | 0 | |
| x_prod / x_dev | vocal | e 미실행 542개의 107개 파일 | 152 | 11 | 11개는 모두 rhythm194.py 모듈 시간 한도(720초) 초과 BLOCKED |
| x_prod / r_dev2 | vocal | 위 원인 수정 후 rhythm194.py만 | 2 | 0 | 원인: 실패 뒤마다 gc.collect()가 6.7GB 힙 전체를 훑어 함수당 약 15~17초. 첫 정리 뒤 gc.freeze()로 해결(이후 0.00~0.03초) |
| b_prod / b_dev2 | long_20min | b 길이 자르기·캐시 한도 | 32 | 6 | advanced_edit.py 메모리 부족. 캐시 0.4GB·전체 길이 사본 캐시 안 함·gc 수정 후 b_dev4로 재시험 중 |
| k_dev / k_dev2 | vocal | c 파일 형식 가드 재시도(platform194) | 2 | 0 | |

records/*.jsonl.gz 는 각 실행의 legacy_records 원본, cmp_all.txt 는 비교 출력 전체.
최종 DEV로 모든 쌍을 다시 돌린 결과는 이 폴더에 추가됨.

## 최종 DEV(메모리 정리 수정 뒤)로 다시 돌린 결과 (12:46–13:05Z)

| 쌍 | 새로 실행 | 실행되던 것이 안 됨 |
|---|---|---|
| x_prod / f_vocal (107개 파일) | 155 | 0 |
| d_prod / f_vocal (desktop212) | 34 | 0 |
| e_prod / f_vocal (콜백 6개 파일) | 11 | 0 |
| v_prod_scene / f_vocal (scene202) | 3 | 0 |
| k_prod / f_vocal (platform194/desktop.py) | 2 | 0 |
| a_prod_raw / f_stems | 140 | 0 (NOT_APPLICABLE→FAILED 3개: LT05146, LT05262, LT05451) |
| c_prod / f_drums | 3 | 0 |
| b_prod / b_dev4 (long_20min) | 39 | 0 |

- LT05146·LT05262·LT05451: 운영본에서는 클립된 stems 입력이 앞단 가드에 걸려 NOT_APPLICABLE이었음. 피크 여유를 준 뒤 패키지 자체 오류(KeyError, ValueError)가 드러남. batch214c에서 같은 기술은 다른 입력 13~14개 모두 FAILED. 상태를 바꾸지 않고 그대로 보고함.
- x 쌍의 상태 변화 중 LT03449(UNSUPPORTED→BLOCKED: 외부 프로그램 gio 없음)와 LT04539(BLOCKED→NOT_APPLICABLE: 상수 호출이 코드 2로 끝남, 입력 무관)는 실행 여부와 상관없는 변화임.
- 12:46Z에 작업 환경이 재시작되어 첫 f_vocal 실행은 중간에 끊겼고, 버린 뒤 처음부터 다시 돌림(ab.log의 RESTART 줄).

## batch214d mono_pitch에서 batch214c 대비 실행 안 된 30개 (15:10–15:33Z 확인)

batch214d의 첫 입력 mono_pitch는 실행 4,207개로 batch214c(3,930개)보다 277개 많았음. 하지만 batch214c에서 실행됐던 30개가 이번에는 실행되지 않음(mono_pitch_lost_vs_batch214c.json).
원인을 가르려고 같은 저장소 store5b로 옛 운영 엔진(수정 a–e 전, prod_engine_before_port_20261218.tgz)과 새 엔진을 21개 파일에서 나란히 돌림(l_old, l_new).

- 28개: 옛 엔진도 store5b에서는 똑같이 실행 안 됨. 엔진 변경 탓이 아니라 저장소 차이임. batch214c는 107c45e의 추적(trace5_out)으로 만든 store5_full을 썼음. 이 환경에는 그 추적이 넘어오지 않아(7.5GB, HANDOFF 표의 '넘어오지 않은 것') 패키지 시험을 다시 추적했음. 그래서 같은 함수라도 기록된 호출과 생산자 사슬이 다름(예: m267.24949.851878 → m267.19596.851878).
- 2개(LT05061, LT05063, session202.py): 따로 돌리면 두 엔진 모두 실행됨(EXECUTED, ANALYSIS_ONLY). batch에서는 모듈 시간 한도 270초에 걸린 뒤 이어진 실패임. 시간 경합 탓.
- 이 21개 파일에서 새 엔진은 옛 엔진보다 4개 더 실행했고, 나빠진 것은 0개였음.

## batch214d 뒤 확인: 지표 10에서 빠진 27개 (m10_lost27_causes.json)
batch214c에서는 지표 10을 채웠지만 batch214d에서 빠진 기술 27개의 원인입니다.
- 22개: 저장소·추적 차이. 옛 운영 엔진도 같은 store5b에서 같은 상태가 나와 엔진 수정 때문이 아닙니다(mono_pitch 30개 확인과 run_ab12의 13개 확인, m_ab12_result.json). 107c45e의 추적 데이터(7.5 GB)가 이 환경에 없어 저장소를 다시 만들었고, 다른 추적 호출이 골라졌습니다. 이 환경 한계로 분류합니다.
- 3개(LT02407, LT05061, LT05063): 배치 안에서 패키지 자체의 벽시계 마감이나 모듈 시간 한도에 걸렸습니다. 단독으로는 실행됩니다. 이 환경 한계로 분류합니다.
- 2개(LT01554, LT01605): 추적 호출이 batch214c와 달라 저장소 차이로 추정하지만, 옛 엔진으로는 확인하지 않았습니다.
- 참고: environmental의 LT04973, LT04974는 배치에서 호출 시간 한도에 걸렸지만 옛·새 엔진 모두 단독으로는 EXECUTED였습니다(지표 10에는 원래 없던 기술이라 27개에 들지 않음).
