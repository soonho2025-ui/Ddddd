# Precision Music 214 이어가기(인수인계) 보고서

- 작성: 2026-12-17 10:50 UTC 무렵
- 저장소: `soonho2025-ui/Ddddd`, 브랜치 `claude/brave-johnson-f1cbam`
- 마지막 확정 커밋: `107c45e`(5차 최종)
- 이 문서와 `handoff214/` 폴더는 그 뒤 커밋에 들어 있습니다.
- 대상: 이 작업을 이어받는 사람이나 다른 AI. 다른 자료 없이 이 문서만 읽고 이어갈 수 있게 썼습니다.

---

## 0. 세 줄 요약

1. **확정·검증된 결과**는 커밋 `107c45e`(5차 최종)입니다.
   - 엔진: `Precision_Music_214_engine/`
   - 보고서: `Precision_Music_214_engine/qa/universal214/REPORT_214_KO.md`
   - 최종 ZIP 검증: `ZIP_VERIFY_214.json`(PASS)
2. 그 뒤 사용자 지시("그거까지 전부다 완료해 무슨방법을 써서라도", "나머지 하나도 빠짐없이 전부 구현")로 **Phase 4**를 시작했습니다.
   - 아직 **개발본(DEV)에서만** 돌았고, 운영 엔진과 보고서에는 반영하지 않았습니다.
   - Phase 4 코드와 결과는 모두 `handoff214/`에 있습니다.
   - 코드는 `dev_overlay/`, 결과는 `evidence_phase4/`, 재현 스크립트는 `pipeline/`에 있습니다.
3. 다음 할 일은 7절의 순서를 따릅니다.
   - M14·M4를 마무리하고 run6을 실행합니다.
   - 증거를 수집하고, DEV를 운영 엔진으로 옮깁니다.
   - 15개 입력 배치 batch214d를 돌리고, 전체 시험 → 보고서 → ZIP → 커밋으로 끝냅니다.
   - **공식 지표는 batch214d를 돌리기 전까지 107c45e 값 그대로입니다.**

---

## 1. 원래 요청(사용자 지시)

사용자는 한국어로 지시하고, 보고서도 한국어로 받기를 원합니다.

1. 첫 지시. 첨부는 `PM212_Claude_01.csv`, `PM212_Claude_02.csv`(offset·base64 열), `REPORT_213_KO.md`, "5차 요청" 작업 목록 사진, 긴 명세("PRECISION MUSIC — ABSOLUTE UNIVERSAL MATHEMATICAL & AUDIO PROCESSING ARCHITECTURE")입니다.
   - "첨부한 CSV 두 개를 Python 코드 실행으로 복원해줘. 01, 02 순서대로 각 행의 base64 열을 디코딩하고 offset을 검증하면서 바이너리를 순서대로 결합해."
   - **"원본 ZIP의 내용은 절대 수정하지 마."**
     - 원본 ZIP: 43,014,787바이트
     - SHA-256 `abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849`
   - "해시가 완전히 일치하는지 확인한 후 압축을 풀고 1,560개 파일을 모두 보존한 상태로 작업을 이어가."
   - "보고서의 미완료·막힘·지원 불가·미검증 목록 항목을 초정밀 분석해서 그부분을 전부다 100퍼센트 끝까지 완료해줘 … 플러그인을 완성하고 보고해"
2. "적용불가 25.7프로도 전부다 어떻게해서든 적용하는걸로 계획바꿔줘"
   - 선언한 적응(adaptation)으로 적용했고, 따로 셌습니다.
3. "만들수 있는한 범용엔진 다만들었어?" → "그거까지 전부다 완료해 무슨방법을 써서라도" → Phase 4.
4. "나머지 가 전부다 하나도빠짐없이 전부다 구현중 맞아? 아니라면 전부다 구현하는식으로 계획 실행하고 100퍼센트 그데로 이어서 작업해"
5. (지금) "지금까지 작업한거 전부다 다주고 다른 ai 에서 이어서 작업할수 있게 이어가기 보고서를 써줘" → 이 문서.

명세의 핵심은 두 가지입니다.

- **상태 9개**: EXECUTED, ANALYSIS_ONLY, IDENTITY_APPLIED, NOT_APPLICABLE, CONFLICT_RESOLVED, BLOCKED, UNSUPPORTED, FAILED, UNVERIFIED.
  - NOT_APPLICABLE·BLOCKED·UNSUPPORTED·UNVERIFIED는 **절대 성공으로 세지 않습니다**.
- **10.2절 분리 지표 10개**: 각 지표를 분자·분모와 함께 냅니다.

---

## 2. 절대 규칙 (이어받는 쪽이 반드시 지킬 것)

1. **원본 보호**
   - 원본 ZIP과 압축을 푼 1,560개 파일은 절대 고치지 않습니다.
   - 작업은 언제나 복사본에서 합니다. 실행 전후 해시를 대조합니다(지표 1·9).
2. **정직한 상태**
   - 9개 상태와 이유를 기술마다, 입력마다 남깁니다.
   - 적응(채널 매핑, 재표본화, 길이, 시험 파일 형식, 해시 고정값, 유도값 등)은 **기록마다 무엇을 바꿨는지 남기고 따로 셉니다**.
   - 입력과 무관한 상수 실행(`input_level: none`)은 입력 실행과 섞지 않습니다.
