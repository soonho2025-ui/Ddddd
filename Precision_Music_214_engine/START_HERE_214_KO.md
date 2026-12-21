# Precision Music 214 엔진 — 시작하기

이 폴더는 원본 `Precision_Music_212.0.12` 패키지 옆에 두고 쓰는 별도 엔진입니다. 원본 파일은 바꾸지 않습니다.

- 보고서: `qa/universal214/REPORT_214_KO.md` (213 보고서 9절 목록을 어떻게 처리했는지, 측정값 포함)
- 이전 보고서: `qa/universal214/REPORT_213_KO.md`
- 안드로이드: `android213/README_KO.md`

## 필요한 것

Python 3.11 이상, numpy, scipy, soundfile, mido, cryptography, packaging, pyloudnorm, mpmath, scikit-learn.
선택: PyQt5, OR-Tools(원본 테스트 일부), Android NDK r30·SDK(안드로이드 검사), REAPER 7.86 Linux x86_64 + xvfb-run + xdotool(REAPER Lua 검사), iproute2(네트워크 네임스페이스 서버 검사).
선택(브라우저 UI): playwright 1.63 + Chromium(`qa/universal214/tools/ui214/`, 원본 `qa/ui192.py`와 `panel204.js` 실행).

## 실행

```
python3 precision214.py --input 노래.wav --goal target_lufs=-14 --out ./runs
python3 precision214.py --input 긴파일.wav --goal target_lufs=-16 --out ./runs --long-threshold 600   # 긴 파일 모드
```

## 검사

```
python3 -m pytest -q qa/universal214
PM214_REAPER_ROOT=/경로/REAPER python3 -m pytest -q qa/universal214/test_reaper214.py
```

필요한 도구가 없는 검사는 SKIP으로 표시되고 PASS로 세지 않습니다.

자세한 결과와 남은 항목은 `qa/universal214/REPORT_214_KO.md`에 있습니다.

## 기존 기술(6,322개) 실행층

엔진은 원본 패키지를 임시 사본으로 복사해 그 안에서만 기존 함수를 부릅니다. 호출 계약 저장소(`evidence/contracts5`)는 원본 테스트를 호출 추적한 결과로 만들며, 크기가 커서 배포 ZIP에는 넣지 않았을 수 있습니다. 다시 만드는 방법은 보고서 10절에 있습니다.
