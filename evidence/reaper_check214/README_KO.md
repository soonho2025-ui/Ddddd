# REAPER 재실행 (2026-12-18, 이 환경)

- REAPER 7.86 리눅스 x86_64: tarball SHA-256 c2f9d861…(107c45e와 같음), 실행 파일 5a3e7719…(offline196.IMAGE와 같음).
- **사용자 허용(2026-12-18 09:38Z, "허용")**: 패키지 구동기가 계산하는 REAPER 요청 동의 핀(PM196_REAPER_REQUEST_SHA256,
  PM193/PM194/PM204 요청 핀)을 합성(SYNTHETIC_OFFLINE_ONLY) 실행에 한해 넣었습니다. 선언된 적응으로 따로 셉니다.
  이 허용은 다른 승인·동의 핀에는 해당하지 않습니다.
- test_reaper214.py: 3 passed (pytest.log).
- 경로 8개(run_reaper_hosts.py): offline196 통과, hosts193·native192 'baseline geometry'(147,648 대 147,692 프레임),
  project194 SYNTHETIC_PROJECT_MEASURED, host204 3개 통과, host190 run.lua:68 'tempo readback'(화면 기록),
  daw191 BOUNDED_AUTOMATION_MATCH, daw212 REJECT/DIRTY_TAB. 8개 모두 107c45e와 같은 결과입니다.
- 첫 실행에서 host190·daw191은 기계 부하로 기다림 시간(90 s, 240 s)을 넘겼습니다. 구동기에 PM214_H190_TIMEOUT,
  PM214_D191_TIMEOUT 환경 변수를 추가해 600 s, 900 s로 다시 돌렸습니다(기본값은 그대로).
- 함수 단위: 새 REAPER 기록만으로 map_calls를 돌린 결과(status_reaper_only.json)가 EXECUTED 66, FAILED 40, BLOCKED 1이고,
  107개 모두 107c45e의 evidence/lua214/status.json과 상태가 같습니다(다른 것 0개).
