# SONIC ULTRA AI

**Hear Every Detail.** 음악을 측정하고, 필요한 만큼만 고치는 데스크톱 음원 복원·마스터링 프로그램입니다.

![메인 화면](docs/images/simple.png)

*English: a local desktop app that measures a song, repairs only what is measurably wrong, and proves the result at matched loudness. The interface is available in Korean and English. All processing stays on your computer.*

## 특징

- **AI ENHANCE 한 번으로** 분석 → 원인 추정 → 모듈 선택 → 안전 한계 측정 → 처리 → 검증 → 재조정까지 진행합니다.
- **고칠 것이 없으면 고치지 않습니다.** 이미 좋은 음원에는 "현재 원본 음질이 우수하여 추가 처리를 권장하지 않습니다."라고 알립니다.
- **음량으로 속이지 않습니다.** A/B는 항상 같은 라우드니스(±0.2 LU)로 비교합니다. AUTO는 음량을 키우지 않습니다.
- **강도 100%는 그 곡의 안전 한계**입니다. 모듈마다 실제로 처리해 보고 부작용이 허용치를 넘지 않는 최대 강도를 찾습니다.
- **차이 듣기, 블라인드 테스트(ABX·선호도), 실측 개선 보고서**로 개선을 직접 확인할 수 있습니다.
- 적응형 프리셋 12종, 레퍼런스 마스터링, 15초 미리듣기, 일괄 처리, 전문가 모드(전체 DSP 매개변수).
- 원본 파일은 절대 덮어쓰지 않으며, 음악은 컴퓨터 밖으로 나가지 않습니다.

이 프로그램의 자동 판단은 신호 측정과 규칙에 기반합니다. 학습된 신경망은 선택 기능인 **악기 분리**에만 쓰입니다.

## 설치와 실행

### 실행 파일 받기 (Windows, macOS, 리눅스)

GitHub에 로그인한 뒤 이 저장소의 **Actions → SONIC ULTRA AI → 초록색으로 끝난 최근 실행 → Artifacts**에서 받습니다. 30일이 지나면 지워지며, 코드를 새로 올리면 다시 만들어집니다.

| 받을 항목 | 압축을 풀고, 안에 든 압축 파일도 푼 뒤 |
|---|---|
| `SONIC-ULTRA-AI-Windows` | `SONIC ULTRA AI.exe` 실행 |
| `SONIC-ULTRA-AI-macOS` (Apple Silicon) | `SONIC ULTRA AI.app` 실행 |
| `SONIC-ULTRA-AI-Linux` | `SONIC ULTRA AI` 실행 |

코드 서명을 하지 않아 처음 열 때 경고가 나옵니다. 넘어가는 방법은 [docs/BUILD.md](docs/BUILD.md#처음-열-때-나오는-경고)에 있습니다.

### Python으로 실행하기

Python 3.11 이상이 필요합니다. FFmpeg은 함께 설치되므로 따로 준비하지 않아도 됩니다.

```bash
git clone -b claude/wizardly-dijkstra-m2y5c8 https://github.com/soonho2025-ui/Ddddd.git
cd Ddddd
python -m venv .venv
.venv\Scripts\activate            # Windows
source .venv/bin/activate         # macOS, Linux
pip install -e .
python -m sonic_ultra             # 창 실행. 뒤에 파일 이름을 붙이면 바로 엽니다
```

첫 실행은 연산 코드를 컴파일하느라 몇 초 더 걸리고, 그다음부터는 저장된 결과를 씁니다.
리눅스에서 소리가 나지 않으면 `sudo apt install libportaudio2`를 실행하세요.

**AI 악기 분리(선택)**: 실행 파일에는 엔진이 들어 있고 모델만 앱에서 내려받으면 됩니다. Python으로 쓸 때는 `pip install -e ".[ai]"`(PyTorch) 또는 `".[ai-onnx]"`를 먼저 설치하세요. 자세한 내용은 [docs/MODELS.md](docs/MODELS.md)에 있습니다.

## 사용법

1. 창에 음악 파일을 끌어다 놓습니다. 여러 파일이나 폴더를 놓으면 일괄 처리가 열립니다.
2. **AI ENHANCE**를 누르거나 먼저 **15초 미리듣기**로 확인합니다.
3. **원본 / 개선 / 차이**를 바꿔 가며 듣습니다. 위치와 음량은 그대로 유지됩니다.
4. **내보내기**에서 형식을 고릅니다. 기본은 원본 샘플레이트와 −1.0 dBTP입니다.

| 키 | 동작 |
|---|---|
| Space | 재생·일시정지 |
| A | 원본 ↔ 개선 |
| D | 차이 듣기 |
| ← → | 5초 이동 |
| Ctrl+O / Ctrl+S | 열기 / 내보내기 |

파형을 끌면 반복 구간이 됩니다.

![전문가 모드](docs/images/expert.png)

### 형식

| | |
|---|---|
| 입력 | MP3, WAV, FLAC, AAC, M4A, ALAC, OGG, OPUS, AIFF |
| 출력 | WAV 16·24·32f, FLAC 16·24, MP3(최대 320 kbps), AAC |
| 샘플레이트 | 44.1–192 kHz. 기본은 원본 유지 |

### 명령줄

```bash
python -m sonic_ultra.cli analyze 노래.mp3
python -m sonic_ultra.cli enhance 폴더/ -o 결과/ -p crystal_clear -i 50 -f flac --bits 24 --report
python -m sonic_ultra.cli enhance 노래.wav --reference 기준곡.flac
```

## 성능

4코어 CPU에서 195초 스테레오 곡의 분석은 약 5초, 전체 처리는 약 15초가 걸렸습니다. 1시간 음원은 약 11분, 메모리는 최대 1.6 GB였습니다. GPU는 필요하지 않습니다.

## 한계

- MP3·AAC가 버린 소리는 복구할 수 없습니다. 고역 추정은 **생성된 소리**이며 그 양을 따로 표시합니다. 측정된 개선 폭도 작습니다.
- 장르·보컬·곡 구간·마스킹은 추정치입니다.
- 보컬만 또렷하게 키우려면 AI 악기 분리가 필요합니다. 없으면 효과가 작습니다.
- Windows와 macOS에서는 GitHub의 가상 컴퓨터로 시험과 실행 파일 동작을 확인했습니다. 실제 PC·Mac의 사운드 장치와 그래픽 카드로는 확인하지 못했습니다.
- 사람이 듣는 청취 평가는 아직 하지 않았습니다. [docs/TESTING.md](docs/TESTING.md)의 절차와 내장 블라인드 테스트로 직접 평가할 수 있습니다.

## 문서

[아키텍처](docs/ARCHITECTURE.md) · [알고리즘과 측정 결과](docs/ALGORITHMS.md) · [AI 모델](docs/MODELS.md) · [시험과 청취 평가](docs/TESTING.md) · [실행 파일 만들기](docs/BUILD.md) · [제3자 라이선스](src/sonic_ultra/assets/THIRD_PARTY.txt)
