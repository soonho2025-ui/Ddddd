# M13: Python 3.11.18로 D-2 블록(028–037, #51–#75와 #654) 다시 실행 (2026-12-18)

- 실행기: CPython 3.11.18(python.org 소스로 빌드, env/pip_freeze_py311.txt). 107c45e는 uv의 python-build-standalone 3.11.18을 썼음.
- 결과: 26개 명령 중 20개 rc=0, 6개 rc=1, 총 11,991초.
- rc=1인 6개(#57–#59 qualify203.py, #61–#63 qualify202.py)는 run7과 같은 결과임. 리뷰 요청 핀(review request/master PIN) 검사에서 멈췄고, 승인·동의 핀은 스스로 만들지 않는다는 규칙에 따라 그대로 둠.
- 같은 6개가 cli214_run7/run.log에서도 rc=1임.