3. **지어내지 않습니다.** 값을 만들어 넣거나, 가짜 페이지·가짜 안드로이드·가짜 실행을 만들거나, 숫자를 부풀리지 않습니다. 못 한 것은 못 했다고 씁니다.
4. **승인·동의·검토·청취 노트 핀은 스스로 만들지 않습니다.**
   - 해당하는 것: `PM196_REAPER_REQUEST_SHA256`, `PM194_QUALIFY` 동의, `USER_HASH`/`REVIEWER_HASH`, `approval.json`, 승인된(approved)·검토된(reviewed) 계획, trust digest.
   - 반대로, 사용자가 확인한 패키지에서 나온 **무결성 핀**은 선언하고 써도 됩니다.
     - 예: `package-integrity.json`의 SHA-256.
     - 예: 사용자가 말한 ZIP 해시. vault210 문서가 "다른 파일은 해당 파일의 알려진 해시를 사용"하라고 적은 경우입니다.
5. **사용자 시스템 Python을 몰래 바꾸지 않습니다.** 전역 `.pth` 훅은 측정용 opt-in(예: `--system-hook`)으로만 넣고, 보고서에 선언합니다.
6. **증거 규칙**
   - run1(첫 시도, 낡음)은 수집에 섞지 않습니다.
   - `run_documented.py` 명령 번호(#0~#654, 총 655개)는 실행 사이에 바뀌면 안 됩니다. 새 명령은 **맨 뒤에 덧붙입니다**.
   - Phase 4 증거로 바꿔 넣는 규칙:
     - 바꿔 넣는 대상: None, NOT_APPLICABLE, 입력 신호 없는 UNSUPPORTED, 기계 수준 UNVERIFIED.
     - **FAILED·BLOCKED는 절대 바꾸지 않습니다.**
     - 적용 순서는 documented(cli214) → vst214 → tests214입니다.
     - 적응은 따로 셉니다.
7. **신뢰하지 않는 데이터**
   - 다운로드·압축 해제한 데이터는 별도 폴더에 둡니다. 그것을 읽는 Python은 `python3 -I`로 실행합니다.
   - 운영 엔진 코드는 배치·시험이 도는 동안 고치지 않습니다. 고칠 때는 DEV 복사본에서 하고, 백업한 뒤 옮깁니다.
8. **보안과 Git**
   - 사용자 개인 정보(이메일 등)는 외부 서비스로 보내지 않습니다.
   - Git은 `claude/brave-johnson-f1cbam` 브랜치에만 push합니다. PR은 사용자가 요청할 때만 만듭니다.
9. Steinberg VST3 SDK의 cmake configure는 이 세션의 권한 시스템이 거부했습니다. 우회하지 마세요. 필요도 없습니다: `tools/vst214/host214.cpp`는 자체 ABI 헤더(`abi214.hpp`)로 동작합니다.
10. `rm -rf`에 와일드카드를 쓰지 않습니다. 남의 프로세스는 멈추지 않습니다.

---

## 3. 현재 상태

### 3.1 확정 결과 (커밋 107c45e, 검증 완료)

- 15개 입력 배치 `batch214c`를 엔진 하나로 돌렸습니다. 6,322개 기존 기술 모두 입력마다 9개 상태 중 하나와 이유를 받았습니다.
- 전체 시험: **260 passed, 0 failed, 0 skipped**(안드로이드 에뮬레이터 시험 포함, 2,349초).
- 최종 ZIP `Precision_Music_214_final.zip`
  - 크기 53,427,945바이트, SHA-256 `abf9a0be7709df3625fcd9d409e0879988e622b731785984eec10b7facded4dc`
  - 1,809개 항목: 원본 1,560개(이름·바이트·날짜·속성 그대로) + 214 엔진 248개 + README
  - 검증 PASS
- 분리 지표(명세 10.2, 107c45e 기준; 정의는 REPORT 12절):

| # | 지표 | 분자/분모 | 비율 |
|---|---|---|---|
| 1 | 명세 보존율 | 1,562/1,562 | 100.00% |
| 2 | 기술 등록률 | 6,322/6,322 | 100.00% |
| 3 | 실행 경로 연결률 | 4,220/6,322 | 66.75% |
| 4 | 전수 적용성 평가율 | 94,830/94,830 | 100.00% |
| 5 | 적용 가능 기술 실행률 | 58,462/88,474 | 66.08% |
| 6 | 정상 결과 검증률 | 58,761/58,872 | 99.81% |
| 7 | 플랫폼 실행률 | 25/30 | 83.33% |
| 8 | 실제 음원 일반화 성능 | 10/11 | 90.91% |
| 9 | 원본 보존 충족률 | 1,605/1,605 | 100.00% |
| 10 | 전체 필수조건 충족률 | 3,670/6,322 | 58.05% |

### 3.2 Phase 4 진행 상황 (개발본, 아직 운영 미반영)

목표는 107c45e에서 실행되지 않은 기술 2,305개를 하나도 빼지 않고 실제로 실행하는 것입니다. 분류 결과는 `evidence_phase4/remaining/notran_by_cat_2305.json.gz`에 있습니다. 실행에는 패키지가 **스스로 문서에 적은 실행 경로**를 씁니다: 명령줄, 단위 시험, 네이티브 플러그인, 재추적.

| 항목 | 내용 | 상태 | 수치·결과 |
|---|---|---|---|
| M1 | 문서에 적힌 Python 명령줄을 그대로 실행하고, 들어간 함수를 프로파일 훅으로 기록 | 실행 완료, 수집은 잠정 | 명령 655개(스크립트·모듈·인라인·예제·smoke·후행 #654). run2+run3+run4 잠정 수집 결과는 아래 따로 적음 |
| M1b/M1c | 문서의 `python -m` 명령과 코드 블록 예제 | 완료(run3) | — |
| M12a | 문서가 이름만 적은 요청 예시 스크립트를 경로(route)마다 단위로 실행 | 완료(run4, 33초) | 15개 스크립트 모두 rc 0 |
| 프로파일러 체인 | 패키지 러너(`qa/run190-194.py`, `regress191-192.py`)가 자기 프로파일러를 깔아도 기록이 이어지게 함 | 구현 완료, 재실행 중단 | run5에서 #76 run194(946초, 진입 4,273), #81 run193(1,395초, 진입 2,793) 완료. 나머지는 **컨테이너 재시작으로 중단** |
| M6 | 추적 예산 때문에 해시만 남은 인자를 예산을 키워 재추적 | 재추적·저장소 완료, 입력 평가는 1개만 | trace5b_out(55개 모듈) → 선택 병합 trace5c → store5b(함수 5,297, 블롭 27,496). mono_melody에서 해시 전용 201개 평가: **실행 66개**(EXECUTED 26, ANALYSIS_ONLY 40). 운영본은 0개. UNSUPPORTED 169 → 94 |
| M7 | 패키지 네이티브 VST3/LV2 인터페이스 함수 실행(자체 호스트 host214, probe214, shim214, LV2 쌍) | 완료 | `evidence/vst214`: 329개 함수(gcov 309, gcov_lines 20) |
| tests214 | 패키지 자체 단위 시험에서 정상 반환한 호출로 함수 실행을 판정(입력 무관) | 완료 | 4,338개 함수. 시험 281개 파일: PASS 2,886, FAIL 1(test_audit122, 원본 데이터 불일치), SKIP 17 |
| M9 | 함수가 이름 바인딩을 거부하면 선언한 배치 형식(layout)으로 다시 시도 | DEV에 구현, 평가 남음 | `legacy_worker.py` |
| M14 | 문서 명령의 자리표시자(PIN, HASH, REQUEST 등)를 문서가 말하는 출처에서 유도해 실행 | 구현 완료, 일부 실행 | 유도 79개, 유도 불가 40개(이유 기록). 유도 79개 중 48개 시험, **44개 성공**. 실패 4개: #264는 패키지가 일부러 거부("Legacy v2 analyzer/mix retired"), #276·#277은 수정 전 오류라 재시험 필요, #344는 xcb 라이브러리 설치 후 재시험 필요. 31개는 아직 실행하지 않음(무거운 데모 등) |
| M4 | 설치기가 만든 설치본(platform194 desktop/review, install201 `.pyz`) 실행 기록 | 훅 쪽만 완료 | 훅은 설치본 경로를 `@절대경로`로 기록하고 자식 프로세스 환경을 이어받게 함. **run_documented 쪽 별칭 해석·후행 명령은 아직 안 함**(7절 A) |
| M10 | 시간 예산 초과(regression_runner, platform194 review) | 대기 | none_now의 time_budget 2개 |
| M12b | backlog x-기능 40개의 입력별 경로 계약 | 선택, 대기 | — |
| M13 | 패키지 최소 버전 CPython 3.11에서 러너 실행(`Result.profile` 분기) | 대기 | Python 3.11.18은 uv로 설치함 |
| M8 | 생산자 체인 정규화 | 필요성 확인만 남음 | producer_failed는 현재 0개 |

M1 잠정 수집(run2+run3+run4, run1 제외; `evidence_phase4/cli214/collect_prov/`):

- 명령 654개를 검토했고, 그중 증거로 센 것은 전체 완료 414개, 통과한 단위만 센 것 6개입니다.
- 실행 증거가 생긴 기술은 5,345개입니다: python 4,962, gcov 195, gcov_lines 16, v8 167, v8_page 5.
- 이것은 **입력과 무관한 실행**(`how: documented_cli_constant`)입니다. 아직 배치 원장에 합치지 않았습니다.

DEV 엔진의 Phase 4 시험 `test_phase4_214.py`는 인수인계 시점에 **36 passed**(49.7초, 실패 0)입니다.

### 3.3 아직 아무 증거도 없는 것: 542개

run2/3/4, tests214, vst214, M6를 반영한 뒤에도 증거가 없는 기술입니다. 목록은 `evidence_phase4/remaining/none_now_542.json`에 있고, 필드는 tid, file, function, status, reason입니다.

| 분류 | 개수 | 뜻과 다음 수단 |
|---|---|---|
| no_call_no_meaning | 147 | 시험 호출이 관찰된 적 없고, 인자 이름에서 입력 의미도 찾을 수 없음. 문서 명령·설치본(M4)·M14로 닿는지 확인 |
| src_no_path | 146 | JS 등 비-Python 소스. 그 페이지·스크립트를 만드는 Python 경로가 실행되지 않음. 페이지 드라이버, M14·M4 이후 다시 확인 |
| instance | 95 | 클래스 인스턴스를 만들 수 없음(예: `Ledger.startTest`). 러너 명령(run5 재실행, 블록 028-037 재실행), M13 |
| nested | 55 | 중첩 함수. 바깥 함수가 이 입력에서 부르지 않음. 중첩·콜백 UI 드라이버 |
| reaper | 41 | REAPER Lua. 패키지 자체 검사가 REAPER 7.86 세션을 거부해 FAILED(원본을 고치지 않으므로 그대로 둠) |
| const_failed | 39 | 상수 호출이 비정상 종료(예: rc 2). 문서 명령으로 정상 경로가 나오는지 확인 |
| binding_rejected | 13 | 이름 바인딩을 함수가 거부함. M9 |
| pkg_exception | 3 | 관찰된 계약으로 불렀더니 패키지가 예외를 냄. FAILED 유지 |
| time_budget | 2 | 모듈 시간 예산 초과. M10 |
| other | 1 | platform194/desktop.py read_local `KeyError: 'mod'`(평가 오류). 원인 조사 필요 |

### 3.4 진척률 (추정)

- 5차 공식 결과물(107c45e): **완료·검증됨**.
- Phase 4(추가 지시) 전체: **약 50%**(추정).
  - 새 실행 메커니즘 구현: 약 75%.
  - 실행과 측정: 약 45%.
  - 최종 통합(포팅·batch214d·보고서·ZIP): 0%.
- 시간 감각: batch214d 한 번에 약 11~12시간이 듭니다. 입력마다 31~55분이고, long_20min은 약 128분입니다.

---

## 4. 들어 있는 것 (파일 지도)

### 4.1 저장소(브랜치)

```
Precision_Music_214_engine/   107c45e 확정 엔진 (package_integrity_214.json과 일치)
README_214_KO.md              최종 ZIP 설명
ZIP_VERIFY_214.json           최종 ZIP 검증(PASS)
HANDOFF_214_KO.md             이 문서
handoff214/
  dev_overlay/Precision_Music_214_engine/...  Phase 4 개발본 파일 28개 (새 파일 18, 바뀐 파일 10)
  dev_overlay_manifest.json   파일마다 SHA-256, 바뀐 파일은 기준(107c45e) SHA-256도
  dev_overlay_modified.diff   바뀐 파일 10개의 통합 diff (읽기용)
  apply_overlay.sh            107c45e 엔진 복사본에 overlay 적용 (기준 해시가 다르면 거부)
  evidence_phase4/
    cli214/cli214_run1..run5/  run.sh, runs.json.gz, run.log.gz, selection.json
    cli214/cli214_m14test/     M14 시험(out, out2, out3)
    cli214/collect_prov/       run2+3+4 잠정 수집(functions.json.gz, runs.json.gz)
    m6/                        재추적 스크립트·모듈 선택(retrace_choice_final.json)·평가 결과(dev_m6_records.jsonl.gz)
    remaining/                 none_now_542.json, notran_by_cat_2305.json.gz, m14_derived_never.json,
                               placeholder_cmds.txt, m14_cmds.txt, doc_cmds.json, list_derive.txt.gz
    notes/                     PROGRESS_214.md (시간순 작업 일지), report_notes.md (보고서에 넣을 메모)
  pipeline/                    최종 단계 스크립트 (경로가 /home/user/work 등으로 고정되어 있음: 바꿔서 사용)
  env/                         도구 버전, pip freeze(3.13·3.11), PyQt5 휠 SHA-256, apt 패키지, librosa 제약
  restore/restore_from_csv.py  CSV 2개 → 원본 ZIP 복원·검증·압축 해제
```

- overlay를 107c45e 엔진에 적용하면 DEV 엔진과 **바이트 단위로 같아집니다**(시험함).
- 단, DEV 쪽 `REPORT_214_KO.md`와 `evidence/pytest_final_214.log`는 확정본보다 오래된 것이라 overlay에서 뺐습니다.

### 4.2 인수인계 ZIP (`Precision_Music_214_handoff.zip`)

- 최종 ZIP의 항목 1,809개를 **그대로 복사**한 것에 이 문서와 `handoff214/` 폴더를 더했습니다.
- 원본 1,560개는 원본 ZIP과 이름·바이트·날짜·속성이 같습니다. 대조 결과는 ZIP을 만든 뒤에 나오므로 ZIP 안이 아니라 저장소의 `handoff214/HANDOFF_ZIP_VERIFY.json`에 있습니다.
- 그러므로 이 ZIP 하나만 있으면 CSV 복원 없이 바로 이어갈 수 있습니다.

### 4.3 크기 때문에 넣지 않은 것 (다시 만드는 방법)

| 자료 | 크기 | 다시 만들기 |
|---|---|---|
| 재생 저장소 store5_full | 1.3 GB | 패키지 단위 시험 추적(trace5_out, 7.5 GB) → `build_store5.py` (REPORT 10절) |
| 재추적 저장소 store5b | 3.4 GB | `pipeline/retrace_m6.sh` → `cmp_retrace.py` → `pipeline/make_trace5c.sh` → `pipeline/store5b_build.sh` |
| 배치 출력 batch214/214b/214c | 각 1.4~2.4 GB | 원장(ledger)과 요약은 엔진 `evidence/batch214`에 커밋되어 있음. 전체는 다시 실행 |
| cli214 실행 폴더(prof/blocks/entered) | 수 GB | runs.json만 보관. 같은 명령으로 다시 실행 |
| 안드로이드 SDK/NDK/AVD | 약 8 GB | 5.11절 |
| REAPER 7.86, Python 3.11, 코퍼스, 실제 녹음 데이터(1.2 GB) | — | 5절, REPORT 3.1 |

---

## 5. 환경 다시 만들기

이 세션의 기계는 Ubuntu 24.04, 4코어, RAM 15 GB였습니다. 디스크는 60 GB 이상을 권합니다. 경로는 이 세션 그대로 적습니다. 바꾸면 `pipeline/` 스크립트 안의 고정 경로도 바꿔야 합니다.

1. **원본 복원.** 둘 중 하나를 합니다. 결과물은 `/home/user/work/PM212_restored.zip`이고, 압축을 푼 패키지 경로는 `/home/user/work/extracted/Precision_Music_212.0.12`입니다(읽기 전용으로 사용).
   - CSV에서 복원:
     ```bash
     python3 -I handoff214/restore/restore_from_csv.py PM212_Claude_01.csv PM212_Claude_02.csv /home/user/work/PM212_restored.zip /home/user/work/extracted
     ```
     크기 43,014,787바이트와 SHA-256이 맞을 때만 씁니다. 항목 1,560개를 확인합니다.
   - 인수인계 ZIP에 든 원본 항목을 쓰기: 같은 바이트입니다.
2. **엔진 배치.** 엔진은 형제 폴더 두 개를 찾습니다. 원본 패키지는 `../Precision_Music_212.0.12`(`legacy_bridge.find_package`)이고, 기존 계약은 `../Precision_Music_213_engine/qa/universal213/evidence/legacy_contracts.json`입니다. 그래서 **세 폴더를 같은 부모 폴더에 나란히** 둡니다. 이것은 ZIP 안의 배치와 같습니다. 운영본은 `/home/user/work/r5`, 개발본은 `/home/user/work/r5/dev214b`입니다.
   ```bash
   mkdir -p /home/user/work/unpacked
   unzip -q Precision_Music_214_handoff.zip -d /home/user/work/unpacked
   mkdir -p /home/user/work/r5/dev214b
   cd /home/user/work/unpacked
   cp -a Precision_Music_212.0.12 Precision_Music_213_engine Precision_Music_214_engine /home/user/work/r5/
   cp -a Precision_Music_212.0.12 Precision_Music_213_engine Precision_Music_214_engine /home/user/work/r5/dev214b/
   # 원본 사본은 읽기 전용
   chmod -R a-w /home/user/work/r5/Precision_Music_212.0.12 /home/user/work/r5/Precision_Music_213_engine
   sh handoff214/apply_overlay.sh /home/user/work/r5/dev214b/Precision_Music_214_engine
   ```
   ZIP 없이 저장소만 받았다면 원본 두 폴더는 1단계의 압축 해제 폴더에서 복사합니다.
3. **Python 3.13**(시스템 `/usr/local/bin/python3.13`). 패키지 버전은 `env/pip_freeze_py313.txt`를 따릅니다. 주요한 것:
   - numpy 2.5.3, scipy 1.18.1, soundfile 0.14.0, scikit-learn 1.10.0
   - PyQt5 5.15.11, playwright 1.63.0
   - librosa는 **0.11.0**. 1.1.0은 `phase_vocoder`의 키워드를 없애 패키지 호출이 TypeError가 납니다. 설치할 때 `env/constraints_librosa.txt`로 기존 버전을 고정합니다.
4. **Python 3.11**(M13용, 패키지 최소 버전):
   ```bash
   UV_PYTHON_INSTALL_DIR=/home/user/work/py311/pythons uv python install 3.11.18
   ```
   그다음 `env/pip_freeze_py311.txt`대로 설치합니다.
5. **apt 패키지** (`env/apt_relevant_packages.txt` 참고):
   - xvfb, xdotool
   - Qt xcb 플러그인용: libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-render-util0, libxcb-xinerama0, libxcb-xkb1, libxkbcommon-x11-0
   - gcc/g++ 13, cmake 3.28
6. **Chromium**: playwright의 chromium-1243(이 세션은 `/opt/pw-browsers`). **Node** 22.
7. **REAPER 7.86 리눅스 x86_64**(M1의 일부, REAPER 경로):
   - `reaper786_linux_x86_64.tar.xz`, SHA-256 `c2f9d8616bd1dc6175993b82451e1c6e352c6761e7ae6d72400a3f3dfb03bedb`(공식 값과 일치)
   - 바이너리 SHA-256 `5a3e7719…`는 패키지 고정값 offline196.IMAGE와 같습니다.
   - 환경 변수 `PM214_REAPER_ROOT=/home/user/work/reaper/reaper_linux_x86_64/REAPER`
8. **PyQt5 휠 폴더**: `/home/user/work/wheels_pyqt5`. M14 `--wheelhouse` 명령에 씁니다. PyPI에서 PyQt5 5.15.11(abi3), pyqt5_qt5 5.15.19, pyqt5_sip 12.20.1(cp313)을 받은 뒤 `env/wheels_pyqt5_sha256.txt`와 대조합니다.
9. **코퍼스**(합성 신호, 정답이 알려진 것; 실제 녹음 아님):
   ```bash
   cd /home/user/work/r5/Precision_Music_214_engine/qa
   python3 -c "from universal214 import synth213; synth213.build('/home/user/work/corpus214', 20.0)"
   ```
10. **재생 저장소**: REPORT 10절의 `run_traced.py` → `build_store5.py`로 store5_full을 만듭니다. M6 저장소 store5b는 4.3절 순서로 만듭니다. 사용할 때 `export PM214_LEGACY_V5=저장소`.
11. **안드로이드**(최종 시험의 에뮬레이터 시험에만 필요):
    - SDK, emulator, 시스템 이미지 API 30 x86_64, AVD 이름 `pm214`, NDK
    - KVM이 없어 TCG(`-accel off`, `ANDROID_I_WANT_MY_TCG=yes`)로 돌립니다. `pipeline/final_suite2.sh` 참고.

---

## 6. Phase 4 도구 구조

### 6.1 `tools/cli214`(엔진 기준 `qa/universal214/tools/cli214`)

- **`run_documented.py PKG OUT`**
  - 패키지 문서(마크다운)에 적힌 명령줄을 모두 읽어 블록(같은 문서 코드 블록)마다 **패키지 복사본에서** 실행합니다.
  - 전용 venv의 `.pth`가 `pm214_cliprof_hook`을 불러 모든 Python 프로세스가 들어간 패키지 함수를 기록합니다.
  - 성공은 rc 0이거나, 문서가 정상 결과라고 적은 코드(`DOCUMENTED_STATUS`, 예: 3 = 보고서를 쓴 뒤의 정상 보류)일 때입니다.
  - 옵션:
    - `--kinds script|module|inline|example|smoke|none`
    - `--also N,..`(긴 제한 시간으로 다시 실행), `--only N,..`
    - `--timeout`, `--rerun-timeout`, `--discover-timeout`, `--jobs`
    - `--corpus`, `--original-zip`, `--wheels`
    - `--list`(명령 목록과 건너뛴 이유)
  - 명령 번호: 스크립트 명령 → extras(module/inline/example) → smoke #635-653 → 후행 #654.
- **`derive214.py`**: M14 유도 규칙(RECIPES 79개)과 유도 불가 목록(NEVER 40개, 이유 포함).
  - 값의 출처: `package-integrity.json`의 핀, 앞선 문서 명령이 출력한 값(같은 블록, 또는 먼저 실행하는 prerequisite), 파일의 sha256·cat·zip JSON, 샌드박스 경로, 코퍼스에서 만든 48 kHz 합성 WAV, 문서의 셸 변수 할당.
  - 유도한 값은 기록마다 `derived_values`에 출처와 함께 남습니다.
- **`pm214_cliprof_hook.py`**
  - 프로그램 자신의 `sys.setprofile`·`threading.setprofile`·`sys.monitoring` 콜백을 체인으로 이어 기록이 끊기지 않게 합니다.
  - unittest 단위마다 통과한 것만 따로 기록합니다. 시간 제한으로 끊겨도 통과한 단위는 남습니다.
  - `subprocess.Popen(env=...)`에도 기록 변수를 이어 줍니다.
  - `PM214_CLIPROF_ALIAS`로 설치본 경로를 기록합니다.
- **`collect_documented.py RUN1,RUN2,... PKG STATIC_AUDIT EVIDENCE_DIR`**: 실행 폴더들을 합쳐 기술별 증거(`functions.json`, `runs.json`)를 만듭니다.
- **`run_routes.py`**(smoke 경로 단위), **`run_example.py`**(코드 블록 예제), **`cliprof.py`**.

### 6.2 `tools/vst214`

- `host214.cpp`: SDK 없는 자체 VST3 호스트.
- `probe214.cpp`, `shim214.cpp`, `abi214.hpp`.
- `run_vst214.py PKG STATIC_AUDIT OUT EVIDENCE` → `evidence/vst214`.

### 6.3 그 밖의 도구와 엔진 변경

- **`tools/trace5/tests_evidence.py STORE TRACE_OUT[,..] STATIC_AUDIT PKG EVIDENCE`** → `evidence/tests214`.
  - 규칙: 패키지 자체 시험에서 그 함수의 보관된 호출 하나 이상이 정상 반환하면 셉니다.
- **`tools/trace5/pm5trace.py`·`run_traced.py`**: 재추적 옵션이 추가되었습니다.
  - 변수: `PM5_TRACE_MAX_BLOB`, `PM5_TRACE_MAX_SNAP`, `PM5_TRACE_STORE_PRODUCED`, `PM5_TRACE_FUNC_BYTES`, `PM5_TRACE_LRU`
  - 옵션: `--modules`
- **`legacy_bridge.py`**: 새 `how` 값이 들어갔습니다.
  - 입력 전이: `documented_cli`.
  - 입력 무관(`input_level: none`): `documented_cli_constant`, `native_*214_constant`, `native_lv2_pair_constant`, `package_test_constant`, `reaper_lua_constant`.
  - REAPER Lua는 이제 "입력 무관 EXECUTED"이고, 입력 자체의 판정(NOT_APPLICABLE)은 `direct_attempt`로 함께 남습니다.
- **`legacy_worker.py`**: M9 배치 형식 재시도 등.
- **`metrics214.py`·`summarize_batch214.py`**: 새 단계(tier)를 따로 셉니다.
- **`natcov214/collect.py`**: 줄 단위 gcov(`gcov_lines`).
- **`ui214/drive_pages.py`**: 해시 없는 페이지 중복 제거를 고쳤습니다.
- **시험**: `test_phase4_214.py`(36개 통과).

---

## 7. 다음에 할 일 (이 순서대로)

변수:

```bash
PKG=/home/user/work/extracted/Precision_Music_212.0.12   # ZIP 경로로 했다면 /home/user/work/r5/Precision_Music_212.0.12 (같은 내용)
E=/home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214
RD=$E/tools/cli214/run_documented.py
```

### A. M14·M4 마무리 (코드)

1. **#344 재시험**(xcb 라이브러리 설치 후):
   ```bash
   cd /home/user/work/r5/cli214_m14test && python3 -B $RD $PKG out4 --only 344,276,277 --wheels /home/user/work/wheels_pyqt5 --timeout 1800
   ```
   #276·#277은 공유 입력 준비 오류를 고치기 전에 실패한 것이라 함께 재시험합니다.
2. **별칭 해석(M4)**:
   - `run_one`의 env에 `PM214_CLIPROF_ALIAS=<블록 폴더>`를 넣습니다(필요하면 `home`도).
   - `unit_evidence`에서 `"@"`로 시작하는 항목을 처리합니다.
     - 대상 파일, 또는 `.pyz`/`.zip` 안의 항목의 **내용 SHA-256**으로 패키지 파일을 찾습니다(패키지 `.py` 내용 해시 색인을 만듦).
     - 같은 파일이면 `(패키지 상대경로, firstlineno, qualname)`으로 바꿉니다. 다르면 버립니다.
   - 매핑은 기록에 `alias_files`로 남깁니다.
3. **`--system-hook`(opt-in)**:
   - 설치된 `desktop194.py`는 venv가 아니라 시스템 `/usr/local/bin/python3.13 -I -B -X utf8`로 실행됩니다.
   - 그래서 그때만 `/usr/local/lib/python3.13/site-packages`에 훅 모듈과 `.pth`를 넣습니다. 환경 변수가 없으면 아무것도 하지 않습니다.
   - 끝나면 지우고, 보고서에 선언합니다.
4. **후행 명령 추가**(번호는 #654 뒤에 이어 붙임; `run_one`에 `argv_base` 지원 필요):
   - install201 `.pyz`(문서 `skills/precision-production/scripts/install201.md:17-25`):
     - 명령: `python -I -B PrecisionMusic201.pyz verify|install|audit`
     - 값: `OS=Linux`; `PIN`은 package-integrity; `ARCHIVE`는 pack 출력의 `archive_sha256`(파일 해시와 대조); `NEW`는 새 폴더; `RECEIPT`는 install 출력의 `receipt_sha256`.
     - `--display`는 Xvfb로 실행합니다.
     - `au`·`audit-au`는 macOS 전용이라 NEVER에 넣습니다.
   - platform194(문서 `platform194.md:20-21, 115`):
     - #373 install 출력의 `desktop_command`로 `--selftest "$HOME/PM194-qt-check"`, `--portable --selftest "$HOME/PM194-portable-check"`, `--review-test "$HOME/PM194-review-check"`를 실행합니다.
     - `--open`, `--review`는 대화형 창이라 건너뜁니다.
5. #136 `daw212.py --demo kit`의 rc 3: daw212 문서가 3을 정상 결과로 적는지 확인합니다. 적혀 있으면 `DOCUMENTED_STATUS`에 넣고, 아니면 실패로 둡니다.
6. 선택(가능하면):
   - install199 readback·install201 read-disc: ISO 추출(pycdlib) + `unshare -Urm` 읽기 전용 바인드. 시험해 보니 동작합니다.
   - #561 offline196 REAPER root: tarball이 있습니다. WDL의 libSwell이 필요할 수 있습니다.
   - vault210 changes: 문서가 덧붙인 두 플러그인 루트.

### B. run6: 유도·후행 명령 전부 실행

```bash
mkdir -p /home/user/work/r5/cli214_run6
cd /home/user/work/r5/cli214_run6
xvfb-run -a python3 -B $RD $PKG out --kinds none \
  --also 44,98,99,107,113,114,115,119,120,127,128,138,139,146,152,154,163,164,168,181,182,187,188,191,196,198,199,208,209,211,213,215,216,217,231,232,233,234,235,236,242,243,258,263,264,266,271,272,273,275,276,277,278,281,282,283,286,296,297,299,315,316,331,341,342,343,344,345,348,349,350,351,352,370,373,379,380,405,407 \
  --wheels /home/user/work/wheels_pyqt5 --timeout 1800 --rerun-timeout 3600 --jobs 1 > run.log 2>&1
```

- 후행 명령 번호도 `--also`에 더합니다.
- #405·#199(90마디)는 메모리를 많이 씁니다. `--jobs 1`을 권하고, 다른 무거운 작업과 동시에 돌리지 마세요.

### C. 수집·설명·시험

- `collect_documented.py`의 `keep`에 다음 필드를 넣습니다: `derived_values`, `derive_error`, `prerequisites`, `alias_files`.
- `legacy_bridge._doc_cmd_desc`가 유도값을 설명하게 합니다.
- `test_phase4_214.py`에 다음을 시험하는 항목을 추가하고, 전체 시험을 통과시킵니다: derive214, 별칭 매핑, env 이어받기, as_user/redirect.

### D. 러너 재실행

1. **run5 다시 실행**: 같은 명령이 `evidence_phase4/cli214/cli214_run5/run.sh`에 있습니다.
   - 블록 038-042와 #424 `unittest discover`(최대 5시간)를 돌립니다.
   - 컨테이너가 재시작되면 다시 돌려야 합니다.
2. **블록 028-037 재실행**(3.13, 새 훅): #654 regress197, regress201 포함.
3. **M13**: 같은 러너 명령을 CPython 3.11 venv로 실행합니다(`Result.profile` 분기).

### E. 남은 메커니즘

- M9 평가: 스테레오·서라운드·긴 입력.
- M12b(선택).
- M10: 시간 예산.
- 중첩·콜백 UI 드라이버: nested 55개.
- tests214 증거 재생성: store5b, trace5_out + trace5b_out.

### F. 최종 수집과 통합

1. 최종 수집: run2, run3, run4, run5(재), run6, …을 넣습니다. **run1은 넣지 않습니다.**
   ```bash
   python3 -B $E/tools/cli214/collect_documented.py <run 폴더들> $PKG $E/evidence/static_audit $E/evidence/cli214
   ```
2. **DEV → 운영 포팅**: 바뀌는 운영 파일을 백업한 뒤 복사하고, 운영 엔진에서 시험합니다(phase4 + phase3 + legacy213 + harness + metrics).
3. **batch214d**: `pipeline/batch214c_chain.sh`를 복사해 쓰고, 출력 폴더를 `batch214d`로, 저장소를 store5b로 바꿉니다.
   - 중간에 끊겨도 다시 실행하면 이어 갑니다(끝난 입력 건너뜀, long_20min은 `PM214_BATCH_RESUME=1`로 재개).
   - 15개 입력 전부, 약 11~12시간.
4. 그다음 순서:
   - `pipeline/final_suite2.sh`: 에뮬레이터 부팅 → 전체 pytest → 에뮬레이터 종료.
   - `tests_md.py`
   - `finalize2.py`: 지표, 원본 대조, `package_integrity_214.json`
   - `fill_report2.py`: 보고서 수치 채우기
   - README 갱신
   - `package214.py`: 최종 ZIP 생성 + 재검증
   - 커밋, push, **한국어 최종 보고**
5. 보고서에는 Phase 4 전후 수치를 함께 적습니다. 새 적응(10절)과 불가능한 것(8절)도 선언합니다.

---

## 8. 불가능으로 남길 것 (정직하게 보고)

- **플랫폼**
  - macOS 전용 AudioToolbox/AU: au191.cpp, install201 `au`/`audit-au`.
  - Windows·macOS 호스트: host202.
  - 실제 휴대폰, ART 위 ARM ABI(에뮬레이터는 x86_64).
- **동의·승인 핀**
  - REAPER 동의 핀: `PM196_REAPER_REQUEST_SHA256`은 사람의 승인 핀입니다.
  - 사람의 승인·검토 계획이 필요한 경로: `engine.py mix`, audit verify, v6 process/daw, v15, v25 build/recover_lock/inspect_plan, arrange212 `--notes`(USER/REVIEWER 해시).
- **없는 입력이나 장치**
  - 예전 배포판: PM204, PM209, PM210(review_legacy205, replay209/210).
  - 잠긴 원본 녹음: `precision.py check/stage --audio`. 패키지가 "Audio ZIP differs from locked recording; do not silently substitute it"로 대체를 거부합니다.
  - 사람의 스템·요청: stems191 lab, daw212 `--prepare`, formant212 measure(voice206 요청).
  - ISO 매체: install199 readback. 7절 A-6의 대안이 있습니다.
  - fs-verity: platform194 freeze.
  - 대화형 창: desktop212 `--archive`, desktop194 `--open`/`--review`.
- **REAPER 실행 결과**
  - 패키지 자체 검사가 거부한 것은 FAILED로 둡니다: hosts193·native192 `baseline geometry`, daw212 `DIRTY_TAB`, host190 `tempo readback`.
  - host190 `render`는 그 앞에서 멈춰 도달하지 못했습니다(BLOCKED).
- **원본 그대로의 실패**: `test_audit122`(원본 데이터 버전 불일치), `qa/ui192.py`(원본 페이지 CSP 때문에 FAIL; `bypass_csp`로만 PASS).
- **검증 데이터**: 7박자 실제 데이터 없음(UNVERIFIED). 공개 인터넷 서버 배치는 하지 않음.

---

## 9. 알려진 함정

- **메모리(15 GB)**
  - rhythm194 같은 작업 프로세스는 약 6.5 GB를 씁니다(v5 번들 적재). 무거운 번들(>12 MB gz)은 8 GB 상한을 두고, 무거운 것 1개와 가벼운 것 2개까지만 동시에 돌립니다.
  - OOM이 실제로 났습니다. 무거운 작업은 동시에 2개 이하로 돌리세요.
- **디스크**
  - 작업 프로세스의 임시 파일이 38 GB까지 찬 적이 있습니다(`_clean_tmp`로 해결).
  - 세션 디스크는 할당량제라 `df`의 Avail 값을 믿지 마세요.
- **컨테이너 재시작**
  - 백그라운드 작업이 모두 죽습니다. 이번 인수인계 직전에도 run5가 그렇게 끊겼습니다.
  - 체인 스크립트는 다시 실행하면 이어 가게 만들어 두었습니다.
- **실행 환경**
  - Chromium은 TMPDIR 소켓 경로가 길면 SIGABRT로 죽습니다. `drive_pages.py`가 짧은 임시 폴더를 씁니다.
  - root는 읽기 전용 권한을 무시합니다. 그래서 store194 명령은 `setpriv`로 nobody(65534)로 실행합니다(`as_user`).
  - Qt `xcb`는 5절의 libxcb-* 라이브러리가 없으면 `--display` 명령이 rc 1로 끝납니다.
- **해석 주의**
  - #264 `engine.py analyze`의 rc 2는 패키지가 일부러 거부한 것입니다("Legacy v2 analyzer/mix retired"). 실패로 그대로 둡니다.
  - 입력 `stems`는 스템 3개의 합이라 1샘플이 클립됩니다(peak 1.0033, 0.33%). 그래서 FAILED가 다른 입력보다 많습니다. 보고서에 이미 적었습니다.
- **추적기**: 출처 창 15,000개와 함수당 4 MiB 예산을 넘으면 해시만 남습니다. M6 변수로 예산을 키웁니다.

---

## 10. 선언한 적응 목록 (보고서에 따로 적을 것)

107c45e 보고서 4.4에 이미 있는 것:

- 채널 매핑(dual mono, BS.775 fold), 재표본화, 길이, 시험 파일 형식, 해시 고정값.
- JSON 안의 상대 오디오 이름에 입력 사본을 두는 것(출력 이름은 제외).
- WAV 리더가 형식을 거부하면 모듈이 선언한 표본율로 다시 시도하는 것.

Phase 4에서 새로 생긴 것(보고서에 추가 필요):

1. librosa 0.11.0 설치(패키지 호출이 0.10/0.11 API). 나머지 패키지 버전은 고정했습니다.
2. Python 3.11 실행(M13).
3. 문서의 `VAR=value` 접두어와 코드 블록의 `export`·`cd`를 해석해 명령 환경으로 씀.
4. smoke 스크립트의 OUT 인자.
5. 자리표시자 유도값(M14, 79개, 출처 기록).
6. vault210의 기대 해시를 사용자가 말한 ZIP 해시로 씀.
7. 코퍼스(44.1 kHz)를 48 kHz로 재표본화한 합성 입력(48k를 요구하는 명령).
8. nobody 사용자로 실행.
9. Xvfb 가상 화면.
10. PyPI 휠 폴더(sha256 대조).
11. 설치본 별칭(**패키지 파일과 바이트가 같을 때만** 그 파일로 셈).
12. 전역 훅(opt-in, 측정 중에만).

---

## 11. 확인 방법 (이어받은 직후 점검)

```bash
# 1) 원본 해시: 43,014,787 바이트, abbfd675…1849
sha256sum /home/user/work/PM212_restored.zip

# 2) overlay 적용 후 DEV 엔진 시험 (기대: 36 passed)
cd /home/user/work/r5/dev214b/Precision_Music_214_engine && python3 -B -m pytest -q -p no:cacheprovider qa/universal214/test_phase4_214.py

# 3) 명령 목록 (기대: 655개, derived 79, never 40)
python3 -B $RD $PKG /tmp/x --list | wc -l
```
