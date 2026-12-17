"""Fill REPORT_214_KO.md placeholders from measured evidence (214, phase 3).
usage: fill_report2.py ENGINE_U UNION_JSON TESTS_MD INTEGRITY_MD METRICS_PREFIX DEFECT_JSON OLD_UNION_JSON [SUPERSEDED_UNION_JSON]"""
import collections
import glob
import gzip
import json
import os
import sys

U, union_p, tests_p, integ_p, metrics_p, defect_p, old_p = sys.argv[1:8]
R = json.load(open(union_p))
OLD = json.load(open(old_p))
MET = json.load(open(metrics_p + ".json"))
DEF = json.load(open(defect_p))
SUP = json.load(open(sys.argv[8])) if len(sys.argv) > 8 and os.path.exists(sys.argv[8]) else None
per = sorted(R["per_input"], key=lambda p: p["input"])
mper = {p["input"]: p for p in MET["per_input"]}
NAMES = {"mono_pitch": "단선율 음높이 +2반음", "speech_denoise": "말소리 잡음 제거 -18 LUFS", "drums_bpm_tone": "드럼 120→100 BPM, 공진 억제",
         "percussion": "타악기 -14 LUFS", "environmental": "환경음", "noisy_mp3": "잡음 섞인 MP3", "drums_protect": "드럼 + 보호 구간",
         "surround51": "5.1 서라운드", "surround714": "7.1.4", "hires96": "96 kHz/24비트", "stems": "스템 여러 개",
         "nodrums_bpm": "드럼 없는 음악 BPM", "vocal": "보컬 음높이", "stereo_music": "스테레오 음악", "long_20min": "20분 긴 파일(-16 LUFS)"}
B213 = {"EXECUTED": 467, "ANALYSIS_ONLY": 512, "NOT_APPLICABLE": 2276, "UNSUPPORTED": 2727, "FAILED": 170, "BLOCKED": 166,
        "UNVERIFIED": 4}
ORDER = ["EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED", "NOT_APPLICABLE", "CONFLICT_RESOLVED", "BLOCKED", "UNSUPPORTED",
         "FAILED", "UNVERIFIED"]
TIERS = [("input_strong", "입력 샘플·파일·바이트가 호출에 직접 들어감"),
         ("input_transitive", "입력을 처리하던 패키지 호출 안에서 실행"),
         ("input_native", "입력을 처리하는 동안 gcov/V8이 계수한 네이티브·JS 함수"),
         ("input_weak", "입력의 성질(표본율·채널 수·길이)만 들어감"),
         ("input_independent", "입력과 무관: 시험의 상수 인자로 이 입력의 실행 안에서 호출")]
N = R["technologies"]


def f(n):
    return "{:,}".format(n)


def pc(a, b):
    return "%.1f%%" % (100.0 * a / b) if b else "-"


def rng(key, src=per):
    v = [p["status_counts"].get(key, 0) for p in src if not p["long"]]
    return (min(v), max(v)) if v else (0, 0)


ran = [p["really_ran"] for p in per if not p["long"]]
dp = next((p for p in per if p["input"] == "drums_protect"), None)
fa, fb = rng("FAILED")
ua, ub = rng("UNSUPPORTED")
ba, bb = rng("BLOCKED")
va, vb = rng("UNVERIFIED")
na_a, na_b = rng("NOT_APPLICABLE")
uni = R["union_best_status_counts"]
ouni = OLD["union_best_status_counts"]
lua = collections.Counter(x["status"] for x in json.load(open(U + "/evidence/lua214/status.json"))["records"])
longp = next((p for p in per if p["long"]), None)
na_new, na_old = uni.get("NOT_APPLICABLE", 0), ouni.get("NOT_APPLICABLE", 0)
integ_ok = sum(1 for p in MET["per_input"] if p["input_copies_unchanged"])
NIN = len(MET["per_input"])
ut, out_ = R["union_ran_by_best_tier"], OLD["union_ran_by_best_tier"]

summary = f"""| 213 상태 | 항목 | 214 결과(측정) | 214 상태 |
|---|---|---|---|
| BLOCKED | 안드로이드 기기 + NDK | NDK r30 4개 ABI 빌드, ARM은 qemu-user 5/5, **공식 에뮬레이터 ART(dalvikvm64/32) 5/5, 설치한 APK `am instrument` 5/5** | 완료(실제 휴대폰만 UNVERIFIED) |
| BLOCKED | REAPER Lua 107개 | REAPER 7.86(실행 파일 SHA-256 = 패키지 고정값)에서 실행: EXECUTED {lua['EXECUTED']}, FAILED {lua['FAILED']}, BLOCKED {lua['BLOCKED']}, UNVERIFIED {lua.get('UNVERIFIED', 0)} | 막힘 해소. FAILED {lua['FAILED']}개는 패키지 스크립트 자체 검사가 REAPER 7.86 세션을 거부(2.2) |
| BLOCKED | PyQt5·tkinter 모듈과 테스트 | 설치 후 원본 테스트 314개 모듈 전부 실행: PASS 3,213 / FAIL 1 / SKIP 17(213: 3,198/5/28) | 완료 |
| BLOCKED | playwright | playwright 1.63 + Chromium: 원본 `ui192` 그대로 FAIL(원본 페이지 CSP가 시험의 eval을 막음), `bypass_csp`만 켜면 PASS | 실행 완료, 원본 비호환 1건 기록 |
| BLOCKED | OR-Tools | 설치, 원본 테스트 안에서 통과 | 완료 |
| BLOCKED | 시간 초과 1 | 214 입력별 레거시 실행에서 시간 초과 BLOCKED: 2.4 | 2.4 |
| UNVERIFIED | 실제 녹음 검증 | MAESTRO·NSynth·Groove·LibriSpeech로 11개 주장 중 10개 측정(3.1) | 7박자만 UNVERIFIED(데이터 없음) |
| UNVERIFIED | 원격 서버 | 네트워크 네임스페이스 + veth, 루프백 아닌 주소에서 TLS 서버 시험 4 passed | 인터넷 공개 서버 배치는 안 함 |
| UNVERIFIED | C 함수 4개 | gcov 함수 단위 계수: C 53개 중 40개 실행 확인, 9개 빌드만(호출 0), 4개 기록 없음 | 3.3 |
| UNSUPPORTED | 오브젝트 기반 Atmos(ADM) | ADM BWF 읽기·렌더 구현, EBU `ear` 참조 구현과 비교 검증 | 완료 |
| UNSUPPORTED | 기존 기술 약 2,700개 | 입력별 UNSUPPORTED {f(ua)}~{f(ub)}개, 합집합 {f(uni.get('UNSUPPORTED', 0))}개(213 드럼+보호 2,727) | 감소, 남은 이유는 4.2 |
| NOT_APPLICABLE | 적용 불가 25.7%(1차 합집합 {f(na_old)}개) | 선언한 적응으로 적용: 합집합 **{f(na_new)}개({pc(na_new, N)})**, 입력별 {f(na_a)}~{f(na_b)}개 | 4.4 |
| UNSUPPORTED | 긴 파일 모드의 기존 기술 | 긴 파일을 분석 세그먼트(처음·가운데·끝)로 나눠 레거시 실행층 실행{'' if not longp else ': 실제 실행 %s개' % f(longp['really_ran'])} | 완료(4.2) |
| FAILED | 기존 기술 입력당 130~217개 | 입력당 FAILED {fa}~{fb}개: 실제로 입력에서 호출한 함수가 크게 늘어난 결과(4.2) | 이유 전부 기록 |
| PARTIAL | 다운믹스·스트리밍·중간 재개·다성 프레임 음높이 | 5절 | 완료 |
| (새로 발견) | 1차 배치에서 레거시 입력 사본 덮어씀 | 원인 수정, 15개 입력 전부 다시 실행, 실행 중 입력 사본 무결성 {integ_ok}/{NIN} | 4.3 |"""

