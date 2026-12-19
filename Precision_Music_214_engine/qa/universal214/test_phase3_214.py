"""214 phase 3 tests: declared adaptations (channel mapping, input properties, relative audio file names, digest pins)
and protection of the input while legacy functions run on it.

Run:  python3 -m pytest -q qa/universal214/test_phase3_214.py
"""
import hashlib
import json
import os
import sys
import textwrap

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from universal214 import legacy_bridge as LB, io213, k_spatial  # noqa: E402
import replay5 as R5  # noqa: E402


def test_fold_tables_are_the_engine_bs775_tables():
    # the replay's channel fold-down must be the engine's own ITU-R BS.775 tables, not a second copy that can drift
    assert R5.FOLD_20 == k_spatial._TO_20
    assert R5.FOLD_51 == k_spatial._TO_51


def test_mono_to_stereo_is_dual_mono_and_declared():
    x = np.linspace(-0.5, 0.5, 64)[:, None]
    y, note = R5.adapt_channels(x, 2)
    assert y.shape == (64, 2) and np.array_equal(y[:, 0], y[:, 1]) and np.array_equal(y[:, 0], x[:, 0])
    assert "dual mono" in note and "no independent L/R information" in note


def test_51_to_stereo_uses_bs775_coefficients():
    n = 32
    x = np.zeros((n, 6))
    x[:, 2] = 1.0          # FC only
    y, note = R5.adapt_channels(x, 2)
    g = k_spatial._TO_20["FC"]["L"]
    assert y.shape == (n, 2) and np.allclose(y[:, 0], g) and np.allclose(y[:, 1], g)
    x2 = np.zeros((n, 6))
    x2[:, 3] = 1.0         # LFE is dropped by the fold-down
    y2, _ = R5.adapt_channels(x2, 2)
    assert np.allclose(y2, 0.0)


def test_input_property_literals_are_recognized():
    assert R5.prop_literal("channels", 2) == "channels"
    assert R5.prop_literal("n_frames", 48000) == "frames"
    assert R5.prop_literal("duration", 3.0) == "seconds"
    assert R5.prop_literal("gain", 2) is None


def test_relative_audio_names():
    assert R5.bare_audio_name("a1.wav") and R5.bare_audio_name("take two.flac")
    assert not R5.bare_audio_name("x/a.wav") and not R5.bare_audio_name("a.bin") and not R5.bare_audio_name(".a.wav")


def test_digest_pins_follow_the_substituted_input(tmp_path):
    rp = R5.Replay({}, None, set())
    p = tmp_path / "copy.wav"
    p.write_bytes(b"RIFF....WAVEfmt input copy")
    old = "ab" * 32
    rp._pin(old, str(p))
    new = hashlib.sha256(p.read_bytes()).hexdigest()
    spec = {"job": {"protected": {"path": "a.wav", "sha256": old}}, "list": [old, "keep"], "n": 3}
    out, changed = rp._apply_pins(spec)
    assert changed and out["job"]["protected"]["sha256"] == new and out["list"] == [new, "keep"] and out["n"] == 3
    assert spec["job"]["protected"]["sha256"] == old      # the recorded value itself is never modified


