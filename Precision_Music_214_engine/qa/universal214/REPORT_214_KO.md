# Precision Music 214 작업 보고서 (5차: 213 보고서 9절 목록 완료 작업)

작성: 2026-12-15. 모든 수치는 이 작업 환경에서 실제로 측정한 값입니다. 측정하지 못한 것은 그렇게 적었습니다.

## 0. 원본 복원과 보호

- `PM212_Claude_01.csv` → `02.csv` 순서로 각 행의 offset을 검증하며 base64를 풀어 결합: 크기 43,014,787바이트, SHA-256 `abbfd675…3fef1849` **완전 일치**.
- 압축 해제 1,560개 파일을 그대로 보존(`restored_manifest.json`). 작업 마지막에 1,560개 SHA-256을 다시 대조했습니다(11절).
- 원본 212.0.12 패키지는 읽기 전용 사본으로만 썼습니다. 원본 테스트·REAPER·커버리지 실행은 모두 별도 복사본(`natcov_pkg`, `reaper_pkg`, `trace_pkg`)에서 했습니다.

## 1. 한눈에 보기 (213 보고서 9절 → 214 결과)

{{SUMMARY_TABLE}}

## 2. 막힘(BLOCKED) 항목

### 2.1 안드로이드 (213: BLOCKED → 214: 에뮬레이터 ART·APK에서 실행 확인)

| 항목 | 결과 |
|---|---|
| NDK 빌드 | 공식 NDK r30(SHA-1 공식 목록 일치)으로 arm64-v8a, armeabi-v7a, x86_64, x86 빌드. ELF 기계·bionic 의존·JNI 진입점 4개 확인 |
| ARM 실행 | arm64/armv7 코드를 bionic 정적 실행 파일로 qemu-user에서 5개 사례 실행, Python 기준값과 일치 |
| ART 실행 | 공식 에뮬레이터(Android 11, API 30, ART 2.1.0, 소프트웨어 에뮬레이션)에서 `dalvikvm64`/`dalvikvm32`로 x86_64/x86 라이브러리 5/5 PASS |
| 설치한 APK | aapt2·d8·zipalign·apksigner로 만든 APK를 `adb install` → `am instrument`: `System.loadLibrary`로 `lib/x86_64`, `lib/x86`에서 불러 5/5 PASS, version 213000 |
| 테스트 | `test_android214_ndk.py` 7 passed, `test_android214_emulator.py` 3 passed(91.7초, `evidence/android214/pytest_emulator.log`) |
| 아직 아닌 것 | 실제 휴대폰(물리 기기) 실행 없음. ART 위의 ARM ABI 실행 없음(ARM은 qemu-user 정적 실행만). 에뮬레이터는 측정 후 메모리 확보를 위해 껐으므로 최종 전체 테스트에서 이 파일은 SKIP으로 나옵니다(PASS로 세지 않음) |

### 2.2 REAPER Lua 107개 (213: 전부 BLOCKED)

사용자 승인으로 reaper.fm 접속을 열고 REAPER 7.86 Linux x86_64를 받았습니다(tar SHA-256 공식 값과 일치). **실행 파일 SHA-256이 패키지가 고정해 둔 값(`offline196.IMAGE = 5a3e7719…`)과 정확히 같습니다.** Xvfb 화면에서 실행했고, REAPER 안의 Lua는 패키지 스크립트를 바꾸지 않고 `dofile`로 감싸 `debug.sethook`으로 함수 진입을 기록했습니다(`tools/reaper214/`).