headline = f"""핵심 수치(15개 입력, 기술 {f(N)}개; 1차 배치는 4.3의 결함 때문에 비교용으로만 씁니다):

| 합집합(기술마다 가장 좋은 상태) | 1차 배치(결함 있음, 14개 입력) | 214 최종(15개 입력) |
|---|---|---|
| 실제 실행(EXECUTED+ANALYSIS_ONLY) | {f(OLD['union_really_ran'])} ({pc(OLD['union_really_ran'], N)}) | **{f(R['union_really_ran'])} ({pc(R['union_really_ran'], N)})** |
| └ 입력 샘플이 직접 들어가거나 입력 처리 중 실행 | {f(OLD['union_ran_on_input_samples'])} | {f(R['union_ran_on_input_samples'])} |
| └ 입력의 성질만 들어감 | {f(out_.get('input_weak', 0))} | {f(ut.get('input_weak', 0))} |
| └ 입력과 무관(시험 상수로 실행, 입력 실행으로 세지 않음) | {f(out_.get('input_independent', 0))} | {f(ut.get('input_independent', 0))} |
| NOT_APPLICABLE | {f(na_old)} ({pc(na_old, N)}) | **{f(na_new)} ({pc(na_new, N)})** |
| UNSUPPORTED | {f(ouni.get('UNSUPPORTED', 0))} | {f(uni.get('UNSUPPORTED', 0))} |
| FAILED | {f(ouni.get('FAILED', 0))} | {f(uni.get('FAILED', 0))} |
| BLOCKED | {f(ouni.get('BLOCKED', 0))} | {f(uni.get('BLOCKED', 0))} |
| UNVERIFIED | {f(ouni.get('UNVERIFIED', 0))} | {f(uni.get('UNVERIFIED', 0))} |

명세 10.2의 분리 지표 10개는 분자·분모와 함께 12절에 있습니다."""

legacy_tests = """원본 테스트 314개 모듈은 모두 실행됐습니다.
- 결과: PASS 3,213, FAIL 1, SKIP 17(213: 3,198/5/28). REAPER 시험 1개는 REAPER 환경 변수를 주면 따로 통과하므로 실질 3,214/1/16입니다.
- FAIL 1: `test_audit122`. 원본 데이터 자체의 버전 불일치(`.codex-plugin` 204.0.0 vs `plugin.json` 212.0.1)이고, 원본은 고치지 않습니다.
- SKIP 17: Qt 위젯 수동 확인 1, macOS AudioUnit 1, REAPER 1(따로 통과), 외부 음색 은행·SF2 9(phrase194, timbre196, transcribe194, analyze192, expression194 2, perform193, poly193, repair192), batch7 전곡 수동 1, rack196 VST3 모듈 2, platform194 비특권 복제 2."""

timeouts = f"""- 호출 추적을 켠 상태에서 시간 초과난 원본 모듈은 3개입니다(budget194, budget_fir194, solver196). 추적 없이 돌리면 3~4초에 통과합니다. 이 3개 모듈의 재생 계약은 추적 없이 실행한 결과와 다른 모듈의 기록으로 채웠습니다.
- 214 입력별 레거시 실행에서 BLOCKED는 입력당 {ba}~{bb}개입니다(213 드럼+보호 166).
- 큰 재생 묶음을 쓰는 모듈 13개(작업자 최대 RSS 6.5 GB)는 한 번에 하나만, 8 GB 상한으로 돌립니다. 나머지는 작업자당 3 GB 상한입니다. 그래서 OOM으로 죽는 작업자가 없습니다."""

rows = []
for p in per:
    sc = p["status_counts"]
    m = mper.get(p["input"], {})
    rows.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
        NAMES.get(p["input"], p["input"]), p["audio_type"], f(p["really_ran"]), f(p.get("ran_input_derived", 0)),
        f(sc.get("EXECUTED", 0)), f(sc.get("ANALYSIS_ONLY", 0)), f(sc.get("NOT_APPLICABLE", 0)),
        f(sc.get("UNSUPPORTED", 0)), sc.get("FAILED", 0), sc.get("BLOCKED", 0), sc.get("UNVERIFIED", 0),
        "예" if m.get("input_copies_unchanged") else ("확인 안 됨" if m.get("input_copies_unchanged") is None else "**아니오**")))
batch = """15개 입력을 모두 같은 최종 코드로 처리했습니다(입력별 원장 `evidence/batch214/`). 각 입력마다 레거시 6,322개 전부에 9개 상태 중 하나와 이유가 붙었습니다. "입력 의존 실행"은 입력과 무관한 실행(시험 상수로 호출)을 뺀 수입니다.

| 입력 | 종류 | 실제 실행 | 입력 의존 실행 | EXECUTED | ANALYSIS_ONLY | NOT_APPLICABLE | UNSUPPORTED | FAILED | BLOCKED | UNVERIFIED | 입력 사본 무결 |
|---|---|---|---|---|---|---|---|---|---|---|---|
""" + "\n".join(rows) + f"""

- 이유 없는(설명 안 된) 기록: **{R['unexplained_total']}개**.
- 입력당 실제 실행 {f(min(ran))}~{f(max(ran))}개(213: 863~1,408개). 15개 입력 합집합 **{f(R['union_really_ran'])}개**(213: 1,479개)."""

