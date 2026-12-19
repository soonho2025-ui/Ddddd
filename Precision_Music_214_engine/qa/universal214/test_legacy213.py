"""Legacy execution bridge tests: a small fake package with known functions is evaluated on a known input.

Each test checks a status that the bridge must give for a reason that is known in advance: a real call with an
observed contract, a by-name call, a transitive execution, a sandbox refusal, a stereo-only function on mono
input, a constants-only function, an exception, a nested function and the engine integration.
Run:  python3 -m pytest -q qa/universal214/test_legacy213.py
"""
import json
import os
import sys
import textwrap

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from universal214 import legacy_bridge as LB, engine, io213, synth213 as S  # noqa: E402

MOD = textwrap.dedent('''
    import functools, subprocess
    import numpy as np

    def rms(x, sr):
        return {"rms": float(np.sqrt(np.mean(np.asarray(x, float) ** 2))), "sr": sr}

    def half(x):
        return x * 0.5

    def _helper(a):
        return float(np.max(np.abs(a)))

    def peak_via_helper(signal):
        return _helper(signal)

    def stereo_width(frames):
        return float(np.mean(frames[:, 0] * frames[:, 1]))

    def constants_only(n):
        return n + 1

    def broken(x):
        raise ValueError("deliberate failure")

    def calls_reaper(path):
        subprocess.run(["reaper", "-nosplash", path])

    def writes_outside(x):
        open("/etc/pm213_should_not_exist", "w").write("x")

    def outer(x):
        def inner(v):
            return v * 2
        return inner(x)

    def deco(f):
        @functools.wraps(f)
        def w(*a, **k):
            return f(*a, **k)
        return w

    @deco
    def decorated_gain(x, gain):
        return x * gain

    def needs_unknown(model_object):
        return model_object.predict()

    def nan_signal(x):
        return x * np.nan

    def make_scaler(gain):
        def scale(x):
            return x * gain
        return scale

    def ratio_gain(x, ratio):
        return x * float(ratio)

    def keyed(x, table):
        return x * table[1]

    def tagged(x, tags):
        return x * (len(tags) / 4.0)

    class Proc:
        def __init__(self, model_path_only):
            raise RuntimeError("needs a model file")

        def apply(self, x):
            return x * self.g
''')


def _fake_pkg(tmp_path):
    root = tmp_path / "Precision_Music_212.0.12"
    d = root / "skills" / "precision-production" / "scripts"
    d.mkdir(parents=True)
    (d / "fakemod.py").write_text(MOD)
    rows = []
    idx = LB.py_index(str(root), "skills/precision-production/scripts/fakemod.py")
    for k, ((line, aq), _) in enumerate(sorted(idx.items())):
        rows.append({"technology_id": "LT9%04d" % k, "original_source_file": "skills/precision-production/scripts/fakemod.py",
                     "line": line, "original_function": aq, "kind": "MATH"})
    rows.append({"technology_id": "LT99998", "original_source_file": "skills/precision-production/scripts/host.lua",
                 "line": 1, "original_function": "main", "kind": "NON_MATH"})
    rows.append({"technology_id": "LT99999", "original_source_file": "skills/precision-production/scripts/fx.cpp",
                 "line": 1, "original_function": "process", "kind": "MATH"})
    f = "skills/precision-production/scripts/fakemod.py"
    first = {aq: v for (line, aq), v in idx.items()}

    def key(name):
        fl, q = first[name]
        return (f, fl, q)
    arr = lambda n, c=None: {"t": "ndarray", "shape": [n] if c is None else [n, c], "dtype": "float64"}
    contracts = {
        key("rms"): [{"argnames": ["x", "sr"], "args": {"x": arr(48000), "sr": {"t": "int", "v": 48000}}, "sigkey": "a"}],
        key("half"): [{"argnames": ["x"], "args": {"x": arr(48000, 1)}, "sigkey": "b"}],
        key("stereo_width"): [{"argnames": ["frames"], "args": {"frames": arr(48000, 2)}, "sigkey": "c"}],
        key("constants_only"): [{"argnames": ["n"], "args": {"n": {"t": "int", "v": 3}}, "sigkey": "d"}],
        key("broken"): [{"argnames": ["x"], "args": {"x": arr(48000)}, "sigkey": "e"}],
        key("calls_reaper"): [{"argnames": ["path"], "args": {"path": {"t": "str", "path": "file", "ext": ".wav"}}, "sigkey": "f"}],
        key("writes_outside"): [{"argnames": ["x"], "args": {"x": arr(48000)}, "sigkey": "g"}],
        key("outer"): [{"argnames": ["x"], "args": {"x": arr(48000)}, "sigkey": "h"}],
        key("decorated_gain"): [{"argnames": ["x", "gain"], "args": {"x": arr(48000), "gain": {"t": "float", "v": 0.25}}, "sigkey": "i"}],
        key("nan_signal"): [{"argnames": ["x"], "args": {"x": arr(48000)}, "sigkey": "j"}],
        key("make_scaler.scale"): [{"argnames": ["x"], "args": {"x": arr(48000)}, "sigkey": "k",
                                    "free": {"gain": {"t": "float", "v": 0.5}}}],
        key("ratio_gain"): [{"argnames": ["x", "ratio"], "args": {"x": arr(48000), "ratio": {"t": "Fraction", "v": [1, 2]}},
                             "sigkey": "l"}],
        key("keyed"): [{"argnames": ["x", "table"], "args": {"x": arr(48000), "table": {
            "t": "dict", "keys": ["1"], "pairs": [[{"t": "int", "v": 1}, {"t": "float", "v": 0.5}]]}}, "sigkey": "m"}],
        key("tagged"): [{"argnames": ["x", "tags"], "args": {"x": arr(48000), "tags": {"t": "set", "n": 2, "v": ["a", "b"]}},
                         "sigkey": "n"}],
        key("Proc.apply"): [{"argnames": ["self", "x"], "args": {"x": arr(48000), "self": {
            "t": "obj", "cls": "fakemod.Proc", "file": f, "attrs": {"g": {"t": "float", "v": 0.5}}}}, "sigkey": "o"}],
    }
    return str(root), rows, contracts


