"""Musical and perceptual descriptors: tone balance, dynamics, stereo, structure."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d, uniform_filter1d

from ..core.audio import AudioStore
from ..core.job import Progress
from ..dsp.bands import smooth_octaves
from ..dsp.filters import butter_sos
from .loudness import LoudnessResult
from .spectral import SpectralFeatures, third_octave

ZONES = (
    ("sub", 20, 60), ("bass", 60, 150), ("lowmid", 150, 400), ("mid", 400, 2000),
    ("presence", 2000, 5000), ("brilliance", 5000, 10000), ("air", 10000, 20000),
)  # fmt: skip


def _db(p):
    return 10 * np.log10(np.maximum(p, 1e-20))


# --- time-domain energies --------------------------------------------------


@dataclass
class TimeFeatures:
    """Energies on a 256-sample (at 44.1 kHz) grid plus the overview waveform."""

    hop: int
    energy: np.ndarray  # broadband mean square
    energy_low: np.ndarray  # below 150 Hz
    energy_high: np.ndarray  # above 4 kHz
    energy_sub: np.ndarray  # below 16 Hz
    ll: np.ndarray
    rr: np.ndarray
    lr: np.ndarray
    low_ll: np.ndarray
    low_rr: np.ndarray
    low_lr: np.ndarray
    wave_min: np.ndarray
    wave_max: np.ndarray
    dc: np.ndarray


def time_features(store: AudioStore, progress: Progress | None = None) -> TimeFeatures:
    progress = progress or Progress()
    sr = store.sr
    hop = 256 * max(1, int(round(sr / 44100)))
    n = store.frames // hop
    sos_lo = butter_sos(4, 150.0, "lowpass", sr)
    sos_hi = butter_sos(4, 4000.0, "highpass", sr)
    sos_sub = butter_sos(6, 16.0, "lowpass", sr)
    zs = np.zeros((sos_sub.shape[0], store.channels, 2))
    zl = np.zeros((sos_lo.shape[0], store.channels, 2))
    zh = np.zeros((sos_hi.shape[0], store.channels, 2))
    out = {k: np.zeros(n) for k in ("e", "lo", "hi", "sub", "ll", "rr", "lr", "bll", "brr", "blr", "mn", "mx")}
    dc = np.zeros(store.channels)
    step = hop * 2048
    for a in range(0, n * hop, step):
        b = min(n * hop, a + step)
        x = store.data[a:b].T.astype(np.float64)
        dc += x.sum(axis=1)
        lo, zl = signal.sosfilt(sos_lo, x, axis=-1, zi=zl)
        hi, zh = signal.sosfilt(sos_hi, x, axis=-1, zi=zh)
        sub, zs = signal.sosfilt(sos_sub, x, axis=-1, zi=zs)
        i, j = a // hop, b // hop

        def m(v):
            return v.reshape(-1, hop).mean(axis=1)

        le, ri = x[0], x[-1]
        out["ll"][i:j], out["rr"][i:j], out["lr"][i:j] = m(le * le), m(ri * ri), m(le * ri)
        out["bll"][i:j], out["brr"][i:j] = m(lo[0] ** 2), m(lo[-1] ** 2)
        out["blr"][i:j] = m(lo[0] * lo[-1])
        out["hi"][i:j] = m((hi**2).mean(axis=0))
        out["sub"][i:j] = m((sub**2).mean(axis=0))
        mono = x.reshape(store.channels, -1, hop)
        out["mn"][i:j], out["mx"][i:j] = mono.min(axis=(0, 2)), mono.max(axis=(0, 2))
        progress.report(b / (n * hop))
    out["e"] = 0.5 * (out["ll"] + out["rr"])
    out["lo"] = 0.5 * (out["bll"] + out["brr"])
    return TimeFeatures(
        hop, out["e"], out["lo"], out["hi"], out["sub"], out["ll"], out["rr"], out["lr"], out["bll"], out["brr"], out["blr"],
        out["mn"].astype(np.float32), out["mx"].astype(np.float32), dc / max(1, n * hop),
    )  # fmt: skip


# --- dynamics --------------------------------------------------------------


@dataclass
class DynamicsResult:
    dr: float = 0.0  # DR14-style: peak over the loudest 20 % RMS
    crest_db: float = 0.0
    plr: float = 0.0  # true peak to loudness ratio
    attack_contrast_db: float = 0.0  # how far onsets rise over what follows
    onset_rate: float = 0.0  # onsets per second
    over_compressed: bool = False


def dynamics(store: AudioStore, tf: TimeFeatures, loud: LoudnessResult, true_peak_db: float) -> DynamicsResult:
    res = DynamicsResult()
    block = 3 * store.sr
    drs = []
    for c in range(store.channels):
        rms, peaks = [], []
        for a in range(0, store.frames, block):
            x = np.asarray(store.data[a : a + block, c], dtype=np.float64)
            if x.size < store.sr // 2:
                continue
            rms.append(np.sqrt(2 * np.mean(x**2)))
            peaks.append(np.abs(x).max())
        if not rms or max(rms) < 1e-6:
            continue
        rms = np.sort(rms)[::-1]
        peaks = np.sort(peaks)[::-1]
        top = rms[: max(1, len(rms) // 5)]
        drs.append(20 * np.log10(peaks[min(1, len(peaks) - 1)] / np.sqrt(np.mean(top**2)) + 1e-9))
    res.dr = float(np.mean(drs)) if drs else 0.0
    mean = tf.energy.mean() if tf.energy.size else 0.0
    peak = max(float(np.abs(tf.wave_max).max(initial=0)), float(np.abs(tf.wave_min).max(initial=0)))
    res.crest_db = float(20 * np.log10(max(peak, 1e-9)) - _db(mean))
    res.plr = float(true_peak_db - loud.integrated)

    rate = store.sr / tf.hop
    on = onsets(tf.energy, rate)
    res.onset_rate = on.size / max(store.duration, 1e-3)
    if on.size >= 4:
        a, b = int(0.03 * rate), int(0.15 * rate)
        contrast = []
        for i in on:
            tail = tf.energy[i + a : i + b]
            if tail.size:
                contrast.append(_db(tf.energy[i : i + a].max()) - _db(tail.mean()))
        res.attack_contrast_db = float(np.median(contrast)) if contrast else 0.0
    res.over_compressed = bool(res.plr < 8.5 and res.dr < 7.0)
    return res


def onsets(energy: np.ndarray, rate: float) -> np.ndarray:
    """Frames where energy rises at least 5 dB above the preceding 60 ms."""
    if energy.size < 20:
        return np.zeros(0, int)
    e = _db(energy)
    w = max(2, int(0.06 * rate))
    prev = np.roll(uniform_filter1d(e, w), w // 2 + 1)
    rise = e - prev
    floor = np.percentile(e, 95) - 30
    peaks, _ = signal.find_peaks(np.where(e > floor, rise, 0.0), height=5.0, distance=max(1, int(0.08 * rate)))
    return peaks


# --- stereo ----------------------------------------------------------------


@dataclass
class StereoResult:
    is_stereo: bool = True
    dual_mono: bool = False
    correlation: float = 1.0
    correlation_low5: float = 1.0  # 5th percentile over 100 ms windows
    low_correlation: float = 1.0  # below 150 Hz
    balance_db: float = 0.0  # right minus left, whole programme
    center_offset_db: float = 0.0  # level offset of centre-panned content
    center_confidence: float = 0.0
    side_ratio_db: float = -60.0
    side_by_zone: dict[str, float] = field(default_factory=dict)
    mono_loss_db: float = 0.0  # level change when folded to mono (0 = none, -3 = uncorrelated)
    corr_curve: np.ndarray = field(default_factory=lambda: np.zeros(0))


def _windowed(v: np.ndarray, w: int) -> np.ndarray:
    n = v.size // w
    return v[: n * w].reshape(n, w).sum(axis=1) if n else v.sum(keepdims=True)


def stereo(store: AudioStore, tf: TimeFeatures, feat: SpectralFeatures) -> StereoResult:
    res = StereoResult(is_stereo=store.channels == 2)
    if store.channels != 2:
        return res
    ll, rr, lr = tf.ll.sum(), tf.rr.sum(), tf.lr.sum()
    if ll + rr <= 0:
        return res
    res.dual_mono = bool(ll + rr - 2 * lr < 1e-9 * (ll + rr))
    if ll > 0 and rr > 0:
        res.correlation = float(lr / np.sqrt(ll * rr))
    w = max(1, int(0.1 * store.sr / tf.hop))
    a, b, c = _windowed(tf.ll, w), _windowed(tf.rr, w), _windowed(tf.lr, w)
    loud = (a + b) > 0.01 * np.percentile(a + b, 95)
    corr = np.where(a * b > 0, c / np.sqrt(np.maximum(a * b, 1e-30)), 1.0)
    res.corr_curve = corr.astype(np.float32)
    if loud.any():
        res.correlation_low5 = float(np.percentile(corr[loud], 5))
    bl, br, bx = tf.low_ll.sum(), tf.low_rr.sum(), tf.low_lr.sum()
    if bl > 0 and br > 0 and (bl + br) > 1e-4 * (ll + rr):
        res.low_correlation = float(bx / np.sqrt(bl * br))
    res.balance_db = float(_db(rr) - _db(ll)) if min(ll, rr) > 0 else 60.0 * np.sign(rr - ll)
    res.side_ratio_db = float(_db((ll + rr - 2 * lr) / 4) - _db((ll + rr + 2 * lr) / 4 + 1e-20))
    res.side_ratio_db = max(-60.0, min(60.0, res.side_ratio_db))
    res.mono_loss_db = float(max(-60.0, _db((ll + rr + 2 * lr) / 2) - _db(ll + rr)))
    for name, lo, hi in ZONES:
        sel = (feat.centres >= lo) & (feat.centres < hi)
        if sel.any():
            m, s = feat.band_mid[:, sel].sum(), feat.band_side[:, sel].sum()
            res.side_by_zone[name] = float(np.clip(_db(s) - _db(m), -60, 60))

    # Where is the phantom centre? Take cells whose channels are almost
    # identical in phase and look at their level ratio. Panned instruments
    # scatter; a channel imbalance shifts the whole cluster.
    sel = (feat.centres > 150) & (feat.centres < 5000)
    pl, pr, px = feat.band_l[:, sel], feat.band_r[:, sel], feat.band_x[:, sel]
    e = pl + pr
    coh = px / np.sqrt(np.maximum(pl * pr, 1e-30))
    use = (coh > 0.97) & (e > 0.02 * np.percentile(e, 98))
    if use.sum() > 200:
        ild = (_db(pr) - _db(pl))[use]
        hist, edges = np.histogram(ild, bins=121, range=(-6.05, 6.05), weights=np.sqrt(e[use]))
        hist = gaussian_filter1d(hist.astype(float), 3)
        i = int(np.argmax(hist))
        res.center_offset_db = float(0.5 * (edges[i] + edges[i + 1]))
        near = np.abs(ild - res.center_offset_db) < 0.75
        res.center_confidence = float(np.clip((near.mean() - 0.3) / 0.4, 0, 1))
    return res


# --- tone ------------------------------------------------------------------


@dataclass
class ToneResult:
    third_freqs: np.ndarray = field(default_factory=lambda: np.zeros(0))
    third_db: np.ndarray = field(default_factory=lambda: np.zeros(0))  # dBFS per band
    zone_share: dict[str, float] = field(default_factory=dict)  # percent of energy
    slope_db_oct: float = 0.0  # 100 Hz .. 10 kHz, per third-octave band
    # (frequency, excess dB, persistence 0..1, bandwidth in octaves)
    resonances: list[tuple[float, float, float, float]] = field(default_factory=list)
    harshness_db: float = 0.0  # 2.5-6.5 kHz over 300-2000 Hz, loudest frames
    harshness_p90: float = 0.0
    harshness_p50: float = 0.0
    sibilance_p99: float = 0.0  # 5-10 kHz over 800-3500 Hz (mid), dB
    sibilance_p75: float = 0.0
    sibilance_freq: float = 7000.0
    sibilance_events_per_min: float = 0.0
    boom_freq: float = 0.0
    boom_excess_db: float = 0.0
    subsonic_db: float = -120.0  # below 16 Hz relative to the whole programme
    band_p90: np.ndarray = field(default_factory=lambda: np.zeros(0))  # dynamic EQ reference
    masking: dict[str, float] = field(default_factory=dict)


def _zone_energy(feat: SpectralFeatures, p: np.ndarray, lo: float, hi: float) -> np.ndarray:
    sel = (feat.centres >= lo) & (feat.centres < hi)
    return p[:, sel].sum(axis=1)


def band_excess(centres: np.ndarray, band_db: np.ndarray) -> np.ndarray:
    """How far each band sticks out of its surroundings (2 octaves, itself excluded)."""
    return band_db - smooth_octaves(centres, band_db, 1.6, exclude=0.25)


def tone(feat: SpectralFeatures, tf: TimeFeatures) -> ToneResult:
    res = ToneResult()
    f, p = feat.freqs, feat.ltas
    res.third_freqs, res.third_db = third_octave(f, p)
    total = p[(f >= 20) & (f < 20000)].sum() + 1e-20
    res.zone_share = {n: float(100 * p[(f >= a) & (f < b)].sum() / total) for n, a, b in ZONES}
    sel = (res.third_freqs >= 100) & (res.third_freqs <= 10000)
    if sel.sum() > 3:
        res.slope_db_oct = float(np.polyfit(np.log2(res.third_freqs[sel]), res.third_db[sel], 1)[0])
    if tf.energy.sum() > 0:
        res.subsonic_db = float(_db(tf.energy_sub.sum() / tf.energy.sum()))

    avg = feat.band_avg
    energy = avg.sum(axis=1)
    loud = energy > 0.05 * np.percentile(energy, 95)
    if loud.sum() < 8:
        res.band_p90 = np.full(feat.centres.size, 6.0)
        return res

    # Harshness and sibilance are ratios, so they do not depend on level.
    presence = _db(_zone_energy(feat, avg, 2500, 6500)) - _db(_zone_energy(feat, avg, 300, 2000))
    res.harshness_p50, res.harshness_p90 = (float(v) for v in np.percentile(presence[loud], [50, 90]))
    res.harshness_db = float(np.average(presence[loud], weights=energy[loud]))
    mid = feat.band_mid
    sib_band = _zone_energy(feat, mid, 5000, 10000)
    sib = _db(sib_band) - _db(_zone_energy(feat, mid, 800, 3500))
    active = sib_band > 10 ** (-6.0)  # above -60 dBFS
    if (active & loud).sum() > 8:
        use = active & loud
        res.sibilance_p75, res.sibilance_p99 = (float(v) for v in np.percentile(sib[use], [75, 99]))
        thr = max(-1.0, res.sibilance_p75 + 9.0)
        hits = (sib > thr) & active
        edges = np.flatnonzero(np.diff(hits.astype(int)) == 1)
        res.sibilance_events_per_min = float(edges.size * 60 * feat.frame_rate / max(1, sib.size))
        zone = (feat.centres >= 4500) & (feat.centres < 11000)
        spec = mid[hits][:, zone].mean(axis=0) if hits.any() else mid[use][:, zone].mean(axis=0)
        res.sibilance_freq = float(np.average(feat.centres[zone], weights=spec + 1e-20))

    # Resonances: ridges of the spectrum that persist whatever is being played.
    # A sustained note looks similar but is a line as thin as the analysis window
    # allows, while a resonance colours a band. The width test separates them and
    # needs fine relative resolution, so nothing below 900 Hz is ever reported.
    top = min(12000.0, feat.sr * 0.45)
    ref = np.geomspace(900, top, int(24 * np.log2(top / 900)))
    half = 2 ** (1 / 48)
    lo = np.searchsorted(f, ref / half)
    hi = np.maximum(np.searchsorted(f, ref * half), lo + 1)
    blocks = feat.blocks.mean(axis=0)
    live = blocks.sum(axis=1) > 0.05 * np.percentile(blocks.sum(axis=1), 95)
    if live.sum() >= 12:
        cum = np.concatenate([np.zeros((live.sum(), 1)), np.cumsum(blocks[live], axis=1, dtype=np.float64)], axis=1)
        fine = _db((cum[:, hi] - cum[:, lo]) / (hi - lo))
        excess = fine - smooth_octaves(ref, fine, 0.9, exclude=0.09)
        mean = np.median(excess, axis=0)
        persistence = (excess > 3.0).mean(axis=0)
        spec = np.median(_db(blocks[live]), axis=0)
        peaks, _ = signal.find_peaks(mean, height=5.0, distance=4)
        for i in peaks:
            k = lo[i] + int(np.argmax(spec[lo[i] : hi[i]]))
            left = right = k
            while left > 0 and spec[left - 1] > spec[k] - 5:
                left -= 1
            while right < f.size - 1 and spec[right + 1] > spec[k] - 5:
                right += 1
            width_oct = float(np.log2(f[right] / max(f[left], 1.0))) if left else 0.0
            if persistence[i] >= 0.75 and right - left >= 5 and 1 / 40 <= width_oct <= 0.4:
                res.resonances.append((float(ref[i]), float(mean[i]), float(persistence[i]), width_oct))
        res.resonances.sort(key=lambda q: -q[1])
        res.resonances = res.resonances[:6]

    ex = band_excess(feat.centres, _db(avg[loud]))
    res.band_p90 = np.percentile(ex, 90, axis=0)

    # Boom: a bump between 70 and 280 Hz that stands out in nearly every
    # stretch of three seconds. A bass line in one key does not.
    w = max(1, int(3 * feat.frame_rate))
    m = avg.shape[0] // w
    if m >= 6:
        seg = avg[: m * w].reshape(m, w, -1).mean(axis=1)
        seg = _db(seg[seg.sum(axis=1) > 0.05 * np.percentile(seg.sum(axis=1), 95)])
        wide = seg - smooth_octaves(feat.centres, seg, 2.4, exclude=0.4)
        wide = gaussian_filter1d(wide, 1.0, axis=1)
        steady = np.percentile(wide, 25, axis=0)
        zone = np.flatnonzero((feat.centres > 70) & (feat.centres < 290))
        i = zone[int(np.argmax(steady[zone]))]
        if steady[i] > 0:
            res.boom_freq, res.boom_excess_db = float(feat.centres[i]), float(steady[i])
    return res


def masking(feat: SpectralFeatures, tf: TimeFeatures, is_stereo: bool) -> dict[str, float]:
    """Energy ratios that indicate masking, estimated from the stereo mix alone.

    Without separated stems nobody can measure true voice-to-accompaniment
    masking. What the mix does reveal: centre versus side energy where speech
    is intelligible, low-mid build-up under the presence range, and how much
    steady bass sits under the kick.
    """
    out: dict[str, float] = {}
    energy = feat.band_avg.sum(axis=1)
    loud = energy > 0.05 * np.percentile(energy, 95)
    if loud.sum() < 8:
        return out
    if is_stereo:
        m = _db(_zone_energy(feat, feat.band_mid, 1000, 4000)[loud])
        s = _db(_zone_energy(feat, feat.band_side, 1000, 4000)[loud])
        out["center_to_side_db"] = float(np.median(m - s))
        out["center_masked_pct"] = float(100 * np.mean(m - s < 3.0))
    a = _db(_zone_energy(feat, feat.band_avg, 200, 500)[loud])
    b = _db(_zone_energy(feat, feat.band_avg, 1000, 4000)[loud])
    out["mud_to_presence_db"] = float(np.median(a - b))
    rate = feat.sr / tf.hop
    on = onsets(tf.energy_low, rate)
    if on.size >= 6:
        w = int(0.05 * rate)
        hit = np.array([tf.energy_low[i : i + w].mean() for i in on])
        gap = np.array([tf.energy_low[max(0, i - 2 * w) : max(1, i - w // 2)].mean() for i in on])
        out["kick_over_bass_db"] = float(np.median(_db(hit) - _db(gap)))
    return out


def vocal_likelihood(feat: SpectralFeatures, is_stereo: bool) -> float:
    """0..1 estimate that a centred voice or lead is present (heuristic).

    Voices sit in the centre, fill 300-3400 Hz and fluctuate at syllable rate.
    """
    sel = (feat.centres > 300) & (feat.centres < 3400)
    mid = feat.band_mid[:, sel].sum(axis=1)
    if mid.size < 64 or mid.max() <= 0:
        return 0.0
    share = mid.sum() / (feat.band_avg.sum() + 1e-20)
    env = _db(mid + 1e-12)
    env = env - uniform_filter1d(env, int(2 * feat.frame_rate))
    spec = np.abs(np.fft.rfft(env * np.hanning(env.size))) ** 2
    f = np.fft.rfftfreq(env.size, 1 / feat.frame_rate)
    syll = spec[(f > 1.5) & (f < 7)].sum() / (spec[(f > 0.3) & (f < 10)].sum() + 1e-12)
    centred = 1.0
    if is_stereo:
        side = feat.band_side[:, sel].sum()
        centred = float(np.clip((_db(mid.sum()) - _db(side) + 1) / 9, 0, 1))
    return float(np.clip(share * 2.2, 0, 1) * np.clip((syll - 0.35) / 0.35, 0, 1) * centred)


# --- structure -------------------------------------------------------------


@dataclass
class Section:
    start: float
    end: float
    label: str  # intro | verse | chorus | climax | bridge | outro
    loudness: float
    harshness: float
    low_ratio: float  # energy below 150 Hz over the rest, dB
    density: float  # onset flux


def sections(feat: SpectralFeatures, loud: LoudnessResult, duration: float) -> list[Section]:
    """Split at spectral/energy novelty and label by level and position.

    Labels are structural guesses from loudness and position, not lyrics-aware
    recognition; the interface calls them "estimated".
    """
    rate = feat.frame_rate
    hop = max(1, int(round(rate * 0.5)))
    b = feat.band_avg
    n = b.shape[0] // hop
    if duration < 24 or n < 40:
        return [_describe(feat, loud, 0.0, duration, "verse")]
    seg = b[: n * hop].reshape(n, hop, -1).mean(axis=1)
    logb = _db(seg + 1e-12)
    z = np.concatenate([logb - logb.mean(axis=1, keepdims=True), 2.5 * logb.mean(axis=1, keepdims=True)], axis=1)
    z = (z - z.mean(axis=0)) / (z.std(axis=0).mean() + 1e-9)
    z = gaussian_filter1d(z, 1.5, axis=0)
    w = 14  # 7 s either side
    c = np.concatenate([np.zeros((1, z.shape[1])), np.cumsum(z, axis=0)])
    nov = np.zeros(n)
    for i in range(w // 2, n - w // 2):
        lo, hi = max(0, i - w), min(n, i + w)
        nov[i] = np.sqrt(np.mean(((c[hi] - c[i]) / (hi - i) - (c[i] - c[lo]) / (i - lo)) ** 2))
    height = np.median(nov) + 0.8 * nov.std()
    peaks, _ = signal.find_peaks(nov, height=height, distance=16, prominence=0.35 * nov.std())
    cuts = [0.0, *(peaks * hop / rate).tolist(), duration]
    parts = [_describe(feat, loud, a, e, "verse") for a, e in zip(cuts[:-1], cuts[1:], strict=True)]
    levels = np.array([s.loudness for s in parts])
    ref = np.average(levels, weights=[s.end - s.start for s in parts])
    top = levels.max()
    for i, s in enumerate(parts):
        if i == 0 and len(parts) > 2 and s.loudness < ref - 1.5:
            s.label = "intro"
        elif i == len(parts) - 1 and len(parts) > 2 and s.loudness < ref - 1.0:
            s.label = "outro"
        elif s.loudness > top - 1.5 and s.loudness > ref + 0.5:
            s.label = "chorus"
        elif s.loudness < ref - 4 and 0 < i < len(parts) - 1:
            s.label = "bridge"
    chorus = [i for i, s in enumerate(parts) if s.label == "chorus"]
    if len(chorus) >= 2:
        parts[max(chorus, key=lambda i: (round(parts[i].loudness, 1), i))].label = "climax"
    return parts


def _describe(feat: SpectralFeatures, loud: LoudnessResult, a: float, b: float, label: str) -> Section:
    i, j = int(a * feat.frame_rate), max(int(a * feat.frame_rate) + 1, int(b * feat.frame_rate))
    p = feat.band_avg[i:j]
    if p.shape[0] == 0:
        p = feat.band_avg[-1:]
    e = p.mean(axis=0)
    m = loud.momentary[int(a * 10) : max(int(a * 10) + 1, int(b * 10))]
    power = np.mean(10 ** (m / 10)) if m.size else 1e-12
    low = e[feat.centres < 150].sum()
    zone = lambda lo, hi: e[(feat.centres >= lo) & (feat.centres < hi)].sum()  # noqa: E731
    return Section(
        float(a), float(b), label, float(_db(power)),
        float(_db(zone(2500, 6500)) - _db(zone(300, 2000))),
        float(_db(low) - _db(e.sum() - low + 1e-20)),
        float(feat.flux[i:j].mean()) if j <= feat.flux.size + 1 else 0.0,
    )  # fmt: skip


# --- acoustic profile ------------------------------------------------------


@dataclass
class ProfileResult:
    label: str = "balanced"  # electronic | band | acoustic | orchestral | vocal | balanced
    scores: dict[str, float] = field(default_factory=dict)
    tempo: float = 0.0
    percussive: float = 0.0


def profile(feat: SpectralFeatures, tn: ToneResult, dyn: DynamicsResult, loud: LoudnessResult,
            st: StereoResult, vocal: float) -> ProfileResult:  # fmt: skip
    """Rule-based acoustic character, used to choose cautious defaults.

    This is deliberately not presented as a trained genre classifier: it scores
    a few measurable traits and the report lists them.
    """
    ramp = lambda v, a, b: float(np.clip((v - a) / (b - a), 0, 1))  # noqa: E731
    share = tn.zone_share
    low = share.get("sub", 0) + share.get("bass", 0)
    dense = ramp(-dyn.plr, -16, -8)
    percussive = ramp(dyn.attack_contrast_db, 4, 14) * ramp(dyn.onset_rate, 0.5, 3.0)
    wide_range = ramp(loud.lra, 6, 15)
    tempo = 0.0
    try:
        import librosa

        if feat.flux.size > 200:
            tempo = float(np.atleast_1d(librosa.feature.tempo(onset_envelope=feat.flux, sr=feat.sr, hop_length=feat.hop))[0])
    except Exception:
        tempo = 0.0
    scores = {
        "electronic": 0.45 * ramp(low, 35, 75) + 0.3 * dense + 0.25 * ramp(share.get("sub", 0), 8, 35),
        "band": 0.4 * percussive + 0.35 * dense + 0.25 * ramp(tn.harshness_db, -12, -2),
        "acoustic": 0.45 * (1 - dense) + 0.3 * ramp(share.get("lowmid", 0) + share.get("mid", 0), 35, 75)
        + 0.25 * (1 - ramp(share.get("sub", 0), 2, 12)),
        "orchestral": 0.5 * wide_range + 0.3 * (1 - percussive) + 0.2 * ramp(st.side_ratio_db, -14, -3),
        "vocal": 0.8 * vocal + 0.2 * ramp(share.get("mid", 0), 15, 40),
    }  # fmt: skip
    ordered = sorted(scores.items(), key=lambda kv: -kv[1])
    label = ordered[0][0] if ordered[0][1] - ordered[1][1] > 0.05 else "balanced"
    return ProfileResult(label, {k: round(v, 3) for k, v in scores.items()}, tempo, percussive)