top_u = "\n".join("| %d | %s |" % (n, k) for k, n in R["top_unsupported_reasons"][:12])
top_f = "\n".join("| %d | %s |" % (n, k) for k, n in R["top_failed_reasons"][:10])
top_na = "\n".join("| %d | %s |" % (n, k) for k, n in R["top_not_applicable_reasons"][:12])
legacy_section = f"""213에서 레거시 실행층은 바꾸지 않았습니다. 214에서는 원본 테스트를 함수 호출 단위로 다시 추적해(`tools/trace5`, 314개 모듈, 43만 줄) 재생 저장소를 만들었습니다(함수 5,255개, 파일 378개, 데이터 25,245개). 그 위에서 각 함수를 **그 함수에 인자를 만들어 준 생산자 호출까지 거슬러 올라가 입력으로 다시 계산**해 호출합니다.

입력 단위 비교(드럼+보호 입력, 213 → 214):

| 상태 | 213 | 214 |
|---|---|---|
""" + "\n".join("| %s | %s | %s |" % (k, f(B213.get(k, 0)), f((dp or {"status_counts": {}})["status_counts"].get(k, 0))) for k in ORDER if k in B213) + f"""

15개 입력 합집합(기술마다 가장 좋은 상태): """ + ", ".join("%s %s" % (k, f(uni.get(k, 0))) for k in ORDER if uni.get(k)) + f""".

이번에 고친 재생 하네스 문제(원본이 아니라 제 실행층의 결함):
- 같은 임시 폴더에 고정 파일을 배타적으로 다시 만들다 FileExistsError가 났습니다(약 70개 함수). 이제 샌드박스 안의 잔여 파일만 지우고 다시 호출합니다. 파일 이름 없이 경로만 담긴 예외(`FileExistsError(p)`)도 처리합니다.
- 복원한 실행 파일에 실행 권한이 없었습니다(ELF·`#!` 파일에 다시 부여).
- Qt 위젯을 만들기 전에 QApplication이 없어 작업자가 중단됐습니다(원본 Qt 시험처럼 먼저 생성).
- 메모리 상한에 걸린 뒤에도 같은 작업자를 계속 써서 이웃 함수까지 실패로 기록됐습니다. 이제 새 작업자로 이어서 돌립니다.
- 함수마다 만든 임시 폴더가 쌓여 디스크를 채웠습니다(입력 하나에 38 GB). 이제 평가가 끝날 때마다 지웁니다.
- 입력 사본을 링크로 넘겨 패키지 함수가 그 링크를 통해 입력 사본을 덮어썼습니다(4.3). 가장 큰 결함이었고, 고친 뒤 15개 입력을 전부 다시 실행했습니다.
- 표본율 인자(`samplerate=48000`)를 입력 길이로 바꿔 넣는 규칙 오류(시험 오디오가 정확히 1초일 때)를 고쳤습니다.

남은 UNSUPPORTED 주된 이유(합집합 기준, 개수 | 이유):

| 개수 | 이유 |
|---|---|
{top_u}

남은 FAILED 주된 이유(합집합 기준):

| 개수 | 이유 |
|---|---|
{top_f}

FAILED가 213보다 많은 까닭: 213은 테스트에서 본 인자 모양을 입력에 맞춰 넣기만 해서, 실제로 호출된 함수가 입력당 979개였습니다. 214는 생산자 사슬 전체를 입력으로 다시 계산해 실제 실행이 크게 늘었습니다. 그만큼 입력에서 예외를 내는 함수도 드러났습니다(예: 테스트 고정 길이를 전제한 배열 연산, 테스트가 직접 계산한 일관성 값). 모든 FAILED에는 예외 종류와 메시지가 붙어 있습니다.

C/C++/JS 함수의 입력별 상태: 이 입력에서 Python 호출자도, 패키지 문서에 적힌 명령줄 계약(4.6)도 그 소스를 빌드·실행하지 않은 함수는 UNSUPPORTED로 둡니다. 기계 수준에서 실행됐다는 증거(3.3, 2.3)는 기록에 `machine_evidence`로 붙였고, 성공으로 세지는 않았습니다. 빌드·실행은 됐지만 그 함수의 계수기가 0이거나 계수 파일이 없으면 UNVERIFIED입니다.
"""
if longp:
    legacy_section += f"""
긴 파일 모드(20분): 분석 세그먼트 처음·가운데·끝 3개에 레거시 실행층 전체를 돌렸습니다. 실제 실행 {f(longp['really_ran'])}개, 상태 {json.dumps(longp['status_counts'], ensure_ascii=False)}. `--legacy-segments all`로 모든 세그먼트를 돌릴 수도 있습니다(시간이 세그먼트 수에 비례).
"""