def _by_fn(recs):
    return {r["function"]: r for r in recs}


@pytest.fixture(scope="module")
def evaluated(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("legacy")
    pkg, rows, contracts = _fake_pkg(tmp)
    sr = 48000
    t = np.arange(sr) / sr
    x = (0.5 * np.sin(2 * np.pi * 440 * t))[:, None]
    src = str(tmp / "in.wav")
    io213.write_wav(src, x, sr, 24)
    recs, summ = LB.run(x, sr, src, str(tmp / "work"), rows, contracts, pkg=pkg, workers=2, call_timeout=10)
    return _by_fn(recs), summ, x, sr, tmp, recs


def test_py_index_maps_nested_and_decorated_names(tmp_path):
    pkg, rows, _ = _fake_pkg(tmp_path)
    idx = LB.py_index(pkg, "skills/precision-production/scripts/fakemod.py")
    q = {aq: v for (line, aq), v in idx.items()}
    assert q["outer.inner"][1] == "outer.<locals>.inner"
    assert q["decorated_gain"][0] < [ln for (ln, aq) in idx if aq == "decorated_gain"][0]  # code starts at the decorator


def test_observed_contract_is_called_on_the_input(evaluated):
    by, summ, x, sr, tmp, _ = evaluated
    r = by["rms"]
    assert r["status"] == "ANALYSIS_ONLY" and r["how"] == "direct" and r["contract_source"] == "test"
    assert r["binding"]["sr"].startswith("input sample rate 48000")
    assert by["half"]["status"] == "EXECUTED" and by["half"]["result"]["shape"] == [sr, 1]


def test_signal_output_is_measured_as_a_trial(evaluated):
    by, summ, x, sr, tmp, recs = evaluated
    tr = {t["technology_id"]: t for t in LB.trials(recs, x, sr, str(tmp / "work"))}
    m = tr[by["half"]["technology_id"]]["metrics"]
    assert m["finite"] and abs(m["difference_vs_input_db"] - 20 * np.log10(0.5)) < 0.01


def test_transitive_execution_is_recorded(evaluated):
    by, *_ = evaluated
    assert by["_helper"]["status"] == "EXECUTED" and by["_helper"]["how"] == "transitive"
    assert by["outer.inner"]["status"] == "EXECUTED" and by["outer.inner"]["how"] == "transitive"


def test_by_name_binding_without_a_test_contract(evaluated):
    by, *_ = evaluated
    assert by["peak_via_helper"]["status"] == "ANALYSIS_ONLY" and by["peak_via_helper"]["contract_source"] == "name"


def test_decorated_function_matches_its_contract(evaluated):
    by, *_ = evaluated
    assert by["decorated_gain"]["status"] == "EXECUTED"


def test_no_channels_are_invented(evaluated):
    # 214 phase 3: a mono input reaches a 2-channel function only as declared dual mono (L = R); the record says so
    by, *_ = evaluated
    r = by["stereo_width"]
    assert r["status"] in ("EXECUTED", "ANALYSIS_ONLY")
    assert any("dual mono" in a and "no independent L/R information" in a for a in r.get("adaptation", []))


def test_constants_only_is_not_counted_as_input_processing(evaluated):
    # it runs inside the input's run with the test's constants, and is counted separately (input level "none")
    by, *_ = evaluated
    r = by["constants_only"]
    assert r["status"] == "EXECUTED" and r.get("input_level") == "none" and r.get("how") == "constant_call"


def test_exception_with_observed_contract_is_failed(evaluated):
    by, *_ = evaluated
    r = by["broken"]
    assert r["status"] == "FAILED" and "deliberate failure" in r["error"]
    assert by["nan_signal"]["status"] == "FAILED" and "non-finite" in by["nan_signal"]["reason"]


def test_sandbox_refuses_external_programs_and_outside_writes(evaluated):
    by, *_ = evaluated
    assert by["calls_reaper"]["status"] == "BLOCKED" and "reaper" in by["calls_reaper"]["reason"]
    assert by["writes_outside"]["status"] == "BLOCKED" and "outside the sandbox" in by["writes_outside"]["reason"]
    assert not os.path.exists("/etc/pm213_should_not_exist")


def test_unbindable_and_non_python_sources_have_reasons(evaluated):
    by, summ, *_ = evaluated
    assert by["needs_unknown"]["status"] == "UNSUPPORTED"
    assert by["deco"]["status"] in ("UNSUPPORTED", "NOT_APPLICABLE")
    assert by["main"]["status"] == "BLOCKED" and "Lua" in by["main"]["reason"]
    assert by["process"]["status"] == "UNSUPPORTED"
    assert summ["every_technology_has_status_and_reason"]
    assert sum(summ["status_counts"].values()) == summ["technologies"]


def test_engine_runs_legacy_layer_and_audits_it(tmp_path):
    pkg, rows, contracts = _fake_pkg(tmp_path)
    audit = tmp_path / "audit"; audit.mkdir()
    (audit / "legacy_technology_ledger.json").write_text(json.dumps(rows))
    cpath = tmp_path / "contracts.json"
    LB.compact_contracts(contracts, str(cpath))
    x, _ = S.music(44100, 120.0, 2, True)
    x = np.asarray(x, float).reshape(len(x), -1)
    x = np.concatenate([x[:, :1], 0.8 * x[:, :1]], axis=1)  # stereo
    src = str(tmp_path / "m.wav"); io213.write_wav(src, x, 44100, 24)
    L = engine.run([src], str(tmp_path / "out"), goal={"target_lufs": -14.0}, audit_dir=str(audit),
                   legacy_pkg=pkg, legacy_contracts=str(cpath), legacy_workers=2)
    lg = L["legacy"]
    assert lg["functions"] == len(rows) and lg["really_ran_on_this_input"] >= 5
    assert os.path.exists(os.path.join(L["out_dir"], "legacy_records.jsonl"))
    assert not os.path.exists(os.path.join(L["out_dir"], "legacy", "pkg"))  # sandbox copy removed after the run
    met = L["audit"]["metrics"]["3_execution_path_connection"]["legacy"]
    assert met["numerator"] == lg["really_ran_on_this_input"] and met["denominator"] == len(rows)
    assert L["audit"]["checks"]["applicability evaluated for every technology"]
    assert L["graph"]["legacy"]["rows"] == len(rows)
    # stereo input: the stereo-only legacy function now runs
    recs = [json.loads(l) for l in open(os.path.join(L["out_dir"], "legacy_records.jsonl"))]
    assert {r["function"]: r for r in recs}["stereo_width"]["status"] == "ANALYSIS_ONLY"
    assert all(L["originals_unchanged"])


def test_nested_function_runs_with_its_observed_closure(evaluated):
    by, summ, x, sr, tmp, recs = evaluated
    r = by["make_scaler.scale"]
    assert r["status"] == "EXECUTED" and r["how"] == "direct" and "closure.gain" in r["binding"]
    tr = {t["technology_id"]: t for t in LB.trials(recs, x, sr, str(tmp / "work"))}
    assert abs(tr[r["technology_id"]]["metrics"]["difference_vs_input_db"] - 20 * np.log10(0.5)) < 0.01


def test_fraction_set_and_non_string_key_dict_arguments_are_rebuilt(evaluated):
    by, *_ = evaluated
    for name in ("ratio_gain", "keyed", "tagged"):
        assert by[name]["status"] == "EXECUTED", (name, by[name].get("reason"))


def test_method_runs_on_observed_instance_state_when_constructor_cannot_bind(evaluated):
    by, *_ = evaluated
    r = by["Proc.apply"]
    assert r["status"] == "EXECUTED" and "state observed" in json.dumps(r["binding"])
