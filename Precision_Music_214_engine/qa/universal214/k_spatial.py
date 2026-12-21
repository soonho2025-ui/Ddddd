"""Channel, phase and spatial kernel.

  K-SPA-MS     M=(L+R)/2, S=(L-R)/2 ; inverse L=M+S, R=M-S (exact)
  K-SPA-CORR   Pearson correlation of L/R (overall and windowed)
  K-SPA-COH    magnitude-squared coherence |Sxy|^2/(Sxx Syy) by Welch averaging
  K-SPA-POL    polarity: sign of zero-lag correlation after delay compensation
  K-SPA-DELAY  inter-channel delay by GCC-PHAT (k_time)
  K-SPA-BAL    energy balance (dB L-R), width = E_S/E_M, per-band pan index
  K-SPA-DMX    ITU-R BS.775 downmix 5.1 -> 2.0  (Lo = L + 0.7071 C + 0.7071 Ls, ...)
  K-SPA-MAP    explicit channel mapping/reordering with record of dropped channels
  K-SPA-UPMIX  mono -> dual-mono (never invents independent L/R information)
  K-SPA-LAYOUT channel names from WAVE_FORMAT_EXTENSIBLE dwChannelMask (bit order), or the
               conventional order for 1/2/6/8/12 channels when no mask is present
  K-SPA-DMXN   matrix fold-down of any named channel-based layout (5.1, 7.1, 5.1.2, 5.1.4, 7.1.2, 7.1.4)
               to 5.1 or 2.0: y = M x, with the coefficient of every source channel recorded
               (LFE dropped; height channels folded to the bed below them with g = 1/sqrt(2)).
               Object-based immersive audio (ADM / Dolby Atmos objects) is not channel-based and
               is outside this kernel.
"""
from __future__ import annotations

import numpy as np

from universal214 import k_spectral as ks
from universal214 import k_time as kt

LAYOUTS = {1: ["M"], 2: ["L", "R"], 6: ["L", "R", "C", "LFE", "Ls", "Rs"], 8: ["L", "R", "C", "LFE", "Ls", "Rs", "Lb", "Rb"]}