bad = [e for e in DEF if e.get("input.wav") and not (e["input.wav"].get("sr") in (None,))]
over = [e for e in bad if e["input.wav"].get("frames") in (48000, 264600) and e["input.wav"].get("subtype") == "DOUBLE"]
src_same = sum(1 for e in DEF if e.get("source_sha256_at_start") and e.get("source_sha256_at_start") == e.get("source_sha256_now"))
orig_same = sum(1 for e in DEF for k, v in e.items() if k.startswith("input_original") and v.get("sha256") == e.get("source_sha256_at_start"))
defect = f"""1차 배치(`batch214`, 14개 입력 완료) 결과를 점검하다가 제 실행층의 결함을 찾았습니다. **보고된 1차 수치(합집합 실제 실행 {f(OLD['union_really_ran'])}개 등)는 이 결함 때문에 믿을 수 없어 최종 결과로 쓰지 않았습니다.** 1차 결과는 결함의 증거로 그대로 보관합니다(`evidence/batch214_first_defect.json`).

| 확인한 사실 | 측정 |
|---|---|
| 레거시 함수에 주는 입력 WAV 사본(`legacy/input.wav`) | {len(over)}/{len(bad)}개 입력에서 입력이 아닌 파일로 바뀌어 있음: 48 kHz 2채널 DOUBLE 48,000프레임(1초), stereo_music은 264,600 Hz로 기록 |
| 사용자 입력 원본 파일(코퍼스) | 실행 전 원장의 SHA-256 = 지금 SHA-256: {src_same}/{len([e for e in DEF if e.get('source_sha256_at_start')])} (바뀌지 않음) |
| 원본 형식 사본(`input_original.*`) | 원본과 SHA-256 일치 {orig_same}개 (바뀌지 않음) |

원인:
1. 재생기가 시험이 쓰던 오디오 경로에 입력 사본을 **심볼릭 링크**로 두었고, 패키지 함수(`v6.wavwrite`, libsndfile)가 그 경로에 쓰면서 링크를 따라 입력 사본을 덮어썼습니다.
2. 이름으로 묶는 경로(by-name, 213 계약)가 입력 경로를 그대로 넘겼습니다.
3. 재생기 길이 규칙이 `samplerate=48000` 인자를 입력 길이로 바꿔 넣었습니다(그래서 264,600 Hz).

영향: 덮어쓴 뒤에 파일로 입력을 읽은 재생은 입력이 아닌 1초짜리 신호로 실행됐습니다. 그래서 1차의 "입력에서 실행" 수치를 쓰지 않았습니다.

수정(모두 시험으로 확인):
- 입력은 항상 **비공개 사본**으로 넘깁니다(링크 없음). 함수가 그 사본을 덮어쓰거나 지워도 다른 함수가 받는 입력은 바뀌지 않습니다.
- 작업자 쓰기 가드에 보호 목록을 두어 입력 파일(실제 경로 기준)에 쓰기·삭제·이동을 거부합니다. C 수준에서 쓰는 libsndfile(`soundfile.SoundFile`)도 막습니다. 보호된 파일을 가리키는 링크에 쓰면 링크만 바꿉니다(쓰기 시 복사).
- by-name·213 계약 경로도 사본을 받습니다. 표본율 이름의 인자는 길이 규칙에서 뺐습니다.
- 매 실행 끝에 입력 사본 3개(프레임, WAV, 원본 형식)의 SHA-256을 다시 재서 원장에 `input_integrity`로 남깁니다.
- 시험: `test_phase3_214.py`의 통합 시험은 함수가 받은 경로에 덮어쓰기·덧붙이기를 해도 입력 사본과 원본 사본의 해시가 그대로인지 봅니다. **고치기 전 코드에서는 이 시험이 실패**(원본 사본 해시 변경)하고, 고친 코드에서는 통과합니다.

결과: 고친 코드로 15개 입력을 전부 다시 실행했고, 실행 중 입력 사본 무결성은 **{integ_ok}/{NIN}**입니다(7절 표 마지막 열)."""

tier_rows = "\n".join("| %s | %s | %s |" % (desc, f(out_.get(k, 0)), f(ut.get(k, 0))) for k, desc in TIERS)
m5 = next(m for m in MET["metrics"] if m["no"] == 5)
adapted_total = m5["detail"]["with_declared_adaptation"]
# records (15 inputs) that a guard rejected for the sample rate / format, retried with the declared normalization, and
# that still did not run: where the retry stopped
import re as _re
_retry_n, _retry_k = 0, collections.Counter()
for _rf in glob.glob(os.path.join(os.path.dirname(union_p), "*", "*legacy_records.jsonl*.gz")):
    with gzip.open(_rf, "rt") as _fh:
        for _line in _fh:
            _r = json.loads(_line)
            _na = _r.get("normalization_attempt")
            if _na and _r.get("status") not in ("EXECUTED", "ANALYSIS_ONLY"):
                _retry_n += 1
                _t = _re.sub(r"\d+", "N", _re.sub(r"'[^']*'", "'X'", _na.get("reason") or ""))
                _m = _re.search(r"(?:raised|rejected this input \()(\w+(?:Error|Exception)?: [^;)]{0,90})", _t)
                _retry_k[(_m.group(1) if _m else _t[:90]).strip()] += 1
retry_line = ("- 가드가 표본율·채널·형식을 이유로 거부해 선언한 정규화(재표본화·채널 접기·길이)로 한 번 더 시도했지만 그래도 "
              "실행되지 않은 기록: 15개 입력 합계 %s건(기록마다 `normalization_attempt`). 다시 시도했을 때 멈춘 이유(많은 순): %s. "
              "정규화로 맞출 수 있는 것은 표본율·채널·길이뿐이라, 다른 이유(입력에서 만들 수 없는 인자, 서로 다른 음원·보정 구간 같은 "
              "패키지의 다른 조건)로 멈춘 것은 그대로 둡니다."
              % (f(_retry_n), "; ".join("`%s` %d" % (k, n) for k, n in _retry_k.most_common(6)))) if _retry_n else ""

