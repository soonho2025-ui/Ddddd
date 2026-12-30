"""Stem separation around a stand-in model. The pretrained networks are tested apart (docs/TESTING.md)."""

import sys
import types

import numpy as np
import pytest
import synth
from scipy import signal

from sonic_ultra.ai import runtime
from sonic_ultra.ai.separate import separate
from sonic_ultra.analysis.analyzer import analyze
from sonic_ultra.core import AudioStore
from sonic_ultra.core.errors import CancelledError, ModelUnavailableError
from sonic_ultra.core.job import CancelToken, Progress
from sonic_ultra.engine.enhancer import EnhanceOptions, enhance
from sonic_ultra.engine.planner import build_plan

SR = 44100


class BandSplit:
    """Splits by frequency: the stems are known and add up to the mix."""

    sources = ("drums", "bass", "other", "vocals")
    segment = 3 * SR
    device = "cpu"

    def __init__(self, share=1.0):
        self.share = share

    def run(self, x):
        low = signal.sosfiltfilt(signal.butter(2, 150, "low", fs=SR, output="sos"), x, axis=-1)
        high = signal.sosfiltfilt(signal.butter(2, 5000, "high", fs=SR, output="sos"), x, axis=-1)
        rest = x - low - high
        return (np.stack([high, low, 0.3 * rest, 0.7 * rest]) * self.share).astype(np.float32)


def store(x, sr=SR):
    return AudioStore(np.asarray(x, np.float32).reshape(len(x), -1), sr)


@pytest.mark.parametrize(("sr", "channels"), [(44100, 2), (48000, 2), (44100, 1)])
def test_stems_add_up_to_the_song(sr, channels):
    s = store(synth.song(8.0, sr=sr)[:, :channels], sr)
    stems = separate(s, BandSplit(), "test")
    total = sum(np.asarray(stems.stores[k].data, np.float64) for k in stems.stores)
    assert total.shape == s.data.shape
    song = np.asarray(s.data, np.float64)
    if sr != SR:  # the models work at 44.1 kHz and cannot see anything above 22 kHz
        audible = signal.butter(12, 20000, fs=sr, output="sos")
        song, total = (signal.sosfiltfilt(audible, q, axis=0) for q in (song, total))
    assert synth.sdr(song, total) > (100 if sr == SR else 55)  # chunk borders leave no seam
    assert stems.quality.usable
    stems.close()


def test_poor_separation_is_not_used():
    s = store(synth.song(8.0))
    stems = separate(s, BandSplit(share=0.3), "bad")
    assert not stems.quality.usable and not stems.quality.has("vocals")
    a = analyze(s)
    r = enhance(s, a, EnhanceOptions(preset="vocal_focus", use_stems=True), stems)
    assert "stems" not in r.plan.active()
    stems.close()


def test_separated_voice_outranks_the_estimate():
    from sonic_ultra.ai.separate import StemQuality

    a = analyze(store(synth.song(8.0)))
    a.vocal, a.tone.harshness_p90 = 0.1, -8.0

    def presence(db):
        q = StemQuality(-40.0, {"vocals": db, "other": -1.0}, {"vocals": 0.1, "other": 0.1})
        stems = types.SimpleNamespace(quality=q)
        return build_plan(a, "vocal_focus", 0.5, stems).modules["vocal"].params["presence"]

    guess = build_plan(a, "vocal_focus").modules["vocal"].params["presence"]
    assert presence(-3.0) > 1.5 * guess
    assert presence(-60.0) <= guess


def test_invalid_model_output_is_refused():
    class Broken(BandSplit):
        def run(self, x):
            return super().run(x) * np.nan

    with pytest.raises(ModelUnavailableError):
        separate(store(synth.song(4.0)), Broken())


def test_cancel():
    token = CancelToken()
    with pytest.raises(CancelledError):
        separate(store(synth.song(12.0)), BandSplit(), progress=Progress(lambda f, _s: f > 0.2 and token.cancel(), token))


