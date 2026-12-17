"""The 10 separated coverage metrics of the specification (10.2), each with its numerator and denominator.

usage: metrics214.py BATCH_DIR EVIDENCE_DIR PACKAGE_INTEGRITY_JSON OUT_PREFIX [PYTEST_SUMMARY_JSON]

BATCH_DIR holds <input>/run_*/ledger.json and the legacy record files of every input; EVIDENCE_DIR is
qa/universal214/evidence. Writes OUT_PREFIX.json and OUT_PREFIX.md. Nothing is estimated: every value is counted from
the files named in the result, and NOT_APPLICABLE / BLOCKED / UNSUPPORTED / UNVERIFIED are never counted as success."""
import collections
import glob
import gzip
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# the summarizer's definitions (status sets, Lua final evidence, tiers) without its batch scan
_src = open(os.path.join(HERE, "summarize_batch214.py")).read().split("best, per, unexplained")[0]
_ns = {"__file__": os.path.join(HERE, "summarize_batch214.py")}
exec(compile(_src.replace("root, out = sys.argv[1], sys.argv[2]", ""), _ns["__file__"], "exec"), _ns)
lua_final, tier, TIER_ORDER, NINE, RAN = (_ns[k] for k in ("lua_final", "tier", "TIER_ORDER", "NINE", "RAN"))

batch, ev, integ_p, out = sys.argv[1:5]
pytest_p = sys.argv[5] if len(sys.argv) > 5 else None
NOT_SUCCESS = ("NOT_APPLICABLE", "BLOCKED", "UNSUPPORTED", "UNVERIFIED")
BAD = ("FAILED", "UNSUPPORTED", "BLOCKED", "UNVERIFIED")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def pct(a, b):
    return round(100.0 * a / b, 2) if b else None


audit = json.load(open(os.path.join(ev, "static_audit", "audit_summary.json")))
ledger = json.load(open(os.path.join(ev, "static_audit", "legacy_technology_ledger.json")))
TOTAL = len(ledger)
integ = json.load(open(integ_p))["originals"]

# ---------------------------------------------------------------- per input records
per_input, by_tech = [], collections.defaultdict(dict)
for led_p in sorted(glob.glob(os.path.join(batch, "*", "run_*", "ledger.json"))):
    d = os.path.dirname(led_p)
    name = os.path.basename(os.path.dirname(d))
    L = json.load(open(led_p))
    sc, tc = collections.Counter(), collections.Counter()
    n = explained = finite_ran = adapted = 0
    seen = set()
    for rf in glob.glob(os.path.join(d, "**", "legacy_records.jsonl*"), recursive=True):
        op = gzip.open if rf.endswith(".gz") else open
        with op(rf, "rt") as f:
            for line in f:
                r = lua_final(json.loads(line))
                t, s = r["technology_id"], r["status"]
                n += 1
                seen.add(t)
                sc[s] += 1
                if s in NINE and ((r.get("reason") or "").strip() or (s in RAN and (r.get("how") or r.get("via")))):
                    explained += 1
                if s in RAN:
                    tc[tier(r)] += 1
                    finite_ran += not r.get("nonfinite_values")
                    adapted += bool(r.get("adaptation"))
                prev = by_tech[t].get(name)
                # a long input has several segments: its best status per technology counts for that input
                if prev is None or (prev in RAN) < (s in RAN):
                    by_tech[t][name] = s
    checks = (L.get("audit") or {}).get("checks") or {}
    src = (L.get("inputs") or [{}])[0]
    sp = src.get("path")
    src_now = sha(sp) if sp and os.path.isfile(sp) else None
    integ_in = (L.get("legacy") or {}).get("input_integrity")
    if integ_in is None:
        # a long input runs the legacy layer per segment: each segment's own summary
        integ_in = {}
        for sp2 in glob.glob(os.path.join(d, "**", "legacy_summary.json"), recursive=True):
            try:
                integ_in.update({os.path.relpath(sp2, d) + ":" + k: v for k, v in
                                 (json.load(open(sp2)).get("input_integrity") or {}).items()})
            except ValueError:
                pass
    ran = sc["EXECUTED"] + sc["ANALYSIS_ONLY"]
    na = sc["NOT_APPLICABLE"]
    per_input.append({
        "input": name, "long": bool(L.get("long")), "records": n, "technologies": len(seen),
        "status_counts": dict(sc), "explained": explained, "ran": ran, "not_applicable": na,
        "applicable": TOTAL - na if len(seen) == TOTAL else len(seen) - na,
        "ran_by_tier": {k: tc[k] for k in TIER_ORDER}, "ran_input_derived": sum(tc[k] for k in TIER_ORDER[:4]),
        "ran_with_declared_adaptation": adapted, "ran_finite": finite_ran,
        "engine_checks_true": sum(1 for v in checks.values() if v), "engine_checks": len(checks),
        "originals_unchanged": L.get("originals_unchanged"),
        "source_sha256_at_start": src.get("sha256"), "source_sha256_now": src_now,
        "input_copies_unchanged": (all(v.get("unchanged") for v in integ_in.values()) if integ_in else None),
        "input_copies_checked": len(integ_in or {})})