phase3 = f"""요청에 따라 "적용 불가"를 그대로 두지 않고, 함수마다 **선언한 적응**으로 입력에 적용하도록 계획을 바꿨습니다. 정의역이 맞지 않는 경우까지 억지로 성공으로 표시하지 않도록, 적응마다 기록에 무엇을 바꿨는지 적고(`adaptation`) 따로 셉니다.

적용한 적응:

| 적응 | 언제 | 무엇을 |
|---|---|---|
| 채널 매핑 | 함수 가드가 모노/스테레오를 요구하거나 기록된 호출이 다른 채널 수였을 때 | 모노 → 스테레오는 dual mono(L=R, 독립 L/R 정보를 만들지 않음을 명시), 5.1·7.1.4 → 스테레오/모노는 ITU-R BS.775 표(엔진 `k_spatial`의 표와 같음, LFE 제외) |
| 재표본화 | 가드 메시지의 표본율(48 kHz 등), 모듈의 표본율 상수, 또는 기록된 호출의 오디오 형식 | polyphase 재표본화(scipy `resample_poly`) |
| 길이 | 가드가 밝힌 범위(예: 1..20 s), 또는 길이를 거부했지만 범위를 밝히지 않을 때 기록된 호출의 길이 | 입력 앞부분을 잘라 씀. 자르지 않은 시도가 실패한 뒤에만 |
| 시험 파일 형식 | 시험이 쓴 오디오 파일의 샘플 형식이 기록돼 있을 때 | 입력 사본을 그 형식(DOUBLE, PCM_16 등)으로 씀(같은 샘플) |
| 상대 파일 이름 | 시험이 직접 만든 `a1.wav` 같은 파일 이름을 넘긴 호출 | 그 이름에 입력 사본을 둠. 함수가 그 파일을 실제로 읽었을 때만 입력 의존으로 셈 |
| 인자 안의 상대 파일 이름 | 시험이 폴더 인자에 직접 써 둔 파일을 사전·목록 인자 안에서 이름으로 가리킨 호출(`{{'path': 'mono.wav', 'sha256': …}}`, 트랙·예시 목록). 기록에는 폴더 이름만 있고 내용은 없음 | 다른 인자를 계산하기 전에 그 폴더의 그 이름 자리에 입력 사본을 둠(이미 있는 파일은 그대로). 그 파일을 읽거나 해시하는 생산자는 사본을 보고, 호출자의 고정값도 사본의 해시가 됨. 이름이 여럿이면 모두 같은 입력이므로, 서로 다른 녹음을 요구하는 함수는 스스로 거부함. 출력 키(`out`·`export`·`render`·`report` 등) 아래의 이름은 함수가 만들 파일이므로 쓰지 않음 |
| JSON 파일 안의 상대 이름 | 요청·목록 JSON 파일이 자기 폴더 기준의 이름으로 오디오를 가리키는 호출(예: `daw212 --prepare inputs.json`, 패키지의 `strict_path`가 그 폴더 기준으로 찾음) | JSON을 복원한 폴더의 그 이름 자리에 입력 사본을 둠(이미 있는 파일은 그대로, 출력 키 아래 이름은 제외). JSON 안의 해시 고정값도 사본의 해시로 바꿈 |
| 패키지 WAV 리더의 형식 거부 | 패키지의 WAV 리더가 입력 사본을 이유 없이 `unsupported format`으로 거부할 때(lab190 `read_wav`는 48 kHz·1–2채널만, backlog109는 `48k mono/stereo and frame budget`) | 거부한 함수의 모듈이 선언한 표본율 상수(없으면 그 모듈이 가져온 패키지 모듈들이 모두 같은 값으로 선언한 상수)로 polyphase 재표본화한 사본으로 한 번 더 시도. 3채널 이상은 BS.775로 스테레오로 접음. 다시 거부되면 처음 상태 그대로 둠. 가드 문구의 `48k`도 48 kHz로 읽음(`8k frames`처럼 개수인 경우는 제외) |
| 해시 고정값 | 호출자가 넘긴 파일의 SHA-256(인자, `{{'path', 'sha256'}}` 참조, 고정 JSON 안의 값) | 그 파일을 입력 사본으로 바꿨으므로 호출자의 고정값을 사본의 해시로 바꿈(사슬로 이어진 값까지) |
| 입력 성질 리터럴 | 채널 수·프레임 수·길이(초) 인자 | 입력의 값으로 바꿈 |
| 입력과 무관한 함수 | 어떤 기록된 호출도 오디오·파일·표본율을 받지 않는 함수 | 시험의 상수 인자로 **이 입력의 실행 안에서** 호출. 입력과 무관한 실행으로 따로 세고, 입력에서 실행한 것으로 세지 않음 |

결과(합집합, 기술마다 가장 좋은 상태의 입력 의존 정도):

| 입력 의존 정도 | 1차 배치 | 214 최종 |
|---|---|---|
{tier_rows}

- NOT_APPLICABLE: 1차 합집합 {f(na_old)}개({pc(na_old, N)}) → **{f(na_new)}개({pc(na_new, N)})**. 입력별 {f(na_a)}~{f(na_b)}개.
- 선언한 적응을 쓴 실행: 15개 입력 합계 {f(adapted_total)}건(기록마다 `adaptation`).

남은 NOT_APPLICABLE 주된 이유(합집합 기준):

| 개수 | 이유 |
|---|---|
{top_na}

{retry_line}

남은 것을 억지로 적용하지 않은 까닭:
- **REAPER 세션 스크립트(Lua 66개)**: 패키지의 REAPER 경로가 합성 세션만 받도록 되어 있습니다(동의 조건 `SYNTHETIC_OFFLINE_ONLY`, `daw191.build`는 서명된 재생 가져오기만 허용). 입력 오디오로 돌리려면 원본 스크립트나 동의 조건을 바꿔야 하는데, 원본은 고치지 않는다는 조건 때문에 하지 않았습니다. 이 66개는 REAPER 7.86 안에서 실행됐고(2.2) 근거가 기록에 붙어 있습니다.
- **정의역 밖**: 함수 자신의 가드가 입력을 거부한 경우입니다. 예를 들어 최소 길이보다 짧은 입력(3초 입력에 "4–31초"): 무음으로 늘리거나 반복하면 없는 소리를 만드는 것이라 하지 않았습니다. 서로 다른 녹음 여러 개가 필요한 함수(서로 다른 참조, 겹치지 않는 스템): 입력이 하나뿐이라 같은 입력을 여러 번 넣으면 함수가 거부합니다.
- **입력을 받지 않고 상수로도 실행되지 않은 함수**: 상수 실행이 이 환경에서 예외를 내 이유와 함께 NOT_APPLICABLE로 남았습니다."""

