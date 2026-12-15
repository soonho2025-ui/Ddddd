"""Precision Music 213 - universal analysis/processing engine (command line).

Examples (run from the package root):
  python3 -I -B precision214.py --demo --out ../run213
  python3 -I -B precision214.py --input song.wav --goal target_lufs=-14 --protect 30-45 --out ../run213
  python3 -I -B precision214.py --input a.wav b.wav c.wav --out ../stems213            (multistem)
  python3 -I -B precision214.py --approve C_chain_canonical --input song.wav --goal target_lufs=-14 --out ../run213b
  python3 -I -B precision214.py --build-native
  python3 -I -B precision214.py --registry-export ../registry213.json
  python3 -I -B precision214.py --serve-bridge 8213          (desktop bridge on 127.0.0.1)
  python3 -I -B precision214.py --serve-server 8443 --tls-cert c.pem --tls-key k.pem
                                                              (SERVER_BRIDGE job API over HTTPS; loopback unless
                                                               --bind HOST --approved-exposure "who approved")

Exit codes: 0 done (approved file written or nothing to approve), 3 recommendation waits for approval
(normal: the original is never replaced automatically), 2 usage error, 4 input unsupported, 1 internal error.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "qa"))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")


def parse_goal(items):
    """--goal accepts JSON ('{"target_lufs": -14}') or key=value pairs; values are parsed as JSON when possible."""
    goal = {}
    for it in items or []:
        it = it.strip()
        if it.startswith("{"):
            goal.update(json.loads(it))
            continue
        if "=" not in it:
            raise ValueError("goal item must be key=value or JSON: %r" % it)
        k, v = it.split("=", 1)
        try:
            goal[k.strip()] = json.loads(v)
        except json.JSONDecodeError:
            goal[k.strip()] = v
    return goal


def parse_protect(items):
    out = []
    for it in items or []:
        a, b = it.split("-", 1)
        a, b = float(a), float(b)
        if not b > a >= 0:
            raise ValueError("protected region must be start-end seconds with end > start >= 0: %r" % it)
        out.append((a, b))
    return out


def build_native():
    src = ROOT / "native213" / "pm_kernel.c"
    out_dir = ROOT / "native213" / "build"
    out_dir.mkdir(exist_ok=True)
    lib = out_dir / ("libpmkernel.dylib" if sys.platform == "darwin" else "libpmkernel.so")
    cc = os.environ.get("CC", "cc")
    cmd = [cc, "-std=c99", "-O2", "-Wall", "-Wextra", "-pedantic", "-fPIC", "-shared", str(src), "-o", str(lib), "-lm"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print(" ".join(cmd))
    if r.returncode != 0:
        print(r.stderr)
        return 1
    from universal214 import native
    st = native.state()
    print(json.dumps(st, indent=1, default=str))
    return 0 if st.get("loaded") and (st.get("selfcheck") or {}).get("pass") else 1


def registry_export(path):
    from universal214 import registry as R, auditor as AU
    audit = os.environ.get("PM214_AUDIT_DIR")
    junit = AU.unit_test_results(audit) if audit else None
    data = {"u213": [R.entry_dict(t, junit) for t in R.T], "fields": list(R.FIELDS),
            "integrity_problems": R.integrity(), "count": len(R.T)}
    if audit:
        rows, facts = R.load_legacy(audit)
        data["legacy_count"] = len(rows)
        data["legacy_source"] = os.path.join(audit, "legacy_technology_ledger.json")
    if os.path.exists(path):
        raise FileExistsError(path)
    with open(path, "x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, default=str)
    print("wrote", path, "U213 entries:", len(R.T))
    return 0


def demo_inputs(tmp):
    from universal214 import synth213 as S, io213
    x, t = S.music(44100, 120.0, 4, True)
    p = os.path.join(tmp, "demo_music.wav")
    io213.write_wav(p, x, 44100, 24)
    return [p], {"target_lufs": -14.0}, [(2.0, 3.0)]


def summary(L):
    sel = L.get("selection") or {}
    lines = ["run: %s" % L.get("out_dir"), "audio type: %s" % (L.get("context") or {}).get("audio_type"),
             "status counts: %s" % json.dumps((L.get("audit") or {}).get("status_counts"))]
    for c in L.get("candidates", []):
        m = c.get("metrics", {})
        lines.append("  %-28s %s  LUFS %s  TP %s dBTP  goal error %s%s" % (
            c["id"], c.get("status"), _r(m.get("lufs")), _r(m.get("true_peak_dbtp")), _r(m.get("goal_error")),
            ("  rejected: " + "; ".join(c["rejected"])) if c.get("rejected") else ""))
    lines.append("recommended: %s (approval: %s)" % (sel.get("recommended"), json.dumps(sel.get("user_approval"), default=str)))
    lg = L.get("legacy") or {}
    if lg.get("status_counts"):
        lines.append("legacy technologies: %s of %s really ran on this input; statuses %s" % (
            lg.get("really_ran_on_this_input", 0), lg.get("functions"), json.dumps({k: v for k, v in lg["status_counts"].items() if v})))
    lines.append("originals unchanged: %s" % L.get("originals_unchanged"))
    return "\n".join(lines)


def _r(v):
    return "-" if v is None else ("%.2f" % v if isinstance(v, float) else str(v))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="precision213", description=__doc__.split("\n")[0])
    ap.add_argument("--input", nargs="+", help="audio files; two or more are treated as stems of one song")
    ap.add_argument("--goal", nargs="*", help="key=value or JSON: target_lufs, ceiling_dbtp, denoise, pitch_semitones, "
                    "time_rate, target_bpm, eq_bands, width, output_bits, compress_ratio, tone")
    ap.add_argument("--protect", nargs="*", help="protected regions in seconds, e.g. 30-45 (kept bit-identical)")
    ap.add_argument("--out", help="output root (a new run_<id> folder is created inside; nothing is overwritten)")
    ap.add_argument("--approve", help="candidate id to write as the approved result (after you have reviewed the run)")
    ap.add_argument("--no-candidate-files", action="store_true", help="do not write candidate WAV files")
    ap.add_argument("--demo", action="store_true", help="run on a generated example (no user audio needed)")
    _sa = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qa", "universal214", "evidence", "static_audit")
    ap.add_argument("--audit-dir", default=os.environ.get("PM214_AUDIT_DIR") or (_sa if os.path.isdir(_sa) else None),
                    help="static audit folder with the legacy technology ledger (default: the shipped evidence/static_audit)")
    ap.add_argument("--no-legacy", action="store_true", help="do not evaluate/call the legacy technologies on the input")
    ap.add_argument("--legacy-workers", type=int, default=4, help="parallel sandbox workers for legacy modules (default 4)")
    ap.add_argument("--legacy-timeout", type=float, default=20.0, help="per-call time budget for a legacy function in seconds")
    ap.add_argument("--long-threshold", type=float, metavar="SECONDS",
                    help="inputs longer than this run in long-file mode (segmented, checkpointed, bounded memory)")
    ap.add_argument("--resume", action="store_true", help="continue an interrupted long-file run of the same input and goal")
    ap.add_argument("--legacy-segments", choices=("sample", "all"), default="sample",
                    help="long-file mode: legacy functions on the first/middle/last segment (sample) or on every segment")
    ap.add_argument("--build-native", action="store_true", help="compile native213/pm_kernel.c and self-check it")
    ap.add_argument("--registry-export", metavar="PATH", help="write the registry (25 fields per technology) as JSON")
    ap.add_argument("--serve-bridge", type=int, metavar="PORT", help="serve the desktop bridge on 127.0.0.1:PORT")
    ap.add_argument("--serve-server", type=int, metavar="PORT", help="serve the SERVER_BRIDGE job API over HTTPS")
    ap.add_argument("--tls-cert", help="certificate (PEM) for --serve-server")
    ap.add_argument("--tls-key", help="private key (PEM) for --serve-server")
    ap.add_argument("--bind", default="127.0.0.1", help="address for --serve-server (default 127.0.0.1)")
    ap.add_argument("--approved-exposure", help="required with a non-loopback --bind: who approved exposing the server")
    a = ap.parse_args(argv)
    if a.build_native:
        return build_native()
    if a.registry_export:
        return registry_export(a.registry_export)
    if a.serve_bridge:
        from universal214 import bridge213
        return bridge213.serve(a.serve_bridge, out_root=a.out or tempfile.mkdtemp(prefix="pm213_bridge_"))
    if a.serve_server is not None:
        if not (a.tls_cert and a.tls_key):
            ap.error("--serve-server needs --tls-cert and --tls-key")
        from universal214 import server213
        try:
            return server213.serve(a.tls_cert, a.tls_key, a.bind, a.serve_server,
                                   out_root=a.out or tempfile.mkdtemp(prefix="pm213_server_"), approved_exposure=a.approved_exposure)
        except PermissionError as e:
            ap.error(str(e))
    if not a.out:
        ap.error("--out is required")
    from universal214 import engine
    try:
        goal = parse_goal(a.goal)
        prot = parse_protect(a.protect)
    except ValueError as e:
        ap.error(str(e))
    if a.demo:
        tmp = tempfile.mkdtemp(prefix="pm213_demo_")
        paths, g0, p0 = demo_inputs(tmp)
        goal = goal or g0
        prot = prot or p0
    else:
        if not a.input:
            ap.error("--input or --demo is required")
        paths = a.input
        for p in paths:
            if not os.path.isfile(p):
                ap.error("not a file: %s" % p)
    os.makedirs(a.out, exist_ok=True)
    L = engine.run(paths, a.out, goal=goal, protect=prot, audit_dir=a.audit_dir,
                   write_candidates=not a.no_candidate_files, approve=a.approve, legacy=not a.no_legacy,
                   legacy_workers=a.legacy_workers, legacy_call_timeout=a.legacy_timeout,
                   long_threshold_s=a.long_threshold, long_opts={"legacy_segments": a.legacy_segments}, resume=a.resume)
    if L.get("status") in ("UNSUPPORTED", "FAILED"):
        print("input %s: %s" % (L["status"], L.get("reason")))
        return 4
    print(summary(L))
    appr = (L.get("selection") or {}).get("user_approval")
    if isinstance(appr, dict) and appr.get("approved"):
        return 0
    return 3 if (L.get("selection") or {}).get("recommended") not in (None, "C0_identity") else 0


if __name__ == "__main__":
    sys.exit(main())
