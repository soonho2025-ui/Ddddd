# 시험과 청취 평가

## 자동 테스트

```bash
pip install -e ".[dev]"
pytest -n 4                      # 창 시험은 화면 없이도 실행됩니다
python tools/stress.py 60        # 1시간 음원 안정성과 메모리
python tools/benchmark.py 깨끗한곡.wav   # 손상 → 복원 → 원본과 비교
python tools/monkey.py 곡.wav    # 창의 버튼과 슬라이더를 1분 동안 무작위로 조작
```

| 요구 항목 | 시험 |
|---|---|
| 처리 전후 라우드니스, ±0.2 LU 비교 | `test_every_preset_is_safe` (프리셋 12개 × 강도 50·100%) |
| 클리핑, 트루 피크 | `test_limiter_holds_true_peak`, `test_every_preset_is_safe` |
| 위상, 모노 호환 | `test_contract`(지연 0), `test_width_is_mono_safe`, 검증 단계의 `mono`·`phase` |
| 주파수 응답 변화 | 검증 단계의 `balance`, `test_bass_never_exceeds_its_cap` |
| 다이내믹 손실 | 검증 단계의 `dynamics` |
| 노이즈 감소 효과 | `test_denoise_lowers_noise_and_keeps_music`, `test_dehum_spares_the_bass` |
| 왜곡 | `test_warmth_does_not_alias`, 검증 단계의 `distortion` |
| 길이·채널 보존, NaN·Inf | `test_every_preset_is_safe`, `test_odd_inputs` |
| 바이패스 PCM 일치 | `test_bypass_export_is_bit_identical`, `test_contract` |
| 미리듣기 = 내보내기 | `test_preview_equals_export`, `test_preview_matches_the_full_result` |
| 긴 파일 | `tools/stress.py` |
| 원본 보호 | `test_open_enhance_compare_export`, `test_batch_survives_bad_files` |
| 모든 모듈 스위치가 작동 | `test_modules_switched_on_by_hand_act_or_say_so` |
| ABX·블라인드 | `test_player.py`, `test_blind_test_does_not_give_itself_away` |

### 실행한 환경

GitHub Actions(`.github/workflows/sonic-ultra.yml`)가 코드를 올릴 때마다 아래에서 187개 시험을 모두 돌립니다.

| | Python | 시험 | 실행 파일 빌드와 자체 점검 |
|---|---|---|---|
| Windows Server 2025 x64 | 3.11, 3.13 | 통과 | 통과(오디오 장치 없음 → 무음 재생) |
| macOS arm64 | 3.12 | 통과 | 통과(가상 사운드 장치로 재생, 끊김 0회) |
| Ubuntu x64 | 3.13, 개발 환경 3.12 | 통과 | 통과 |

자체 점검은 완성된 실행 파일이 직접 창을 열어 손상된 곡을 개선하고, 원본·개선·차이를 재생하고, 저장까지 해 보는 시험입니다([BUILD.md](BUILD.md)).

실제 운영체제에서 돌려 보고 고친 문제: 처리를 취소할 때 드물게 프로그램이 죽던 오류(macOS), 한글 파일 이름을 출력하다 멈추던 명령줄(Windows), CoreML이 분리 모델을 열지 못해 악기 분리가 되지 않던 문제(macOS), 복원된 피크가 파형 그림 밖으로 잘리던 표시.

창을 무작위로 조작하는 시험(`tools/monkey.py`)에서도 두 가지를 찾아 고쳤습니다. 처음 쓸 때 내보내기 창의 저장 버튼이 실패하던 오류와, 간편·전문가 보기를 바꾼 뒤 이전 화면이 계속 신호를 받던 오류입니다. 고친 뒤 5회, 약 3,200번의 조작에서 오류가 없었습니다.

### 재생

가상 사운드 장치에서 나오는 소리를 녹음해 확인했습니다.

- 장치에 넘긴 신호는 곡과 비트 단위로 같았습니다.
- 재생·정지·이동·전환 순간의 3 kHz 위 잡음은 −13…−19 dBFS에서 −54…−66 dBFS로 줄었습니다(페이드를 넣기 전과 후).
- 버퍼 35 ms는 처리 중에 끊겼고 100 ms와 200 ms는 끊기지 않아 200 ms를 씁니다.
- OpenGL 그래프는 소프트웨어 렌더러에서만 확인했습니다.

## 실제 음악으로 확인한 것

공개 라이선스의 기악·전자·오케스트라·포크·앰비언트 음원과 합성 신호를 썼습니다.
- 전곡 42개에서 클릭 오검출을 확인했습니다(38곡은 0건).
- 손상 음원 × 프리셋 36조합에서 검증 실패가 없었습니다.
- 실제 독창 녹음으로 보컬 분리와 VOCAL FOCUS의 효과를 정답과 비교했습니다([MODELS.md](MODELS.md)).
- **1시간 스테레오 음원**(48 kHz, STUDIO MASTER): 불러오기 5초, 분석 144초, 처리 403초, 저장 98초. 메모리는 매핑한 파일을 빼고 최대 1.64 GB, 길이 일치, 트루 피크 −1.05 dBTP, 검증 항목 모두 통과.

이 시험에서 찾아 고친 문제도 있습니다. 긴 파일의 트루 피크를 블록으로 나눠 잴 때 경계를 피크로 잘못 세던 오류, 전체 균형이 맞는 곡의 좌우를 옮기던 규칙, 드럼을 클릭으로 오인하던 검출기입니다.

## 확인하지 못한 것

- **청취 평가.** 이 프로그램은 소리를 들을 수 없는 환경에서 개발됐습니다. 모든 수치는 측정값이며, 좋게 들린다는 증거가 아닙니다.
- 실제 사운드 카드·블루투스 장치에서의 재생, 실제 그래픽 카드에서의 OpenGL과 CUDA·MPS.
- 보컬이 있는 상용 음원. 독창 녹음 두 개를 반주와 섞은 곡으로만 시험했습니다.
- 보컬 유무 추정의 정확도. 기악 14곡 중 1곡을 보컬로 오인했고, 보컬이 있어도 확신이 낮은 경우가 많습니다. 확신이 낮으면 AUTO는 보컬 처리를 하지 않습니다.
- 개인용 Windows PC와 Mac. 위 표는 GitHub의 가상 컴퓨터입니다.

## 청취 평가 방법

1. **곡 고르기**: 잘 아는 곡 8곡 이상. 보컬 팝, 어쿠스틱, 록, 전자음악, 클래식, 오래된 녹음, 저비트레이트 MP3를 섞습니다.
2. **환경**: 유선 헤드폰이나 모니터 스피커. 운영체제의 음장·EQ 효과는 끕니다. 음량은 한 번 정한 뒤 바꾸지 않습니다.
3. **ABX**: 개선 후 *블라인드 테스트* → *ABX*. 12회 중 10회 이상 맞히면 우연일 확률이 2% 미만입니다. 구별하지 못했다면 그 처리는 최소한 해롭지 않습니다.
4. **선호도**: 같은 창의 *선호도*. 어느 쪽이 원본인지 모른 채 고르며, 두 소리의 음량은 자동으로 같게 맞춥니다.
5. **차이 듣기**: 사라진 성분에 멜로디나 가사가 들리면 강도를 낮추세요. 잡음만 들려야 정상입니다.
6. **부작용 점검표**: 금속성 고역, 물방울 같은 울림, 숨 쉬는 듯한 음량 변화, 무뎌진 어택, 과한 저음, 좁아지거나 흔들리는 음상.

판단은 한 곡, 한 수치로 하지 마세요.