def test_file_reference_mapping_is_pinned_to_the_input_copy(tmp_path):
    # {'path': name, 'sha256': digest} passed with a folder argument: the digest of the copy written at that name
    rp = R5.Replay({}, None, set())
    root = tmp_path / "root"
    root.mkdir()
    f = root / "take.wav"
    f.write_bytes(b"RIFF....WAVEfmt the input copy")
    rp.input_copies[os.path.realpath(str(f))] = str(f)
    old = "cd" * 32
    vals = {"root": str(root), "ref": {"path": "take.wav", "sha256": old}, "other": {"path": "x.wav", "sha256": "ef" * 32}}
    rp._pin_file_refs(["root", "ref", "other"], vals)
    out, changed = rp._apply_pins(vals["ref"])
    assert changed and out["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
    # a reference to a file this replay did not write keeps its recorded digest
    assert rp._apply_pins(vals["other"]) == (vals["other"], False)


def test_digest_pins_are_transitive():
    # recorded digest X recomputed on the input as R, and R then pinned to the copy's digest C: X follows to C
    rp = R5.Replay({}, None, set())
    X, Rr, C = "a" * 64, "b" * 64, "c" * 64
    rp._pin_digest(X, "sha256:" + Rr)
    rp._set_pin(Rr, C)
    assert rp.pin_map[X] == C and rp.pin_map[Rr] == C
    assert rp._apply_pins({"mix_sha256": X, "ref": "sha256:" + Rr}) == ({"mix_sha256": C, "ref": "sha256:" + C}, True)
    rp._set_pin(C, C)                 # never a self pin
    assert C not in rp.pin_map


def _worker_regexes(*names):
    # legacy_worker reads its job from argv at import: its module-level patterns are evaluated from the source instead
    import ast
    import re
    src = open(os.path.join(HERE, "legacy_worker.py")).read()
    ns = {"re": re}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) in names for t in node.targets):
            exec(compile(ast.Module([node], []), "legacy_worker.py", "exec"), ns)
    return type("LW", (), {n: ns[n] for n in names})


def test_length_bounds_in_guard_messages():
    LW = _worker_regexes("_SPAN_RE", "_LEN_RE")
    m = LW._SPAN_RE.search("4\u201331 seconds of finite PCM")
    assert m and m.group(1) == "4" and m.group(2) == "31"
    assert LW._SPAN_RE.search("48 kHz finite float [1..20 s,1..2 ch]").group(2) == "20"
    assert LW._LEN_RE.search("48 kHz mono/stereo length")


MOD = textwrap.dedent('''
    import numpy as np
    import soundfile as sf

    def overwrite(path):
        # writes over the file it was given (as some package fixtures do): it must only ever reach its own copy
        sf.write(path, np.zeros((480, 2)), 48000, subtype="DOUBLE")
        return 1.0

    def append_bytes(path):
        with open(path, "ab") as fh:
            fh.write(b"junk")
        return 2.0

    def peak(path):
        x, sr = sf.read(path, always_2d=True)
        return {"peak": float(np.max(np.abs(x))), "sr": sr, "frames": len(x)}
''')


def _pkg(tmp):
    root = tmp / "Precision_Music_212.0.12"
    d = root / "skills" / "precision-production" / "scripts"
    d.mkdir(parents=True)
    (d / "guardmod.py").write_text(MOD)
    f = "skills/precision-production/scripts/guardmod.py"
    idx = LB.py_index(str(root), f)
    rows, contracts = [], {}
    for k, ((line, aq), (fl, q)) in enumerate(sorted(idx.items())):
        rows.append({"technology_id": "LT8%04d" % k, "original_source_file": f, "line": line, "original_function": aq,
                     "kind": "MATH"})
        contracts[(f, fl, q)] = [{"argnames": ["path"], "args": {"path": {"t": "str", "path": "file", "ext": ".wav"}},
                                  "sigkey": "p%d" % k}]
    return str(root), rows, contracts


def test_functions_that_write_to_their_input_path_never_change_the_input(tmp_path):
    pkg, rows, contracts = _pkg(tmp_path)
    sr = 44100
    t = np.arange(sr) / sr
    x = (0.25 * np.sin(2 * np.pi * 220 * t))[:, None]
    src = str(tmp_path / "in.wav")
    io213.write_wav(src, x, sr, 24)
    before = hashlib.sha256(open(src, "rb").read()).hexdigest()
    work = str(tmp_path / "work")
    recs, summ = LB.run(x, sr, src, work, rows, contracts, pkg=pkg, workers=1, call_timeout=10)
    by = {r["function"]: r for r in recs}
    # the writers ran on private copies; the reader that ran after them still saw the input
    assert by["overwrite"]["status"] in ("EXECUTED", "ANALYSIS_ONLY")
    assert by["peak"]["status"] == "ANALYSIS_ONLY"
    assert summ["input_integrity"] and all(e["unchanged"] for e in summ["input_integrity"].values())
    assert hashlib.sha256(open(src, "rb").read()).hexdigest() == before
    import soundfile as sf
    y, sr2 = sf.read(os.path.join(work, "input.wav"), always_2d=True)
    assert sr2 == sr and y.shape == x.shape and np.max(np.abs(y - x)) < 1e-6
    # the run's copy of the original file (bound to path arguments with the same extension) is unchanged too
    assert hashlib.sha256(open(os.path.join(work, "input_original.wav"), "rb").read()).hexdigest() == before


