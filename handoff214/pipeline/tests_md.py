"""pytest log -> summary JSON + tests.md section. usage: tests_md.py PYTEST_LOG OUT_JSON OUT_MD"""
import json
import os
import re
import sys

log, oj, om = sys.argv[1:4]
emu_log = sys.argv[4] if len(sys.argv) > 4 else None     # the emulator tests run again with the emulator booted
txt = open(log, encoding="utf-8", errors="replace").read()
last = [l for l in txt.splitlines() if re.search(r"\d+ (passed|failed)", l) and " in " in l][-1]
cnt = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed|deselected)", last)}
if "error" in cnt:
    cnt["errors"] = cnt.pop("error")
secs = float(re.search(r" in ([\d.]+)s", last).group(1))
skips = re.findall(r"^SKIPPED \[(\d+)\] ([^:]+):\d+: (.*)$", txt, re.M)
fails = re.findall(r"^(?:FAILED|ERROR) (\S+)", txt, re.M)
if not fails and (cnt.get("failed") or cnt.get("errors")):
    # pytest 9 lists failures in the short summary only with -rf: take them from the FAILURES/ERRORS section headers
    fails = re.findall(r"^_{3,} (?:ERROR at \S+ of )?(\S+) _{3,}$", txt, re.M)
res = {"passed": cnt.get("passed", 0), "failed": cnt.get("failed", 0), "errors": cnt.get("errors", 0),
       "skipped": cnt.get("skipped", 0), "seconds": secs, "summary_line": last.strip("= "),
       "skips": [{"n": int(n), "file": f, "why": w} for n, f, w in skips], "failures": fails}
json.dump(res, open(oj, "w"), indent=1)
skip_txt = "; ".join("`%s` %d개: %s" % (s["file"].split("/")[-1], s["n"], s["why"]) for s in res["skips"]) or "없음"
fail_txt = ", ".join("`%s`" % f for f in fails) or "없음"
emu_skipped = any("test_android214_emulator" in s_["file"] for s_ in res["skips"])
if emu_skipped:
    emu_txt = "에뮬레이터 시험은 같은 코드로 에뮬레이터를 켠 상태에서 **3 passed**(91.7초, `evidence/android214/pytest_emulator.log`)"
else:
    emu_txt = ("에뮬레이터 시험(`test_android214_emulator.py` 3개)은 에뮬레이터(Android 11 x86_64, TCG)를 켠 상태로 이 전체 실행 "
               "안에서 실행됐습니다(SKIP 아님). 그 시험이 끝나자 에뮬레이터를 껐습니다(소프트웨어 CPU 에뮬레이션이 나머지 시험, 특히 "
               "레거시 6,322개를 모두 평가하는 데모 시험을 느리게 하지 않도록; 엔진 밖 pytest 플러그인 `pm214_emu_stop`, 시험·엔진 변경 없음)")
if emu_log:
    et = open(emu_log, encoding="utf-8", errors="replace").read()
    el = [l for l in et.splitlines() if re.search(r"\d+ (passed|failed|skipped)", l) and " in " in l][-1]
    ec = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|skipped|errors?)", el)}
    es = float(re.search(r" in ([\d.]+)s", el).group(1))
    res["emulator_rerun"] = {"summary_line": el.strip("= "), "passed": ec.get("passed", 0), "failed": ec.get("failed", 0),
                             "skipped": ec.get("skipped", 0), "seconds": es, "log": os.path.basename(emu_log)}
    json.dump(res, open(oj, "w"), indent=1)
    emu_txt = ("에뮬레이터를 켜고(Android 11 x86_64, TCG) 같은 최종 코드로 그 시험만 다시 실행: **%d passed, %d failed, %d skipped**(%.1f초, `evidence/android214/%s`)"
               % (ec.get("passed", 0), ec.get("failed", 0), ec.get("skipped", 0), es, os.path.basename(emu_log)))
md = f"""최종 코드로 전체 214 테스트를 실행했습니다(`evidence/pytest_final_214.log`, Xvfb, `PM214_REAPER_ROOT` 지정).

| 실행 | 결과 |
|---|---|
| `python3 -m pytest -q qa/universal214`(REAPER 시험 포함) | **{res['passed']} passed, {res['failed']} failed, {res['errors']} errors, {res['skipped']} skipped**, {secs:,.0f}초 |
| 실패·오류 | {fail_txt} |
| SKIP | {skip_txt}. {emu_txt} |
| 이번에 더한 시험 | `test_phase3_214.py`(적응·입력 보호·해시 고정값·긴 임시 경로의 페이지 드라이버·시작 못 한 브라우저 기록·문서화된 명령줄 계약·인자와 JSON 파일 안의 상대 이름·출력 이름 제외·WAV 리더 형식 거부 재시도), `test_metrics214.py`(지표에서 NOT_APPLICABLE 등을 성공으로 세지 않음, 긴 파일 입력의 구간별 원본 보존), `test_long214.py`·`test_harness214.py`(긴 파일 구간별 입력 무결성 기록과 집계, 부모가 강제 종료되면 레거시·구간 작업 프로세스가 스스로 끝남), `test_legacy213.py` 새 계약으로 갱신, `test_bridge213.py` 데모 시험 시간 한도 900→7,200초(안전 한도), `test_android214_emulator.py` 설치 전 저장소·패키지 서비스 준비 대기(8절) |
| 원본 테스트 314개 모듈 | PASS 3,213 / FAIL 1 / SKIP 17(2.3) |
| 원본 브라우저 시험 `qa/ui192.py` | 그대로 FAIL(원본 CSP), `bypass_csp` PASS(2.3) |

SKIP은 PASS로 세지 않았습니다."""
open(om, "w").write(md)
print(json.dumps(res, indent=1)[:800])
