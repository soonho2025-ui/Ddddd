"""Stem separation around a stand-in model. The pretrained networks are tested apart (docs/TESTING.md)."""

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
