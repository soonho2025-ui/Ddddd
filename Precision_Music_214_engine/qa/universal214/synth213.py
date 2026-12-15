"""Synthetic test corpus with known ground truth.

These are SYNTHETIC signals. They verify that each kernel recovers parameters that were put in on purpose.
They are not real recordings, so passing them does not prove generalisation to real music or speech
(that remains UNVERIFIED until independent real recordings are supplied).
"""
import json
import os

import numpy as np

from . import io213

RNG_SEED = 213


def _rng(k=0):
    return np.random.default_rng(RNG_SEED + k)


def tone(f0, sr, dur, n=8, amp=0.2, decay=None, rolloff=1.0):
    t = np.arange(int(sr * dur)) / sr
    y = np.zeros_like(t)
    for h in range(1, n + 1):
        if f0 * h < sr / 2 - 100:
            y += np.sin(2 * np.pi * f0 * h * t) / h ** rolloff
    if decay:
        y *= np.exp(-t / decay)
    return amp * y


def env_ad(n, sr, a=0.01, r=0.05):
    e = np.ones(n)
    na, nr = int(a * sr), int(r * sr)
    e[:na] = np.linspace(0, 1, na) if na else 1
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def midi_hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def kick(sr):
    n = int(0.25 * sr); t = np.arange(n) / sr
    f = 50 + 100 * np.exp(-t / 0.03)
    return 0.9 * np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t / 0.08)


def snare(sr, rng):
    n = int(0.2 * sr); t = np.arange(n) / sr
    return (0.4 * rng.standard_normal(n) + 0.3 * np.sin(2 * np.pi * 190 * t)) * np.exp(-t / 0.05)


def hat(sr, rng):
    n = int(0.05 * sr); t = np.arange(n) / sr
    x = rng.standard_normal(n)
    x = np.diff(np.r_[0, x])
    return 0.15 * x * np.exp(-t / 0.012)


def _place(buf, ev, i):
    j = min(len(buf), i + len(ev))
    if i < len(buf):
        buf[i:j] += ev[: j - i]


PROG = [("C:maj", 48, (0, 4, 7)), ("G:maj", 43, (0, 4, 7)), ("A:min", 45, (0, 3, 7)), ("F:maj", 41, (0, 4, 7))]


def music(sr=44100, bpm=120.0, bars=8, drums=True, seed=1):
    rng = _rng(seed)
    beat = 60.0 / bpm
    n = int(round(bars * 4 * beat * sr))
    x = np.zeros(n)
    truth_chords = []
    for b in range(bars):
        lab, root, iv = PROG[b % 4]
        i0 = int(round(b * 4 * beat * sr)); dur = 4 * beat
        pad = sum(tone(midi_hz(root + 12 + k), sr, dur, 6, 0.08) for k in iv)
        bass = tone(midi_hz(root - 12 + 12), sr, dur, 4, 0.18)
        seg = (pad + bass) * env_ad(len(pad), sr, 0.02, 0.05)
        _place(x, seg, i0)
        truth_chords.append({"start_s": b * 4 * beat, "end_s": (b + 1) * 4 * beat, "label": lab})
    beats = [k * beat for k in range(bars * 4)]
    if drums:
        for k, t in enumerate(beats):
            i = int(round(t * sr))
            if k % 4 in (0, 2):
                _place(x, kick(sr), i)
            else:
                _place(x, snare(sr, rng), i)
            _place(x, hat(sr, rng), i)
            _place(x, hat(sr, rng) * 0.6, int(round((t + beat / 2) * sr)))
    x *= 0.5 / np.max(np.abs(x))
    truth = {"bpm": bpm if drums else None, "beats_s": beats if drums else None,
             "downbeats_s": beats[::4] if drums else None, "key": "C major", "chords": truth_chords,
             "has_drums": drums, "type": "music"}
    return x, truth