def _page_fixture(tmp_path):
    page = tmp_path / "p.html"
    page.write_text("<!doctype html><button id=b>go</button><script>function clicked(){document.title='x'}"
                    "document.getElementById('b').addEventListener('click', clicked);</script>")
    pj = tmp_path / "pages.jsonl"
    pj.write_text(json.dumps({"page": str(page), "via": "LT_TEST", "input_level": "none", "sha256": "0" * 64}) + "\n")
    out = tmp_path / "ncov"
    out.mkdir()
    env = dict(os.environ, HOME=str(tmp_path))
    for k in ("PM214_PAGE_JS_ROOT", "DISPLAY", "PM214_NATCOV_DIR"):
        env.pop(k, None)
    return pj, out, env


def _drive(pj, out, env):
    import subprocess
    return subprocess.run([sys.executable, "-I", os.path.join(HERE, "tools", "ui214", "drive_pages.py"), str(pj), str(out),
                           "4"], capture_output=True, text=True, timeout=300, env=env)


def test_page_driver_survives_a_long_tmpdir(tmp_path):
    # the batch's legacy TMPDIR (RUN/legacy/tmp) is longer than a Unix socket path allows (107 bytes); Chromium used
    # to abort at launch there (SIGABRT), so no page was driven in the batch. The driver now gives the browser a short
    # private temp folder of its own and removes it afterwards.
    pytest.importorskip("playwright")
    pj, out, env = _page_fixture(tmp_path)
    longtmp = tmp_path / ("t" * 70) / "legacy" / "tmp"
    longtmp.mkdir(parents=True)
    assert len(os.path.join(str(longtmp), ".org.chromium.Chromium.XXXXXX", "SingletonSocket")) > 107
    env["TMPDIR"] = str(longtmp)
    p = _drive(pj, out, env)
    assert p.returncode == 0, p.stderr[-800:]
    summary = json.loads(p.stdout.strip().splitlines()[-1])
    assert summary["short_tmp"] is True and summary["launch_error"] is None and summary["ok"] == 1
    cov = json.load(open(out / "js_none" / "page_LT_TEST_0.json"))
    counts = {f["functionName"]: f["ranges"][0]["count"] for s in cov["scripts"] for f in s["functions"]}
    assert counts.get("clicked", 0) >= 1          # the page's own control was operated and its handler ran
    run = json.load(open(out / "pages_run.json"))
    assert run[0]["steps"]["ok"] >= 1 and "error" not in run[0]


def test_page_driver_writes_down_a_browser_that_cannot_start(tmp_path):
    # a browser that cannot start is recorded in pages_run.json with a non-zero exit, never lost silently
    pytest.importorskip("playwright")
    pj, out, env = _page_fixture(tmp_path)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "chromium").write_text("#!/bin/sh\nexit 3\n")
    os.chmod(fake / "chromium", 0o755)
    env["PATH"] = str(fake) + os.pathsep + env.get("PATH", "")
    p = _drive(pj, out, env)
    assert p.returncode == 1
    summary = json.loads(p.stdout.strip().splitlines()[-1])
    assert summary["ok"] == 0 and summary["launch_error"]
    run = json.load(open(out / "pages_run.json"))
    assert run and "launch_error" in run[-1]


