"""The report section for this continuation (batch214d + Phase 4 evidence + reruns), in Korean, from the files.
usage: report_section214d.py OUT_MD
Reads: final/metrics214_107c45e.json (the 107c45e report's metrics), the engine's evidence/metrics214.json (this run),
final/m10_missing_classified.json, final/pytest_summary.json, batch214d_p4/phase4_applied.json, m10gap files."""
import json
import sys

out = sys.argv[1]
F = "/home/user/work/r5/final"
ENG_EV = "/home/user/work/r5/Precision_Music_214_engine/qa/universal214/evidence"
old = {m["no"]: m for m in json.load(open(F + "/metrics214_107c45e.json"))["metrics"]}
new = {m["no"]: m for m in json.load(open(ENG_EV + "/metrics214.json"))["metrics"]}
cls = json.load(open(F + "/m10_missing_classified.json"))
pt = json.load(open(F + "/pytest_summary.json"))
p4 = json.load(open("/home/user/work/r5/batch214d_p4/phase4_applied.json"))
raw = json.load(open("/home/user/work/m10gap/m10_batch214d_vs_c.json"))


def n(x):
    return "{:,}".format(x) if isinstance(x, int) else str(x)


L = []
L.append("## 6차: 이어받은 작업 결과 (2026-12-17 ~ 12-19, batch214d)")
L.append("")
L.append("이 절은 107c45e(5차) 이후 이어서 한 작업의 결과입니다. 아래 절들(0~11절)은 5차 보고서를 그대로 두었고, 수치가 바뀐 곳은 이 절의 값이 최종입니다.")
L.append("")
L.append("### 6.1 지표 10개: 107c45e와 나란히")
L.append("")
L.append("| # | 지표 | 107c45e | 이번(최종) | 차이 |")
L.append("|---|---|---|---|---|")
for k in range(1, 11):
    o, w = old[k], new[k]
    d = w["numerator"] - o["numerator"]
    L.append("| %d | %s | %s / %s (%.2f%%) | %s / %s (%.2f%%) | %s%s |" % (
        k, w["name"], n(o["numerator"]), n(o["denominator"]), o["percent"], n(w["numerator"]), n(w["denominator"]),
        w["percent"], "+" if d > 0 else "", n(d)))
L.append("")
L.append("- 최종 원장은 batch214d(15개 입력, 이 엔진)에 Phase 4 증거(문서 명령 실행 `evidence/cli214`, VST3 `evidence/vst214`, 패키지 시험 `evidence/tests214`)를 레거시 계층의 같은 함수로 합친 것입니다(6.3절). 합치기 전 batch214d 그대로의 지표 10은 %s개입니다(batch214c %s개)." % (
    n(raw["batch214d"]["metric10"]), n(raw["batch214c"]["metric10"])))
