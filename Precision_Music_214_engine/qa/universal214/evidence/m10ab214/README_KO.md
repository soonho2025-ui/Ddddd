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
