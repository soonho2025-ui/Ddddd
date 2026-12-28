# 8COUNT 16 — 이 저장소에서 일하는 AI를 위한 안내

8COUNT 16은 휴대폰 브라우저 안에서 도는 춤 영상 편집기다. 서버가 없고, 한국어로 시키면 편집한다.

**먼저 읽을 것: `docs/3-이어가기.md`.** 지금 상태, 남은 일의 차례, 명령, 코드의 약속, 지금까지 잰 값이 모두 있다. 그다음 `docs/2-차세대-계획.md`(할 일과 합격선)와 `docs/8count-qa-16.초안.md`(검증 기록 초안)를 읽는다. `docs/4-작업메모.md`는 함수, 동작, 효과의 이름을 찾아볼 때만 연다.

## 일하는 차례

`docs/3-이어가기.md` 2절의 차례를 그대로 따른다. 새 기능을 더하지 말고, 남은 일을 끝내고, 검증 기록과 안내서를 쓰고, 마지막 보고를 한다.

## 준비와 확인

```
npm ci
npm install --no-save playwright@1.66.1 && npx playwright install --with-deps chromium   # ffmpeg도 있어야 한다
node tests/app/device.mjs && node tools/models.mjs
npx tsc --noEmit -p .
node tests/all.mjs --quick
```

- 한 가지를 고치면 그 부분의 시험을 바로 돌리고, 올리기 전에 형 검사, 단위 시험, 관계있는 앱 시험을 돌린다. 어느 시험을 돌릴지는 `docs/3-이어가기.md` 3절에 있다.
- 말 규칙이나 문장 파일을 고쳤으면 `node tools/lines.mjs`를 돌린다. 셰이더는 `node tools/shaders.mjs`, 러스트는 `node tools/engine.mjs`.

## 지킬 것

- 사용자에게는 쉬운 한국어로 짧게 답한다. 사용자는 휴대폰으로 읽는다.
- 화면의 글, 주석, 문서, 커밋 글도 한국어로 쓴다.
- 시험을 끄거나, 건너뛰게 하거나, 합격선을 낮추어 통과시키지 않는다. 재는 방법을 바꿨으면 검증 기록에 까닭을 적는다.
- 재지 않은 것을 됐다고 말하지 않는다. 할 수 없는 것은 할 수 없다고 적는다.
- 공개 저장소다. 이메일, 받은 원본 파일, 열쇠, 개인 정보를 올리지 않는다.
- 저절로 만든 파일(`*.gen.ts`, `lines.ts`, `phrases.ts`, `feet.net.ts`, `engine.wasm`)을 손으로 고치지 않는다.
