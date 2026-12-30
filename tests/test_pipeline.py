"""The whole chain: safety, loudness matching, determinism, cancellation, export."""

import hashlib
import json

import numpy as np
import pytest
import soundfile as sf
import synth
from benchmark import damage

from sonic_ultra.analysis.analyzer import analyze
from sonic_ultra.analysis.loudness import measure, true_peak
from sonic_ultra.core import AudioStore
from sonic_ultra.core.errors import CancelledError
from sonic_ultra.core.job import CancelToken, Progress
from sonic_ultra.engine.enhancer import EnhanceOptions, ModuleOverride, enhance, make_plan
from sonic_ultra.engine.pipeline import ORDER, render
from sonic_ultra.engine.presets import PRESET_ORDER
from sonic_ultra.engine.preview import predicted_preview, render_preview, smart_preview
from sonic_ultra.engine.reference import ReferenceProfile
from sonic_ultra.engine.report import build_report, save_json, to_html

SR = 44100


def store(x, sr=SR):
    return AudioStore(np.asarray(x, np.float32).reshape(len(x), -1), sr)


@pytest.fixture(scope="module")
def worn():
    """A song with audible problems: hum, hiss, clicks and a dull top."""
    x = synth.quiet_gaps(synth.song(10.0), SR, 4.0, 0.8)
    x = damage("hum", damage("clicks", damage("dull", x, SR), SR), SR)
    s = store(synth.add_noise(x, -60) * 0.9)
    return s, analyze(s)


@pytest.fixture(scope="module")
def result(worn):
    return enhance(*worn, EnhanceOptions(preset="crystal_clear"))


def test_good_source_is_left_alone(song44):
    s = store(song44)
    r = enhance(s, analyze(s), EnhanceOptions())
    assert r.no_action and r.output is s and not r.plan.active()


@pytest.mark.parametrize("preset", PRESET_ORDER)
@pytest.mark.parametrize("intensity", [0.5, 1.0])
def test_every_preset_is_safe(worn, preset, intensity):
    s, a = worn
    digest = hashlib.sha256(s.data.tobytes()).hexdigest()
    r = enhance(s, a, EnhanceOptions(preset=preset, intensity=intensity))
    assert hashlib.sha256(s.data.tobytes()).hexdigest() == digest, "the source was modified"
    if r.no_action:
        return
    y = r.output.data
    assert y.shape == s.data.shape and r.output.sr == s.sr
    assert np.isfinite(y).all()
    assert not r.verification.failed(), r.verification.failed()
    assert true_peak(r.output).max() <= -1.0 + 0.05
    # Loudness-matched playback within 0.2 LU, and only by turning something down.
    played = (a.loudness.integrated + r.gain_original, r.after.loudness.integrated + r.gain_enhanced)
    assert abs(played[0] - played[1]) < 0.2
    assert max(r.gain_original, r.gain_enhanced) <= 0
    if r.plan.target_lufs is None:
        assert r.after.loudness.integrated <= a.loudness.integrated + 0.2
    for k in ORDER:
        if k != "mastering":
            assert r.plan.effective(k) <= r.plan.modules[k].safe_max + 1e-9


def test_full_intensity_is_not_everything_at_maximum(worn):
    plan, _ = make_plan(*worn, EnhanceOptions(preset="deep_bass", intensity=1.0))
    assert not all(plan.effective(k) > 0 for k in ORDER)
    assert min(plan.modules[k].safe_max for k in ORDER) < 1.0 or len(plan.active()) < len(ORDER) - 2


def test_balance_is_corrected_only_when_the_whole_song_leans(song44):
    """A tilted channel is a fault; an off-centre singer in a level mix is a choice."""
    a = analyze(store(song44 * [1.0, 10 ** (-1.5 / 20)]))
    plan, _ = make_plan(store(song44), a, EnhanceOptions())
    assert plan.modules["spatial"].params["balance"] == pytest.approx(-1.5, abs=0.4)
    a.stereo.balance_db = -0.05  # same centre, but the song as a whole is level
    plan, _ = make_plan(store(song44), a, EnhanceOptions())
    assert not plan.modules["spatial"].params.get("balance")


def test_no_treble_is_invented_where_the_music_already_fades():
    from scipy import signal

    n = 12 * SR
    noise = np.random.default_rng(3).standard_normal((n, 2)) * 0.05
    pink = signal.sosfilt(signal.butter(1, 2500, fs=SR, output="sos"), noise, axis=0)
    wall = signal.butter(18, 15500, fs=SR, output="sos")
    fading = signal.sosfiltfilt(signal.butter(3, 9500, fs=SR, output="sos"), pink, axis=0)
    chosen = {}
    for name, x in {"open": pink, "fading": fading}.items():
        a = analyze(store(signal.sosfiltfilt(wall, x, axis=0)))
        a.lossy.suspected, a.lossy.cutoff_hz, a.lossy.drop_db = True, 15500.0, 40.0
        chosen[name] = make_plan(store(x), a, EnhanceOptions(preset="lossy_repair"))[0].modules["extension"]
    assert chosen["open"].enabled
    assert not chosen["fading"].enabled and chosen["fading"].disabled_reason[0] == "skip.extension_steep"