def melody(sr=44100, seed=2):
    notes = [60, 62, 64, 65, 67, 69, 71, 72]
    out = []; truth = []; t = 0.0
    for m in notes:
        d = 0.4
        y = tone(midi_hz(m), sr, d, 6, 0.3) * env_ad(int(sr * d), sr, 0.01, 0.06)
        out.append(y); truth.append({"midi": m, "onset_s": t, "offset_s": t + d})
        gap = np.zeros(int(sr * 0.1)); out.append(gap); t += d + 0.1
    return np.concatenate(out), {"notes": truth, "type": "music_mono_melody"}


def glottal_formant(f0_curve, sr, formants, bws, amp=0.3):
    """Pulse train following f0_curve (Hz per sample) through a cascade of 2-pole resonators."""
    from . import k_spectral as ks
    ph = np.cumsum(f0_curve / sr)
    src = np.zeros(len(f0_curve))
    idx = np.nonzero(np.diff(np.floor(ph)) > 0)[0] + 1
    src[idx] = 1.0
    src = np.convolve(src, np.hanning(int(0.002 * sr) | 1), "same")
    y = src
    for fc, bw in zip(formants, bws):
        r = np.exp(-np.pi * bw / sr); th = 2 * np.pi * fc / sr
        y, _ = ks.lfilter([1 - r], [1.0, -2 * r * np.cos(th), r * r], y)
    return amp * y / (np.max(np.abs(y)) + 1e-12)


def vocal(sr=44100, seed=3):
    n = int(sr * 3.0); t = np.arange(n) / sr
    f0 = 220.0 * 2 ** ((5.5 * 0.0 + 0.3 * np.sin(2 * np.pi * 5.5 * t)) / 12)  # 5.5 Hz vibrato, 30 cents
    y = glottal_formant(f0, sr, (700, 1220, 2600), (80, 90, 120)) * env_ad(n, sr, 0.05, 0.2)
    return y, {"f0_hz_mean": 220.0, "vibrato_hz": 5.5, "vibrato_cents": 30.0, "formants_hz": [700, 1220, 2600],
               "type": "vocal"}


def speech(sr=16000, seed=4):
    rng = _rng(seed)
    vowels = [((730, 1090, 2440), 120), ((270, 2290, 3010), 130), ((300, 870, 2240), 110), ((530, 1840, 2480), 125)]
    out = []; segs = []; t = 0.0
    for k, (fm, f0) in enumerate(vowels * 2):
        d = 0.25 + 0.05 * (k % 3)
        nn = int(sr * d)
        f0c = f0 * (1.0 + 0.15 * np.linspace(0.5, -0.5, nn))
        v = glottal_formant(f0c, sr, fm, (70, 90, 130)) * env_ad(nn, sr, 0.02, 0.05)
        cons = rng.standard_normal(int(0.05 * sr)) * 0.03
        out += [cons, v, np.zeros(int(sr * 0.12))]
        segs.append({"start_s": t + 0.05, "end_s": t + 0.05 + d, "formants": fm})
        t += 0.05 + d + 0.12
    return np.concatenate(out), {"voiced_segments": segs, "type": "speech"}


def environmental(sr=44100, seed=5):
    rng = _rng(seed)
    n = sr * 6
    w = rng.standard_normal(n)
    X = np.fft.rfft(w); f = np.arange(len(X)); f[0] = 1
    pink = np.fft.irfft(X / np.sqrt(f), n)
    pink *= 0.05 / np.std(pink)
    ev = []
    for k in range(5):
        i = int(rng.uniform(0.5, 5.5) * sr)
        burst = rng.standard_normal(int(0.08 * sr)) * np.exp(-np.arange(int(0.08 * sr)) / (0.02 * sr)) * 0.4
        _place(pink, burst, i); ev.append(i / sr)
    return pink, {"events_s": sorted(ev), "type": "environmental", "pitched": False}


def percussion(sr=44100, bpm=100.0, seed=6):
    x, truth = music(sr, bpm, 6, True, seed)
    rng = _rng(seed)
    beat = 60.0 / bpm; n = int(round(24 * beat * sr)); y = np.zeros(n)
    for k in range(24):
        i = int(round(k * beat * sr))
        _place(y, kick(sr) if k % 4 in (0, 2) else snare(sr, rng), i)
        _place(y, hat(sr, rng), i)
    y *= 0.5 / np.max(np.abs(y))
    return y, {"bpm": bpm, "beats_s": [k * beat for k in range(24)], "type": "percussion", "pitched": False}