def test_bar_edges_follow_the_scripts_grid_rules():
    assert LB._bar_edges(96000, 48000) == [0, 48000, 96000]
    assert LB._bar_edges(95999, 48000) is None                  # shorter than two 1 s bars
    for n in (96000, 250000, 48000 * 37 + 11, 48000 * 200):
        e = LB._bar_edges(n, 48000)
        spans = [b - a for a, b in zip(e, e[1:])]
        assert e[0] == 0 and e[-1] == n and len(e) % 2 == 1 and len(e) <= 201
        assert all(48000 <= s <= 4 * 48000 for s in spans)


def test_documented_cli_contract_runs_on_the_input(tmp_path):
    # dry213.cjs has no Python caller in the package; its command line is documented by the package itself
    # (qa/finish212/arrange212_KO.md). It runs on a copy of the input in the one layout it reads, under V8 coverage,
    # with every change declared; the package's own synthetic node test runs once and counts as input-independent.
    import shutil
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    from universal214 import registry as REG
    pkg = LB.find_package()
    rng = np.random.default_rng(214)
    x = 0.1 * rng.standard_normal((int(44100 * 5.2), 6))
    x0 = x.copy()
    ncov = tmp_path / "natcov"
    ncov.mkdir()
    (tmp_path / "tmp").mkdir()
    env = dict(os.environ, TMPDIR=str(tmp_path / "tmp"), HOME=str(tmp_path))
    notes, tcov, summ = LB._cli_contracts(str(tmp_path), x, 44100, str(ncov), env, pkg)
    rec = next(s for s in summ if s["file"] == "qa/finish212/dry213.cjs")
    assert rec["rc"] == 0, rec
    assert rec["scope"] == "DRY_SPECTRAL_COMPARISON_ONLY" and rec["pairs"] == rec["bars"] // 2
    a = notes["qa/finish212/dry213.cjs"]["adaptation"]
    assert "channels 6 -> 2" in a and "resampled 44100 -> 48000 Hz (polyphase)" in a
    assert "the response file is the input itself" in a and "24-bit WAVE_FORMAT_PCM" in a
    assert np.array_equal(x, x0)                                   # the input itself is never changed
    assert not (tmp_path / "cli" / "dry213.cjs.input.wav").exists()   # the copy is removed after the run
    assert json.load(open(ncov / "cli_run.json")) == summ
    t = next(s for s in summ if s.get("test"))
    assert t["rc"] == 0 and '"CLI"]' in t["stdout"] and '"max_error"' in t["stdout"]   # the test's own last check passed
    rows, _ = REG.load_legacy(os.path.join(HERE, "evidence", "static_audit"))
    rows = [r for r in rows if r["original_source_file"].startswith("qa/finish212/") and
            r["original_source_file"].endswith("dry213.cjs")]
    smap = LB.NC.source_map(pkg)
    on_input = {v["function"] for v in LB.NC.collect(rows, str(ncov), smap, pkg)["functions"].values() if v["ran"]}
    assert {"compare", "readPCM", "measure", "magnitudes", "p75", "delta"} <= on_input
    assert tcov is not None
    in_test = {(v["file"], v["function"]) for v in LB.NC.collect(rows, tcov, smap, pkg)["functions"].values() if v["ran"]}
    assert any(f.endswith("test_dry213.cjs") for f, _ in in_test)


def test_short_input_is_refused_by_the_cli_contract_not_padded(tmp_path):
    import shutil
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    (tmp_path / "natcov").mkdir()
    notes, _, summ = LB._cli_contracts(str(tmp_path), np.zeros((48000, 1)) + 0.1, 48000, str(tmp_path / "natcov"),
                                       dict(os.environ, TMPDIR=str(tmp_path)), LB.find_package())
    assert "qa/finish212/dry213.cjs" not in notes
    assert "shorter than two 1 s bars" in next(s for s in summ if s["file"] == "qa/finish212/dry213.cjs")["refused"]


class _CopyCtx:
    """The one Ctx method the relative-name binders use: a private copy of the input at dst."""

    def __init__(self, src):
        self.src = src

    def input_copy(self, ext, dst, info=None):
        import shutil
        shutil.copyfile(self.src, dst)
        return dst


