# store5b 다시 만들기 (2026-12-18)

- 입력: trace5c (trace5_out에 cmp_retrace가 고른 다시 추적한 모듈 55개를 합친 것, 107c45e의 retrace_choice_final.json과 같은 선택). 링크 314개.
- 처음 두 번은 메모리 부족으로 멈춤(BUILD_RC 137). 원인: 기록 8,000개를 담는 LRU 캐시. 가장 큰 기록 8,000개가 JSON으로 약 3GB이고, 읽어 들이면 그 몇 배가 되어 15GB에 들어가지 않았음.
- 수정: build_store5.py에서 100kB보다 큰 기록은 캐시에 두지 않고 쓸 때마다 다시 읽음. 메모리에 무엇을 두는지만 바뀌고, 읽는 기록은 똑같음.
- 결과: BUILD_RC 0. 함수 5,299개, 파일 378개, blob 27,905개(모두 하드 링크). 최대 메모리 약 2.9GB(store5b_mem.txt).
- batch214d는 14:17:45Z에 이 store5b로 시작함(batch214d_chain.sh).
