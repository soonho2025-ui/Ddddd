"""commit message from the measured files (no hand-copied numbers). usage: make_commit_msg.py PYTEST_JSON OUT"""
import json
import sys

U = "/home/user/work/r5/Precision_Music_214_engine/qa/universal214"
tj, out = sys.argv[1:3]
T = json.load(open(tj))
M = {m["no"]: m for m in json.load(open(U + "/evidence/metrics214.json"))["metrics"]}
B = json.load(open(U + "/evidence/batch214/batch214_union.json"))


def f(n):
    return format(n, ",")


def met(no):
    m = M[no]
    return "%s/%s" % (f(m["numerator"]), f(m["denominator"]))


un = B["union_best_status_counts"]
ran = (un.get("EXECUTED", 0) + un.get("ANALYSIS_ONLY", 0)) if isinstance(un, dict) else None
lines = [
    "Precision Music 214: final 15-input run, declared adaptations, report and metrics",
    "",
    "- One engine for all 15 inputs (batch214c): every one of the 6,322 legacy technologies gets one of the nine",
    "  statuses with a reason on every input%s." % (
        "; union of inputs: %s ran (EXECUTED %s, ANALYSIS_ONLY %s), NOT_APPLICABLE %s" % (
            f(ran), f(un.get("EXECUTED", 0)), f(un.get("ANALYSIS_ONLY", 0)), f(un.get("NOT_APPLICABLE", 0)))
        if ran is not None else ""),
    "- Declared adaptations for NOT_APPLICABLE (relative names inside arguments and restored JSON files, output",
    "  names excluded; package WAV-reader format rejections retried at the module's declared rate), recorded per",
    "  record (adaptation, normalization_attempt) and counted separately.",
    "- Long inputs keep each segment's input-copy integrity (legacy_summary.json); summarizer and metrics read it.",
    "- Legacy and long-mode segment workers end when the run that started them is killed.",
    "- Emulator APK test waits for the storage/package services before installing.",
    "- Final full test run: %d passed, %d failed, %d errors, %d skipped (emulator tests included)." % (
        T["passed"], T["failed"], T.get("errors", 0), T["skipped"]),
    "- Separated metrics (spec 10.2): " + "; ".join("%d %s" % (no, met(no)) for no in sorted(M)) + ".",
    "- Report: Precision_Music_214_engine/qa/universal214/REPORT_214_KO.md",
    "",
    "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
    "Claude-Session: https://claude.ai/code/session_015wtihBjUmpZa9JBhLBqpdd",
]
open(out, "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
