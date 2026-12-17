# handoff214 — Phase 4 인수인계 자료

먼저 저장소 맨 위의 `HANDOFF_214_KO.md`(이어가기 보고서)를 읽으세요.

| 폴더/파일 | 내용 |
|---|---|
| `dev_overlay/` + `dev_overlay_manifest.json` + `apply_overlay.sh` | Phase 4 개발본 코드(새 파일 18, 바뀐 파일 10). 107c45e 엔진 복사본에 적용하면 개발본과 바이트 단위로 같아짐 |
| `dev_overlay_modified.diff` | 바뀐 파일 10개의 diff(읽기용) |
| `evidence_phase4/` | Phase 4 실행 결과(cli214 run1~run5, M14 시험, 잠정 수집, M6 재추적, 남은 542개, 작업 일지) |
| `pipeline/` | 최종 단계 스크립트(배치 체인, 전체 시험, 마무리, 보고서 채우기, ZIP, 커밋). 경로가 고정되어 있으니 바꿔서 사용 |
| `env/` | 도구 버전, pip freeze(3.13·3.11), 휠 SHA-256, apt 패키지 |
| `restore/restore_from_csv.py` | CSV 두 개 → 원본 ZIP 복원·해시 확인·압축 해제 |
| `HANDOFF_ZIP_VERIFY.json` | 인수인계 ZIP 검증 결과(원본 1,560개 대조) |