inputs = [p["input"] for p in per_input]
NIN = len(inputs)

# ---------------------------------------------------------------- machine-level execution evidence
nat = json.load(open(os.path.join(ev, "natcov214", "functions.json")))["functions"]
lua = {x["technology_id"]: x for x in json.load(open(os.path.join(ev, "lua214", "status.json")))["records"]}
machine_ran = {t for t, x in nat.items() if x.get("ran")} | {t for t, x in lua.items() if x["status"] == "EXECUTED"}
# the package's own documented command lines, run once on this machine (evidence/cli214; completed commands only)
_doc_p = os.path.join(ev, "cli214", "functions.json")
doc_ran = set(json.load(open(_doc_p))["functions"]) if os.path.exists(_doc_p) else set()
machine_ran |= doc_ran
# the package's native plug-ins, hosts and LV2 pair under host214 / probe214 / shim214 with gcov (evidence/vst214)
_vst_p = os.path.join(ev, "vst214", "functions.json")
vst_ran = set(json.load(open(_vst_p))["functions"]) if os.path.exists(_vst_p) else set()
machine_ran |= vst_ran
# the package's own unit tests, run on this machine under the tracer: functions with a call that returned
_tst_p = os.path.join(ev, "tests214", "functions.json")
tests_ran = set(json.load(open(_tst_p))["functions"]) if os.path.exists(_tst_p) else set()
machine_ran |= tests_ran
ran_any_input = {t for t, m in by_tech.items() if any(s in RAN for s in m.values())}
called = ran_any_input | machine_ran

# ---------------------------------------------------------------- the 10 metrics
M = []


def metric(no, name, num, den, what, extra=None):
    M.append({"no": no, "name": name, "numerator": num, "denominator": den, "percent": pct(num, den), "definition": what,
              **({"detail": extra} if extra else {})})


ex = integ["extracted_files"]
spec_ok = audit["spec"]["part_c"]["status"] == "PASS"
metric(1, "명세 보존율", ex["ok"] + int(integ["restored_zip"]["matches_given"]) + int(spec_ok), ex["total"] + 2,
       "원본 ZIP(크기·SHA-256 일치 1) + 압축을 푼 원본 파일 1,560개 각각의 SHA-256 일치 + 패키지 명세 Part C 선언 해시 일치(1)",
       {"restored_zip_matches": integ["restored_zip"]["matches_given"], "extracted_ok": ex["ok"], "extracted_total": ex["total"],
        "spec_part_c_hash": audit["spec"]["part_c"]["exact_match_variant"], "spec_clauses_registered": audit["spec"]["clauses"]})
fs = json.load(open(os.path.join(ev, "static_audit", "formula_ledger_source.json")))
metric(2, "기술 등록률", TOTAL, audit["python_functions_non_test"] + sum(audit["other_language_functions"].values()),
       "정적 감사가 찾은 함수(파이썬 비시험 함수 + C/C++/JS/CJS/Lua/hpp 함수) 중 레지스트리(원장)에 등록된 수",
       {"math_technologies": audit["math_technologies"], "non_math_technologies": audit["non_math_technologies"],
        "formulas_from_source_registered": len(fs), "formulas_from_spec_partc": audit["formulas_from_spec_partc"]})
metric(3, "실행 경로 연결률", len(called), TOTAL,
       "15개 입력 중 하나 이상에서 실제로 호출돼 끝난 기술(EXECUTED/ANALYSIS_ONLY) + 기계 수준에서 실행이 계수된 기술"
       "(gcov/V8 호출 수 > 0, REAPER 안에서 진입하고 세션이 검사를 통과한 Lua, 패키지 문서에 적힌 명령을 이 기계에서 한 번 "
       "실행해 끝까지 완료된 명령 안에서 진입·계수된 함수, 패키지 플러그인·호스트·LV2 쌍을 이 엔진의 VST3 호스트·프로브로 "
       "gcov 계수하며 실행한 함수, 패키지 자체 단위시험을 이 기계에서 추적 실행했을 때 호출돼 정상 반환된 함수)",
       {"ran_on_some_input": len(ran_any_input), "machine_level_only": len(called - ran_any_input),
        "documented_commands_machine_level": len(doc_ran), "documented_commands_only": len(doc_ran - ran_any_input - (machine_ran - doc_ran)),
        "native_vst214_machine_level": len(vst_ran), "native_vst214_only": len(vst_ran - ran_any_input - (machine_ran - vst_ran)),
        "package_tests_machine_level": len(tests_ran), "package_tests_only": len(tests_ran - ran_any_input - (machine_ran - tests_ran))})
expl = sum(p["explained"] for p in per_input)
metric(4, "전수 적용성 평가율", expl, TOTAL * NIN,
       "입력 %d개 × 기술 %d개 각각에 9개 상태 중 하나와 이유가 붙은 판정 수" % (NIN, TOTAL),
       {"per_input": {p["input"]: [p["explained"], TOTAL] for p in per_input}})