def ms_encode(x):
    return np.stack([(x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2], 1)


def ms_decode(m):
    return np.stack([m[:, 0] + m[:, 1], m[:, 0] - m[:, 1]], 1)


def correlation(l, r):
    l = l - l.mean(); r = r - r.mean()
    d = np.sqrt((l * l).sum() * (r * r).sum())
    return float((l * r).sum() / d) if d > 0 else float("nan")


def windowed_correlation(l, r, sr, win_s=0.4):
    n = int(win_s * sr)
    return np.array([correlation(l[i:i + n], r[i:i + n]) for i in range(0, len(l) - n + 1, n)])


def coherence(x, y, sr, n_fft=2048):
    X = ks.stft(x, n_fft, n_fft // 2); Y = ks.stft(y, n_fft, n_fft // 2)
    Sxy = np.mean(X * np.conj(Y), 0); Sxx = np.mean(np.abs(X) ** 2, 0); Syy = np.mean(np.abs(Y) ** 2, 0)
    c = np.abs(Sxy) ** 2 / (Sxx * Syy + 1e-30)
    return np.fft.rfftfreq(n_fft, 1 / sr), c


def polarity(a, b, sr):
    d = kt.gcc_phat(a, b, sr, 0.02)
    lag = int(round(d["delay_samples"]))
    if lag >= 0:
        aa, bb = a[: len(a) - lag], b[lag:]
    else:
        aa, bb = a[-lag:], b[: len(b) + lag]
    c = correlation(aa, bb)
    return {"inverted": bool(c < -0.3 or (d.get("inverted") and c <= 0)), "corr_after_delay": c,
            "delay_samples": d["delay_samples"]}


def balance_width(x):
    l, r = x[:, 0], x[:, 1]
    el, er = float((l * l).sum()), float((r * r).sum())
    m = ms_encode(x)
    em, es = float((m[:, 0] ** 2).sum()), float((m[:, 1] ** 2).sum())
    return {"balance_db": 10 * np.log10((el + 1e-30) / (er + 1e-30)), "side_to_mid": es / (em + 1e-30)}


def band_pan(x, sr):
    out = []
    for lo, fc, hi in ks.octave_bands(sr):
        L = ks.band_energies(x[:, 0], sr, [(lo, fc, hi)])[0]["energy"]
        R = ks.band_energies(x[:, 1], sr, [(lo, fc, hi)])[0]["energy"]
        out.append({"fc": fc, "pan": float((R - L) / (R + L + 1e-30))})
    return out


def downmix_51_to_20(x):
    """BS.775 Table 2: Lo = L + 0.7071 C + 0.7071 Ls ; Ro = R + 0.7071 C + 0.7071 Rs ; LFE dropped."""
    g = 1 / np.sqrt(2)
    L, R, C, _lfe, Ls, Rs = (x[:, i] for i in range(6))
    return np.stack([L + g * C + g * Ls, R + g * C + g * Rs], 1), {"dropped": ["LFE"], "coefficients": {"C": g, "Ls": g, "Rs": g}}


def remap(x, src, dst):
    idx, dropped = [], [c for c in src if c not in dst]
    out = np.zeros((len(x), len(dst)))
    for j, c in enumerate(dst):
        if c in src:
            out[:, j] = x[:, src.index(c)]
    return out, {"dropped": dropped, "silent_new": [c for c in dst if c not in src]}


def mono_to_dual(m):
    return np.stack([m, m], 1), {"note": "dual-mono copy; no independent L/R information is created"}


# WAVE_FORMAT_EXTENSIBLE speaker bits (Microsoft KSAUDIO_SPEAKER_* / dwChannelMask), in bit order
MASK_BITS = [(0x1, "FL"), (0x2, "FR"), (0x4, "FC"), (0x8, "LFE"), (0x10, "BL"), (0x20, "BR"), (0x40, "FLC"),
             (0x80, "FRC"), (0x100, "BC"), (0x200, "SL"), (0x400, "SR"), (0x800, "TC"), (0x1000, "TFL"),
             (0x2000, "TFC"), (0x4000, "TFR"), (0x8000, "TBL"), (0x10000, "TBC"), (0x20000, "TBR")]
DEFAULT_ORDER = {1: ["FC"], 2: ["FL", "FR"], 6: ["FL", "FR", "FC", "LFE", "BL", "BR"],
                 8: ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"],
                 12: ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR", "TFL", "TFR", "TBL", "TBR"]}
LAYOUT_NAMES = {("FL", "FR"): "2.0", ("FL", "FR", "FC", "LFE", "BL", "BR"): "5.1",
                ("FL", "FR", "FC", "LFE", "SL", "SR"): "5.1(side)",
                ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"): "7.1",
                ("FL", "FR", "FC", "LFE", "BL", "BR", "TFL", "TFR"): "5.1.2",
                ("FL", "FR", "FC", "LFE", "SL", "SR", "TFL", "TFR"): "5.1.2(side)",
                ("FL", "FR", "FC", "LFE", "BL", "BR", "TFL", "TFR", "TBL", "TBR"): "5.1.4",
                ("FL", "FR", "FC", "LFE", "SL", "SR", "TFL", "TFR", "TBL", "TBR"): "5.1.4(side)",
                ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR", "TFL", "TFR"): "7.1.2",
                ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR", "TFL", "TFR", "TBL", "TBR"): "7.1.4"}


def layout(channels, mask=None):
    """Channel names in file order. A mask is authoritative; without one only the conventional
    orders are assumed, and any other count is reported as unknown (never guessed)."""
    if mask:
        names = [n for b, n in MASK_BITS if mask & b]
        extra = channels - len(names)
        if extra < 0:
            names = names[:channels]
        names = names + ["UNK%d" % i for i in range(max(0, extra))]
        source = "channel mask 0x%X" % mask
    elif channels in DEFAULT_ORDER:
        names = list(DEFAULT_ORDER[channels]); source = "conventional order for %d channels (no mask)" % channels
    else:
        names = ["UNK%d" % i for i in range(channels)]; source = "unknown: %d channels and no mask" % channels
    return {"names": names, "name": LAYOUT_NAMES.get(tuple(names), "mono" if names == ["FC"] else "custom"),
            "source": source, "known": not any(n.startswith("UNK") for n in names)}


G = 1 / np.sqrt(2)
# target -> source -> gain. 2.0 fold-down extends BS.775 (C, surrounds at -3 dB) to back/side/height pairs.
_TO_20 = {"FL": {"L": 1.0}, "FR": {"R": 1.0}, "FC": {"L": G, "R": G}, "LFE": {},
          "BL": {"L": G}, "BR": {"R": G}, "SL": {"L": G}, "SR": {"R": G}, "BC": {"L": 0.5, "R": 0.5},
          "FLC": {"L": 1.0}, "FRC": {"R": 1.0}, "TFL": {"L": G}, "TFR": {"R": G}, "TBL": {"L": G * G},
          "TBR": {"R": G * G}, "TFC": {"L": 0.5, "R": 0.5}, "TC": {"L": 0.5, "R": 0.5}, "TBC": {"L": G * 0.5, "R": G * 0.5}}
_TO_51 = {"FL": {"L": 1.0}, "FR": {"R": 1.0}, "FC": {"C": 1.0}, "LFE": {"LFE": 1.0},
          "BL": {"Ls": G}, "BR": {"Rs": G}, "SL": {"Ls": G}, "SR": {"Rs": G}, "BC": {"Ls": 0.5, "Rs": 0.5},
          "FLC": {"L": G, "C": G}, "FRC": {"R": G, "C": G}, "TFL": {"L": G}, "TFR": {"R": G},
          "TBL": {"Ls": G}, "TBR": {"Rs": G}, "TFC": {"C": G}, "TC": {"Ls": 0.5, "Rs": 0.5}, "TBC": {"Ls": 0.5, "Rs": 0.5}}


def downmix_matrix(names, target="2.0"):
    """Return (M [n_out, n_in], output names, per-source coefficient record). Unknown channels refuse."""
    unk = [n for n in names if n not in _TO_20]
    if unk:
        raise ValueError("cannot fold unknown channel(s) %s: layout not identified" % unk)
    if target == "2.0":
        outs, table = ["L", "R"], _TO_20
    elif target == "5.1":
        outs, table = ["L", "R", "C", "LFE", "Ls", "Rs"], _TO_51
        if names == ["FL", "FR", "FC", "LFE", "BL", "BR"]:
            table = dict(_TO_51, BL={"Ls": 1.0}, BR={"Rs": 1.0})
    else:
        raise ValueError("target must be 2.0 or 5.1")
    if target == "5.1" and (("BL" in names) != ("SL" in names)):
        # a single surround pair maps straight to Ls/Rs (no -3 dB): it is the same speaker role
        table = dict(table, BL={"Ls": 1.0}, BR={"Rs": 1.0}, SL={"Ls": 1.0}, SR={"Rs": 1.0})
    M = np.zeros((len(outs), len(names)))
    rec = {}
    for j, n in enumerate(names):
        for o, g in table[n].items():
            M[outs.index(o), j] = g
        rec[n] = dict(table[n]) or "dropped"
    return M, outs, rec


def downmix(x, names, target="2.0", headroom=False):
    """y = x M^T. With headroom=True the result is scaled so its sample peak never exceeds the
    largest input sample peak (scale recorded); otherwise no gain change is applied."""
    M, outs, rec = downmix_matrix(list(names), target)
    y = np.asarray(x, float) @ M.T
    info = {"target": target, "outputs": outs, "coefficients": rec,
            "dropped": [n for n, v in rec.items() if v == "dropped"], "scale": 1.0}
    if headroom:
        pin, pout = float(np.max(np.abs(x))), float(np.max(np.abs(y)))
        if pout > pin > 0:
            info["scale"] = pin / pout
            y = y * info["scale"]
    return y, info
