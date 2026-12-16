"""metrics214: the 10 separated metrics never count NOT_APPLICABLE / BLOCKED / UNSUPPORTED / UNVERIFIED as success.

Run:  python3 -m pytest -q qa/universal214/test_metrics214.py
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "tools", "metrics214.py")
EV = os.path.join(HERE, "evidence")


def _batch(tmp_path, statuses):
    """A batch of two inputs whose legacy records carry the given statuses (technology -> (status_a, status_b))."""
    b = tmp_path / "batch"
    for k, name in enumerate(("in_a", "in_b")):
        d = b / name / "run_x"
        (d / "legacy").mkdir(parents=True)
        src = tmp_path / (name + ".wav")
        src.write_bytes(b"RIFF" + name.encode())
        import hashlib
        led = {"inputs": [{"path": str(src), "sha256": hashlib.sha256(src.read_bytes()).hexdigest()}],
               "audit": {"checks": {"c1": True, "c2": True}}, "originals_unchanged": True,
               "legacy": {"input_integrity": {"input.wav": {"sha256": "0" * 64, "unchanged": True}}}}
        (d / "ledger.json").write_text(json.dumps(led))
        with open(d / "legacy" / "legacy_records.jsonl", "w") as fh:
            for tid, sts in statuses.items():
                r = {"technology_id": tid, "file": "x.py", "function": tid, "status": sts[k], "reason": "r",
                     "how": "direct", "input_level": "strong"}
                fh.write(json.dumps(r) + "\n")
    integ = tmp_path / "integ.json"
    integ.write_text(json.dumps({"originals": {"restored_zip": {"matches_given": True},
                                               "extracted_files": {"ok": 1560, "changed": 0, "missing": 0, "total": 1560}}}))
    return b, integ


def _run(tmp_path, statuses):
    b, integ = _batch(tmp_path, statuses)
    out = tmp_path / "m"
    subprocess.run([sys.executable, "-B", TOOL, str(b), EV, str(integ), str(out)], check=True, capture_output=True)
    return {m["no"]: m for m in json.load(open(str(out) + ".json"))["metrics"]}


def test_not_success_statuses_are_never_counted(tmp_path):
    st = {"LT00001": ("EXECUTED", "ANALYSIS_ONLY"), "LT00002": ("NOT_APPLICABLE", "NOT_APPLICABLE"),
          "LT00003": ("BLOCKED", "EXECUTED"), "LT00004": ("UNSUPPORTED", "UNVERIFIED"), "LT00005": ("FAILED", "EXECUTED")}
    M = _run(tmp_path, st)
    # 5: ran / (records - NOT_APPLICABLE) per input: a = 1 of 4 applicable, b = 3 of 4
    assert (M[5]["numerator"], M[5]["denominator"]) == (4, 8)
    # 10: only LT00001 ran with no FAILED/UNSUPPORTED/BLOCKED/UNVERIFIED anywhere (LT00002 never ran)
    assert M[10]["numerator"] == 1
    # 4: every record has a status and a reason
    assert M[4]["numerator"] == 10 and M[4]["denominator"] == 6322 * 2
    # 9: package files + both inputs' sources, copies and originals
    assert (M[9]["numerator"], M[9]["denominator"]) == (1560 + 6, 1560 + 6)


def test_unexplained_records_are_not_counted_as_assessed(tmp_path):
    b, integ = _batch(tmp_path, {"LT00001": ("EXECUTED", "EXECUTED")})
    rf = b / "in_a" / "run_x" / "legacy" / "legacy_records.jsonl"
    rf.write_text(json.dumps({"technology_id": "LT00001", "file": "x.py", "status": "NOT_APPLICABLE", "reason": ""}) + "\n")
    out = tmp_path / "m"
    subprocess.run([sys.executable, "-B", TOOL, str(b), EV, str(integ), str(out)], check=True, capture_output=True)
    M = {m["no"]: m for m in json.load(open(str(out) + ".json"))["metrics"]}
    assert M[4]["numerator"] == 1        # the record without a reason is not an applicability decision


def test_long_input_copies_are_counted_from_each_segments_summary(tmp_path):
    """A long input's ledger has no single input_integrity: metric 9 reads each segment's legacy_summary.json, and a
    segment whose input copy changed (or a long input with no segment summary at all) is not counted as preserved."""
    b, integ = _batch(tmp_path, {"LT00001": ("EXECUTED", "EXECUTED")})
    d = b / "in_b" / "run_x"
    led = json.loads((d / "ledger.json").read_text())
    led["long"] = True
    del led["legacy"]["input_integrity"]
    (d / "ledger.json").write_text(json.dumps(led))

    def metric9():
        out = tmp_path / "m"
        subprocess.run([sys.executable, "-B", TOOL, str(b), EV, str(integ), str(out)], check=True, capture_output=True)
        m = {x["no"]: x for x in json.load(open(str(out) + ".json"))["metrics"]}[9]
        return m["numerator"], m["denominator"]

    assert metric9() == (1560 + 5, 1560 + 6)          # no segment summary: the long input's copies are not counted
    for k in (0, 20, 39):
        s = d / "legacy" / ("seg_%05d" % k)
        s.mkdir(parents=True)
        (s / "legacy_summary.json").write_text(json.dumps({"input_integrity": {"input.wav": {"unchanged": True}}}))
    assert metric9() == (1560 + 6, 1560 + 6)
    (d / "legacy" / "seg_00020" / "legacy_summary.json").write_text(
        json.dumps({"input_integrity": {"input.wav": {"unchanged": False}}}))
    assert metric9() == (1560 + 5, 1560 + 6)
