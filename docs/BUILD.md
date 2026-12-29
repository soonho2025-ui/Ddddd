# 실행 파일 만들기

PyInstaller는 교차 빌드를 하지 못합니다. **Windows용은 Windows에서, macOS용은 macOS에서** 만드세요.

```bash
pip install -e ".[build]"
python packaging/make_icons.py
pyinstaller --noconfirm packaging/sonic_ultra.spec
```

결과는 `dist/SONIC ULTRA AI/`(macOS는 `dist/SONIC ULTRA AI.app`)에 생깁니다. Python이 없는 컴퓨터에서도 실행되며, 크기는 리눅스 기준 약 670 MB입니다.
대부분은 LLVM(170 MB), FFmpeg(165 MB), Qt(110 MB)입니다.

명령줄 기능도 들어 있습니다.

```bash
"dist/SONIC ULTRA AI/SONIC ULTRA AI" --cli enhance 노래.wav -o 결과
```

## AI 악기 분리를 포함하기

```bash
pip install -e ".[ai-onnx]"
SONIC_ULTRA_WITH_AI=onnx pyinstaller --noconfirm packaging/sonic_ultra.spec
```

`torch`로 바꾸면 PyTorch판이 들어가며 크기가 몇 GB 늘어납니다. 모델 가중치는 포함하지 않고, 사용자가 처음 쓸 때 내려받습니다.

## 배포할 때

- **Windows**: 서명하지 않은 프로그램은 SmartScreen 경고가 나옵니다. 배포하려면 `signtool`로 서명하세요.
- **macOS**: 다른 사람에게 주려면 `codesign`과 공증(`notarytool`)이 필요합니다.
- **라이선스**: PySide6·libsndfile·soxr는 LGPL, 포함된 FFmpeg 프로그램은 GPL-3.0입니다. `THIRD_PARTY.txt`를 함께 배포하고 각 라이선스의 의무를 지키세요.

## 확인한 범위

| 환경 | 상태 |
|---|---|
| Linux x86-64 (Python 3.12) | 빌드, 창 실행, 음원 분석, 명령줄 처리와 MP3 저장을 확인 |
| Windows, macOS | **확인하지 못함.** 코드는 플랫폼별 차이를 처리하지만 실제로 실행해 보지 않았습니다 |
