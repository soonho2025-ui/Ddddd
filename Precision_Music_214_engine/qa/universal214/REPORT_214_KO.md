# Precision Music 214 작업 보고서 (5차: 213 보고서 9절 목록 완료 작업 + 적용 불가 항목 적용)

작성: 2026-12-16, 6차 갱신 2026-12-19. 모든 수치는 이 작업 환경에서 실제로 측정한 값입니다. 측정하지 못한 것은 그렇게 적었습니다.

## 6차: 이어받은 작업 결과 (2026-12-17 ~ 12-19, batch214d)

이 절은 107c45e(5차) 이후 이어서 한 작업의 결과입니다. 아래 절들(0~11절)은 5차 보고서를 그대로 두었고, 수치가 바뀐 곳은 이 절의 값이 최종입니다.

### 6.1 지표 10개: 107c45e와 나란히

| # | 지표 | 107c45e | 이번(최종) | 차이 |
|---|---|---|---|---|
| 1 | 명세 보존율 | 1,562 / 1,562 (100.00%) | 1,562 / 1,562 (100.00%) | 0 |
| 2 | 기술 등록률 | 6,322 / 6,322 (100.00%) | 6,322 / 6,322 (100.00%) | 0 |
| 3 | 실행 경로 연결률 | 4,220 / 6,322 (66.75%) | 6,058 / 6,322 (95.82%) | +1,838 |
| 4 | 전수 적용성 평가율 | 94,830 / 94,830 (100.00%) | 94,830 / 94,830 (100.00%) | 0 |
| 5 | 적용 가능 기술 실행률 | 58,462 / 88,474 (66.08%) | 82,824 / 94,401 (87.74%) | +24,362 |
| 6 | 정상 결과 검증률 | 58,761 / 58,872 (99.81%) | 83,189 / 83,283 (99.89%) | +24,428 |
| 7 | 플랫폼 실행률 | 25 / 30 (83.33%) | 25 / 30 (83.33%) | 0 |
| 8 | 실제 음원 일반화 성능 | 10 / 11 (90.91%) | 10 / 11 (90.91%) | 0 |
| 9 | 원본 보존 충족률 | 1,605 / 1,605 (100.00%) | 1,605 / 1,605 (100.00%) | 0 |
| 10 | 전체 필수조건 충족률 | 3,670 / 6,322 (58.05%) | 5,378 / 6,322 (85.07%) | +1,708 |

- 최종 원장은 batch214d(15개 입력, 이 엔진)에 Phase 4 증거(문서 명령 실행 `evidence/cli214`, VST3 `evidence/vst214`, 패키지 시험 `evidence/tests214`)를 레거시 계층의 같은 함수로 합친 것입니다(6.3절). 합치기 전 batch214d 그대로의 지표 10은 4,122개입니다(batch214c 3,670개).
- 합친 기록은 모두 `input_level: none`(입력과 무관한 실행)이고 지표 5에서는 입력 의존 정도별로 따로 셉니다. 입력마다 바뀐 기록 수는 `evidence/batch214/phase4_applied.json`에 있습니다.

### 6.2 지표 10에서 빠진 기술의 남은 이유 (944개)

- **(1) 원래 불가능: 234개**
  - 패키지의 시험·문서 어디에도 호출이 없고, 인자를 지어내지 않고는 부를 방법이 없음: 188개
  - 사람의 승인·검토 핀이나 잠긴 원본 녹음이 필요함(스스로 만들지 않음): 22개
  - 입력을 받지 않고, 상수로 실행된 경로도 없음: 15개
  - C/C++/JS 소스인데 파이썬 호출자도 호출 계약도 없음(macOS 전용 au191 등): 9개
- **(2) 원본 자체 실패: 579개**
  - 재생하면 패키지 코드가 직접 예외를 냄: 308개
  - 패키지 가드가 입력을 거부함(형식·표본율·채널 등; 가드 문구대로 정규화해도 거부): 140개
  - 앞 단계(생산자) 함수가 이 입력에서 패키지 예외를 냄: 88개
  - REAPER 안에서는 실행됐지만 패키지 자체 검사가 세션을 거부함: 40개
  - 그 밖의 패키지 쪽 판정: 3개
- **(3) 이 환경 한계: 131개**
  - 추적에 인자 내용이 남지 않아 재생할 수 없음(이 환경의 추적 데이터 한계): 93개
  - 107c45e의 추적 데이터(7.5 GB)가 이 환경에 없어 다시 만든 저장소가 다른 추적 호출을 고름(옛 엔진도 같은 결과): 23개
  - 배치 안의 시간 한도(모듈 시간 예산, 패키지 자체 벽시계 마감)에 걸림. 단독으로는 실행됨: 9개
  - 이 환경에 없는 프로그램·모듈(gio, tkinter)이나 메모리 한도: 6개

기술별 분류와 근거 문구는 `evidence/m10_missing_classified_214d.json`에 있습니다. 분류는 기록의 이유 문구에 규칙을 차례로 적용한 것이고, 규칙도 같은 파일에 있습니다.

### 6.3 이번에 한 일과 선언한 적응

- 엔진 수정(DEV에서 고치고 작은 부분 집합으로 운영본과 비교해 나빠진 것 0개 확인 뒤 운영 엔진에 옮김, `evidence/m10ab214`):
  - a) stems: 세 스템의 합이 1샘플 클립(피크 1.0033)돼 패키지 가드가 거부하던 것을, 레거시 입력을 만들 때 피크가 1.0을 넘지 않게 여유를 두는 **선언된 적응**으로 해결.
  - b) long_20min: 이 입력에서만 실패하던 원인 중 하나인 구간 편집(advanced_edit)의 듀얼 모노 전체 복사로 인한 메모리 초과를 고침(부분 집합에서 실행 83개 → 113개).
  - c) 패키지 가드 문구가 요구하는 조건(표본율·채널·길이 등)에 맞춘 **선언된 정규화**로 다시 시도. 입력 종류 자체를 요구하는 가드는 문구를 근거로 남기고 따로 셈.
  - d) 함수 안에 정의된 클래스·콜백 복원을 재생기에서 지원.
  - e) Phase 4로도 증거가 없던 542개를 분류별로 다시 시도.
  - **재분류(FAILED → NOT_APPLICABLE): 0개.** 가드에 걸린 기록은 정규화해도 거부되면 FAILED 그대로 두고 가드 문구를 이유로 남겼습니다(6.2절 (2)의 "패키지 가드가 입력을 거부함" 140개).
  - 메모리만 바꾼 것(결과에 영향 없음): 재생 뒤 gc.freeze, 저장소 기록 캐시에서 큰 기록 제외.