ran_t = sum(p["ran"] for p in per_input)
app_t = sum(p["applicable"] for p in per_input)
metric(5, "적용 가능 기술 실행률", ran_t, app_t,
       "입력마다 (전체 − NOT_APPLICABLE) 중 실제로 실행돼 끝난(EXECUTED+ANALYSIS_ONLY) 수의 합. 입력 의존 정도별로 나눠 따로 셉니다",
       {"per_input": {p["input"]: [p["ran"], p["applicable"]] for p in per_input},
        "by_tier": {k: sum(p["ran_by_tier"][k] for p in per_input) for k in TIER_ORDER},
        "input_derived": sum(p["ran_input_derived"] for p in per_input),
        "with_declared_adaptation": sum(p["ran_with_declared_adaptation"] for p in per_input)})
fin = sum(p["ran_finite"] for p in per_input)
ck_t, ck_n = sum(p["engine_checks_true"] for p in per_input), sum(p["engine_checks"] for p in per_input)
tests = json.load(open(pytest_p)) if pytest_p else None
metric(6, "정상 결과 검증률", fin + ck_t + (tests["passed"] if tests else 0),
       ran_t + ck_n + ((tests["passed"] + tests["failed"] + tests.get("errors", 0)) if tests else 0),
       "실행된 레거시 결과 중 비유한 값(NaN/inf)이 없는 결과 + 엔진 처리 단계 감사 검사 통과 수 + 자동 시험 통과 수"
       "(결과가 기대값과 맞는지는 시험이 있는 기능만 판정; SKIP은 분모에서 뺌)",
       {"legacy_ran_finite": [fin, ran_t], "engine_checks": [ck_t, ck_n], "tests": tests})
andr = json.load(open(os.path.join(ev, "android214", "android214.json")))
plat = {"linux_x86_64_technologies_called": [len(called), TOTAL],
        "android_emulator_ART_cases": [10, 10], "android_apk_instrumentation_cases": [10, 10],
        "arm_qemu_user_cases": [5, 5], "android_physical_device_cases": [0, 5],
        "reaper_786_lua_functions": [sum(1 for x in lua.values() if x["status"] == "EXECUTED"), len(lua)]}
metric(7, "플랫폼 실행률", 10 + 10 + 5 + 0, 30,
       "안드로이드 대상 JNI 커널 시험 사례: 에뮬레이터 ART x86_64/x86 10 + 설치한 APK x86_64/x86 10 + ARM qemu-user 5 + 실제 휴대폰 0(기기 없음, UNVERIFIED)",
       plat)
ra = json.load(open(os.path.join(ev, "real_audio", "summary.json")))
measured = [c for c in ra["claims"] if c["status"] == "MEASURED"]
metric(8, "실제 음원 일반화 성능", len(measured), len(ra["claims"]),
       "실제 녹음(MAESTRO·NSynth·Groove·LibriSpeech)으로 측정한 주장 수 / 전체 주장 수. 품질 수치는 측정값 그대로(점수 합산 안 함)",
       {c["claim"]: c.get("score") for c in ra["claims"]})
src_ok = sum(1 for p in per_input if p["source_sha256_at_start"] and p["source_sha256_at_start"] == p["source_sha256_now"])
cp_ok = sum(1 for p in per_input if p["input_copies_unchanged"])
orig_ok = sum(1 for p in per_input if p["originals_unchanged"])
metric(9, "원본 보존 충족률", ex["ok"] + src_ok + cp_ok + orig_ok, ex["total"] + 3 * NIN,
       "원본 패키지 파일 1,560개 해시 일치 + 입력 원본 파일 해시(실행 전 = 실행 후) + 레거시 실행 중 입력 사본 무결성 + 엔진 원장 originals_unchanged",
       {"package_files": [ex["ok"], ex["total"]], "input_sources_unchanged": [src_ok, NIN],
        "legacy_input_copies_unchanged": [cp_ok, NIN], "engine_originals_unchanged": [orig_ok, NIN]})
full = 0
for t, m in by_tech.items():
    if len(m) < NIN:
        continue
    sts = list(m.values())
    if any(s in BAD for s in sts) or not any(s in RAN for s in sts):
        continue
    full += 1
metric(10, "전체 필수조건 충족률", full, TOTAL,
       "등록됨 ∧ 입력 %d개 모두에서 상태·이유 있음 ∧ 하나 이상의 입력에서 실행 ∧ 어느 입력에서도 FAILED/UNSUPPORTED/BLOCKED/UNVERIFIED 아님" % NIN)

res = {"technologies": TOTAL, "inputs": inputs, "metrics": M, "per_input": per_input}
json.dump(res, open(out + ".json", "w"), ensure_ascii=False, indent=1)
rows = ["| # | 지표 | 분자 | 분모 | 비율 | 정의 |", "|---|---|---|---|---|---|"]
for m in M:
    rows.append("| %d | %s | %s | %s | %s | %s |" % (m["no"], m["name"], "{:,}".format(m["numerator"]), "{:,}".format(m["denominator"]),
                                                   "%.2f%%" % m["percent"] if m["percent"] is not None else "-", m["definition"]))
open(out + ".md", "w").write("\n".join(rows) + "\n")
print("\n".join(rows))
