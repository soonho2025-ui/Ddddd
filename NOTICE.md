# 출처와 라이선스

이 저장소의 앱에는 아래의 것들이 들어 있습니다. 앱 안에서는 **프로젝트 → 출처**에서 같은 내용을 볼 수 있습니다.

## 연습용 무대와 시험 영상

- **춤 동작**: The data used in this project was obtained from mocap.cs.cmu.edu. The database was created with funding from NSF EIA-0196217. 원본 동작 파일은 저장소에 넣지 않았습니다. 영상 속 사람은 실제 사람이 아니라 이 동작을 입힌 3차원 몸입니다.
- **3차원 몸과 옷**: [MakeHuman](http://www.makehumancommunity.org/) 기본 자산, CC0.
- 무대, 조명, 음악, 효과음은 이 저장소의 코드로 만들었습니다.

## 글꼴 (SIL Open Font License 1.1, 전문은 `assets/fonts/OFL.txt`)

Pretendard © Kil Hyung-jin · 검은고딕 © The Black Han Sans Project Authors · 도현, 주아 © The Do Hyeon / BM JUA Project Authors · 나눔손글씨 펜 © NHN Corporation · Anton © The Anton Project Authors

## 인물 분석 모델 (Apache License 2.0)

Google MediaPipe의 EfficientDet-Lite0, Pose Landmarker (full), Selfie Multiclass. 디딤 찾기와 중간 화면을 만드는 작은 신경망은 위의 연습용 무대로 직접 가르쳤습니다.

## 라이브러리

| 이름 | 라이선스 | 하는 일 |
|---|---|---|
| [MediaPipe Tasks Vision](https://www.npmjs.com/package/@mediapipe/tasks-vision) | Apache-2.0 | 인물 분석 모델을 돌린다 |
| [Mediabunny](https://github.com/Vanilagy/mediabunny) | MPL-2.0 | 영상 파일을 읽고 쓴다 |
| [@mediabunny/aac-encoder](https://github.com/Vanilagy/mediabunny/tree/main/packages/aac-encoder) | MPL-2.0, 안에 든 FFmpeg는 LGPL-2.1 이상 | 브라우저에 AAC 부호기가 없을 때 쓴다 |
| [Preact](https://github.com/preactjs/preact), [Signals](https://github.com/preactjs/signals) | MIT | 화면 |
| [fflate](https://github.com/101arrowz/fflate) | MIT | 압축 |