remaining = f"""- 실제 휴대폰(물리 기기) 실행: 기기가 없습니다. ART 위 ARM ABI 실행 없음(에뮬레이터는 x86_64 이미지).
- REAPER: hosts193·native192 렌더 44프레임 부족(`baseline geometry`), daw212 `DIRTY_TAB`, host190 `tempo readback`. 모두 패키지 스크립트 자체 검사가 REAPER 7.86 세션을 거부한 것이고, 원본을 고치지 않는다는 조건 때문에 그대로 FAILED로 둡니다. host190 `render` 1개는 그 앞에서 멈춰 도달하지 못했습니다(BLOCKED).
- REAPER Lua 66개의 입력별 적용: 패키지가 합성 세션만 허용(4.4). 원본 수정 없이는 불가.
- `qa/ui192.py`: 원본 그대로는 원본 페이지 CSP 때문에 FAIL입니다(`bypass_csp`로 PASS).
- `test_audit122`: 원본 데이터 버전 불일치로 FAIL(원본 보존).
- 7박자 실제 데이터 없음(UNVERIFIED). 인터넷에 공개된 별도 서버 배치는 하지 않았습니다(주소·인증서·승인 필요).
- C/C++ 함수 중 기록 없는 것: width210.cpp 35, focus212.cpp 32(VST3 번들은 만들지만 계수 파일이 안 써짐), platform194 echo/rack 38, au191.cpp 5(macOS 전용) 등.
- JS 페이지 함수(studio209·studio210·auditory212·panel204): 그 페이지를 만드는 패키지 Python 함수가 입력에서 패키지 자체 가드에 막혀 페이지가 만들어지지 않습니다(4.6 표). 페이지를 대신 만들지 않았습니다.
- 추적 저장 예산을 넘어 해시만 기록된 인자: 그 호출은 다시 추적하지 않으면 재생할 수 없습니다(예산을 키운 재추적은 하지 않음).
- 기존 기술의 입력별 UNSUPPORTED {f(ua)}~{f(ub)}개, FAILED {fa}~{fb}개, UNVERIFIED {(f(va) + '개(모든 입력 같음)') if va == vb else (f(va) + '~' + f(vb) + '개')}, NOT_APPLICABLE {f(na_a)}~{f(na_b)}개: 이유는 4.2·4.4와 입력별 원장에 함수마다 기록했습니다.
- GitHub push: 처음에는 이 세션에 GitHub 권한이 없어 403이었지만, 권한이 연결된 뒤 `claude/brave-johnson-f1cbam` 브랜치로 push했습니다(PR은 만들지 않음)."""

commands = """```bash
# 엔진 실행(레거시 실행층 포함, 결과는 OUT/run_<id>)
python3 precision214.py --input 노래.wav --goal target_lufs=-14 --out ./runs
# 긴 파일: 임계값(초), 중간 재개, 레거시 세그먼트(sample = 처음·가운데·끝, all = 전부)
python3 precision214.py --input 긴파일.wav --goal target_lufs=-16 --out ./runs --long-threshold 600 --resume --legacy-segments sample
# 재생 저장소 다시 만들기(원본 테스트 호출 추적 → 저장소)
python3 qa/universal214/tools/trace5/run_traced.py 원본사본 추적출력
python3 qa/universal214/tools/trace5/build_store5.py 추적출력 저장소
export PM214_LEGACY_V5=저장소
# 15개 입력 배치, 요약, 분리 지표
python3 qa/universal214/tools/run_batch214.py 코퍼스 출력 qa/universal214/evidence/static_audit [입력이름...]
python3 qa/universal214/tools/summarize_batch214.py 출력 qa/universal214/evidence/batch214/batch214
python3 qa/universal214/tools/metrics214.py 출력 qa/universal214/evidence package_integrity_214.json qa/universal214/evidence/metrics214 [pytest요약.json]
# REAPER(Xvfb, xdotool)
PM214_REAPER_ROOT=/경로/REAPER python3 -m pytest -q qa/universal214/test_reaper214.py
xvfb-run -a python3 qa/universal214/tools/reaper214/run_reaper_hosts.py 원본사본 /경로/REAPER 결과.json offline196 project194 host204 daw191 host190 daw212
# 안드로이드(에뮬레이터 부팅 상태): python3 -m pytest -q qa/universal214/test_android214_emulator.py
# 브라우저 UI: python3 -I qa/universal214/tools/ui214/run_ui192.py 원본사본 결과.json [--bypass-csp]
# 전체 테스트
python3 -m pytest -q qa/universal214
```"""

mrows = open(metrics_p + ".md").read().strip()
d5 = m5["detail"]
d6 = next(m for m in MET["metrics"] if m["no"] == 6)["detail"]
d9 = next(m for m in MET["metrics"] if m["no"] == 9)["detail"]
d3 = next(m for m in MET["metrics"] if m["no"] == 3)["detail"]
d7 = next(m for m in MET["metrics"] if m["no"] == 7)["detail"]
by_t = d5["by_tier"]
metrics = mrows + f"""

지표별 세부(모두 `evidence/metrics214.json`):
- 3. 실행 경로 연결률: 입력에서 실행 {f(d3['ran_on_some_input'])}개 + 기계 수준에서만 실행 {f(d3['machine_level_only'])}개. 이 지표는 "호출 경로가 실제로 동작함"을 뜻하며, 입력과 무관한 실행도 포함합니다(5번에서 나눠 셈).
- 5. 적용 가능 기술 실행률(15개 입력 합계) 입력 의존 정도별: """ + ", ".join("%s %s" % (desc.split(":")[0], f(by_t.get(k, 0))) for k, desc in TIERS) + f""". 입력과 무관한 실행을 빼면 {f(d5['input_derived'])} / {f(m5['denominator'])} = {pc(d5['input_derived'], m5['denominator'])}. 선언한 적응을 쓴 실행 {f(d5['with_declared_adaptation'])}건.
- 6. 정상 결과 검증률: 레거시 실행 결과 중 NaN/inf 없음 {f(d6['legacy_ran_finite'][0])}/{f(d6['legacy_ran_finite'][1])}, 엔진 처리 단계 감사 검사 {f(d6['engine_checks'][0])}/{f(d6['engine_checks'][1])}""" + (f", 자동 시험 통과 {f(d6['tests']['passed'])}/{f(d6['tests']['passed'] + d6['tests']['failed'] + d6['tests'].get('errors', 0))}" if d6.get("tests") else "") + f""". 레거시 함수 결과가 "기대한 값"과 맞는지는 그 함수에 판정 기준(시험)이 있을 때만 알 수 있어, 여기서는 유한성만 셉니다.
- 7. 플랫폼 실행률: 리눅스 x86-64에서 호출된 기술 {f(d7['linux_x86_64_technologies_called'][0])}/{f(d7['linux_x86_64_technologies_called'][1])}, REAPER 7.86 Lua {d7['reaper_786_lua_functions'][0]}/{d7['reaper_786_lua_functions'][1]}, 실제 휴대폰 0/5(UNVERIFIED).
- 8. 실제 음원 일반화 성능: 측정값은 3.1 표 그대로입니다(서로 다른 지표를 한 점수로 합치지 않음).
- 9. 원본 보존 충족률: 원본 패키지 파일 {d9['package_files'][0]}/{d9['package_files'][1]}, 입력 원본 파일 {d9['input_sources_unchanged'][0]}/{d9['input_sources_unchanged'][1]}, 레거시 실행 중 입력 사본 {d9['legacy_input_copies_unchanged'][0]}/{d9['legacy_input_copies_unchanged'][1]}, 엔진 원장 originals_unchanged {d9['engine_originals_unchanged'][0]}/{d9['engine_originals_unchanged'][1]}. (1차 배치의 입력 사본 덮어쓰기는 4.3)
- NOT_APPLICABLE·BLOCKED·UNSUPPORTED·UNVERIFIED는 어느 지표에서도 성공으로 세지 않았습니다."""

