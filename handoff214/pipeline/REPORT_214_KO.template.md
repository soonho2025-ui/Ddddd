# Precision Music 214 작업 보고서 (5차: 213 보고서 9절 목록 완료 작업 + 적용 불가 항목 적용)

작성: 2026-12-16. 모든 수치는 이 작업 환경에서 실제로 측정한 값입니다. 측정하지 못한 것은 그렇게 적었습니다.

## 0. 원본 복원과 보호

- `PM212_Claude_01.csv` → `02.csv` 순서로 각 행의 offset을 검증하며 base64를 풀어 결합: 크기 43,014,787바이트, SHA-256 `abbfd675…3fef1849` **완전 일치**.
- 압축 해제 1,560개 파일을 그대로 보존(`restored_manifest.json`). 작업 마지막에 1,560개 SHA-256을 다시 대조했습니다(11절).
- 원본 212.0.12 패키지는 읽기 전용 사본으로만 썼습니다. 원본 테스트·REAPER·커버리지 실행은 모두 별도 복사본(`natcov_pkg`, `reaper_pkg`, `trace_pkg`)에서 했습니다.

## 1. 한눈에 보기 (213 보고서 9절 → 214 결과)

{{SUMMARY_TABLE}}

{{HEADLINE}}

## 2. 막힘(BLOCKED) 항목

### 2.1 안드로이드 (213: BLOCKED → 214: 에뮬레이터 ART·APK에서 실행 확인)

| 항목 | 결과 |
|---|---|
| NDK 빌드 | 공식 NDK r30(SHA-1 공식 목록 일치)으로 arm64-v8a, armeabi-v7a, x86_64, x86 빌드. ELF 기계·bionic 의존·JNI 진입점 4개 확인 |
| ARM 실행 | arm64/armv7 코드를 bionic 정적 실행 파일로 qemu-user에서 5개 사례 실행, Python 기준값과 일치 |
| ART 실행 | 공식 에뮬레이터(Android 11, API 30, ART 2.1.0, 소프트웨어 에뮬레이션)에서 `dalvikvm64`/`dalvikvm32`로 x86_64/x86 라이브러리 5/5 PASS |
| 설치한 APK | aapt2·d8·zipalign·apksigner로 만든 APK를 `adb install` → `am instrument`: `System.loadLibrary`로 `lib/x86_64`, `lib/x86`에서 불러 5/5 PASS, version 213000 |
| 테스트 | `test_android214_ndk.py` 7 passed, `test_android214_emulator.py` 3 passed(처음 측정 91.7초, `evidence/android214/pytest_emulator.log`). {{ANDROID_FINAL}} |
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

설치 후 원본 테스트 314개 모듈 전부를 다시 실행했습니다(호출 추적 없이, 함수 단위 C/C++/JS/Lua 커버리지 수집과 함께). {{LEGACY_TESTS}}

**playwright·브라우저 UI**: Python playwright 1.63.0을 설치하고 이 환경의 Chromium(빌드 1243)으로 원본 `qa/ui192.py`를 그대로 실행했습니다(`tools/ui214/run_ui192.py`).
- 원본 그대로 실행하면 **FAIL**입니다. listen192 페이지의 CSP(`script-src 'unsafe-inline'`, `unsafe-eval` 없음)가 playwright의 문자열 술어 `wait_for_function("…")` 평가(eval)를 막습니다. playwright 1.40에서도 같은 오류가 납니다. 원본 시험 코드와 원본 페이지 정책이 서로 맞지 않는 문제입니다.
- playwright의 공식 페이지 옵션 `bypass_csp=True` 하나만 켜면 **PASS**합니다(2.6초). 두 시점(390×824, 1200×960) 모두에서 원본 단언을 통과했습니다: 검사 23개, 점수칸 12개, 스크립트 오류 없음, A/B 재생, 다운로드 양식, 제출 상태 RETAIN_ORIGINAL·승인 없음.
- 증거: `evidence/ui214/ui192_plain.json`, `ui192_bypass.json`.

`panel204.js`는 패키지 자체 고정 데이터(`session204.produce`)로 만든 작업대 페이지에서 실행했습니다. Chromium의 V8 정밀 커버리지로 재서 함수 7개가 모두 실행됐습니다(stage 3, enablePair 2, taps 2, valuesOf 3, phaseRecord 1, audioUrl 6, phaseStatus 3회; `tools/ui214/cover_panel204.py`). `dry213.cjs`와 `test_dry213.cjs` 14개 함수도 패키지 문서의 명령(`node qa/finish212/test_dry213.cjs`, 검사 49개 통과)으로 모두 실행됐습니다(`evidence/ui214/`).

### 2.4 시간 초과

{{TIMEOUTS}}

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

{{LEGACY_SECTION}}

### 4.3 입력 보호 결함(1차 배치)과 수정

{{DEFECT}}

### 4.4 적용 불가(NOT_APPLICABLE) 항목 적용

{{PHASE3}}

### 4.5 2차 배치 중 발견한 페이지 드라이버 결함과 수정

{{PAGEDEFECT}}

### 4.6 JS/CJS 함수와 문서화된 명령줄 계약(dry213.cjs)

{{CLICONTRACT}}

## 5. 부분 구현(PARTIAL) 항목

| 항목 | 214 |
|---|---|
| 다채널 다운믹스 | 채널 기반 + ADM 오브젝트 렌더(4.1) |
| 스트리밍 | 분석뿐 아니라 변환(지연·정렬·게인 등)을 상태를 정확히 이어 가며 블록 단위로 처리. 전체 파일 처리와 1e-12 이내 또는 비트 일치. 음수 지연 지원 추가(`test_stream214.py` 42 passed) |
| 체크포인트 | 긴 파일을 처리 중간에서 이어 하기: 3번 중단 후 재개해도 중단 없이 처리한 결과와 바이트 단위로 같음, 재개 횟수 3 기록(`test_long214.py` 5 passed) |
| 프레임 다성 음높이 | 합성 3화음 외에 MAESTRO 실제 피아노 녹음으로 측정(3.1): F 0.483 |

## 6. 테스트 결과

{{TESTS}}

## 7. 15개 입력 실행

{{BATCH}}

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

{{REMAINING}}

## 10. 재현 명령

{{COMMANDS}}

## 11. 무결성

{{INTEGRITY}}

## 12. 분리 지표 10개(명세 10.2)

{{METRICS}}