def multistem(sr=48000, delays=(0.0, 7.25, -3.5), seed=7):
    from . import k_time as kt
    x, truth = music(sr, 120.0, 4, True, seed)
    rng = _rng(seed)
    base = [x, tone(110.0, sr, len(x) / sr, 4, 0.3) + 0.02 * rng.standard_normal(len(x)),
            vocal(sr)[0]]
    L = len(x)
    stems = []
    # multi-microphone model: every stem carries its own source plus bleed of the common drum/music bus,
    # all delayed by the stem's path delay; the shared bleed is what makes inter-stem delay measurable
    for k, (s, d) in enumerate(zip(base, delays)):
        s = np.pad(s, (0, max(0, L - len(s))))[:L]
        mix = s if k == 0 else 0.65 * s + 0.35 * x
        stems.append(kt.frac_delay_fft(mix, d))
    return stems, {"delays_samples": list(delays), "reference_stem": 0, "type": "multistem",
                   "model": "stem k = delay_k(own source + 0.35 x common bus); stem 0 is the bus"}


def surround51(sr=48000, seed=8):
    rng = _rng(seed)
    n = sr * 3
    L = tone(330, sr, 3, 4, 0.2); R = tone(440, sr, 3, 4, 0.2); C = tone(220, sr, 3, 4, 0.3)
    lfe = tone(40, sr, 3, 1, 0.3); Ls = 0.05 * rng.standard_normal(n); Rs = 0.05 * rng.standard_normal(n)
    return np.stack([L, R, C, lfe, Ls, Rs], 1), {"layout": "5.1", "order": ["FL", "FR", "FC", "LFE", "BL", "BR"],
                                                  "type": "music"}


def surround714(sr=48000, seed=9):
    """7.1.4 bed: a distinct tone per ear-level speaker, noise in the four heights, sub tone in LFE."""
    rng = _rng(seed)
    n = sr * 3
    f = [330, 440, 220, 40, 262, 294, 349, 392]
    beds = [tone(fq, sr, 3, 1 if fq == 40 else 4, 0.15) for fq in f]
    tops = [0.03 * rng.standard_normal(n) for _ in range(4)]
    names = ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR", "TFL", "TFR", "TBL", "TBR"]
    return np.stack(beds + tops, 1), {"layout": "7.1.4", "order": names, "channel_mask": 0x2D63F, "type": "music"}


CODECS = [  # (name, extension, ffmpeg args, expect_lossless)
    ("wav_pcm16", "wav", None, True), ("wav_pcm24", "wav", None, True), ("wav_float32", "wav", None, True),
    ("wav_pcm8", "wav", None, True), ("flac", "flac", ["-c:a", "flac"], True),
    ("aiff", "aiff", ["-c:a", "pcm_s16be"], True), ("alac_m4a", "m4a", ["-c:a", "alac"], True),
    ("mp3", "mp3", ["-c:a", "libmp3lame", "-b:a", "192k"], False),
    ("aac_m4a", "m4a", ["-c:a", "aac", "-b:a", "192k"], False),
    ("ogg_vorbis", "ogg", ["-c:a", "libvorbis", "-q:a", "6"], False),
    ("opus", "opus", ["-c:a", "libopus", "-b:a", "128k"], False),
]