# --- 4.5 page-driver defect, 4.6 JS/CJS functions per file (final batch records) ---
JS_BEST = {}
for rf in glob.glob(os.path.join(os.path.dirname(union_p), "*", "*legacy_records.jsonl*.gz")):
    with gzip.open(rf, "rt") as fh:
        for line in fh:
            r = json.loads(line)
            fn = r.get("file") or ""
            JS_BEST.setdefault(r["technology_id"], []).append(r)
RANK = {"EXECUTED": 0, "ANALYSIS_ONLY": 1}


def best_of(tid):
    rs = JS_BEST.get(tid, [])
    return min(rs, key=lambda r: RANK.get(r["status"], 5)) if rs else None


js_files = collections.OrderedDict()
for tid, rs in sorted(JS_BEST.items()):
    fn = rs[0].get("file") or ""
    if fn.endswith((".js", ".cjs")):
        b = best_of(tid)
        js_files.setdefault(fn, collections.Counter())[(b["status"], b.get("how"))] += 1
BUILDERS = {"qa/expansion/studio209.js": [("qa/expansion/studio209.py", "page"), ("qa/expansion/studio209.py", "_build"),
                                          ("qa/revision/studio210.py", "render")],
            "qa/revision/studio210.js": [("qa/revision/studio210.py", "render"), ("qa/revision/studio210.py", "page"),
                                         ("qa/revision/studio210.py", "build")],
            "qa/finish212/auditory212.js": [("qa/finish212/auditory212.py", "render"), ("qa/finish212/auditory212.py", "page"),
                                            ("qa/finish212/auditory212.py", "analyze")],
            "skills/precision-production/scripts/panel204.js": [("skills/precision-production/scripts/panel204.py", "panel")],
            "qa/finish212/focus_web212.js": [("qa/finish212/web212.py", "render")],
            "qa/research/listen211.js": [("qa/research/listen211.py", "render")],
            "qa/finish212/dry213.cjs": [], "qa/finish212/test_dry213.cjs": []}
by_fn = {}
for tid, rs in JS_BEST.items():
    by_fn[(rs[0].get("file"), rs[0].get("function"))] = tid


def builder_note(jf):
    out = []
    for bf, bfn in BUILDERS.get(jf, []):
        tid = by_fn.get((bf, bfn))
        b = best_of(tid) if tid else None
        if b:
            why = b.get("reason") or ""
            import re as _re
            m = _re.search(r"raised (\w+: [^;|]{0,80})", why) or _re.search(r"failed on this input \(([^)]{0,80})\)", why) or \
                _re.search(r"(argument '[^']*' [^;|]{0,70})", why)
            why = m.group(1) if m else why[:80]
            out.append("`%s.%s` %s%s" % (os.path.basename(bf)[:-3], bfn, b["status"],
                                         "" if b["status"] in RANK else ": " + why.replace("|", "/").strip()))
    return "; ".join(out) or "-"


HOWK = {"native_v8": "입력 처리 중 V8 계수", "native_v8_page": "입력 성질로 만든 페이지", "native_v8_constant_page": "상수로 만든 페이지(입력 무관)",
        "native_v8_constant_test": "패키지 자체 node 시험(입력 무관)"}
js_rows = []
for jf, c in js_files.items():
    ran = sum(v for (st, h), v in c.items() if st in RANK)
    hows = ", ".join("%s %d" % (HOWK.get(h, h), v) for (st, h), v in sorted(c.items()) if st in RANK) or "-"
    rest = ", ".join("%s %d" % (st, v) for (st, h), v in sorted(c.items()) if st not in RANK) or "-"
    js_rows.append("| `%s` | %d | %d (%s) | %s | %s |" % (jf, sum(c.values()), ran, hows, rest, builder_note(jf)))
js_table = "\n".join(js_rows)


def pages_of(per_list):
    return {p["input"]: p for p in per_list}


nowp = pages_of(R["per_input"])
supp = pages_of(SUP["per_input"]) if SUP else {}
pd_rows = []
for name in sorted(supp):
    a, b = supp[name], nowp.get(name, {})
    ja = sum(a.get("js_ran_by_how", {}).values())
    jb = sum(b.get("js_ran_by_how", {}).values())
    pa, pb = a.get("pages") or {}, b.get("pages") or {}
    pd_rows.append("| %s | %d / %d | %d | %d / %d | %d | %s → %s |" % (
        NAMES.get(name, name), pa.get("driven", 0), pa.get("runs", 0), ja, pb.get("driven", 0), pb.get("runs", 0), jb,
        f(a.get("really_ran", 0)), f(b.get("really_ran", 0))))