def _lit(v, **kw):
    return dict({"k": "lit", "v": v}, **kw)


def _dict(**items):
    return {"k": "dict", "items": [[_lit(k), v] for k, v in items.items()]}


def test_relative_names_nested_in_arguments_are_written_into_the_folder_argument(tmp_path):
    # backlog110.project_exchange(root, out, tracks=[{'path': 'audio.wav', 'sha256': <from a producer>}]): the test
    # wrote audio.wav into root itself; the recording kept only the name
    src = tmp_path / "input.wav"
    src.write_bytes(b"RIFF....WAVEfmt the input")
    root = tmp_path / "root"
    root.mkdir()
    (root / "kept.wav").write_bytes(b"already there")
    rp = R5.Replay({}, _CopyCtx(str(src)), set())
    args = {"root": {"k": "path", "kind": "dir", "v": "/recorded/root"},
            "tracks": {"k": "list", "items": [
                _dict(path=_lit("audio.wav"), sha256=_lit("ab" * 32, **{"from": ["m1.1.1", "r"]})),
                _dict(path=_lit("kept.wav")),
                _dict(path=_lit("made.wav", **{"from": ["m1.1.2", "r"]}))]},     # a producer's value: not a name
            "out": {"k": "list", "items": [_lit("render.wav")]},                    # a file the call creates
            "spec": _dict(output=_lit("mix.wav"), stem=_lit("b.flac"), export=_dict(file=_lit("stem.wav")))}
    vals = {"root": str(root)}
    rp._bind_nested_names(["root", "tracks", "out", "spec"], args, vals, 0)
    written = sorted(os.listdir(root))
    assert written == ["audio.wav", "b.flac", "kept.wav"]
    assert (root / "audio.wav").read_bytes() == src.read_bytes()
    assert (root / "kept.wav").read_bytes() == b"already there"          # an existing file is left as it is
    assert sorted(os.path.basename(p) for p in rp.bare_files) == ["audio.wav", "b.flac"]
    assert "'audio.wav'" in rp.notes["root#names"] and "folder argument 'root'" in rp.notes["root#names"]
    # the copies are remembered, so a {'path': 'audio.wav', 'sha256': ...} reference is pinned to the copy's digest
    assert os.path.realpath(str(root / "audio.wav")) in rp.input_copies
    # without a folder argument nothing is written
    rp2 = R5.Replay({}, _CopyCtx(str(src)), set())
    rp2._bind_nested_names(["tracks"], {"tracks": args["tracks"]}, {}, 0)
    assert rp2.bare_files == [] and not rp2.notes


def test_relative_names_inside_a_restored_json_file_are_written_beside_it(tmp_path):
    # daw212 --prepare inputs.json: strict_path() resolves the names in the request relative to its own folder
    src = tmp_path / "input.wav"
    src.write_bytes(b"RIFF....WAVEfmt the input")
    d = tmp_path / "req"
    d.mkdir()
    mp = d / "inputs.json"
    j = {"tracks": [{"file": "drums.wav", "gain": 1.0}, {"file": "bass.flac"}], "render_path": "out.wav",
         "export": {"file": "stem.wav"}, "nested": {"deeper": ["x/y.wav", "z.wav"]}}
    mp.write_text(json.dumps(j))
    rp = R5.Replay({}, _CopyCtx(str(src)), set())
    made = rp._materialize_beside(str(mp), j)
    assert made == ["bass.flac", "drums.wav", "z.wav"]
    assert sorted(os.listdir(d)) == ["bass.flac", "drums.wav", "inputs.json", "z.wav"]
    assert all((d / m).read_bytes() == src.read_bytes() for m in made)
    # 'stem.wav' sits under 'export' (a file the call creates) and 'x/y.wav' is not a bare name: neither is written
    # a second restore leaves the files already there alone and writes nothing
    assert rp._materialize_beside(str(mp), j) == []


