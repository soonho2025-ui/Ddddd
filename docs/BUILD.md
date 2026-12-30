# 실행 파일 만들기

## GitHub에서 자동으로 만들기

코드를 올릴 때마다 `.github/workflows/sonic-ultra.yml`이 Windows·macOS·리눅스에서 시험을 돌리고 실행 파일을 만듭니다.
만든 프로그램을 실제로 켜서 자체 점검, 명령줄 처리, 모델 내려받기와 악기 분리까지 해 본 뒤 *Artifacts*에 올립니다.

- `SONIC-ULTRA-AI-<운영체제>`: 실행 파일(30일 보관)
- `self-check-<운영체제>`: 그 컴퓨터에서 찍은 화면 4장과 점검 결과(14일 보관)

## 직접 만들기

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
"dist/SONIC ULTRA AI/SONIC ULTRA AI" --cli enhance 노래.wav -o 결과      # macOS는 .app/Contents/MacOS/ 안의 프로그램
"dist/SONIC ULTRA AI/sonic-ultra-cli.exe" enhance 노래.wav -o 결과         # Windows는 글자가 보이는 전용 프로그램
```

만든 프로그램이 그 컴퓨터에서 제대로 도는지는 이렇게 확인합니다. 창을 열어 손상된 곡을 만들어 개선하고, 재생하고, 저장합니다.
화면과 결과(`self-check.json`)가 폴더에 남고, 문제가 있으면 종료 코드가 1입니다.

```bash
"dist/SONIC ULTRA AI/SONIC ULTRA AI" --self-check 점검결과
```

## AI 악기 분리를 포함하기

```bash
pip install -e ".[ai-onnx]"
SONIC_ULTRA_WITH_AI=onnx pyinstaller --noconfirm packaging/sonic_ultra.spec
```

리눅스 기준 약 95 MB 늘어나며, 자동 빌드에는 들어 있습니다. `torch`로 바꾸면 PyTorch판이 들어가며 크기가 몇 GB 늘어납니다. 모델 가중치는 포함하지 않고, 사용자가 처음 쓸 때 내려받습니다.

## 처음 열 때 나오는 경고

서명하지 않은 프로그램이라 운영체제가 막습니다. 직접 만들었거나 이 저장소의 Actions에서 받은 파일일 때만 허용하세요.

- **Windows**: "Windows의 PC 보호" 창에서 *추가 정보 → 실행*.
- **macOS**: 한 번 열어 본 뒤 *시스템 설정 → 개인정보 보호 및 보안 → 그래도 열기*. 안 되면 터미널에서 `xattr -dr com.apple.quarantine "SONIC ULTRA AI.app"`.

## 배포할 때

- **Windows**: 배포하려면 `signtool`로 서명하세요.
- **macOS**: 경고 없이 열리게 하려면 `codesign`과 공증(`notarytool`)이 필요합니다.
- **라이선스**: PySide6·libsndfile·soxr는 LGPL, 포함된 FFmpeg 프로그램은 GPL-3.0입니다. `THIRD_PARTY.txt`를 함께 배포하고 각 라이선스의 의무를 지키세요.

## 확인한 범위

| 환경 | 상태 |
|---|---|
| Windows Server 2025 x64, macOS arm64, Ubuntu x64 (GitHub 가상 컴퓨터) | 빌드, 창 실행과 자체 점검, 명령줄 처리, 모델 내려받기와 악기 분리 |
| 실제 Windows PC, 실제 Mac, Intel Mac | 확인하지 못함. 자동 빌드의 macOS용은 Apple Silicon 전용입니다 |