pd_table = "\n".join(pd_rows) or "| - | - | - | - | - | - |"
launch_err = sum(len((p.get("pages") or {}).get("launch_errors", [])) for p in R["per_input"])
pages_ok = sum(1 for p in R["per_input"] if (p.get("pages") or {}).get("runs"))
pagedefect = f"""2차 배치를 돌리는 동안 끝난 입력(mono_pitch)의 남은 UNSUPPORTED를 나누다가, JS/CJS 함수 174개가 **전부** UNSUPPORTED인 것을 보고 찾은 결함입니다. 실행 폴더의 `legacy/natcov`에 페이지 실행 결과(`js_*`, `pages_run.json`)가 하나도 없었습니다.

- 원인: Chromium은 TMPDIR 아래에 Unix 소켓(`.org.chromium.Chromium.XXXXXX/SingletonSocket`)을 만드는데, 소켓 경로는 최대 107바이트입니다. 배치의 TMPDIR(`RUN/legacy/tmp`, 75바이트)에 46바이트가 붙어 한도를 넘었고, Chromium이 시작하자마자 SIGABRT로 끝났습니다. 브리지가 페이지 드라이버의 출력을 버리고 있어서 배치 요약에 드러나지 않았습니다. 개발 실행은 짧은 경로에서 돌아서 정상이었습니다.
- 재현: 같은 페이지로 경로 길이만 바꿨습니다. 57바이트 경로는 정상, 85바이트 경로는 SIGABRT였습니다.
- 수정: TMPDIR가 길면 드라이버가 브라우저에 짧은 전용 임시 폴더를 주고, 끝나면 지웁니다. 브라우저가 시작하지 못하면 `pages_run.json`에 `launch_error`로 남기고 종료 코드 1을 돌려줍니다. 브리지는 페이지 실행 결과를 원장(`legacy.pages_run`)에 기록합니다. 시험 `test_page_driver_survives_a_long_tmpdir`과 `test_page_driver_writes_down_a_browser_that_cannot_start`가 추가되었고, 고치기 전 드라이버에서는 첫 시험이 실패합니다(SIGABRT).
- 재실행: 2차 배치(`batch214b`)는 4개 입력을 마친 뒤 멈췄습니다. 이 결함 수정, 4.6의 명령줄 계약, 4.4의 "인자 안의 상대 파일 이름"·"JSON 파일 안의 상대 이름"·"패키지 WAV 리더의 형식 거부" 적응을 모두 넣은 하나의 엔진으로 15개 입력 전체를 3차 배치(`batch214c`)로 다시 돌렸습니다. 최종 수치는 모두 3차 배치에서 나왔습니다. 2차 배치의 4개 입력 결과는 증거로 `evidence/batch214_superseded/`에 그대로 보관합니다.

| 입력 | 2차: 실행한 페이지 / 드라이버 실행 | 2차: JS 실행 | 3차: 실행한 페이지 / 드라이버 실행 | 3차: JS 실행 | 기존 기술 실제 실행(2차 → 3차) |
|---|---|---|---|---|---|
{pd_table}

최종 15개 입력에서 페이지 드라이버가 돈 입력은 {pages_ok}/{len(R['per_input'])}개이고, 브라우저 시작 실패(`launch_error`)는 {launch_err}건입니다."""

cli_stat = collections.Counter()
for p in R["per_input"]:
    for k, v in (p.get("js_ran_by_how") or {}).items():
        cli_stat[k] += v
clicontract = f"""`qa/finish212/dry213.cjs`는 패키지의 어떤 Python 함수도 실행하지 않아서 입력마다 UNSUPPORTED였습니다. 그런데 패키지 문서(`qa/finish212/arrange212_KO.md`, `skills/precision-production/SKILL.md`)에 그 명령줄이 적혀 있습니다: `node qa/finish212/dry213.cjs X.wav response1.wav '[0,73846,147692]'`. 이 **문서화된 명령줄을 호출 계약으로 삼아** 입력마다 입력 사본에 실행하고, V8 정밀 커버리지로 함수별 호출 수를 셉니다. 패키지 자체 node 시험(`test_dry213.cjs`, 상수만 씀)도 한 번 돌려 **입력과 무관한 실행으로 따로** 셉니다.

스크립트가 읽는 형식에 맞추려고 바꾼 것(기록의 `adaptation`에 모두 적음): 48 kHz polyphase 재표본화, 2채널을 넘으면 BS.775 접기, 200초를 넘으면 앞 200초(스크립트 자체 크기 한도), 24비트 WAVE_FORMAT_PCM 사본(엔진의 24비트 쓰기는 EXTENSIBLE이라 스크립트가 거부함), 약 2초 마디 짝수 개. 응답 파일은 입력 자체입니다. 후보 편집이 없으므로 `response_texture_change`는 구조상 0이고, 질문 마디와 응답 마디 사이의 질감(`texture`)은 입력에서 잰 값입니다. 2초보다 짧은 입력은 늘리지 않고 거부로 기록합니다.

JS/CJS 함수(파일별, 15개 입력 중 가장 좋은 상태 기준):

| 파일 | 함수 | 실행(방식) | 나머지 | 페이지를 만드는 Python 함수의 결과 |
|---|---|---|---|---|
{js_table}

JS 페이지 함수는 그 페이지를 만드는 패키지 Python 함수가 입력에서 페이지를 만들었을 때만 실행합니다. 페이지를 대신 만들어 넣으면 패키지 경로가 아니므로 하지 않았습니다. 그 Python 함수가 패키지 자체 가드에 막힌 경우는 위 표 마지막 열에 그 이유를 적었습니다."""

# the emulator tests in the final full run: from the pytest summary that metric 6 carries (with -rs every SKIP is
# listed with its file and every FAILED/ERROR with its test id; a test of that file in neither list passed)
tj = next(m for m in MET["metrics"] if m["no"] == 6)["detail"].get("tests") or {}
emu_sk = sum(x["n"] for x in tj.get("skips", []) if "test_android214_emulator" in x["file"])
emu_fl = [x for x in tj.get("failures", []) if "test_android214_emulator" in x]
stop_note = "/home/user/work/emulator_stop_note.txt"
stopped = open(stop_note).read().strip() if os.path.exists(stop_note) else ""
if emu_fl:
    android_final = "최종 전체 테스트에서 이 파일의 시험이 실패했습니다: " + ", ".join("`%s`" % x for x in emu_fl)
elif emu_sk:
    android_final = "최종 전체 테스트에서는 이 파일 %d개가 SKIP입니다(PASS로 세지 않음)" % emu_sk
else:
    android_final = ("최종 전체 테스트(최종 코드)에서도 에뮬레이터를 켠 상태로 이 파일 3개가 모두 통과했습니다(SKIP·실패 없음)"
                     + ("; 그 시험이 끝난 뒤 에뮬레이터를 껐습니다" if "emulator stopped" in stopped else ""))
s = open(U + "/REPORT_214_KO.md").read()
for k, v in {"SUMMARY_TABLE": summary, "HEADLINE": headline, "LEGACY_TESTS": legacy_tests, "TIMEOUTS": timeouts,
             "LEGACY_SECTION": legacy_section, "DEFECT": defect, "PHASE3": phase3, "PAGEDEFECT": pagedefect,
             "CLICONTRACT": clicontract,
             "TESTS": open(tests_p).read().strip(), "BATCH": batch, "REMAINING": remaining, "COMMANDS": commands,
             "INTEGRITY": open(integ_p).read().strip(), "METRICS": metrics, "ANDROID_FINAL": android_final}.items():
    s = s.replace("{{%s}}" % k, v)
assert "{{" not in s, s[s.index("{{"):s.index("{{") + 40]
open(U + "/REPORT_214_KO.md", "w").write(s)
print("filled", len(s))
