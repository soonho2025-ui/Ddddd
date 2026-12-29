"""Runs all analysers on one file and gathers their results."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from ..core.audio import AudioStore
from ..core.job import Progress
from ..io.decoder import MediaInfo
from . import defects, loudness, musical, spectral


@dataclass
class Analysis:
    info: MediaInfo | None
    sr: int
    channels: int
    duration: float
    loudness: loudness.LoudnessResult
    true_peak: np.ndarray  # dBTP per channel
    sample_peak: np.ndarray  # dBFS per channel
    spectral: spectral.SpectralFeatures
    time: musical.TimeFeatures
    clipping: defects.ClippingResult
    clicks: defects.ClickResult
    hum: defects.HumResult
    noise: defects.NoiseResult
    lossy: defects.LossyResult
    dynamics: musical.DynamicsResult
    stereo: musical.StereoResult
    tone: musical.ToneResult
    masking: dict[str, float]
    vocal: float
    sections: list[musical.Section]
    profile: musical.ProfileResult

    @property
    def true_peak_max(self) -> float:
        return float(self.true_peak.max())

    @property
    def silent(self) -> bool:
        return self.loudness.integrated <= loudness.ABSOLUTE_GATE


def analyze(store: AudioStore, info: MediaInfo | None = None, progress: Progress | None = None) -> Analysis:
    """Full analysis. Independent detectors run in parallel threads."""
    progress = progress or Progress()
    cancel = progress.cancel
    quiet = Progress(cancel=cancel)
    with ThreadPoolExecutor(4) as pool:
        f_loud = pool.submit(loudness.measure, store, 0, None, quiet)
        f_tp = pool.submit(loudness.true_peak, store, quiet)
        f_time = pool.submit(musical.time_features, store, quiet)
        f_clip = pool.submit(defects.detect_clipping, store, quiet)
        feat = spectral.extract(store, progress.sub(0.0, 0.55))
        f_hum = pool.submit(defects.detect_hum, store, quiet)
        f_noise = pool.submit(defects.estimate_noise, feat)
        clicks = defects.detect_clicks(store, progress.sub(0.55, 0.85))
        loud, tp, tf = f_loud.result(), f_tp.result(), f_time.result()
        clipping, hum, noise = f_clip.result(), f_hum.result(), f_noise.result()
    progress.report(0.88)
    lossy = defects.detect_lossy(feat, bool(info and info.lossy_codec))
    dyn = musical.dynamics(store, tf, loud, float(tp.max()))
    st = musical.stereo(store, tf, feat)
    tn = musical.tone(feat, tf)
    is_stereo = st.is_stereo and not st.dual_mono
    mask = musical.masking(feat, tf, is_stereo)
    vocal = musical.vocal_likelihood(feat, is_stereo)
    progress.report(0.94)
    secs = musical.sections(feat, loud, store.duration)
    prof = musical.profile(feat, tn, dyn, loud, st, vocal)
    progress.report(1.0)
    return Analysis(
        info=info, sr=store.sr, channels=store.channels, duration=store.duration,
        loudness=loud, true_peak=tp, sample_peak=loudness.sample_peak(store),
        spectral=feat, time=tf, clipping=clipping, clicks=clicks, hum=hum, noise=noise, lossy=lossy,
        dynamics=dyn, stereo=st, tone=tn, masking=mask, vocal=vocal, sections=secs, profile=prof,
    )  # fmt: skip