L.append("- 합친 기록은 모두 `input_level: none`(입력과 무관한 실행)이고 지표 5에서는 입력 의존 정도별로 따로 셉니다. 입력마다 바뀐 기록 수는 `evidence/batch214d_interim/phase4_applied.json`에 있습니다.")
L.append("")
s = cls["summary"]
L.append("### 6.2 지표 10에서 빠진 기술의 남은 이유 (%s개)" % n(s["missing"]))
L.append("")
names = {"1": "(1) 원래 불가능", "2": "(2) 원본 자체 실패", "3": "(3) 이 환경 한계"}
rule_ko = {
    "no_invocation_contract": "패키지의 시험·문서 어디에도 호출이 없고, 인자를 지어내지 않고는 부를 방법이 없음",
    "approval_pin": "사람의 승인·검토 핀이나 잠긴 원본 녹음이 필요함(스스로 만들지 않음)",
    "no_input_and_no_constant_run": "입력을 받지 않고, 상수로 실행된 경로도 없음",
    "native_no_caller": "C/C++/JS 소스인데 파이썬 호출자도 호출 계약도 없음(macOS 전용 au191 등)",
    "package_raised": "재생하면 패키지 코드가 직접 예외를 냄",
    "package_guard_refusal": "패키지 가드가 입력을 거부함(형식·표본율·채널 등; 가드 문구대로 정규화해도 거부)",
    "package_producer_error": "앞 단계(생산자) 함수가 이 입력에서 패키지 예외를 냄",
    "reaper_package_check": "REAPER 안에서는 실행됐지만 패키지 자체 검사가 세션을 거부함",
    "other_package_status": "그 밖의 패키지 쪽 판정",
    "constant_call_raised": "상수로 부른 호출이 패키지 예외를 냄",
    "trace_not_captured": "추적에 인자 내용이 남지 않아 재생할 수 없음(이 환경의 추적 데이터 한계)",
    "store_trace_difference": "107c45e의 추적 데이터(7.5 GB)가 이 환경에 없어 다시 만든 저장소가 다른 추적 호출을 고름(옛 엔진도 같은 결과)",
    "time": "배치 안의 시간 한도(모듈 시간 예산, 패키지 자체 벽시계 마감)에 걸림. 단독으로는 실행됨",
    "env_missing_program_module_memory": "이 환경에 없는 프로그램·모듈(gio, tkinter)이나 메모리 한도",
}
for k in ("1", "2", "3"):
    L.append("- **%s: %s개**" % (names[k], n(s["by_kind"].get(k, 0))))
    for kr, c in s["by_rule"].items():
        kk, rule = kr.split(":", 1)
        if kk == k:
            L.append("  - %s: %s개" % (rule_ko.get(rule, rule), n(c)))