def write_long_wav(path, minutes=20.0, sr=44100):
    """Long file written block by block (bounded memory): click-track at 128 BPM + tone, mono 16 bit."""
    import struct
    n = int(minutes * 60 * sr)
    block = sr * 10
    beat = 60.0 / 128.0
    with io213._open_new(path) as f:
        data_bytes = n * 2
        f.write(b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVEfmt " +
                struct.pack("<IHHIIHH", 16, 1, 1, sr, sr * 2, 2, 16) + b"data" + struct.pack("<I", data_bytes))
        for i0 in range(0, n, block):
            m = min(block, n - i0)
            t = (i0 + np.arange(m)) / sr
            y = 0.1 * np.sin(2 * np.pi * 220.0 * t)
            ph = np.mod(t, beat)
            y += 0.4 * np.exp(-ph / 0.01) * np.sin(2 * np.pi * 1500 * ph)
            f.write(np.round(np.clip(y, -1, 1 - 1 / 32768) * 32768).astype("<i2").tobytes())
    return {"path": path, "frames": n, "sr": sr, "minutes": minutes, "bpm": 128.0}


def build(outdir, long_minutes=20.0):
    os.makedirs(outdir, exist_ok=True)
    man = {"note": "synthetic signals with known ground truth; not real recordings", "items": []}

    def add(name, x, sr, truth, bits=24, flt=False):
        p = os.path.join(outdir, name + ".wav")
        if not os.path.exists(p):
            io213.write_wav(p, x, sr, bits, flt)
        man["items"].append({"name": name, "path": p, "sr": sr, "truth": truth})

    x, t = music(44100, 120.0, 8, True); add("music_drums", x, 44100, t)
    x, t = music(44100, 120.0, 8, False); add("music_nodrums", x, 44100, t)
    x, t = melody(); add("mono_melody", x, 44100, t)
    x, t = vocal(); add("vocal", x, 44100, t)
    x, t = speech(); add("speech", x, 16000, t, 16)
    x, t = environmental(); add("environmental", x, 44100, t)
    x, t = percussion(); add("percussion", x, 44100, t)
    x, t = music(96000, 120.0, 2, True); add("hires_96k24", x, 96000, t, 24)
    x, t = surround51(); add("surround51", x, 48000, t)
    x, t = surround714(); add("surround714", x, 48000, t)
    st, t = multistem()
    for k, s in enumerate(st):
        add("stem%d" % k, s, 48000, dict(t, stem=k), 32, True)
    # codec matrix from a 6 s stereo excerpt of the drummed music
    x, t = music(44100, 120.0, 3, True)
    xs = np.stack([x, np.roll(x, 3) * 0.9], 1)
    codec_items = []
    for name, ext, args, lossless in CODECS:
        p = os.path.join(outdir, "codec_%s.%s" % (name, ext))
        if not os.path.exists(p):
            if name.startswith("wav"):
                bits = {"wav_pcm16": 16, "wav_pcm24": 24, "wav_float32": 32, "wav_pcm8": 8}[name]
                io213.write_wav(p, xs, 44100, bits, name == "wav_float32")
            else:
                try:
                    io213.encode_with_ffmpeg(xs, 44100, p, args)
                except RuntimeError as e:
                    codec_items.append({"name": name, "status": "UNSUPPORTED", "reason": str(e)[:200]})
                    continue
        codec_items.append({"name": name, "path": p, "expect_lossless": lossless, "sr": 44100, "truth": t})
    man["codecs"] = codec_items
    # noisy lossy file
    x, t = music(44100, 120.0, 4, True)
    noisy = x + 0.03 * _rng(9).standard_normal(len(x))
    p = os.path.join(outdir, "noisy_music.mp3")
    if not os.path.exists(p):
        try:
            io213.encode_with_ffmpeg(noisy, 44100, p, ["-c:a", "libmp3lame", "-b:a", "128k"])
        except RuntimeError:
            pass
    man["items"].append({"name": "noisy_mp3", "path": p, "sr": 44100, "truth": dict(t, added_noise_std=0.03)})
    if long_minutes:
        p = os.path.join(outdir, "long_%dmin.wav" % int(long_minutes))
        if not os.path.exists(p):
            write_long_wav(p, long_minutes)
        man["long"] = {"path": p, "minutes": long_minutes, "bpm": 128.0, "sr": 44100}
    mp = os.path.join(outdir, "manifest.json")
    with open(mp, "w") as f:
        json.dump(man, f, indent=1, default=float)
    return man
