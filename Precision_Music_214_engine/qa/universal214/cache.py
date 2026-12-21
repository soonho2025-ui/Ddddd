"""Shared feature cache (spec 7.1): every common quantity is computed once per input and reused.
Each entry keeps the parameters it was computed with, so reuse only happens within the same validated scope."""
import hashlib
import time

import numpy as np

from . import k_spectral as ks, k_time as kt, k_pitch as kp, k_loud as kl


class FeatureCache:
    channel_mask = None
    def __init__(self, x, sr):
        self.x = np.asarray(x, float) if np.ndim(x) == 2 else np.asarray(x, float)[:, None]
        self.sr = int(sr)
        self.channel_mask = None   # WAVE_FORMAT_EXTENSIBLE dwChannelMask when the file carries one
        self.store = {}
        self.log = []          # (key, "miss"/"hit", seconds)
        self.hits = 0
        self.misses = 0

    def get(self, key, fn):
        if key in self.store:
            self.hits += 1
            self.log.append((repr(key), "hit", 0.0))
            return self.store[key]
        t0 = time.perf_counter()
        v = fn()
        dt = time.perf_counter() - t0
        self.store[key] = v
        self.misses += 1
        self.log.append((repr(key), "miss", round(dt, 4)))
        return v

    # ---- common features
    def mono(self):
        return self.get(("mono",), lambda: self.x.mean(1))

    def analysis_signal(self, max_sr=22050):
        """Mono signal decimated (integer factor, windowed-sinc) for pitch/rhythm analysis of high-rate input."""
        def f():
            m = self.mono()
            d = 1
            while self.sr // (d * 2) >= max_sr and self.sr % (d * 2) == 0:
                d *= 2
            if d == 1:
                return m, self.sr
            from . import k_process as kpr
            y = kpr.resample(m, self.sr, self.sr // d)
            return y, self.sr // d
        return self.get(("analysis_signal", max_sr), f)

    def stft(self, purpose="general"):
        n_fft, hop = ks.choose_resolution(self.sr, purpose)
        return self.get(("stft", n_fft, hop), lambda: (ks.stft(self.mono(), n_fft, hop), n_fft, hop))

    def magnitude(self, purpose="general"):
        S, n, h = self.stft(purpose)
        return self.get(("mag", n, h), lambda: (np.abs(S), n, h))

    def onset(self):
        def f():
            y, sr = self.analysis_signal()
            return kt.onset_strength(y, sr)
        return self.get(("onset",), f)

    def tempo(self):
        def f():
            env, rate = self.onset()
            t = kt.tempo(env, rate)
            y, sr = self.analysis_signal()
            return kt.metric_level(y, sr, t, rate)
        return self.get(("tempo",), f)

    def beats(self):
        def f():
            t = self.tempo()
            if not t.get("bpm"):
                return np.array([])
            env, rate = self.onset()
            return kt.beat_track(env, rate, t["bpm"])
        return self.get(("beats",), f)

    def f0(self):
        def f():
            y, sr = self.analysis_signal()
            return kp.yin(y, sr)
        return self.get(("yin",), f)

    def poly_notes(self, max_s=30):
        def f():
            y, sr = self.analysis_signal()
            return kp.poly_notes(y[: int(sr * max_s)], sr)
        return self.get(("poly_notes", max_s), f)

    def chord_segments(self, seg_s=0.5, max_s=30):
        def f():
            y, sr = self.analysis_signal()
            y = y[: int(sr * max_s)]
            notes, _ = self.poly_notes(max_s)
            return kp.chord_segments(notes, len(y) / sr, seg_s)
        return self.get(("chord_segments", seg_s, max_s), f)

    def chroma(self):
        def f():
            y, sr = self.analysis_signal()
            return kp.chroma(y, sr)
        return self.get(("chroma",), f)

    def loudness_blocks(self):
        return self.get(("lufs_blocks",), lambda: kl.loudness_blocks(self.x, self.sr))

    def integrated(self):
        def f():
            return kl.integrated_from_blocks(self.loudness_blocks())
        return self.get(("integrated",), f)

    def true_peak(self):
        return self.get(("true_peak",), lambda: kl.true_peak(self.x, self.sr))

    def true_peak_precise(self):
        return self.get(("true_peak_precise",), lambda: kl.true_peak_precise(self.x, self.sr))

    def hpss(self):
        def f():
            from . import k_process as kpr
            y, sr = self.analysis_signal()
            h, p = kpr.hpss(y, sr)
            return h, p, sr
        return self.get(("hpss",), f)

    def summary(self):
        return {"entries": len(self.store), "hits": self.hits, "misses": self.misses,
                "reuse_ratio": {"numerator": self.hits, "denominator": self.hits + self.misses},
                "log": self.log}


def signal_hash(x):
    a = np.ascontiguousarray(np.asarray(x, np.float64))
    return hashlib.sha256(a.tobytes() + str(a.shape).encode()).hexdigest()


class StemCache(FeatureCache):
    """Cache for a multistem input: the mix is analysed as usual, stems are kept for inter-stem techs."""

    def __init__(self, stems, sr):
        L = max(len(s) for s in stems)
        st = [np.pad(np.asarray(s, float) if np.ndim(s) == 2 else np.asarray(s, float)[:, None],
                     ((0, L - len(s)), (0, 0))) for s in stems]
        self.stems = st
        mix = sum(s.mean(1) for s in st)[:, None]
        super().__init__(mix, sr)

    def stem_delays(self):
        def f():
            ref = self.stems[0].mean(1)
            out = []
            for k, s in enumerate(self.stems[1:], 1):
                r = kt.gcc_phat(ref, s.mean(1), self.sr, 0.05)
                out.append({"stem": k, "delay_samples": r["delay_samples"], "confidence": r["confidence"]})
            return {"reference": 0, "delays": out}
        return self.get(("stem_delays",), f)

    def stem_masking(self):
        def f():
            out = []
            for i in range(len(self.stems)):
                for j in range(len(self.stems)):
                    if i != j:
                        smr, frac = ks.masking_ratio(self.stems[i].mean(1)[: self.sr * 20], self.stems[j].mean(1)[: self.sr * 20], self.sr)
                        out.append({"target": i, "masker": j, "masked_band_fraction": frac})
            return {"pairs": out}
        return self.get(("stem_masking",), f)

    def stem_masking_tv(self):
        """Frame-aligned (time-varying, tonality-aware) inter-stem masking, first 20 s."""
        def f():
            out = []
            n = self.sr * 20
            for i in range(len(self.stems)):
                for j in range(len(self.stems)):
                    if i != j:
                        smr, frac, info = ks.masking_ratio_frames(self.stems[i].mean(1)[:n], self.stems[j].mean(1)[:n], self.sr)
                        out.append({"target": i, "masker": j, "masked_cell_fraction": frac,
                                    "median_smr_db": float(np.median(smr))})
            return {"pairs": out, "model": "Johnston tonality offset, power-sum spreading, Terhardt ATH",
                    "assumed_spl_of_full_scale_sine_db": 96.0}
        return self.get(("stem_masking_tv",), f)


def _stem_delays_single(self):
    """For a single multichannel input the channel pair plays the role of two stems."""
    def f():
        if self.x.shape[1] < 2:
            return {"delays": []}
        r = kt.gcc_phat(self.x[: self.sr * 30, 0], self.x[: self.sr * 30, 1], self.sr, 0.02)
        return {"reference": "channel 0", "delays": [{"channel": 1, "delay_samples": r["delay_samples"], "confidence": r["confidence"]}]}
    return self.get(("stem_delays",), f)


FeatureCache.stem_delays = _stem_delays_single