L.append("")
L.append("기술별 분류와 근거 문구는 `evidence/m10_missing_classified_214d.json`에 있습니다. 분류는 기록의 이유 문구에 규칙을 차례로 적용한 것이고, 규칙도 같은 파일에 있습니다.")
L.append("")
L.append("### 6.3 이번에 한 일과 선언한 적응")
L.append("")
L.append("- 엔진 수정(DEV에서 고치고 작은 부분 집합으로 운영본과 비교해 나빠진 것 0개 확인 뒤 운영 엔진에 옮김, `evidence/m10ab214`):")
L.append("  - a) stems: 세 스템의 합이 1샘플 클립(피크 1.0033)돼 패키지 가드가 거부하던 것을, 레거시 입력을 만들 때 피크가 1.0을 넘지 않게 여유를 두는 **선언된 적응**으로 해결.")
L.append("  - b) long_20min: 구간 처리의 메모리 초과(advanced_edit) 수정.")
L.append("  - c) 패키지 가드 문구가 요구하는 조건(표본율·채널·길이 등)에 맞춘 **선언된 정규화**로 다시 시도. 입력 종류 자체를 요구하는 가드는 문구를 근거로 남기고 따로 셈.")
L.append("  - d) 함수 안에 정의된 클래스·콜백 복원을 재생기에서 지원.")
L.append("  - e) Phase 4로도 증거가 없던 542개를 분류별로 다시 시도.")
L.append("  - 메모리만 바꾼 것(결과에 영향 없음): 재생 뒤 gc.freeze, 저장소 기록 캐시에서 큰 기록 제외.")
L.append("- 저장소 store5b를 이 환경에서 다시 만듦(함수 5,299개, 파일 378개). 107c45e의 추적 데이터는 넘어오지 않았습니다.")
L.append("- batch214d: 15개 입력 전부. long_20min만 시간 한도를 18,000초로 늘림(**선언된 적응**). 중간에 환경이 한 번 다시 시작돼 stems를 처음부터 다시 돌림.")
L.append("- Phase 4 증거 합치기: batch214d를 돌릴 때 운영 엔진에 evidence/cli214·vst214·tests214가 없었습니다(핸드오프 7절 F의 순서와 다름). 같은 함수(`legacy_bridge._apply_documented/_apply_vst/_apply_tests`)를 끝난 원장의 사본에 적용했습니다(`tools/apply_phase4_214.py`). 원래 원장은 `evidence/batch214d_before_phase4/`에 그대로 있습니다. long_20min은 구간별이 아니라 합쳐진 원장에 적용했습니다.")
L.append("- 문서 명령 재실행: run2r(364개 실행, rc 0 289개), run3r(원래와 같은 결과), run4r(15개 rc 0). run5, run6(재실행 포함), a6, run7, M13과 함께 최종 수집(run1 제외): 실행 증거가 있는 기술 5,713개(107c45e 잠정 수집 5,345개).")
L.append("- REAPER 요청 동의 핀(PM196, PM193/PM194/PM204): 사용자 허락(12-18)에 따라 **SYNTHETIC_OFFLINE_ONLY REAPER 실행에서만** 패키지 드라이버가 계산하는 대로 넣음(**선언된 적응, 따로 셈**). 그 밖의 승인·검토 핀은 만들지 않았습니다(run2r #364를 건너뛴 이유).")
L.append("- 크로미움: 브라우저 폴더 심볼릭 링크(/opt/pw-browsers → 작업 폴더)를 씀(**선언된 적응**).")
L.append("")
L.append("### 6.4 지표 10에서 빠진 27개 (batch214c에서는 채웠던 기술)")
L.append("")
L.append("- 22개: 저장소·추적 차이. 옛 운영 엔진도 같은 store5b에서 같은 상태가 나와 엔진 수정 때문이 아닙니다.")
L.append("- 3개(LT02407, LT05061, LT05063): 배치 안의 시간 한도. 단독으로는 실행됩니다.")
L.append("- 2개(LT01554, LT01605): 추적 호출이 달라 저장소 차이로 추정(옛 엔진으로는 확인 안 함).")
L.append("- stems에서 NOT_APPLICABLE이던 3개(LT05146, LT05262, LT05451)는 피크 여유를 둔 뒤 실제로 실행돼 패키지 자체 오류로 FAILED가 됐습니다(다른 13~14개 입력에서도 FAILED). 그대로 보고합니다.")
L.append("")
L.append("### 6.5 이 환경에서 못 함")
L.append("")
L.append("- 107c45e의 추적 데이터(trace5_out, 7.5 GB)와 run2~4 실행 폴더(48 GB)는 넘어오지 않았습니다. 저장소와 실행 폴더는 다시 만들었고, 그 차이로 생긴 결과는 6.2절 (3)에 넣었습니다.")
L.append("- tkinter(시스템 패키지)가 이 환경의 파이썬에 없어 그 모듈을 쓰는 기술 2개는 BLOCKED입니다.")
L.append("- REAPER·안드로이드 SDK·크로미움·Python 3.11은 사용자가 네트워크를 허용한 뒤 이 환경에서 직접 실행했습니다. 이 항목들은 107c45e의 증거를 대신하지 않고 이번 실행 결과로 바꿨습니다.")
L.append("")
L.append("### 6.6 최종 시험")
L.append("")
L.append("- 전체 pytest(`qa/universal214`, 안드로이드 에뮬레이터를 켠 상태로 시작): %s passed, %s failed, %s errors, %s skipped (%.0f초)." % (
    n(pt["passed"]), pt["failed"], pt["errors"], pt["skipped"], pt["seconds"]))
if pt["passed"] < 260:
    L.append("- 107c45e(260 passed)보다 적습니다. 이 환경에서 돌지 않은 시험:")
    for s_ in pt["skips"]:
        L.append("  - `%s` %d개: %s" % (s_["file"], s_["n"], s_["why"]))
    for f_ in pt["failures"]:
        L.append("  - 실패: `%s`" % f_)
else:
    for s_ in pt["skips"]:
        L.append("- 건너뛴 시험: `%s` %d개: %s" % (s_["file"], s_["n"], s_["why"]))
    for f_ in pt["failures"]:
        L.append("- 실패: `%s`" % f_)
L.append("")
open(out, "w").write("\n".join(L) + "\n")
print("\n".join(L[:20]))