- 저장소 store5b를 이 환경에서 다시 만듦(함수 5,299개, 파일 378개). 107c45e의 추적 데이터는 넘어오지 않았습니다.
- batch214d: 15개 입력 전부. long_20min만 시간 한도를 18,000초로 늘림(**선언된 적응**). 중간에 환경이 한 번 다시 시작돼 stems를 처음부터 다시 돌림.
- Phase 4 증거 합치기: batch214d를 돌릴 때 운영 엔진에 evidence/cli214·vst214·tests214가 없었습니다(핸드오프 7절 F의 순서와 다름). 같은 함수(`legacy_bridge._apply_documented/_apply_vst/_apply_tests`)를 끝난 원장의 사본에 적용했습니다(`tools/apply_phase4_214.py`). 원래 원장은 `evidence/batch214d_before_phase4/`에 그대로 있습니다. long_20min은 구간별이 아니라 합쳐진 원장에 적용했습니다.
- 문서 명령 재실행: run2r(364개 실행, rc 0 289개), run3r(원래와 같은 결과), run4r(15개 rc 0). run5, run6(재실행 포함), a6, run7, M13과 함께 최종 수집(run1 제외): 실행 증거가 있는 기술 5,713개(107c45e 잠정 수집 5,345개).
- REAPER 요청 동의 핀(PM196, PM193/PM194/PM204): 사용자 허락(12-18)에 따라 **SYNTHETIC_OFFLINE_ONLY REAPER 실행에서만** 패키지 드라이버가 계산하는 대로 넣음(**선언된 적응, 따로 셈**). 그 밖의 승인·검토 핀은 만들지 않았습니다(run2r #364를 건너뛴 이유).
- 크로미움: 브라우저 폴더 심볼릭 링크(/opt/pw-browsers → 작업 폴더)를 씀(**선언된 적응**).

### 6.4 지표 10에서 빠진 27개 (batch214c에서는 채웠던 기술)

- 22개: 저장소·추적 차이. 옛 운영 엔진도 같은 store5b에서 같은 상태가 나와 엔진 수정 때문이 아닙니다.
- 3개(LT02407, LT05061, LT05063): 배치 안의 시간 한도. 단독으로는 실행됩니다.
- 2개(LT01554, LT01605): 추적 호출이 달라 저장소 차이로 추정(옛 엔진으로는 확인 안 함).
- stems에서 NOT_APPLICABLE이던 3개(LT05146, LT05262, LT05451)는 피크 여유를 둔 뒤 실제로 실행돼 패키지 자체 오류로 FAILED가 됐습니다(다른 13~14개 입력에서도 FAILED). 그대로 보고합니다.

### 6.5 이 환경에서 못 함

- 107c45e의 추적 데이터(trace5_out, 7.5 GB)와 run2~4 실행 폴더(48 GB)는 넘어오지 않았습니다. 저장소와 실행 폴더는 다시 만들었고, 그 차이로 생긴 결과는 6.2절 (3)에 넣었습니다.
- tkinter(시스템 패키지)가 이 환경의 파이썬에 없어 그 모듈을 쓰는 기술 2개는 실행되지 못했습니다(6.2절 (3)의 6개에 포함).
- REAPER·안드로이드 SDK·크로미움·Python 3.11은 사용자가 네트워크를 허용한 뒤 이 환경에서 직접 실행했습니다. 이 항목들은 107c45e의 증거를 대신하지 않고 이번 실행 결과로 바꿨습니다.

### 6.6 원본 보호 (12-19 다시 확인)

- 복원 ZIP: 43,014,787바이트, SHA-256 `abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849` → 주어진 값과 **일치**.
- 압축 해제한 원본 1,560개 파일을 다시 대조했습니다: 일치 1,560, 바뀜 0, 없음 0.

### 6.7 최종 시험

- 전체 pytest(`qa/universal214`, 안드로이드 에뮬레이터를 켠 상태로 시작): 309 passed, 0 failed, 0 errors, 5 skipped (5047초).
- 건너뛴 시험: `qa/universal214/test_adm214.py` 1개: UNVERIFIED here: EBU ADM Renderer (ear) not installed
- 건너뛴 시험: `qa/universal214/test_server214_netns.py` 4개: needs root and iproute2 for network namespaces

## 0. 원본 복원과 보호

- `PM212_Claude_01.csv` → `02.csv` 순서로 각 행의 offset을 검증하며 base64를 풀어 결합: 크기 43,014,787바이트, SHA-256 `abbfd675…3fef1849` **완전 일치**.
- 압축 해제 1,560개 파일을 그대로 보존(`restored_manifest.json`). 작업 마지막에 1,560개 SHA-256을 다시 대조했습니다(11절).
- 원본 212.0.12 패키지는 읽기 전용 사본으로만 썼습니다. 원본 테스트·REAPER·커버리지 실행은 모두 별도 복사본(`natcov_pkg`, `reaper_pkg`, `trace_pkg`)에서 했습니다.

## 1. 한눈에 보기 (213 보고서 9절 → 214 결과)

| 213 상태 | 항목 | 214 결과(측정) | 214 상태 |
|---|---|---|---|
| BLOCKED | 안드로이드 기기 + NDK | NDK r30 4개 ABI 빌드, ARM은 qemu-user 5/5, **공식 에뮬레이터 ART(dalvikvm64/32) 5/5, 설치한 APK `am instrument` 5/5** | 완료(실제 휴대폰만 UNVERIFIED) |
| BLOCKED | REAPER Lua 107개 | REAPER 7.86(실행 파일 SHA-256 = 패키지 고정값)에서 실행: EXECUTED 66, FAILED 40, BLOCKED 1, UNVERIFIED 0 | 막힘 해소. FAILED 40개는 패키지 스크립트 자체 검사가 REAPER 7.86 세션을 거부(2.2) |
| BLOCKED | PyQt5·tkinter 모듈과 테스트 | 설치 후 원본 테스트 314개 모듈 전부 실행: PASS 3,213 / FAIL 1 / SKIP 17(213: 3,198/5/28) | 완료 |
| BLOCKED | playwright | playwright 1.63 + Chromium: 원본 `ui192` 그대로 FAIL(원본 페이지 CSP가 시험의 eval을 막음), `bypass_csp`만 켜면 PASS | 실행 완료, 원본 비호환 1건 기록 |
| BLOCKED | OR-Tools | 설치, 원본 테스트 안에서 통과 | 완료 |
| BLOCKED | 시간 초과 1 | 214 입력별 레거시 실행에서 시간 초과 BLOCKED: 2.4 | 2.4 |
| UNVERIFIED | 실제 녹음 검증 | MAESTRO·NSynth·Groove·LibriSpeech로 11개 주장 중 10개 측정(3.1) | 7박자만 UNVERIFIED(데이터 없음) |
| UNVERIFIED | 원격 서버 | 네트워크 네임스페이스 + veth, 루프백 아닌 주소에서 TLS 서버 시험 4 passed | 인터넷 공개 서버 배치는 안 함 |
| UNVERIFIED | C 함수 4개 | gcov 함수 단위 계수: C 53개 중 40개 실행 확인, 9개 빌드만(호출 0), 4개 기록 없음 | 3.3 |
| UNSUPPORTED | 오브젝트 기반 Atmos(ADM) | ADM BWF 읽기·렌더 구현, EBU `ear` 참조 구현과 비교 검증 | 완료 |
| UNSUPPORTED | 기존 기술 약 2,700개 | 입력별 UNSUPPORTED 1,604~1,643개, 합집합 1,554개(213 드럼+보호 2,727) | 감소, 남은 이유는 4.2 |
| NOT_APPLICABLE | 적용 불가 25.7%(1차 합집합 1,624개) | 선언한 적응으로 적용: 합집합 **382개(6.0%)**, 입력별 416~431개 | 4.4 |
| UNSUPPORTED | 긴 파일 모드의 기존 기술 | 긴 파일을 분석 세그먼트(처음·가운데·끝)로 나눠 레거시 실행층 실행: 실제 실행 3,823개 | 완료(4.2) |
| FAILED | 기존 기술 입력당 130~217개 | 입력당 FAILED 247~386개: 실제로 입력에서 호출한 함수가 크게 늘어난 결과(4.2) | 이유 전부 기록 |
| PARTIAL | 다운믹스·스트리밍·중간 재개·다성 프레임 음높이 | 5절 | 완료 |
| (새로 발견) | 1차 배치에서 레거시 입력 사본 덮어씀 | 원인 수정, 15개 입력 전부 다시 실행, 실행 중 입력 사본 무결성 15/15 | 4.3 |

핵심 수치(15개 입력, 기술 6,322개; 1차 배치는 4.3의 결함 때문에 비교용으로만 씁니다):

| 합집합(기술마다 가장 좋은 상태) | 1차 배치(결함 있음, 14개 입력) | 214 최종(15개 입력) |
|---|---|---|
| 실제 실행(EXECUTED+ANALYSIS_ONLY) | 2,503 (39.6%) | **4,017 (63.5%)** |
| └ 입력 샘플이 직접 들어가거나 입력 처리 중 실행 | 2,391 | 2,846 |
| └ 입력의 성질만 들어감 | 112 | 166 |
| └ 입력과 무관(시험 상수로 실행, 입력 실행으로 세지 않음) | 0 | 1,005 |
| NOT_APPLICABLE | 1,624 (25.7%) | **382 (6.0%)** |
| UNSUPPORTED | 1,788 | 1,554 |
| FAILED | 284 | 273 |
| BLOCKED | 2 | 3 |
| UNVERIFIED | 121 | 93 |

명세 10.2의 분리 지표 10개는 분자·분모와 함께 12절에 있습니다.

## 2. 막힘(BLOCKED) 항목

### 2.1 안드로이드 (213: BLOCKED → 214: 에뮬레이터 ART·APK에서 실행 확인)

| 항목 | 결과 |
|---|---|
| NDK 빌드 | 공식 NDK r30(SHA-1 공식 목록 일치)으로 arm64-v8a, armeabi-v7a, x86_64, x86 빌드. ELF 기계·bionic 의존·JNI 진입점 4개 확인 |
| ARM 실행 | arm64/armv7 코드를 bionic 정적 실행 파일로 qemu-user에서 5개 사례 실행, Python 기준값과 일치 |
| ART 실행 | 공식 에뮬레이터(Android 11, API 30, ART 2.1.0, 소프트웨어 에뮬레이션)에서 `dalvikvm64`/`dalvikvm32`로 x86_64/x86 라이브러리 5/5 PASS |
| 설치한 APK | aapt2·d8·zipalign·apksigner로 만든 APK를 `adb install` → `am instrument`: `System.loadLibrary`로 `lib/x86_64`, `lib/x86`에서 불러 5/5 PASS, version 213000 |
| 테스트 | `test_android214_ndk.py` 7 passed, `test_android214_emulator.py` 3 passed(처음 측정 91.7초, `evidence/android214/pytest_emulator.log`). 최종 전체 테스트(최종 코드)에서도 에뮬레이터를 켠 상태로 이 파일 3개가 모두 통과했습니다(SKIP·실패 없음); 그 시험이 끝난 뒤 에뮬레이터를 껐습니다 |
| 아직 아닌 것 | 실제 휴대폰(물리 기기) 실행 없음. ART 위의 ARM ABI 실행 없음(ARM은 qemu-user 정적 실행만) |

### 2.2 REAPER Lua 107개 (213: 전부 BLOCKED)

사용자 승인으로 reaper.fm 접속을 열고 REAPER 7.86 Linux x86_64를 받았습니다(tar SHA-256 공식 값과 일치). **실행 파일 SHA-256이 패키지가 고정해 둔 값(`offline196.IMAGE = 5a3e7719…`)과 정확히 같습니다.** Xvfb 화면에서 실행했고, REAPER 안의 Lua는 패키지 스크립트를 바꾸지 않고 `dofile`로 감싸 `debug.sethook`으로 함수 진입을 기록했습니다(`tools/reaper214/`).

| 패키지 경로 | 결과 |
|---|---|
| `test_offline196.Host.test_actual_host`(패키지 자체 테스트) | **PASS** (16~17초, 산출물 14개) |
| project194 실행 | `SYNTHETIC_PROJECT_MEASURED`, host_executed True |
| host204 측정 3종(90bars, 142s, 142.02s) | 3개 모두 `SYNTHETIC_MEASURED` |
| daw191 준비→REAPER→검증 | `BOUNDED_AUTOMATION_MATCH`, dry 최대 오차 5.96e-8 |
| hosts193, native192 | REAPER에서 실행됐지만 **패키지 자체 검사 실패**: 렌더 길이 147,648프레임, 패키지 기대값 147,692프레임(44프레임 짧음), `baseline geometry` |
| host190 | 213에서는 "설치된 VST3 효과"가 없어 BLOCKED. 214에서는 **패키지가 직접 만드는 VST3**(`qa/finish212` `focus212.compile_native`, 'PM Focus 212', 제조사 'Precision Music', SDK 없이 패키지 소스로 이 자리에서 빌드)를 REAPER 플러그인 폴더에 넣었습니다. REAPER가 이를 `VST3: PM Focus 212 (Precision Music)`로 찾았고(스크립트의 `EnumInstalledFX` 단언 통과), 운영자 승인 뒤 프로젝트를 열었습니다. 그러나 효과를 불러오기 전에 **스크립트 자체 단언 `tempo readback`(run.lua:68, 두 번째 템포 표지 읽기)이 REAPER 7.86에서 실패** → FAILED(화면 `evidence/reaper214/host190_tempo_readback.png`) |
| daw212 | 213 보고 직후 제 드라이버가 키트의 예약 파일(`PM212/<nonce>/<이름>`, 스크립트가 `r+b`로 열어 덮어씀)을 지운 것이 실패 원인이었습니다. 고친 뒤 REAPER가 예약 파일 4개를 28초 만에 모두 다시 썼고, `daw212.inspect` 결과: dry/repeat 차이 0(비트 일치), 대응 셀 27/27, 표지 최대 오차 1/52,000,000,000. **판정은 REJECT**: 문제는 하나뿐이며 `DIRTY_TAB`(스크립트의 실행 취소 뒤에도 REAPER 7.86이 탭을 '변경됨'으로 보고) → FAILED |

운영자 조작 기록: REAPER 첫 실행 질문("portable install … scan system VST/CLAP/LV2 paths?")에 "No"(offline196이 ini로 하는 선택과 같음), daw191의 "Local review … save paired WAV?"에 기본값 "Yes". 모두 시각과 함께 `evidence/reaper214/hosts_*.json`에 남겼습니다.

함수 단위 결과(107개, `evidence/lua214/status.json`):

| 상태 | 개수 | 내용 |
|---|---|---|
| EXECUTED | 66 | REAPER 7.86 안에서 진입했고 그 세션을 패키지 검사가 통과(offline196 gain/project 34, platform194/project 18, daw191 14) |
| FAILED | 40 | REAPER 안에서 실행됐지만 패키지 검사가 그 세션을 거부(native192/reaper.lua 15 `baseline geometry`, daw212.lua 21 `DIRTY_TAB`, host190.lua 4 `tempo readback`) |
| BLOCKED | 1 | host190.lua `render`: 스크립트가 REAPER 안에서 돌았지만 그 앞의 단언에서 멈춰 도달하지 못함 |
| UNVERIFIED | 0 | (213: 107개 전부 BLOCKED) |

입력별 원장에서는 REAPER 스크립트가 입력 오디오를 받지 않으므로, 기계에서 EXECUTED로 확인된 66개는 NOT_APPLICABLE(근거 첨부), 나머지는 기계 수준 상태(FAILED/BLOCKED/UNVERIFIED)를 그대로 씁니다.

### 2.3 PyQt5·tkinter·OR-Tools 모듈과 테스트

설치 후 원본 테스트 314개 모듈 전부를 다시 실행했습니다(호출 추적 없이, 함수 단위 C/C++/JS/Lua 커버리지 수집과 함께). 원본 테스트 314개 모듈은 모두 실행됐습니다.
- 결과: PASS 3,213, FAIL 1, SKIP 17(213: 3,198/5/28). REAPER 시험 1개는 REAPER 환경 변수를 주면 따로 통과하므로 실질 3,214/1/16입니다.
- FAIL 1: `test_audit122`. 원본 데이터 자체의 버전 불일치(`.codex-plugin` 204.0.0 vs `plugin.json` 212.0.1)이고, 원본은 고치지 않습니다.
- SKIP 17: Qt 위젯 수동 확인 1, macOS AudioUnit 1, REAPER 1(따로 통과), 외부 음색 은행·SF2 9(phrase194, timbre196, transcribe194, analyze192, expression194 2, perform193, poly193, repair192), batch7 전곡 수동 1, rack196 VST3 모듈 2, platform194 비특권 복제 2.

**playwright·브라우저 UI**: Python playwright 1.63.0을 설치하고 이 환경의 Chromium(빌드 1243)으로 원본 `qa/ui192.py`를 그대로 실행했습니다(`tools/ui214/run_ui192.py`).
- 원본 그대로 실행하면 **FAIL**입니다. listen192 페이지의 CSP(`script-src 'unsafe-inline'`, `unsafe-eval` 없음)가 playwright의 문자열 술어 `wait_for_function("…")` 평가(eval)를 막습니다. playwright 1.40에서도 같은 오류가 납니다. 원본 시험 코드와 원본 페이지 정책이 서로 맞지 않는 문제입니다.
- playwright의 공식 페이지 옵션 `bypass_csp=True` 하나만 켜면 **PASS**합니다(2.6초). 두 시점(390×824, 1200×960) 모두에서 원본 단언을 통과했습니다: 검사 23개, 점수칸 12개, 스크립트 오류 없음, A/B 재생, 다운로드 양식, 제출 상태 RETAIN_ORIGINAL·승인 없음.
- 증거: `evidence/ui214/ui192_plain.json`, `ui192_bypass.json`.

`panel204.js`는 패키지 자체 고정 데이터(`session204.produce`)로 만든 작업대 페이지에서 실행했습니다. Chromium의 V8 정밀 커버리지로 재서 함수 7개가 모두 실행됐습니다(stage 3, enablePair 2, taps 2, valuesOf 3, phaseRecord 1, audioUrl 6, phaseStatus 3회; `tools/ui214/cover_panel204.py`). `dry213.cjs`와 `test_dry213.cjs` 14개 함수도 패키지 문서의 명령(`node qa/finish212/test_dry213.cjs`, 검사 49개 통과)으로 모두 실행됐습니다(`evidence/ui214/`).

### 2.4 시간 초과

- 호출 추적을 켠 상태에서 시간 초과난 원본 모듈은 3개입니다(budget194, budget_fir194, solver196). 추적 없이 돌리면 3~4초에 통과합니다. 이 3개 모듈의 재생 계약은 추적 없이 실행한 결과와 다른 모듈의 기록으로 채웠습니다.
- 214 입력별 레거시 실행에서 BLOCKED는 입력당 2~6개입니다(213 드럼+보호 166).
- 큰 재생 묶음을 쓰는 모듈 13개(작업자 최대 RSS 6.5 GB)는 한 번에 하나만, 8 GB 상한으로 돌립니다. 나머지는 작업자당 3 GB 상한입니다. 그래서 OOM으로 죽는 작업자가 없습니다.

## 3. 미검증(UNVERIFIED) 항목

### 3.1 실제 녹음 검증 (`evidence/real_audio/`)

| 기능 | 데이터 | 측정 |
|---|---|---|
| 다성 음표 | MAESTRO | 음표 F(50 ms, 음높이) 평균 0.407(0.324~0.521). 합성 신호 0.915보다 크게 낮음 |
| 프레임 다성 음높이 | MAESTRO | P 0.446, R 0.526, F 0.483 |
| 확장 화음 | MAESTRO | 정확 일치 25.5%, 근음 43.8%, 음 집합 Jaccard 0.718 |
| 단음 음높이 | NSynth | 50센트 이내 84.5%, 유성 판정 90.4%, 옥타브 오류 2.8% |
| 포먼트 보존 | LibriSpeech/librosa | 보존 모드 포먼트 이동 중앙값 98센트(음높이 이동의 −0.064배), 비보존 323센트(0.548배) |
| 템포 | Groove MIDI 52곡 | Acc1 34.6%, Acc2 67.3%. 템포를 내지 않은 7곡(자기상관 강도 0.068~0.095 < 0.1) |
| 박자 | Groove MIDI | 추정 박: 3/4 3/5, 4/4 30/40, 5/4 0/1, 5/8 1/1, 6/8 4/5. 정답 박 사용 시 48/52 |
| 마스킹 | 실제 녹음 | 방향 검사 통과 |
| 7박자 | — | **데이터 없음 → UNVERIFIED** |

11개 주장 중 10개 측정, 1개(7박자) 미검증. 박 추적기는 Ellis(2007) 방식대로 시작 강도 포락선을 표준편차로 정규화하고 가우시안으로 평활하도록 고쳤습니다(4/4 정답률 5/40 → 30/40).

### 3.2 원격 서버 배치

리눅스 네트워크 네임스페이스와 veth 쌍(10.214.0.1/30)으로 루프백이 아닌 주소에서 TLS 서버를 띄워 시험했습니다(`test_server214_netns.py` 4 passed): 작업 왕복과 SHA 일치, 트래픽이 veth로 흐름, 잘못된 토큰 401, 잘못된 CA 거부, 승인 없는 비루프백 바인드 거부. **인터넷에 공개된 실제 별도 서버 배치는 하지 않았습니다**(사용자 서버 주소·인증서·승인 필요).

### 3.3 C 함수 단위 추적 (213: C 4개 UNVERIFIED + 49개 UNSUPPORTED)

원본 테스트 실행 중 컴파일러 호출에 `--coverage`를, node에 V8 정밀 커버리지를 주입해 함수별 호출 수를 모았습니다(`evidence/natcov214/functions.json`): 컴파일 75회, 카운터가 기록된 실행 69회.

| 언어 | 함수 수 | 실행 확인 | 빌드만 됨(호출 0) | 기록 없음 |
|---|---|---|---|---|
| C | 53 | 40 | 9 | 4 |
| C++ | 295 | 136 | 34 | 125 |
| hpp | 14 | 8 | 0 | 6 |
| JS | 160 | 160(153 + Chromium 7) | 0 | 0 |
| CJS | 14 | 14(node V8) | 0 | 0 |

기록 없는 함수의 주된 원인: width210.cpp 35·focus212.cpp 32(VST3 번들을 만들지만 카운터 파일이 써지지 않음), platform194 echo/rack 38(이 테스트 경로에서 컴파일되지 않는 분기), au191.cpp 5(macOS AudioUnit 전용). JS와 CJS는 214에서 기록 없는 함수가 0개가 됐습니다(2.3).

## 4. 지원 불가(UNSUPPORTED) 항목

### 4.1 오브젝트 기반 Atmos(ADM)

ADM BWF(BS.2076/BS.2088) 읽기·렌더를 구현하고 EBU `ear` 참조 구현과 비교 검증했습니다(`test_adm214.py`). 긴 파일 모드에서도 chna/axml 보존과 렌더 확인(`test_long214.py`).

### 4.2 기존 기술 약 2,700개와 긴 파일 모드

213에서 레거시 실행층은 바꾸지 않았습니다. 214에서는 원본 테스트를 함수 호출 단위로 다시 추적해(`tools/trace5`, 314개 모듈, 43만 줄) 재생 저장소를 만들었습니다(함수 5,255개, 파일 378개, 데이터 25,245개). 그 위에서 각 함수를 **그 함수에 인자를 만들어 준 생산자 호출까지 거슬러 올라가 입력으로 다시 계산**해 호출합니다.

입력 단위 비교(드럼+보호 입력, 213 → 214):

| 상태 | 213 | 214 |
|---|---|---|
| EXECUTED | 467 | 2,328 |
| ANALYSIS_ONLY | 512 | 1,561 |
| NOT_APPLICABLE | 2,276 | 426 |
| BLOCKED | 166 | 4 |
| UNSUPPORTED | 2,727 | 1,620 |
| FAILED | 170 | 290 |
| UNVERIFIED | 4 | 93 |

15개 입력 합집합(기술마다 가장 좋은 상태): EXECUTED 2,503, ANALYSIS_ONLY 1,514, NOT_APPLICABLE 382, BLOCKED 3, UNSUPPORTED 1,554, FAILED 273, UNVERIFIED 93.

이번에 고친 재생 하네스 문제(원본이 아니라 제 실행층의 결함):
- 같은 임시 폴더에 고정 파일을 배타적으로 다시 만들다 FileExistsError가 났습니다(약 70개 함수). 이제 샌드박스 안의 잔여 파일만 지우고 다시 호출합니다. 파일 이름 없이 경로만 담긴 예외(`FileExistsError(p)`)도 처리합니다.
- 복원한 실행 파일에 실행 권한이 없었습니다(ELF·`#!` 파일에 다시 부여).
- Qt 위젯을 만들기 전에 QApplication이 없어 작업자가 중단됐습니다(원본 Qt 시험처럼 먼저 생성).
- 메모리 상한에 걸린 뒤에도 같은 작업자를 계속 써서 이웃 함수까지 실패로 기록됐습니다. 이제 새 작업자로 이어서 돌립니다.
- 함수마다 만든 임시 폴더가 쌓여 디스크를 채웠습니다(입력 하나에 38 GB). 이제 평가가 끝날 때마다 지웁니다.
- 입력 사본을 링크로 넘겨 패키지 함수가 그 링크를 통해 입력 사본을 덮어썼습니다(4.3). 가장 큰 결함이었고, 고친 뒤 15개 입력을 전부 다시 실행했습니다.
- 표본율 인자(`samplerate=48000`)를 입력 길이로 바꿔 넣는 규칙 오류(시험 오디오가 정확히 1초일 때)를 고쳤습니다.

남은 UNSUPPORTED 주된 이유(합집합 기준, 개수 | 이유):

| 개수 | 이유 |
|---|---|
| 146 | nested function: no test call observed, and its enclosing function did not run it on this input |
| 133 | js source: no Python caller built or ran it for this input, and no invocation contract binds it to audio direc |
| 97 | instance of Result could not be constructed: required parameter(s) stream, descriptions, verbosity: no test ca |
| 94 | replay of mN.N.N: argument 'X' (bytes) was recorded as a hash only (storage budget); replay of mN.N.N: argumen |
| 52 | replay of mN.N.N: argument 'X' (bytes) was recorded as a hash only (recomputed through its producer); replay o |
| 30 | binding by parameter names was rejected by the function (ValueError); no test-observed contract exists |
| 28 | replay of mN.N.N: producer measure failed on this input (ValueError: N kHz required); replay of mN.N.N: produc |
| 26 | required parameter(s) spec: no test call observed and no input-derived meaning by name |
| 24 | the traced call carries test-specific consistency values that the test computed itself (not by a package call) |
| 23 | cpp source: no Python caller built or ran it for this input, and no invocation contract binds it to audio dire |
| 21 | instance of Studio could not be constructed: required parameter(s) pin, engine: no test call observed and no i |
| 15 | argument 'X' needs an existing .json file not derived from the audio input |

남은 FAILED 주된 이유(합집합 기준):

| 개수 | 이유 |
|---|---|
| 40 | machine-level result of this REAPER script function (not input-dependent): entered inside REAPER, but the pack |
| 18 | replayed on this input with the whole provenance chain and raised ValueError: regular file and budget |
| 12 | replayed on this input with the whole provenance chain and raised ValueError: input missing |
| 11 | replayed on this input with the whole provenance chain and raised ValueError: operands could not be broadcast  |
| 7 | replayed on this input with the whole provenance chain and raised ValueError: integer N..N required |
| 5 | called with the test-observed contract bound to this input and raised ValueError |
| 5 | replayed on this input with the whole provenance chain and raised KeyError: 'X' |
| 4 | replayed on this input with the whole provenance chain and raised FileNotFoundError: [Errno N] No such file or |
| 4 | replay of mN.N.N: argument 'X' (array [N, N]) was recorded as a hash only: the per-function storage budget was |
| 3 | replayed on this input with the whole provenance chain and raised ValueError: map domain |

FAILED가 213보다 많은 까닭: 213은 테스트에서 본 인자 모양을 입력에 맞춰 넣기만 해서, 실제로 호출된 함수가 입력당 979개였습니다. 214는 생산자 사슬 전체를 입력으로 다시 계산해 실제 실행이 크게 늘었습니다. 그만큼 입력에서 예외를 내는 함수도 드러났습니다(예: 테스트 고정 길이를 전제한 배열 연산, 테스트가 직접 계산한 일관성 값). 모든 FAILED에는 예외 종류와 메시지가 붙어 있습니다.

C/C++/JS 함수의 입력별 상태: 이 입력에서 Python 호출자도, 패키지 문서에 적힌 명령줄 계약(4.6)도 그 소스를 빌드·실행하지 않은 함수는 UNSUPPORTED로 둡니다. 기계 수준에서 실행됐다는 증거(3.3, 2.3)는 기록에 `machine_evidence`로 붙였고, 성공으로 세지는 않았습니다. 빌드·실행은 됐지만 그 함수의 계수기가 0이거나 계수 파일이 없으면 UNVERIFIED입니다.

긴 파일 모드(20분): 분석 세그먼트 처음·가운데·끝 3개에 레거시 실행층 전체를 돌렸습니다. 실제 실행 3,823개, 상태 {"EXECUTED": 2324, "NOT_APPLICABLE": 434, "UNSUPPORTED": 1634, "ANALYSIS_ONLY": 1499, "FAILED": 336, "BLOCKED": 2, "UNVERIFIED": 93}. `--legacy-segments all`로 모든 세그먼트를 돌릴 수도 있습니다(시간이 세그먼트 수에 비례).


### 4.3 입력 보호 결함(1차 배치)과 수정

1차 배치(`batch214`, 14개 입력 완료) 결과를 점검하다가 제 실행층의 결함을 찾았습니다. **보고된 1차 수치(합집합 실제 실행 2,503개 등)는 이 결함 때문에 믿을 수 없어 최종 결과로 쓰지 않았습니다.** 1차 결과는 결함의 증거로 그대로 보관합니다(`evidence/batch214_first_defect.json`).

| 확인한 사실 | 측정 |
|---|---|
| 레거시 함수에 주는 입력 WAV 사본(`legacy/input.wav`) | 14/14개 입력에서 입력이 아닌 파일로 바뀌어 있음: 48 kHz 2채널 DOUBLE 48,000프레임(1초), stereo_music은 264,600 Hz로 기록 |
| 사용자 입력 원본 파일(코퍼스) | 실행 전 원장의 SHA-256 = 지금 SHA-256: 14/14 (바뀌지 않음) |
| 원본 형식 사본(`input_original.*`) | 원본과 SHA-256 일치 13개 (바뀌지 않음) |

원인:
1. 재생기가 시험이 쓰던 오디오 경로에 입력 사본을 **심볼릭 링크**로 두었고, 패키지 함수(`v6.wavwrite`, libsndfile)가 그 경로에 쓰면서 링크를 따라 입력 사본을 덮어썼습니다.
2. 이름으로 묶는 경로(by-name, 213 계약)가 입력 경로를 그대로 넘겼습니다.
3. 재생기 길이 규칙이 `samplerate=48000` 인자를 입력 길이로 바꿔 넣었습니다(그래서 264,600 Hz).

영향: 덮어쓴 뒤에 파일로 입력을 읽은 재생은 입력이 아닌 1초짜리 신호로 실행됐습니다. 그래서 1차의 "입력에서 실행" 수치를 쓰지 않았습니다.

수정(모두 시험으로 확인):
- 입력은 항상 **비공개 사본**으로 넘깁니다(링크 없음). 함수가 그 사본을 덮어쓰거나 지워도 다른 함수가 받는 입력은 바뀌지 않습니다.
- 작업자 쓰기 가드에 보호 목록을 두어 입력 파일(실제 경로 기준)에 쓰기·삭제·이동을 거부합니다. C 수준에서 쓰는 libsndfile(`soundfile.SoundFile`)도 막습니다. 보호된 파일을 가리키는 링크에 쓰면 링크만 바꿉니다(쓰기 시 복사).
- by-name·213 계약 경로도 사본을 받습니다. 표본율 이름의 인자는 길이 규칙에서 뺐습니다.
- 매 실행 끝에 입력 사본 3개(프레임, WAV, 원본 형식)의 SHA-256을 다시 재서 원장에 `input_integrity`로 남깁니다.
- 시험: `test_phase3_214.py`의 통합 시험은 함수가 받은 경로에 덮어쓰기·덧붙이기를 해도 입력 사본과 원본 사본의 해시가 그대로인지 봅니다. **고치기 전 코드에서는 이 시험이 실패**(원본 사본 해시 변경)하고, 고친 코드에서는 통과합니다.

결과: 고친 코드로 15개 입력을 전부 다시 실행했고, 실행 중 입력 사본 무결성은 **15/15**입니다(7절 표 마지막 열).

### 4.4 적용 불가(NOT_APPLICABLE) 항목 적용

요청에 따라 "적용 불가"를 그대로 두지 않고, 함수마다 **선언한 적응**으로 입력에 적용하도록 계획을 바꿨습니다. 정의역이 맞지 않는 경우까지 억지로 성공으로 표시하지 않도록, 적응마다 기록에 무엇을 바꿨는지 적고(`adaptation`) 따로 셉니다.

적용한 적응:

| 적응 | 언제 | 무엇을 |
|---|---|---|
| 채널 매핑 | 함수 가드가 모노/스테레오를 요구하거나 기록된 호출이 다른 채널 수였을 때 | 모노 → 스테레오는 dual mono(L=R, 독립 L/R 정보를 만들지 않음을 명시), 5.1·7.1.4 → 스테레오/모노는 ITU-R BS.775 표(엔진 `k_spatial`의 표와 같음, LFE 제외) |
| 재표본화 | 가드 메시지의 표본율(48 kHz 등), 모듈의 표본율 상수, 또는 기록된 호출의 오디오 형식 | polyphase 재표본화(scipy `resample_poly`) |
| 길이 | 가드가 밝힌 범위(예: 1..20 s), 또는 길이를 거부했지만 범위를 밝히지 않을 때 기록된 호출의 길이 | 입력 앞부분을 잘라 씀. 자르지 않은 시도가 실패한 뒤에만 |
| 시험 파일 형식 | 시험이 쓴 오디오 파일의 샘플 형식이 기록돼 있을 때 | 입력 사본을 그 형식(DOUBLE, PCM_16 등)으로 씀(같은 샘플) |
| 상대 파일 이름 | 시험이 직접 만든 `a1.wav` 같은 파일 이름을 넘긴 호출 | 그 이름에 입력 사본을 둠. 함수가 그 파일을 실제로 읽었을 때만 입력 의존으로 셈 |
| 인자 안의 상대 파일 이름 | 시험이 폴더 인자에 직접 써 둔 파일을 사전·목록 인자 안에서 이름으로 가리킨 호출(`{'path': 'mono.wav', 'sha256': …}`, 트랙·예시 목록). 기록에는 폴더 이름만 있고 내용은 없음 | 다른 인자를 계산하기 전에 그 폴더의 그 이름 자리에 입력 사본을 둠(이미 있는 파일은 그대로). 그 파일을 읽거나 해시하는 생산자는 사본을 보고, 호출자의 고정값도 사본의 해시가 됨. 이름이 여럿이면 모두 같은 입력이므로, 서로 다른 녹음을 요구하는 함수는 스스로 거부함. 출력 키(`out`·`export`·`render`·`report` 등) 아래의 이름은 함수가 만들 파일이므로 쓰지 않음 |
| JSON 파일 안의 상대 이름 | 요청·목록 JSON 파일이 자기 폴더 기준의 이름으로 오디오를 가리키는 호출(예: `daw212 --prepare inputs.json`, 패키지의 `strict_path`가 그 폴더 기준으로 찾음) | JSON을 복원한 폴더의 그 이름 자리에 입력 사본을 둠(이미 있는 파일은 그대로, 출력 키 아래 이름은 제외). JSON 안의 해시 고정값도 사본의 해시로 바꿈 |
| 패키지 WAV 리더의 형식 거부 | 패키지의 WAV 리더가 입력 사본을 이유 없이 `unsupported format`으로 거부할 때(lab190 `read_wav`는 48 kHz·1–2채널만, backlog109는 `48k mono/stereo and frame budget`) | 거부한 함수의 모듈이 선언한 표본율 상수(없으면 그 모듈이 가져온 패키지 모듈들이 모두 같은 값으로 선언한 상수)로 polyphase 재표본화한 사본으로 한 번 더 시도. 3채널 이상은 BS.775로 스테레오로 접음. 다시 거부되면 처음 상태 그대로 둠. 가드 문구의 `48k`도 48 kHz로 읽음(`8k frames`처럼 개수인 경우는 제외) |
| 해시 고정값 | 호출자가 넘긴 파일의 SHA-256(인자, `{'path', 'sha256'}` 참조, 고정 JSON 안의 값) | 그 파일을 입력 사본으로 바꿨으므로 호출자의 고정값을 사본의 해시로 바꿈(사슬로 이어진 값까지) |
| 입력 성질 리터럴 | 채널 수·프레임 수·길이(초) 인자 | 입력의 값으로 바꿈 |
| 입력과 무관한 함수 | 어떤 기록된 호출도 오디오·파일·표본율을 받지 않는 함수 | 시험의 상수 인자로 **이 입력의 실행 안에서** 호출. 입력과 무관한 실행으로 따로 세고, 입력에서 실행한 것으로 세지 않음 |

결과(합집합, 기술마다 가장 좋은 상태의 입력 의존 정도):

| 입력 의존 정도 | 1차 배치 | 214 최종 |
|---|---|---|
| 입력 샘플·파일·바이트가 호출에 직접 들어감 | 1,582 | 1,750 |
| 입력을 처리하던 패키지 호출 안에서 실행 | 737 | 850 |
| 입력을 처리하는 동안 gcov/V8이 계수한 네이티브·JS 함수 | 72 | 246 |
| 입력의 성질(표본율·채널 수·길이)만 들어감 | 112 | 166 |
| 입력과 무관: 시험의 상수 인자로 이 입력의 실행 안에서 호출 | 0 | 1,005 |

- NOT_APPLICABLE: 1차 합집합 1,624개(25.7%) → **382개(6.0%)**. 입력별 416~431개.
- 선언한 적응을 쓴 실행: 15개 입력 합계 7,737건(기록마다 `adaptation`).

남은 NOT_APPLICABLE 주된 이유(합집합 기준):

| 개수 | 이유 |
|---|---|
| 99 | takes no audio-derived input: none of its N traced call(s) receives audio, an audio file, audio bytes, a sampl |
| 69 | takes no audio-derived input (the by-name binding uses no input-derived data (constants only), so it says noth |
| 66 | REAPER session script function, verified on this machine (entered inside REAPER N.N/linux-xN_N (binary SHA-N e |
| 61 | takes no audio-derived input (the observed test binding uses no input-derived data (constants only), so it say |
| 19 | outside the function's domain: its own precondition guard rejected this input (ValueError: unsupported format) |
| 8 | replay of mN.N.N: argument 'X' (bytes) was recorded as a hash only (storage budget); replay of mN.N.N: argumen |
| 4 | replay of mN.N.N: argument 'X' (bytes) was recorded as a hash only (recomputed through its producer); replay o |
| 4 | outside the function's domain: its own precondition guard rejected this input (ValueError: partition entire st |
| 3 | replay of mN.N.N: producer append failed on this input (ValueError: stale or untrusted head) | N binding: take |
| 3 | outside the function's domain: its own precondition guard rejected this input (ValueError: N kHz finite float  |
| 2 | outside the function's domain: its own precondition guard rejected this input (ValueError: unreliable pitch re |
| 2 | outside the function's domain: its own precondition guard rejected this input (ValueError: Nk mono/stereo and  |

- 가드가 표본율·채널·형식을 이유로 거부해 선언한 정규화(재표본화·채널 접기·길이)로 한 번 더 시도했지만 그래도 실행되지 않은 기록: 15개 입력 합계 5,055건(기록마다 `normalization_attempt`). 다시 시도했을 때 멈춘 이유(많은 순): `argument 'X' is an object (function) with no input-derived construction` 524; `called with the test-observed contract bound to this input and raised ValueError` 312; `argument 'X' is raw bytes not derived from the input by contract` 287; `the traced call carries test-specific consistency values that the test computed itself (no` 251; `binding by parameter names was rejected by the function (ValueError); no test-observed con` 238; `takes no audio-derived input (the observed test binding uses no input-derived data (consta` 200. 정규화로 맞출 수 있는 것은 표본율·채널·길이뿐이라, 다른 이유(입력에서 만들 수 없는 인자, 서로 다른 음원·보정 구간 같은 패키지의 다른 조건)로 멈춘 것은 그대로 둡니다.

남은 것을 억지로 적용하지 않은 까닭:
- **REAPER 세션 스크립트(Lua 66개)**: 패키지의 REAPER 경로가 합성 세션만 받도록 되어 있습니다(동의 조건 `SYNTHETIC_OFFLINE_ONLY`, `daw191.build`는 서명된 재생 가져오기만 허용). 입력 오디오로 돌리려면 원본 스크립트나 동의 조건을 바꿔야 하는데, 원본은 고치지 않는다는 조건 때문에 하지 않았습니다. 이 66개는 REAPER 7.86 안에서 실행됐고(2.2) 근거가 기록에 붙어 있습니다.
- **정의역 밖**: 함수 자신의 가드가 입력을 거부한 경우입니다. 예를 들어 최소 길이보다 짧은 입력(3초 입력에 "4–31초"): 무음으로 늘리거나 반복하면 없는 소리를 만드는 것이라 하지 않았습니다. 서로 다른 녹음 여러 개가 필요한 함수(서로 다른 참조, 겹치지 않는 스템): 입력이 하나뿐이라 같은 입력을 여러 번 넣으면 함수가 거부합니다.
- **입력을 받지 않고 상수로도 실행되지 않은 함수**: 상수 실행이 이 환경에서 예외를 내 이유와 함께 NOT_APPLICABLE로 남았습니다.

### 4.5 2차 배치 중 발견한 페이지 드라이버 결함과 수정

2차 배치를 돌리는 동안 끝난 입력(mono_pitch)의 남은 UNSUPPORTED를 나누다가, JS/CJS 함수 174개가 **전부** UNSUPPORTED인 것을 보고 찾은 결함입니다. 실행 폴더의 `legacy/natcov`에 페이지 실행 결과(`js_*`, `pages_run.json`)가 하나도 없었습니다.

- 원인: Chromium은 TMPDIR 아래에 Unix 소켓(`.org.chromium.Chromium.XXXXXX/SingletonSocket`)을 만드는데, 소켓 경로는 최대 107바이트입니다. 배치의 TMPDIR(`RUN/legacy/tmp`, 75바이트)에 46바이트가 붙어 한도를 넘었고, Chromium이 시작하자마자 SIGABRT로 끝났습니다. 브리지가 페이지 드라이버의 출력을 버리고 있어서 배치 요약에 드러나지 않았습니다. 개발 실행은 짧은 경로에서 돌아서 정상이었습니다.
- 재현: 같은 페이지로 경로 길이만 바꿨습니다. 57바이트 경로는 정상, 85바이트 경로는 SIGABRT였습니다.
- 수정: TMPDIR가 길면 드라이버가 브라우저에 짧은 전용 임시 폴더를 주고, 끝나면 지웁니다. 브라우저가 시작하지 못하면 `pages_run.json`에 `launch_error`로 남기고 종료 코드 1을 돌려줍니다. 브리지는 페이지 실행 결과를 원장(`legacy.pages_run`)에 기록합니다. 시험 `test_page_driver_survives_a_long_tmpdir`과 `test_page_driver_writes_down_a_browser_that_cannot_start`가 추가되었고, 고치기 전 드라이버에서는 첫 시험이 실패합니다(SIGABRT).
- 재실행: 2차 배치(`batch214b`)는 4개 입력을 마친 뒤 멈췄습니다. 이 결함 수정, 4.6의 명령줄 계약, 4.4의 "인자 안의 상대 파일 이름"·"JSON 파일 안의 상대 이름"·"패키지 WAV 리더의 형식 거부" 적응을 모두 넣은 하나의 엔진으로 15개 입력 전체를 3차 배치(`batch214c`)로 다시 돌렸습니다. 최종 수치는 모두 3차 배치에서 나왔습니다. 2차 배치의 4개 입력 결과는 증거로 `evidence/batch214_superseded/`에 그대로 보관합니다.

| 입력 | 2차: 실행한 페이지 / 드라이버 실행 | 2차: JS 실행 | 3차: 실행한 페이지 / 드라이버 실행 | 3차: JS 실행 | 기존 기술 실제 실행(2차 → 3차) |
|---|---|---|---|---|---|
| 드럼 120→100 BPM, 공진 억제 | 0 / 0 | 0 | 2 / 1 | 37 | 3,832 → 3,892 |
| 단선율 음높이 +2반음 | 0 / 0 | 0 | 2 / 1 | 37 | 3,863 → 3,930 |
| 타악기 -14 LUFS | 2 / 1 | 23 | 2 / 1 | 37 | 3,848 → 3,887 |
| 말소리 잡음 제거 -18 LUFS | 0 / 0 | 0 | 2 / 1 | 37 | 3,857 → 3,929 |

최종 15개 입력에서 페이지 드라이버가 돈 입력은 15/15개이고, 브라우저 시작 실패(`launch_error`)는 0건입니다.

### 4.6 JS/CJS 함수와 문서화된 명령줄 계약(dry213.cjs)

`qa/finish212/dry213.cjs`는 패키지의 어떤 Python 함수도 실행하지 않아서 입력마다 UNSUPPORTED였습니다. 그런데 패키지 문서(`qa/finish212/arrange212_KO.md`, `skills/precision-production/SKILL.md`)에 그 명령줄이 적혀 있습니다: `node qa/finish212/dry213.cjs X.wav response1.wav '[0,73846,147692]'`. 이 **문서화된 명령줄을 호출 계약으로 삼아** 입력마다 입력 사본에 실행하고, V8 정밀 커버리지로 함수별 호출 수를 셉니다. 패키지 자체 node 시험(`test_dry213.cjs`, 상수만 씀)도 한 번 돌려 **입력과 무관한 실행으로 따로** 셉니다.

스크립트가 읽는 형식에 맞추려고 바꾼 것(기록의 `adaptation`에 모두 적음): 48 kHz polyphase 재표본화, 2채널을 넘으면 BS.775 접기, 200초를 넘으면 앞 200초(스크립트 자체 크기 한도), 24비트 WAVE_FORMAT_PCM 사본(엔진의 24비트 쓰기는 EXTENSIBLE이라 스크립트가 거부함), 약 2초 마디 짝수 개. 응답 파일은 입력 자체입니다. 후보 편집이 없으므로 `response_texture_change`는 구조상 0이고, 질문 마디와 응답 마디 사이의 질감(`texture`)은 입력에서 잰 값입니다. 2초보다 짧은 입력은 늘리지 않고 거부로 기록합니다.

JS/CJS 함수(파일별, 15개 입력 중 가장 좋은 상태 기준):

| 파일 | 함수 | 실행(방식) | 나머지 | 페이지를 만드는 Python 함수의 결과 |
|---|---|---|---|---|
| `qa/expansion/studio209.js` | 46 | 0 (-) | UNSUPPORTED 46 | `studio209.page` FAILED: ValueError: unsigned inspection only; `studio209._build` FAILED: ValueError: unsigned inspection only; `studio210.render` UNSUPPORTED: argument 'base/acoustic.json' (bytes) was recorded as a hash only (storage budget) |
| `qa/finish212/auditory212.js` | 36 | 0 (-) | UNSUPPORTED 36 | `auditory212.render` UNSUPPORTED: ValueError: detached receipt; `auditory212.page` UNSUPPORTED: the traced call carries test-specific consistency values that the test computed; `auditory212.analyze` UNSUPPORTED: the traced call carries test-specific consistency values that the test computed |
| `qa/finish212/dry213.cjs` | 10 | 10 (입력 처리 중 V8 계수 10) | - | - |
| `qa/finish212/focus_web212.js` | 35 | 10 (상수로 만든 페이지(입력 무관) 10) | UNSUPPORTED 25 | `web212.render` EXECUTED |
| `qa/finish212/test_dry213.cjs` | 4 | 4 (패키지 자체 node 시험(입력 무관) 4) | - | - |
| `qa/research/listen211.js` | 19 | 17 (입력 성질로 만든 페이지 17) | UNSUPPORTED 2 | `listen211.render` ANALYSIS_ONLY |
| `qa/revision/studio210.js` | 17 | 0 (-) | UNSUPPORTED 17 | `studio210.render` UNSUPPORTED: argument 'base/acoustic.json' (bytes) was recorded as a hash only (storage budget); `studio210.page` UNSUPPORTED: argument 'parent_files' is a list whose contents were not captured (not JSON data); `studio210.build` UNSUPPORTED: argument 'parent_files' is a list whose contents were not captured (not JSON data) |
| `skills/precision-production/scripts/panel204.js` | 7 | 0 (-) | UNSUPPORTED 7 | `panel204.panel` UNSUPPORTED: argument 'base/acoustic.json' (bytes) was recorded as a hash only (storage budget) |

JS 페이지 함수는 그 페이지를 만드는 패키지 Python 함수가 입력에서 페이지를 만들었을 때만 실행합니다. 페이지를 대신 만들어 넣으면 패키지 경로가 아니므로 하지 않았습니다. 그 Python 함수가 패키지 자체 가드에 막힌 경우는 위 표 마지막 열에 그 이유를 적었습니다.

## 5. 부분 구현(PARTIAL) 항목

| 항목 | 214 |
|---|---|
| 다채널 다운믹스 | 채널 기반 + ADM 오브젝트 렌더(4.1) |
| 스트리밍 | 분석뿐 아니라 변환(지연·정렬·게인 등)을 상태를 정확히 이어 가며 블록 단위로 처리. 전체 파일 처리와 1e-12 이내 또는 비트 일치. 음수 지연 지원 추가(`test_stream214.py` 42 passed) |
| 체크포인트 | 긴 파일을 처리 중간에서 이어 하기: 3번 중단 후 재개해도 중단 없이 처리한 결과와 바이트 단위로 같음, 재개 횟수 3 기록(`test_long214.py` 5 passed) |
| 프레임 다성 음높이 | 합성 3화음 외에 MAESTRO 실제 피아노 녹음으로 측정(3.1): F 0.483 |

## 6. 테스트 결과

최종 코드로 전체 214 테스트를 실행했습니다(`evidence/pytest_final_214.log`, Xvfb, `PM214_REAPER_ROOT` 지정).

| 실행 | 결과 |
|---|---|
| `python3 -m pytest -q qa/universal214`(REAPER 시험 포함) | **260 passed, 0 failed, 0 errors, 0 skipped**, 2,349초 |
| 실패·오류 | 없음 |
| SKIP | 없음. 에뮬레이터 시험(`test_android214_emulator.py` 3개)은 에뮬레이터(Android 11 x86_64, TCG)를 켠 상태로 이 전체 실행 안에서 실행됐습니다(SKIP 아님). 그 시험이 끝나자 에뮬레이터를 껐습니다(소프트웨어 CPU 에뮬레이션이 나머지 시험, 특히 레거시 6,322개를 모두 평가하는 데모 시험을 느리게 하지 않도록; 엔진 밖 pytest 플러그인 `pm214_emu_stop`, 시험·엔진 변경 없음) |
| 이번에 더한 시험 | `test_phase3_214.py`(적응·입력 보호·해시 고정값·긴 임시 경로의 페이지 드라이버·시작 못 한 브라우저 기록·문서화된 명령줄 계약·인자와 JSON 파일 안의 상대 이름·출력 이름 제외·WAV 리더 형식 거부 재시도), `test_metrics214.py`(지표에서 NOT_APPLICABLE 등을 성공으로 세지 않음, 긴 파일 입력의 구간별 원본 보존), `test_long214.py`·`test_harness214.py`(긴 파일 구간별 입력 무결성 기록과 집계, 부모가 강제 종료되면 레거시·구간 작업 프로세스가 스스로 끝남), `test_legacy213.py` 새 계약으로 갱신, `test_bridge213.py` 데모 시험 시간 한도 900→7,200초(안전 한도), `test_android214_emulator.py` 설치 전 저장소·패키지 서비스 준비 대기(8절) |
| 원본 테스트 314개 모듈 | PASS 3,213 / FAIL 1 / SKIP 17(2.3) |
| 원본 브라우저 시험 `qa/ui192.py` | 그대로 FAIL(원본 CSP), `bypass_csp` PASS(2.3) |

SKIP은 PASS로 세지 않았습니다.

## 7. 15개 입력 실행

15개 입력을 모두 같은 최종 코드로 처리했습니다(입력별 원장 `evidence/batch214/`). 각 입력마다 레거시 6,322개 전부에 9개 상태 중 하나와 이유가 붙었습니다. "입력 의존 실행"은 입력과 무관한 실행(시험 상수로 호출)을 뺀 수입니다.

| 입력 | 종류 | 실제 실행 | 입력 의존 실행 | EXECUTED | ANALYSIS_ONLY | NOT_APPLICABLE | UNSUPPORTED | FAILED | BLOCKED | UNVERIFIED | 입력 사본 무결 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 드럼 120→100 BPM, 공진 억제 | music | 3,892 | 2,810 | 2,331 | 1,561 | 424 | 1,620 | 289 | 4 | 93 | 예 |
| 드럼 + 보호 구간 | music | 3,889 | 2,809 | 2,328 | 1,561 | 426 | 1,620 | 290 | 4 | 93 | 예 |
| 환경음 | environmental | 3,909 | 2,833 | 2,335 | 1,574 | 428 | 1,619 | 270 | 3 | 93 | 예 |
| 96 kHz/24비트 | music | 3,928 | 2,875 | 2,337 | 1,591 | 417 | 1,615 | 266 | 3 | 93 | 예 |
| 20분 긴 파일(-16 LUFS) | monophonic_pitched | 3,823 | 2,708 | 2,324 | 1,499 | 434 | 1,634 | 336 | 2 | 93 | 예 |
| 단선율 음높이 +2반음 | monophonic_pitched | 3,930 | 2,874 | 2,330 | 1,600 | 423 | 1,614 | 260 | 2 | 93 | 예 |
| 드럼 없는 음악 BPM | music | 3,884 | 2,801 | 2,327 | 1,557 | 425 | 1,623 | 294 | 3 | 93 | 예 |
| 잡음 섞인 MP3 | music | 3,928 | 2,874 | 2,324 | 1,604 | 420 | 1,610 | 265 | 6 | 93 | 예 |
| 타악기 -14 LUFS | percussion | 3,887 | 2,803 | 2,332 | 1,555 | 425 | 1,626 | 289 | 2 | 93 | 예 |
| 말소리 잡음 제거 -18 LUFS | speech | 3,929 | 2,881 | 2,304 | 1,625 | 431 | 1,619 | 247 | 3 | 93 | 예 |
| 스템 여러 개 | multistem | 3,782 | 2,679 | 2,322 | 1,460 | 416 | 1,643 | 386 | 2 | 93 | 예 |
| 스테레오 음악 | music | 3,913 | 2,859 | 2,324 | 1,589 | 420 | 1,619 | 272 | 5 | 93 | 예 |
| 5.1 서라운드 | music | 3,926 | 2,876 | 2,322 | 1,604 | 423 | 1,604 | 274 | 2 | 93 | 예 |
| 7.1.4 | music | 3,928 | 2,879 | 2,320 | 1,608 | 416 | 1,604 | 279 | 2 | 93 | 예 |
| 보컬 음높이 | vocal | 3,914 | 2,860 | 2,321 | 1,593 | 428 | 1,616 | 269 | 2 | 93 | 예 |

- 이유 없는(설명 안 된) 기록: **0개**.
- 입력당 실제 실행 3,782~3,930개(213: 863~1,408개). 15개 입력 합집합 **4,017개**(213: 1,479개).

## 8. 정직성 점검

- NOT_APPLICABLE, BLOCKED, UNSUPPORTED, UNVERIFIED는 성공으로 세지 않았습니다.
- 에뮬레이터는 실제 휴대폰이 아니고, REAPER는 평가판 라이선스로 Xvfb에서 실행했습니다.
- REAPER 운영자 조작(대화상자 응답)은 모두 기록했습니다.
- 입력이 함수에 따라 달라진 정도를 나눠 셉니다: 입력 샘플이 직접 들어감 / 입력을 처리하던 호출 안에서 실행 / 네이티브 계수 / 입력의 성질(표본율·채널 수·길이)만 들어감 / 입력과 무관(시험의 상수로 실행). 입력과 무관한 실행은 "입력에서 실행"으로 세지 않습니다.
- 선언한 적응(채널 매핑, 재표본화, 길이 자르기, 시험 파일 형식, 고정 파일 이름·해시, 인자와 JSON 파일 안의 상대 이름, WAV 리더 형식 거부 재시도)은 기록마다 `adaptation`에 적었고 따로 셉니다. 재시도했지만 실행되지 않은 경우도 `normalization_attempt`에 멈춘 이유를 남겼습니다.
- `stems` 입력은 스템 3개를 그대로 더한 믹스입니다. 더한 값의 피크가 1.0033인 표본 1개가 24비트로 쓸 때 최대값에서 잘렸습니다(0.33%). 이 입력에서 FAILED가 다른 입력보다 많은 것(386개)은, 시험이 작은 신호 여러 개를 더하던 자리에 풀스케일 입력이 들어가 합이 1.0을 넘고 패키지의 정규화 검사(`finite normalized 48k audio required` 등)가 예외를 낸 결과입니다. 1차 배치에서도 같은 방향이었습니다.
- 정규화 재시도가 늘어 일부 모듈의 시간 예산(50초·240초)을 먼저 쓰게 되어, 그 모듈 뒤쪽 함수 몇 개가 입력에 따라 BLOCKED(시간 예산 초과)로 남았습니다(입력당 2~6개). 입력과 무관한 상수 호출 하나(`semantic_mutation181.run`)는 2차 배치에서 21.9초에 끝났지만 3차 배치의 한 입력에서는 시간 제한에 걸렸습니다. 둘 다 성공으로 세지 않았습니다.
- 최종 전체 테스트 1회차에서 CLI 데모 시험 1개가 시험 안의 시간 제한(900초)에 걸려 실패했습니다. 데모는 엔진을 돌린 뒤(첫 레거시 작업 프로세스가 약 10분 뒤에 시작) 레거시 6,322개를 모두 평가하므로 900초를 넘습니다. 이 시간 제한은 안전 한도일 뿐이라 7,200초로 올리고 전체를 다시 실행했습니다(1회차 기록: `evidence/pytest_final_214_run1_demo_timeout.log`). 데모를 포함한 최종 3회차 전체 테스트는 2,349초에 끝났습니다.
- 최종 전체 테스트 2회차(에뮬레이터를 켠 상태)에서는 APK 설치 시험 1개가 실패했습니다. 부팅 완료(`sys.boot_completed=1`) 약 2분 뒤 `adb install`이 안드로이드 패키지 서비스 안에서 `StorageManager.getVolumes()` NullPointerException으로 끝났습니다. 소프트웨어 에뮬레이션(TCG)에서는 부팅 완료 표시 뒤에도 시스템 서비스가 아직 준비 중일 수 있습니다. 그래서 시험이 설치 전에 저장소(`mount`)·패키지 서비스가 세 번 연속 응답할 때까지 기다리게 고쳤습니다. 이런 준비 안 됨 오류로 설치가 실패하면 다시 기다린 뒤 같은 APK로 다시 시도합니다(최대 3회, 단언은 그대로). 2회차의 나머지 259개는 통과했고(데모 시험 포함, 39분), 기록은 `evidence/pytest_final_214_run2_apk_storage_not_ready.log`에 남겼습니다. 6절의 결과는 이 수정 뒤 처음부터 다시 실행한 3회차입니다.
- 그 1회차에서 시간 제한으로 죽은 데모의 레거시 작업 프로세스 하나가 고아로 계속 돌고 있어 직접 종료했습니다. 원인은 부모가 강제 종료(SIGKILL)되면 작업 프로세스가 그것을 알 수 없던 것입니다. 이제 브리지가 작업에 자기 프로세스 번호를 적고, 작업 프로세스는 모든 신호를 막은 감시 스레드로 부모를 1초마다 확인해 부모가 사라지면 스스로 끝납니다(호출별 시간 제한 SIGALRM은 그대로 주 스레드가 받습니다). 긴 파일 구간 작업 프로세스도 같습니다. 시험 2개(`test_harness214.py`)와 함께, 실제 데모를 레거시 평가 중에 강제 종료해 작업 프로세스 3개가 1.82초 안에 모두 끝나는 것을 확인했습니다(`evidence/orphan214.json`). 이 수정은 3차 배치 뒤에 했고, 부모가 살아 있는 동안에는 동작이 같습니다(관련 시험 53개 통과, 최종 전체 테스트는 이 코드로 실행).
- 긴 파일(long_20min)은 구간(처음·가운데·끝)마다 레거시를 실행하므로 원장에 입력 사본 무결성이 하나로 남지 않았고, 처음 지표 계산에서 9번이 1,604/1,605로 나왔습니다. 엔진이 구간마다 `legacy_summary.json`에 무결성을 쓰도록 고쳤고(시험 추가), 3차 배치의 긴 파일은 실행 때 구간 결과(`long/manifest.pkl`)에 이미 기록된 값을 그 파일로 꺼냈습니다(파일에 `extracted_from` 표시). 3개 구간 모두 입력 사본이 바뀌지 않았습니다.
- 원본 파일은 바꾸지 않았습니다. 패키지 자체 테스트 1개(`test_audit122`)는 원본 데이터의 버전 불일치(.codex-plugin 204.0.0 vs plugin.json 212.0.1)로 실패하며, 원본을 고치지 않는다는 조건 때문에 그대로 두었습니다.

## 9. 남은 것

- 실제 휴대폰(물리 기기) 실행: 기기가 없습니다. ART 위 ARM ABI 실행 없음(에뮬레이터는 x86_64 이미지).
- REAPER: hosts193·native192 렌더 44프레임 부족(`baseline geometry`), daw212 `DIRTY_TAB`, host190 `tempo readback`. 모두 패키지 스크립트 자체 검사가 REAPER 7.86 세션을 거부한 것이고, 원본을 고치지 않는다는 조건 때문에 그대로 FAILED로 둡니다. host190 `render` 1개는 그 앞에서 멈춰 도달하지 못했습니다(BLOCKED).
- REAPER Lua 66개의 입력별 적용: 패키지가 합성 세션만 허용(4.4). 원본 수정 없이는 불가.
- `qa/ui192.py`: 원본 그대로는 원본 페이지 CSP 때문에 FAIL입니다(`bypass_csp`로 PASS).
- `test_audit122`: 원본 데이터 버전 불일치로 FAIL(원본 보존).
- 7박자 실제 데이터 없음(UNVERIFIED). 인터넷에 공개된 별도 서버 배치는 하지 않았습니다(주소·인증서·승인 필요).
- C/C++ 함수 중 기록 없는 것: width210.cpp 35, focus212.cpp 32(VST3 번들은 만들지만 계수 파일이 안 써짐), platform194 echo/rack 38, au191.cpp 5(macOS 전용) 등.
- JS 페이지 함수(studio209·studio210·auditory212·panel204): 그 페이지를 만드는 패키지 Python 함수가 입력에서 패키지 자체 가드에 막혀 페이지가 만들어지지 않습니다(4.6 표). 페이지를 대신 만들지 않았습니다.
- 추적 저장 예산을 넘어 해시만 기록된 인자: 그 호출은 다시 추적하지 않으면 재생할 수 없습니다(예산을 키운 재추적은 하지 않음).
- 기존 기술의 입력별 UNSUPPORTED 1,604~1,643개, FAILED 247~386개, UNVERIFIED 93개(모든 입력 같음), NOT_APPLICABLE 416~431개: 이유는 4.2·4.4와 입력별 원장에 함수마다 기록했습니다.
- GitHub push: 처음에는 이 세션에 GitHub 권한이 없어 403이었지만, 권한이 연결된 뒤 `claude/brave-johnson-f1cbam` 브랜치로 push했습니다(PR은 만들지 않음).

## 10. 재현 명령

```bash
# 엔진 실행(레거시 실행층 포함, 결과는 OUT/run_<id>)
python3 precision214.py --input 노래.wav --goal target_lufs=-14 --out ./runs
# 긴 파일: 임계값(초), 중간 재개, 레거시 세그먼트(sample = 처음·가운데·끝, all = 전부)
python3 precision214.py --input 긴파일.wav --goal target_lufs=-16 --out ./runs --long-threshold 600 --resume --legacy-segments sample
# 재생 저장소 다시 만들기(원본 테스트 호출 추적 → 저장소)
python3 qa/universal214/tools/trace5/run_traced.py 원본사본 추적출력
python3 qa/universal214/tools/trace5/build_store5.py 추적출력 저장소
export PM214_LEGACY_V5=저장소
# 15개 입력 배치, 요약, 분리 지표
python3 qa/universal214/tools/run_batch214.py 코퍼스 출력 qa/universal214/evidence/static_audit [입력이름...]
python3 qa/universal214/tools/summarize_batch214.py 출력 qa/universal214/evidence/batch214/batch214
python3 qa/universal214/tools/metrics214.py 출력 qa/universal214/evidence package_integrity_214.json qa/universal214/evidence/metrics214 [pytest요약.json]
# REAPER(Xvfb, xdotool)
PM214_REAPER_ROOT=/경로/REAPER python3 -m pytest -q qa/universal214/test_reaper214.py
xvfb-run -a python3 qa/universal214/tools/reaper214/run_reaper_hosts.py 원본사본 /경로/REAPER 결과.json offline196 project194 host204 daw191 host190 daw212
# 안드로이드(에뮬레이터 부팅 상태): python3 -m pytest -q qa/universal214/test_android214_emulator.py
# 브라우저 UI: python3 -I qa/universal214/tools/ui214/run_ui192.py 원본사본 결과.json [--bypass-csp]
# 전체 테스트
python3 -m pytest -q qa/universal214
```

## 11. 무결성

- 복원 ZIP: 43,014,787바이트, SHA-256 `abbfd67501e5b5b7df9021e838690964004a03c0b274971c4ec543173fef1849` → 주어진 값과 **일치**.
- 압축 해제한 원본 1,560개 파일을 다시 대조했습니다: 일치 1,560, 바뀜 0, 없음 0.
- 214 엔진 파일의 SHA-256 목록: `package_integrity_214.json`. 최종 ZIP을 만든 뒤 ZIP 안의 원본 1,560개와 엔진 파일을 이 목록과 다시 대조합니다(결과는 ZIP 옆 `ZIP_VERIFY_214.json`).

## 12. 분리 지표 10개(명세 10.2)

| # | 지표 | 분자 | 분모 | 비율 | 정의 |
|---|---|---|---|---|---|
| 1 | 명세 보존율 | 1,562 | 1,562 | 100.00% | 원본 ZIP(크기·SHA-256 일치 1) + 압축을 푼 원본 파일 1,560개 각각의 SHA-256 일치 + 패키지 명세 Part C 선언 해시 일치(1) |
| 2 | 기술 등록률 | 6,322 | 6,322 | 100.00% | 정적 감사가 찾은 함수(파이썬 비시험 함수 + C/C++/JS/CJS/Lua/hpp 함수) 중 레지스트리(원장)에 등록된 수 |
| 3 | 실행 경로 연결률 | 4,220 | 6,322 | 66.75% | 15개 입력 중 하나 이상에서 실제로 호출돼 끝난 기술(EXECUTED/ANALYSIS_ONLY) + 기계 수준에서 실행이 계수된 기술(gcov/V8 호출 수 > 0, REAPER 안에서 진입하고 세션이 검사를 통과한 Lua) |
| 4 | 전수 적용성 평가율 | 94,830 | 94,830 | 100.00% | 입력 15개 × 기술 6322개 각각에 9개 상태 중 하나와 이유가 붙은 판정 수 |
| 5 | 적용 가능 기술 실행률 | 58,462 | 88,474 | 66.08% | 입력마다 (전체 − NOT_APPLICABLE) 중 실제로 실행돼 끝난(EXECUTED+ANALYSIS_ONLY) 수의 합. 입력 의존 정도별로 나눠 따로 셉니다 |
| 6 | 정상 결과 검증률 | 58,761 | 58,872 | 99.81% | 실행된 레거시 결과 중 비유한 값(NaN/inf)이 없는 결과 + 엔진 처리 단계 감사 검사 통과 수 + 자동 시험 통과 수(결과가 기대값과 맞는지는 시험이 있는 기능만 판정; SKIP은 분모에서 뺌) |
| 7 | 플랫폼 실행률 | 25 | 30 | 83.33% | 안드로이드 대상 JNI 커널 시험 사례: 에뮬레이터 ART x86_64/x86 10 + 설치한 APK x86_64/x86 10 + ARM qemu-user 5 + 실제 휴대폰 0(기기 없음, UNVERIFIED) |
| 8 | 실제 음원 일반화 성능 | 10 | 11 | 90.91% | 실제 녹음(MAESTRO·NSynth·Groove·LibriSpeech)으로 측정한 주장 수 / 전체 주장 수. 품질 수치는 측정값 그대로(점수 합산 안 함) |
| 9 | 원본 보존 충족률 | 1,605 | 1,605 | 100.00% | 원본 패키지 파일 1,560개 해시 일치 + 입력 원본 파일 해시(실행 전 = 실행 후) + 레거시 실행 중 입력 사본 무결성 + 엔진 원장 originals_unchanged |
| 10 | 전체 필수조건 충족률 | 3,670 | 6,322 | 58.05% | 등록됨 ∧ 입력 15개 모두에서 상태·이유 있음 ∧ 하나 이상의 입력에서 실행 ∧ 어느 입력에서도 FAILED/UNSUPPORTED/BLOCKED/UNVERIFIED 아님 |

지표별 세부(모두 `evidence/metrics214.json`):
- 3. 실행 경로 연결률: 입력에서 실행 4,017개 + 기계 수준에서만 실행 203개. 이 지표는 "호출 경로가 실제로 동작함"을 뜻하며, 입력과 무관한 실행도 포함합니다(5번에서 나눠 셈).
- 5. 적용 가능 기술 실행률(15개 입력 합계) 입력 의존 정도별: 입력 샘플·파일·바이트가 호출에 직접 들어감 24,009, 입력을 처리하던 패키지 호출 안에서 실행 12,122, 입력을 처리하는 동안 gcov/V8이 계수한 네이티브·JS 함수 3,690, 입력의 성질(표본율·채널 수·길이)만 들어감 2,600, 입력과 무관 16,041. 입력과 무관한 실행을 빼면 42,421 / 88,474 = 47.9%. 선언한 적응을 쓴 실행 7,737건.
- 6. 정상 결과 검증률: 레거시 실행 결과 중 NaN/inf 없음 58,351/58,462, 엔진 처리 단계 감사 검사 150/150, 자동 시험 통과 260/260. 레거시 함수 결과가 "기대한 값"과 맞는지는 그 함수에 판정 기준(시험)이 있을 때만 알 수 있어, 여기서는 유한성만 셉니다.
- 7. 플랫폼 실행률: 리눅스 x86-64에서 호출된 기술 4,220/6,322, REAPER 7.86 Lua 66/107, 실제 휴대폰 0/5(UNVERIFIED).
- 8. 실제 음원 일반화 성능: 측정값은 3.1 표 그대로입니다(서로 다른 지표를 한 점수로 합치지 않음).
- 9. 원본 보존 충족률: 원본 패키지 파일 1560/1560, 입력 원본 파일 15/15, 레거시 실행 중 입력 사본 15/15, 엔진 원장 originals_unchanged 15/15. (1차 배치의 입력 사본 덮어쓰기는 4.3)
- NOT_APPLICABLE·BLOCKED·UNSUPPORTED·UNVERIFIED는 어느 지표에서도 성공으로 세지 않았습니다.