| 패키지 경로 | 결과 |
|---|---|
| `test_offline196.Host.test_actual_host`(패키지 자체 테스트) | **PASS** (16~17초, 산출물 14개) |
| project194 실행 | `SYNTHETIC_PROJECT_MEASURED`, host_executed True |
| host204 측정 3종(90bars, 142s, 142.02s) | 3개 모두 `SYNTHETIC_MEASURED` |
| daw191 준비→REAPER→검증 | `BOUNDED_AUTOMATION_MATCH`, dry 최대 오차 5.96e-8 |
| hosts193, native192 | REAPER에서 실행됐지만 **패키지 자체 검사 실패**: 렌더 길이 147,648프레임, 패키지 기대값 147,692프레임(44프레임 짧음), `baseline geometry` |
| host190 | 운영자에게 "설치된 VST3 효과 이름"을 묻는 대화형 진단. 이 환경에 제3자 VST3가 없어 영수증 없음 → BLOCKED |
| daw212 | 데모 키트로 REAPER 실행했으나 240초 안에 `trace.tsv`를 쓰지 않음 → FAILED |

운영자 조작 기록: REAPER 첫 실행 질문("portable install … scan system VST/CLAP/LV2 paths?")에 "No"(offline196이 ini로 하는 선택과 같음), daw191의 "Local review … save paired WAV?"에 기본값 "Yes". 모두 시각과 함께 `evidence/reaper214/hosts_*.json`에 남겼습니다.

함수 단위 결과(107개, `evidence/lua214/status.json`):

| 상태 | 개수 | 내용 |
|---|---|---|
| EXECUTED | 66 | REAPER 7.86 안에서 진입했고 그 세션을 패키지 검사가 통과(offline196 gain/project 34, platform194/project 18, daw191 14) |
| FAILED | 34 | REAPER 안에서 실행됐지만 패키지 검사가 그 세션을 거부(native192/reaper.lua 15, daw212.lua 19) |
| BLOCKED | 5 | host190.lua: 설치된 VST3 효과 필요 |
| UNVERIFIED | 2 | daw212.lua: 패키지 테스트의 모의 `reaper` 표로만 실행 |

입력별 원장에서는 REAPER 스크립트가 입력 오디오를 받지 않으므로, 기계에서 EXECUTED로 확인된 66개는 NOT_APPLICABLE(근거 첨부), 나머지는 기계 수준 상태(FAILED/BLOCKED/UNVERIFIED)를 그대로 씁니다.

### 2.3 PyQt5·tkinter·OR-Tools 모듈과 테스트

설치 후 원본 테스트 314개 모듈 전부를 다시 실행했습니다(호출 추적 없이, 함수 단위 C/C++/JS/Lua 커버리지 수집과 함께). {{LEGACY_TESTS}}

playwright(Python)는 설치하지 않았습니다(`qa/ui192.py`). 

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
| JS | 160 | 153 | 0 | 7 |
| CJS | 14 | 0 | 0 | 14 |

기록 없는 함수의 주된 원인: width210.cpp 35·focus212.cpp 32(VST3 번들을 만들지만 카운터 파일이 써지지 않음), platform194 echo/rack 38(이 테스트 경로에서 컴파일되지 않는 분기), au191.cpp 5(macOS AudioUnit 전용), panel204.js 7(브라우저 필요), dry213.cjs 14(별도 node 테스트 경로).

## 4. 지원 불가(UNSUPPORTED) 항목

### 4.1 오브젝트 기반 Atmos(ADM)

ADM BWF(BS.2076/BS.2088) 읽기·렌더를 구현하고 EBU `ear` 참조 구현과 비교 검증했습니다(`test_adm214.py`). 긴 파일 모드에서도 chna/axml 보존과 렌더 확인(`test_long214.py`).

### 4.2 기존 기술 약 2,700개와 긴 파일 모드

{{LEGACY_SECTION}}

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
- 원본 파일은 바꾸지 않았습니다. 패키지 자체 테스트 1개(`test_audit122`)는 원본 데이터의 버전 불일치(.codex-plugin 204.0.0 vs plugin.json 212.0.1)로 실패하며, 원본을 고치지 않는다는 조건 때문에 그대로 두었습니다.

## 9. 남은 것

{{REMAINING}}

## 10. 재현 명령

{{COMMANDS}}

## 11. 무결성

{{INTEGRITY}}
