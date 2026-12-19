# 지표 10에서 빠진 기술 목록(batch214c)

- 만든 도구: `tools/m10_gap214.py tools evidence/batch214 OUT` (metrics214.py와 같은 정의: 입력별 최선 상태, REAPER Lua 최종 결과 적용).
- `batch214c_gap.json` / `.tsv`: 하나 이상의 입력에서 실행됐지만 어느 입력에서 FAILED/UNSUPPORTED/BLOCKED/UNVERIFIED인 기술 **347개**, 기술·입력·상태·오류·이유별.
- 원인별(1차 분류, 오류 문구 기준): 스템 입력에서만 실패 99, long_20min에서만 실패 37, 가드·ValueError 174, 함수 안 클래스·콜백 11, 기타 26.
- `metrics_recomputed_from_107c45e_files.json`: 107c45e의 증거 파일을 지금 도구(metrics214.py)로 다시 센 값. 지표 10은 **3,736**(107c45e 표 3,670). 차이 66개는 REAPER Lua 기술(evidence/lua214 EXECUTED 66개)이 이 계산에서는 lua_final로 반영되기 때문입니다. 지표 3·5·6·9도 107c45e 표와 다릅니다(같은 커밋 안에서 표를 만든 뒤 기계 수준 증거 파일이 갱신된 것으로 보임; 지표 9는 이 기계에 입력 원본 경로가 없어 1개 덜 셈). 최종 비교표는 두 값을 모두 적습니다.