def test_modules_switched_on_by_hand_act_or_say_so():
    """No dead switches: a module changes the sound, or the result says that it did not."""
    s = store(synth.song(6.0))
    a = analyze(s)
    for keys, acts in {("bass", "vocal", "high", "spatial", "warmth"): True, ("declip", "dehum", "extension"): False}.items():
        off = {k: ModuleOverride(enabled=k in keys) for k in ORDER if k != "mastering"}
        r = enhance(s, a, EnhanceOptions(preset="audiophile", overrides=off))
        assert set(keys) <= set(r.plan.active())
        assert {k: k in r.plan.audible() for k in keys} == dict.fromkeys(keys, acts)
        listed = {m["key"] for m in build_report(r)["modules"] if m["active"]}
        assert (set(keys) <= listed) is acts


def test_zero_intensity_changes_nothing(worn):
    s, a = worn
    plan, _ = make_plan(s, a, EnhanceOptions(preset="studio_master", intensity=0.0), calibrate=False)
    out = render(s, plan, [k for k in ORDER if k != "mastering"])
    np.testing.assert_array_equal(out.data, s.data)


def test_preview_equals_export(worn, result):
    """Same samples whatever the chunking, thread count or start position."""
    s, _ = worn
    chain = [k for k in ORDER if k != "mastering"]
    full = render(s, result.plan, chain, workers=4)
    one = render(s, result.plan, chain, workers=1)
    np.testing.assert_array_equal(full.data, one.data)
    a, b = 3 * SR + 777, 8 * SR + 13
    part = render(s, result.plan, chain, a, b)
    assert np.abs(part.data - full.data[a:b]).max() < 1e-5


def test_preview_render_is_matched(worn, result):
    s, a = worn
    span = predicted_preview(a, 6)
    assert 0 <= span[0] < span[1] <= a.duration + 1e-6
    out, go, ge = render_preview(s, a, result.plan, span)
    i, j = int(span[0] * SR), int(span[1] * SR)
    assert out.frames == s.frames and not out.data[:i].any() and not out.data[j:].any()
    level = [measure(q, i, j).integrated + g for q, g in ((s, go), (out, ge))]
    assert abs(level[0] - level[1]) < 0.2
    best = smart_preview(s, result.output, 1.0, a, 6)
    assert 5 <= best[1] - best[0] <= 10


def test_bypass_export_is_bit_identical(tmp_path, song44):
    from sonic_ultra.io import ExportSpec, export, load

    src = tmp_path / "in.wav"
    sf.write(src, song44, SR, "PCM_16")
    s, info = load(src)
    r = enhance(s, analyze(s, info), EnhanceOptions())
    rep = export(r.output, tmp_path / "out", ExportSpec("wav", 16), src, modified=not r.no_action)
    np.testing.assert_array_equal(sf.read(src, dtype="int16")[0], sf.read(rep.path, dtype="int16")[0])
    assert not rep.dithered


def test_manual_modules_and_limits(worn):
    s, a = worn
    off = {k: ModuleOverride(enabled=False) for k in ORDER}
    plan, _ = make_plan(s, a, EnhanceOptions(overrides=off))
    assert plan.is_bypass()
    hot = {"bass": ModuleOverride(enabled=True, strength=1.0, params={"depth": 6.0, "punch": 6.0, "max_boost": 6.0})}
    plan, found = make_plan(s, a, EnhanceOptions(overrides=hot, intensity=1.0))
    free, _ = make_plan(s, a, EnhanceOptions(overrides=hot, intensity=1.0, unlock_safety=True))
    assert plan.effective("bass") < 1.0 and any(f.module == "bass" and f.limiting for f in found)
    assert free.effective("bass") == 1.0


def test_target_loudness_is_reached_and_still_compared_fairly(worn):
    s, a = worn
    goal = a.loudness.integrated + 4
    r = enhance(s, a, EnhanceOptions(target_lufs=goal, max_gr=6.0))
    assert r.after.loudness.integrated == pytest.approx(goal, abs=0.3)
    assert r.gain_enhanced == pytest.approx(a.loudness.integrated - r.after.loudness.integrated, abs=0.05)


def test_reference_moves_tone_toward_target(worn):
    s, a = worn
    bright = store(synth.song(10.0, seed=5) + 0.05 * synth.pink(10 * SR)[:, None])
    ref = ReferenceProfile.from_analysis(analyze(bright), "ref")
    plan, _ = make_plan(s, a, EnhanceOptions(reference=ref, reference_amount=1.0), calibrate=False)
    keys = [q[0] for m in plan.modules.values() for q in m.reasons]
    assert "why.reference" in keys