def _worker_defs(names, **glob):
    # legacy_worker reads its job from argv at import: the functions under test (and the patterns they use) are
    # compiled from the source into a namespace holding the given globals (SR, NCH, NFR, PKG)
    import ast
    import inspect as _inspect
    import re
    src = open(os.path.join(HERE, "legacy_worker.py")).read()
    ns = dict({"re": re, "os": os, "inspect": _inspect, "np": np}, **glob)
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and all(getattr(t, "id", "")[:1] == "_" and getattr(t, "id", "")[1:2].isupper()
                                                 for t in node.targets):
            try:
                exec(compile(ast.Module([node], []), "legacy_worker.py", "exec"), ns)
            except Exception:
                pass
        elif isinstance(node, ast.FunctionDef) and node.name in names:
            exec(compile(ast.Module([node], []), "legacy_worker.py", "exec"), ns)
    return ns


def test_bare_k_rates_in_guard_messages():
    ns = _worker_defs(["_norm_hint"], SR=44100, NCH=1, NFR=44100 * 30)
    K = ns["_KRATE_RE"]
    assert K.search("48k mono/stereo and frame budget").group(1) == "48"
    assert K.search("needs 44.1k PCM").group(1) == "44.1"
    assert K.search("(48k)") and K.search("48k sample rate required")
    assert not K.search("8k frames max") and not K.search("at most 16k samples")
    # backlog109's soundfile guard: the input resampled to 48 kHz, its channel count kept (mono is allowed)
    assert ns["_norm_hint"](["ValueError: 48k mono/stereo and frame budget"]) == (48000, None, None)
    ns48 = _worker_defs(["_norm_hint"], SR=48000, NCH=1, NFR=48000 * 30)
    assert ns48["_norm_hint"](["ValueError: 48k mono/stereo and frame budget"]) is None


def test_unsupported_format_retries_at_the_rate_the_readers_module_declares(tmp_path):
    import importlib.util
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "reader48.py").write_text("SR=48000\ndef read(p):\n    raise ValueError('unsupported format')\n")
    (pkg / "reader44.py").write_text("SR=44100\n")
    (pkg / "own96.py").write_text("SR=96000\n")
    (pkg / "nosr.py").write_text("X=1\n")

    def load(name, **attrs):
        spec = importlib.util.spec_from_file_location(name, str(pkg / (name + ".py")))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        for k, v in attrs.items():
            setattr(m, k, v)
        return m

    r48, r44 = load("reader48"), load("reader44")
    user = load("nosr", lab=r48, np=np)                       # imports the reader (and numpy, outside the package)
    both = load("nosr", a=r48, b=r44)                         # two readers that disagree: no rate is guessed
    own = load("own96", lab=r48)                              # a module's own constant comes first
    txt = ["outside the function's domain: its own precondition guard rejected this input (ValueError: unsupported "
           "format)"]
    ns = _worker_defs(["_module_rate_hint", "_sr_const", "_in_pkg"], SR=44100, NCH=1, PKG=os.path.realpath(str(pkg)))
    h = ns["_module_rate_hint"]
    assert h(user, txt) == (48000, None, None)
    assert h(user, ["replay of m1.2.3: producer _read failed on this input (ValueError: unsupported format)"]) == \
        (48000, None, None)
    assert h(both, txt) is None
    assert h(own, txt) == (96000, None, None)
    assert h(user, ["ValueError: finite float array required"]) is None      # not a reader's format rejection
    assert h(r48, txt) == (48000, None, None)
    # a 48 kHz input: the rate is right, so only a multichannel input is folded (the readers take 1-2 channels)
    ns48 = _worker_defs(["_module_rate_hint", "_sr_const", "_in_pkg"], SR=48000, NCH=1, PKG=os.path.realpath(str(pkg)))
    assert ns48["_module_rate_hint"](user, txt) is None
    ns6 = _worker_defs(["_module_rate_hint", "_sr_const", "_in_pkg"], SR=48000, NCH=6, PKG=os.path.realpath(str(pkg)))
    assert ns6["_module_rate_hint"](user, txt) == (48000, None, 2)