def test_everything_works_without_a_model(monkeypatch):
    monkeypatch.setattr(runtime, "installed", lambda _c: False)
    assert runtime.best_model() is None
    assert all(runtime.status(c) == "install" for c in runtime.MODELS.values())
    with pytest.raises(ModelUnavailableError):
        runtime.download(next(iter(runtime.MODELS.values())))


def test_download_falls_back_to_the_authors_and_can_be_cancelled(monkeypatch, tmp_path):
    """Blocked hub, then the authors' server; a wrong or half file never counts as a model."""
    import hashlib
    import sys

    weights = b"weights" * 200_000
    good = hashlib.sha256(weights).hexdigest()[:8]
    remote = tmp_path / "remote"
    remote.mkdir()
    (remote / "files.txt").write_text("")
    (remote / "htdemucs.yaml").write_text("models: ['abc']")
    source = tmp_path / "server" / f"abc-{good}.th"
    source.parent.mkdir()

    def check(path, checksum):
        if hashlib.sha256(path.read_bytes()).hexdigest()[: len(checksum)] != checksum:
            raise RuntimeError("Invalid checksum")

    def module(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, m)

    module("demucs")
    module("demucs.hf", DEFAULT_NAMESPACE="n", hf_repo_name=lambda n: n)
    module("demucs.pretrained", REMOTE_ROOT=remote, _parse_remote_files=lambda _p: {"abc": source.as_uri()})
    module("demucs.repo", check_checksum=check)

    def blocked(*_a):
        raise OSError("403")

    monkeypatch.setattr(runtime, "installed", lambda _c: True)
    monkeypatch.setattr(runtime, "_from_hub", blocked)
    monkeypatch.setattr(runtime, "user_cache_dir", lambda: tmp_path / "cache")
    monkeypatch.delenv("SONIC_ULTRA_DEMUCS_DIR", raising=False)
    card = runtime.MODELS["htdemucs"]

    source.write_bytes(weights[:-5])
    with pytest.raises(ModelUnavailableError):
        runtime.download(card)
    assert runtime.local_repo("htdemucs") is None

    source.write_bytes(weights)
    token = CancelToken()
    with pytest.raises(CancelledError):
        runtime.download(card, Progress(lambda f, _s: f > 0.4 and token.cancel(), token))
    assert runtime.local_repo("htdemucs") is None

    seen = []
    runtime.download(card, Progress(lambda f, _s: seen.append(f)))
    assert runtime.local_repo("htdemucs") == tmp_path / "cache" / "demucs"
    assert len(seen) > 2
    assert not list((tmp_path / "cache").rglob("*.part"))
    assert runtime.local_repo("htdemucs_ft") is None


@pytest.mark.parametrize("breaks", ["opening", "running"])
def test_onnx_falls_back_to_the_cpu(monkeypatch, breaks):
    """CoreML refused the network on a real Mac; separation must still work there."""
    from sonic_ultra.ai.separate import OnnxDemucs

    class Session:
        def __init__(self, path, providers):
            self.first = providers[0]
            if breaks == "opening" and self.first != "CPUExecutionProvider":
                raise RuntimeError("Error compiling model")

        def run(self, names, feed):
            if self.first != "CPUExecutionProvider":
                raise RuntimeError("out of memory")
            return [np.stack([feed["mix"][0]] * 4)[None]]

    info = types.SimpleNamespace(sources=BandSplit.sources, filename_fp32="x.onnx")
    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(InferenceSession=Session))
    monkeypatch.setitem(sys.modules, "demucs_onnx", types.ModuleType("demucs_onnx"))
    monkeypatch.setitem(sys.modules, "demucs_onnx._hub", types.SimpleNamespace(MODEL_REGISTRY={"htdemucs": info}))
    monkeypatch.setattr(runtime, "onnx_file", lambda name: "x.onnx")
    model = OnnxDemucs(device="CUDAExecutionProvider")
    assert model.run(np.ones((2, 8))).shape == (4, 2, 8)
    assert model.device == "cpu"