@pytest.mark.parametrize("shape", [(0, 2), (1, 1), (3, 2), (5000, 1), (SR // 2, 2), (4 * SR, 1)])
def test_odd_inputs(shape):
    x = 0.2 * synth.rng().standard_normal(shape)
    s = store(x) if shape[0] else AudioStore(np.zeros(shape, np.float32), SR)
    r = enhance(s, analyze(s), EnhanceOptions(preset="studio_master", intensity=1.0))
    assert r.output.data.shape == shape and np.isfinite(r.output.data).all()


@pytest.mark.parametrize("sr", [22050, 48000, 96000, 192000])
def test_other_sample_rates(sr):
    x = synth.song(7.0, sr=sr) + 0.01 * synth.pink(7 * sr)[:, None]
    s = store(np.clip(x, -0.35, 0.35), sr)
    r = enhance(s, analyze(s), EnhanceOptions(preset="crystal_clear"))
    assert r.output.sr == sr and r.output.frames == s.frames
    assert r.no_action or not r.verification.failed()


def test_cancel_stops_quickly(worn):
    token = CancelToken()

    def stop(f, _stage):
        if f > 0.3:
            token.cancel()

    with pytest.raises(CancelledError):
        enhance(*worn, EnhanceOptions(preset="crystal_clear"), progress=Progress(stop, token))


def test_report_is_complete_and_honest(result, tmp_path):
    rep = build_report(result, "<b>song</b>.mp3")
    save_json(rep, tmp_path / "r.json")
    back = json.loads((tmp_path / "r.json").read_text("utf-8"))
    assert back["before"]["integrated"] == pytest.approx(result.before.loudness.integrated)
    assert back["after"]["true_peak"] == pytest.approx(result.after.true_peak_max)
    assert "score" not in json.dumps(back)
    html = to_html(rep)
    assert "<b>song</b>" not in html and html.count("<svg") == 3
    assert "http://" not in html and "https://" not in html  # opens without a network


def test_batch_survives_bad_files(tmp_path):
    from sonic_ultra.engine.batch import BatchItem, BatchOptions, collect, run_batch

    folder = tmp_path / "in"
    folder.mkdir()
    sf.write(folder / "a.wav", np.clip(synth.song(7.0), -0.3, 0.3), SR, "PCM_16")
    sf.write(folder / "b.wav", synth.song(7.0), SR, "PCM_16")
    (folder / "bad.mp3").write_text("not audio")
    (folder / "notes.txt").write_text("ignored")
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    items = [BatchItem(p) for p in collect([folder])]
    run_batch(items, BatchOptions(tmp_path / "out", write_report=True))
    states = {i.path.name: i.state for i in items}
    assert states == {"a.wav": "done", "b.wav": "kept", "bad.mp3": "failed"}
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    names = sorted(p.name for p in (tmp_path / "out").iterdir())
    assert names == ["a (SONIC ULTRA).html", "a (SONIC ULTRA).wav", "b (SONIC ULTRA).html"]


def test_cli(tmp_path, capsys):
    from sonic_ultra.cli import main

    src = tmp_path / "s.wav"
    sf.write(src, np.clip(synth.song(7.0), -0.3, 0.3), SR, "PCM_16")
    assert main(["--lang", "en", "analyze", str(src)]) == 0
    assert "LUFS" in capsys.readouterr().out
    assert main(["--lang", "ko", "--quiet", "enhance", str(src), "-o", str(tmp_path / "o"), "-f", "wav", "--bits", "16"]) == 0
    assert (tmp_path / "o" / "s (SONIC ULTRA).wav").exists()
    assert main(["enhance", str(tmp_path / "missing.wav")]) == 1
    assert main(["models"]) == 0


def test_cli_survives_a_terminal_without_hangul(tmp_path):
    """Windows gives redirected output an old code page; the title must not stop the job."""
    import os
    import subprocess
    import sys

    src = tmp_path / "노래 제목.wav"
    sf.write(src, np.clip(synth.song(4.0), -0.3, 0.3), SR, "PCM_16")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    r = subprocess.run([sys.executable, "-m", "sonic_ultra.cli", "--lang", "ko", "analyze", str(src)], env=env, capture_output=True)
    assert r.returncode == 0, r.stderr
    assert b"LUFS" in r.stdout


def test_every_text_exists_in_both_languages():
    import re
    from pathlib import Path

    from sonic_ultra.i18n.strings import STRINGS

    root = Path(__file__).parents[1] / "src" / "sonic_ultra"
    used = set()
    for f in root.rglob("*.py"):
        used |= set(re.findall(r'\btr\(\s*"([a-z_.0-9]+)"', f.read_text("utf-8")))
    import sonic_ultra.i18n  # noqa: F401  merges the window texts

    used |= {f"stem.{k}" for k in ("vocals", "drums", "bass", "other")}
    assert not {k for k in used if k not in STRINGS and not k.endswith(".")}
    holes = lambda t: sorted(re.findall(r"\{(\w+)", t))  # noqa: E731
    assert not [k for k, (ko, en) in STRINGS.items() if not ko or not en or holes(ko) != holes(en)]
