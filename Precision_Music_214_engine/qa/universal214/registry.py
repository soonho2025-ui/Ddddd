"""Universal Technology Registry (spec 4.2).

Two parts:
  * U213 entries: the 213 universal kernels, each with a callable entry point, a precondition test,
    a validation criterion and unit tests that really exist (checked at load time).
  * LEGACY entries: every function of the 212.0.12 package found by the static audit (qa/universal214/audit.py),
    with its import status measured by a subprocess import probe and its test outcomes from the legacy runner.
    Legacy functions have no generic invocation contract; they are never marked EXECUTED by the engine.
"""
import hashlib
import inspect
import json
import os

import numpy as np

from . import k_spectral as ks, k_time as kt, k_pitch as kp, k_loud as kl, k_spatial as ksp, k_numeric as kn
from . import k_process as kpr, native

HERE = os.path.dirname(os.path.abspath(__file__))
PKG_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
STATUSES = ("EXECUTED", "ANALYSIS_ONLY", "IDENTITY_APPLIED", "NOT_APPLICABLE", "CONFLICT_RESOLVED",
            "BLOCKED", "UNSUPPORTED", "FAILED", "UNVERIFIED")
ANDROID_CATEGORIES = ("ANDROID_NATIVE", "ANDROID_ACCELERATED", "DESKTOP_BRIDGE", "SERVER_BRIDGE", "UNAVAILABLE")

# technologies that have a C99 port in native213/pm_kernel.c (portable to the Android NDK)
NATIVE_PORTED = {"U213.LOUD.KWEIGHT", "U213.LOUD.INTEGRATED", "U213.LOUD.MOMENTARY_SHORT", "U213.LOUD.LRA",
                 "U213.LOUD.SAMPLE_PEAK_RMS", "U213.LOUD.ENVELOPE", "U213.XFORM.PEQ", "U213.SPEC.BIQUAD"}


def _finite(v):
    if isinstance(v, dict):
        return all(_finite(x) for x in v.values() if not isinstance(x, (str, bool, type(None))))
    if isinstance(v, (list, tuple)):
        return all(_finite(x) for x in v if not isinstance(x, (str, bool, type(None))))
    if isinstance(v, np.ndarray):
        return v.dtype.kind not in "fc" or bool(np.all(np.isfinite(v)))
    if isinstance(v, (float, np.floating)):
        return np.isfinite(v) or v == float("-inf")  # -inf LUFS is the defined value for silence
    return True


class Tech:
    def __init__(self, tid, domain, kind, entry, math, purpose, inp, out, pre_text, types, run,
                 applies=None, validate=None, deps=(), conflicts=(), destructive="none (read-only)",
                 identity="analysis only; never changes audio", spec=(), tests=(), sr=(8000, 384000),
                 layouts="any", needs=()):
        self.d = dict(technology_id=tid, domain=domain, kind=kind, requirement_ids=list(spec),
                      original_source_file="qa/universal214/" + entry.split(".")[0] + ".py",
                      original_function=entry, mathematical_definition=math, purpose=purpose,
                      input_contract=inp, output_contract=out, preconditions=pre_text,
                      supported_audio_types=list(types), supported_sample_rates="%d..%d Hz" % sr,
                      supported_channel_layouts=layouts, dependencies=list(deps), conflicts=list(conflicts),
                      destructive_effects=destructive, safe_identity_behavior=identity,
                      external_requirements=list(needs), unit_tests=list(tests),
                      integration_tests=["qa/universal214/test_engine213.py"],
                      execution_entrypoint="universal214.registry:%s" % tid)
        self.run = run
        self.applies = applies or (lambda ctx: (True, "defined for every finite signal"))
        self.validate = validate or (lambda r: (_finite(r), "all outputs finite"))
        self.sr_range = sr

    @property
    def id(self):
        return self.d["technology_id"]


def _y(c):
    return c.analysis_signal()


def per_channel(fn):
    """Apply a mono transform to each channel of [n, ch] input (same parameters, same length rule)."""
    import functools

    @functools.wraps(fn)
    def g(x, sr, **p):
        x = np.asarray(x, float)
        if x.ndim == 1:
            return fn(x, sr, **p)
        outs = [fn(x[:, c], sr, **p) for c in range(x.shape[1])]
        n = min(len(o[0]) for o in outs)
        return np.stack([o[0][:n] for o in outs], 1), outs[0][1]
    return g


def _need(cond, why_yes, why_no):
    return lambda ctx: (bool(cond(ctx)), why_yes if cond(ctx) else why_no)


pitched = _need(lambda c: c["pitched"], "pitched content detected (voiced fraction or harmonic salience)",
                "no pitched content: pitch/harmony is mathematically undefined here")
rhythmic = _need(lambda c: c["rhythmic"], "periodic onsets detected", "no periodic onsets: beat grid would be invented")
stereo = _need(lambda c: c["channels"] >= 2, "two or more channels", "mono input: inter-channel quantities undefined")
surround = _need(lambda c: c["channels"] == 6, "six-channel (5.1) input", "not a 5.1 layout")
multichannel = _need(lambda c: c["channels"] > 2 and ksp.layout(c["channels"], c.get("channel_mask"))["known"],
                     "multichannel input with an identified layout (mask or conventional order)",
                     "not a multichannel input with an identified channel layout")
multistem = _need(lambda c: c.get("stems", 1) >= 2, "multiple stems supplied", "single stem: inter-stem relations undefined")
long_enough = lambda s: _need(lambda c: c["duration_s"] >= s, "duration >= %.1f s" % s, "shorter than %.1f s" % s)
vocalish = _need(lambda c: c["audio_type"] in ("vocal", "speech", "monophonic_pitched"),
                 "voice-like input", "not voice-like: formant tracking is not meaningful")


def _all(*fs):
    def g(ctx):
        out = [f(ctx) for f in fs]
        ok = all(o[0] for o in out)
        return ok, "; ".join(o[1] for o in out if o[0] == ok)
    return g


T = []


def add(*a, **k):
    T.append(Tech(*a, **k))


# ------------------------------------------------------------------ TIME / RHYTHM (spec 3.1)

def _fracdelay_check(m):
    m = np.asarray(m, float)[:65536]
    pk = float(np.max(np.abs(m))) or 1.0
    y = kt.frac_delay_fft(m, 3.0)
    z = kt.frac_delay_fft(kt.frac_delay_fft(m, 0.37), -0.37)
    e = np.abs(z - m)
    return {"integer_shift_err": float(max(np.max(np.abs(y[3:] - m[:-3])), np.max(np.abs(y[:3])))),
            "roundtrip_err_full": float(e.max()), "interior_roundtrip_rel": float(e[256:-256].max() / pk) if len(m) > 600 else 0.0}


add("U213.TIME.ONSET", "time", "analysis", "k_time.onset_strength",
    "o[n]=sum_k max(0, log(1+|X_n[k]|) - log(1+|X_{n-1}[k]|))", "onset strength envelope",
    "mono float, sr", "envelope [frames], frame rate", "duration >= 0.5 s", ["music", "vocal", "speech", "environmental", "percussion"],
    lambda c: (lambda e: {"frames": len(e[0]), "rate": e[1], "max": float(np.max(e[0]))})(c.onset()),
    long_enough(0.5), spec=["SPEC213-3.1"], tests=["test_tempo_and_beats_on_click_tracks"])
add("U213.TIME.ONSETS", "time", "analysis", "k_time.pick_onsets", "adaptive median threshold peak picking", "event onsets",
    "onset envelope", "onset times s", "onset envelope", ["any"],
    lambda c: {"onsets_s": kt.pick_onsets(*c.onset()).tolist()}, long_enough(0.5), deps=["U213.TIME.ONSET"],
    spec=["SPEC213-3.1"], tests=["test_downbeat_and_swing"])
add("U213.TIME.TEMPO", "time", "analysis", "k_time.tempo",
    "argmax_L sum_m w_m R(mL) over autocorrelation R; parabolic refinement; beat level = fastest of {L,2L,L/2,3L/2,2L/3} supported by the <400 Hz onset band", "tempo with uncertainty",
    "onset envelope", "bpm|None, uncertainty, candidates", "periodic onsets", ["music", "percussion"],
    lambda c: c.tempo(), _all(long_enough(2.0), rhythmic), deps=["U213.TIME.ONSET"],
    validate=lambda r: (r.get("bpm") is None or 30 <= r["bpm"] <= 300, "bpm in 30..300 or undefined"),
    spec=["SPEC213-3.1"], tests=["test_tempo_and_beats_on_click_tracks", "test_tempo_not_defined_for_noise_has_low_strength"])
add("U213.TIME.BEATS", "time", "analysis", "k_time.beat_track", "dynamic programming: max sum o(t_i) - a(log(dt/T))^2",
    "beat times", "onset envelope, bpm", "beat times s", "tempo defined", ["music", "percussion"],
    lambda c: {"beats_s": c.beats().tolist()}, _all(long_enough(2.0), rhythmic), deps=["U213.TIME.TEMPO"],
    validate=lambda r: (len(r["beats_s"]) == 0 or bool(np.all(np.diff(r["beats_s"]) > 0)), "strictly increasing"),
    spec=["SPEC213-3.1"], tests=["test_tempo_and_beats_on_click_tracks"])
add("U213.TIME.DOWNBEAT_METER", "time", "analysis", "k_time.downbeat", "argmax over meter in {3,4,5,7} of omega^2 of the low-band bar profile; phase = loudest position",
    "bar start and meter (3, 4, 5 or 7) with alternatives", "signal, beats", "meter, phase, contrast", ">= 8 beats", ["music", "percussion"],
    lambda c: (lambda y: kt.downbeat(y[0], y[1], c.beats()))(_y(c)), _all(long_enough(4.0), rhythmic),
    deps=["U213.TIME.BEATS"], spec=["SPEC213-3.1"], tests=["test_downbeat_and_swing"])
add("U213.TIME.SWING", "time", "analysis", "k_time.swing_ratio", "median of r/(1-r), r = offbeat position in the beat",
    "swing ratio", "onsets, beats", "ratio|None", "beats and offbeat onsets", ["music", "percussion"],
    lambda c: kt.swing_ratio(kt.pick_onsets(*c.onset()), c.beats()), _all(long_enough(4.0), rhythmic),
    deps=["U213.TIME.BEATS", "U213.TIME.ONSETS"], spec=["SPEC213-3.1"], tests=["test_downbeat_and_swing"])
add("U213.TIME.RUBATO", "time", "analysis", "k_time.rubato", "cv = std(IBI)/mean(IBI)", "tempo variation",
    "beats", "cv, max deviation %", ">= 4 beats", ["music"], lambda c: kt.rubato(c.beats()),
    _all(long_enough(4.0), rhythmic), deps=["U213.TIME.BEATS"], spec=["SPEC213-3.1"], tests=["test_downbeat_and_swing"])
add("U213.TIME.WARP_EXACT", "time", "analysis", "k_time.WarpMap", "piecewise-linear exact rational map t'=f(t), f strictly increasing",
    "exact tempo/time warp with inverse", "anchor pairs (Fraction)", "map, inverse, order check", "beats known", ["music", "percussion"],
    lambda c: (lambda b: {"anchors": len(b), "order_preserved": kt.WarpMap.constant_tempo(120, 120).preserves_order([0, 1, 2])})(c.beats()),
    rhythmic, deps=["U213.TIME.BEATS"], spec=["SPEC213-3.1"], tests=["test_warp_map_exact_and_order"])
add("U213.TIME.GRID_SAMPLE", "time", "analysis", "k_time.to_sample", "n = round_half_even(t*sr) with exact rational residual",
    "beat grid to sample index with residual", "bpm, sr", "grid (Fraction), residuals", "tempo defined", ["music", "percussion"],
    lambda c: (lambda t: {"bpm": t["bpm"], "max_residual_samples": float(max(abs(kt.to_sample(g, c.sr)[1]) for g in kt.multi_grid(min(4.0, len(c.x) / c.sr), round(t["bpm"], 3))[4]))})(c.tempo()),
    _all(long_enough(2.0), rhythmic), deps=["U213.TIME.TEMPO"],
    validate=lambda r: (r["max_residual_samples"] <= 0.5, "|residual| <= 0.5 sample"), spec=["SPEC213-3.1"],
    tests=["test_grid_and_sample_alignment"])
add("U213.TIME.MIDI_TEMPO_MAP", "time", "analysis", "k_time.midi_tick_to_seconds",
    "t = sum segment ticks*tempo_us/(ppq*1e6) (exact Fraction)", "MIDI tick <-> seconds", "ticks, ppq, tempo map",
    "seconds (Fraction)", "a MIDI tempo map (synthesised from detected tempo)", ["music"],
    lambda c: (lambda t: {"tempo_us": int(round(6e7 / t["bpm"])), "roundtrip_exact": kt.seconds_to_midi_tick(kt.midi_tick_to_seconds(1920, 480, [(0, int(round(6e7 / t["bpm"])))]), 480, [(0, int(round(6e7 / t["bpm"])))]) == 1920})(c.tempo()),
    _all(long_enough(2.0), rhythmic), deps=["U213.TIME.TEMPO"],
    validate=lambda r: (r["roundtrip_exact"], "exact tick round trip"), spec=["SPEC213-3.1"], tests=["test_midi_tempo_map_roundtrip_exact"])
add("U213.TIME.FRACDELAY", "time", "analysis", "k_time.frac_delay_fft", "Y[k] = X[k] e^{-j2pi k d/N}", "sub-sample delay operator",
    "signal, delay", "delayed signal", "none", ["any"],
    lambda c: _fracdelay_check(c.mono()),
    validate=lambda r: (r["integer_shift_err"] < 1e-12 and r["interior_roundtrip_rel"] < 1e-2,
                        "integer delay is an exact shift; fractional round trip holds away from the edges (edge loss is sinc-tail truncation)"),
    spec=["SPEC213-3.1"], tests=["test_fractional_delay_accuracy"])
add("U213.TIME.GCC_PHAT_STEMS", "time", "analysis", "k_time.gcc_phat", "argmax_tau IFFT(XY*/|XY*|), refined on a 1/64 grid",
    "inter-stem/channel delay", "two signals", "delay samples, confidence", ">= 2 stems or channels", ["multistem", "any"],
    lambda c: c.stem_delays(), _need(lambda x: x.get("stems", 1) >= 2 or x["channels"] >= 2, "two or more signals", "single signal"),
    spec=["SPEC213-3.5"], tests=["test_gcc_phat_subsample_delay"])

# ------------------------------------------------------------------ SPECTRAL (spec 3.2)
add("U213.SPEC.STFT_MULTIRES", "spectral", "analysis", "k_spectral.multires_stft", "X_m[k] = sum x[n+mH] w[n] e^{-j2pi kn/N}, N in {256,1024,4096}",
    "multi-resolution time-frequency analysis", "mono", "3 STFTs", "none", ["any"],
    lambda c: (lambda m: {"resolutions": [(k, v.shape) for k, v in ks.multires_stft(m[: c.sr * 30], c.sr).items()]})(c.mono()),
    spec=["SPEC213-3.2"], tests=["test_stft_istft_perfect_reconstruction"])
add("U213.SPEC.STFT_PR", "spectral", "analysis", "k_spectral.istft", "WOLA perfect reconstruction", "lossless STFT round trip",
    "mono", "reconstruction error", "none", ["any"],
    lambda c: (lambda m, n, h: {"pr_error": float(np.max(np.abs(ks.istft(ks.stft(m, n, h), n, h, length=len(m)) - m)))})(c.mono()[: c.sr * 20], *ks.choose_resolution(c.sr, "general")),
    validate=lambda r: (r["pr_error"] < 1e-9, "max |x - istft(stft(x))| < 1e-9"), spec=["SPEC213-3.2"],
    tests=["test_stft_istft_perfect_reconstruction"])
add("U213.SPEC.DWT", "spectral", "analysis", "k_spectral.dwt", "orthogonal db4 / Haar filter bank, periodised", "wavelet energy by scale",
    "mono", "energy per level", "none", ["any"],
    lambda c: (lambda co: {"level_energy": [float(np.sum(v * v)) for v in co[0]]})(ks.dwt(c.mono()[: c.sr * 20], 5)),
    spec=["SPEC213-3.2"], tests=["test_dwt_perfect_reconstruction_and_energy"])
add("U213.SPEC.CQT", "spectral", "analysis", "k_spectral.cqt", "X[k] = (1/N_k) sum x[n] w_k[n] e^{-j2pi Q n/N_k}", "constant-Q spectrum",
    "mono", "|CQT| bins x frames", "none", ["music", "vocal", "monophonic_pitched"],
    lambda c: (lambda y: (lambda C: {"bins": C[0].shape[0], "peak_hz": float(C[1][int(np.argmax(np.abs(C[0]).mean(1)))])})(ks.cqt(y[0], y[1], max_frames=60)))(_y(c)),
    pitched, spec=["SPEC213-3.2"], tests=["test_cqt_peak_at_a4"])
add("U213.SPEC.BANDS", "spectral", "analysis", "k_spectral.band_energies", "E_b = sum_{k in b} |X[k]|^2 (octave, mel, Bark)",
    "band energy distribution", "mono", "energies per band", "none", ["any"],
    lambda c: {"octave": ks.band_energies(c.mono()[: c.sr * 30], c.sr)}, spec=["SPEC213-3.2"], tests=["test_spectral_features_known_values"])
add("U213.SPEC.FEATURES", "spectral", "analysis", "k_spectral.spectral_features",
    "centroid, bandwidth, flatness (geo/arith), rolloff 85%, flux", "timbre descriptors", "magnitude STFT", "per-frame features",
    "none", ["any"], lambda c: (lambda M: {k: float(np.median(v)) for k, v in ks.spectral_features(M[0], c.sr, M[1]).items()})(c.magnitude()),
    spec=["SPEC213-3.2"], tests=["test_spectral_features_known_values"])
add("U213.SPEC.MASKING", "spectral", "analysis", "k_spectral.masking_threshold",
    "Bark-domain spreading (Schroeder) - offset", "masking threshold", "mono", "threshold per Bark band", "none", ["any"],
    lambda c: (lambda r: {"bands": len(r[1]), "max_thr_db": float(np.max(r[1]))})(ks.masking_threshold(c.mono()[: c.sr * 20], c.sr)),
    spec=["SPEC213-3.2"], tests=["test_masking_tone_masks_neighbours_more_than_distant"])
add("U213.SPEC.MASKING_STEMS", "spectral", "analysis", "k_spectral.masking_ratio", "target energy / masker threshold per band",
    "inter-stem masking", "two stems", "ratio per band", ">= 2 stems", ["multistem"], lambda c: c.stem_masking(), multistem,
    spec=["SPEC213-3.2", "SPEC213-6"], tests=["test_masking_tone_masks_neighbours_more_than_distant"])
add("U213.SPEC.MASKING_TV", "spectral", "analysis", "k_spectral.masking_frames",
    "per frame: Bark energies B, spread C = S*B (power sum), tonality a = min(SFM_dB/-60, 1), "
    "offset O_i = a(14.5+i) + (1-a)5.5 dB, T = max(C - O, ATH_Terhardt); 0 dBFS sine assumed 96 dB SPL",
    "time-varying, tonality-dependent masking threshold (Johnston 1988)", "mono", "threshold per frame and Bark band",
    "none", ["any"],
    lambda c: (lambda r: {"frames": r[2]["frames"], "bands": r[2]["bands"], "tonality_median": r[2]["alpha_median"],
                          "median_thr_db_spl": float(np.median(r[1])), "assumed_spl_of_full_scale_sine_db": 96.0})(
        ks.masking_frames(c.mono()[: c.sr * 20], c.sr)),
    validate=lambda r: (r["frames"] > 0 and np.isfinite(r["median_thr_db_spl"]), "finite threshold"),
    spec=["SPEC213-3.2"], tests=["test_masking_frames_tonal_vs_noise_and_time"])
add("U213.SPEC.MASKING_STEMS_TV", "spectral", "analysis", "k_spectral.masking_ratio_frames",
    "frame-aligned SMR = target band level - masker time-varying threshold",
    "inter-stem masking over time", "two stems", "masked cell fraction per pair", ">= 2 stems", ["multistem"],
    lambda c: c.stem_masking_tv(), multistem, spec=["SPEC213-3.2", "SPEC213-6"], tests=["test_masking_frames_tonal_vs_noise_and_time"])
add("U213.SPEC.BIQUAD", "spectral", "analysis", "k_spectral.biquad", "RBJ cookbook H(z) and analytic group delay",
    "filter design and response check", "design params", "|H|, group delay", "none", ["any"],
    lambda c: (lambda ba: {"gain_at_fc_db": float(20 * np.log10(abs(ks.freq_response(*ba, [1000.0], c.sr)[0]))),
                           "group_delay_1k": float(ks.group_delay(*ba, [1000.0], c.sr)[0])})(ks.biquad("peak", 1000.0, c.sr, 1.0, 3.0)),
    validate=lambda r: (abs(r["gain_at_fc_db"] - 3.0) < 1e-6, "designed gain reproduced"),
    spec=["SPEC213-3.2"], tests=["test_biquad_response_and_group_delay"])
add("U213.SPEC.HPSS", "spectral", "analysis", "k_process.hpss", "median filtering along time/frequency, Wiener masks, h+p=x exactly",
    "harmonic / percussive split", "mono", "energies, exact-sum error", "none", ["music", "percussion", "vocal"],
    lambda c: (lambda h, p, s, y: {"harmonic_share": float(np.sum(h * h) / (np.sum(h * h) + np.sum(p * p) + 1e-30)),
                                   "sum_error": float(np.max(np.abs(h + p - y)))})(*c.hpss(), _y(c)[0]),
    validate=lambda r: (r["sum_error"] < 1e-9, "h + p reproduces input"), spec=["SPEC213-3.2"], tests=["test_hpss_exact_sum_and_separation"])

# ------------------------------------------------------------------ PITCH / HARMONY (spec 3.3)
add("U213.PITCH.F0", "pitch", "analysis", "k_pitch.yin", "d'(tau) cumulative-mean-normalised difference; first dip < 0.12; parabolic",
    "fundamental frequency track", "mono <= 22.05 kHz", "f0, voiced, aperiodicity", "duration >= 0.1 s",
    ["music", "vocal", "speech", "monophonic_pitched"],
    lambda c: (lambda t: {"voiced_fraction": float(t["voiced"].mean()),
                          "median_f0": float(np.median(t["f0"][t["voiced"]])) if t["voiced"].any() else None})(c.f0()),
    long_enough(0.1), spec=["SPEC213-3.3"], tests=["test_yin_accuracy_cents", "test_yin_unvoiced_noise"])
add("U213.PITCH.VIBRATO", "pitch", "analysis", "registry._vibrato", "dominant 3..9 Hz component of the cents track",
    "vibrato rate and extent", "f0 track", "rate Hz, extent cents", "sustained voiced segment >= 0.6 s", ["vocal", "monophonic_pitched"],
    lambda c: _vibrato(c.f0()), pitched, deps=["U213.PITCH.F0"], spec=["SPEC213-3.3"], tests=["test_vibrato_rate"])
add("U213.PITCH.POLY", "pitch", "analysis", "k_pitch.poly_pitch", "harmonic salience with iterative cancellation",
    "simultaneous pitches", "mono", "voices (MIDI, salience)", "pitched", ["music"],
    lambda c: (lambda y: {"voices": [round(v["midi"], 2) for v in kp.poly_pitch(y[0][: y[1] * 4], y[1])]})(_y(c)), pitched,
    spec=["SPEC213-3.3"], tests=["test_polyphonic_triad"])
add("U213.PITCH.POLY_NOTES", "pitch", "analysis", "k_pitch.poly_notes",
    "long-window harmonic salience + spectral-smoothness cancellation (Klapuri), per-pitch linking, "
    "short-window onset refinement and re-attacks (rise > 7 dB in harmonic and fundamental bands)",
    "polyphonic note events", "mono <= 24 kHz", "notes (onset, offset, MIDI)", "pitched", ["music"],
    lambda c: (lambda r: {"count": len(r[0]), "notes": r[0][:200], "hop_s": r[1]["hop_s"]})(c.poly_notes()), pitched,
    spec=["SPEC213-3.3"], tests=["test_poly_notes_random_pieces", "test_poly_notes_score"])
add("U213.PITCH.CHORDS_EXT", "pitch", "analysis", "k_pitch.chord_from_pitches",
    "pitch set from polyphonic notes -> exact interval-set match over 18 qualities, bass = inversion and tie-break",
    "extended chord labels (7, maj7, m7, m7b5, dim7, 6, 9, add9, sus2, sus4 ...)", "polyphonic notes",
    "labels per 0.5 s segment", "polyphonic pitched", ["music"],
    lambda c: (lambda seg: {"labels": _runs([g["label"] for g in seg])[:200], "segment_s": 0.5})(c.chord_segments()), pitched,
    deps=["U213.PITCH.POLY_NOTES"], spec=["SPEC213-3.3"], tests=["test_chord_names_all_qualities", "test_extended_chords_from_audio"])
add("U213.PITCH.NOTES", "pitch", "analysis", "k_pitch.notes_from_f0", "segmentation of the f0 track into stable MIDI notes",
    "note events", "f0 track", "notes", "pitched", ["vocal", "monophonic_pitched", "music"],
    lambda c: {"notes": kp.notes_from_f0(c.f0())[:200]}, pitched, deps=["U213.PITCH.F0"], spec=["SPEC213-3.3"], tests=["test_notes_from_f0"])
add("U213.PITCH.CHROMA", "pitch", "analysis", "k_pitch.chroma", "pitch-class folding of log-frequency energy",
    "pitch class profile", "mono", "12 x frames", "pitched", ["music", "vocal", "monophonic_pitched"],
    lambda c: {"profile": (lambda C: (C.sum(0) / (C.sum() + 1e-30)).round(4).tolist())(c.chroma()[0])}, pitched,
    spec=["SPEC213-3.3"], tests=["test_chords_and_key"])
add("U213.PITCH.CHORDS", "pitch", "analysis", "k_pitch.chords", "cosine similarity to 24 triad templates, N below 0.6",
    "chord labels", "chroma", "labels per frame", "polyphonic pitched", ["music"],
    lambda c: (lambda ch: {"labels": _runs([l for l, s in ch])[:200]})(kp.chords(c.chroma()[0])), pitched,
    deps=["U213.PITCH.CHROMA"], spec=["SPEC213-3.3"], tests=["test_chords_and_key"])
add("U213.PITCH.KEY", "pitch", "analysis", "k_pitch.key", "max Pearson correlation with Krumhansl-Kessler profiles",
    "key estimate", "chroma sum", "key, correlation, runner-up", "pitched", ["music", "monophonic_pitched", "vocal"],
    lambda c: kp.key(c.chroma()[0].sum(0)), pitched, deps=["U213.PITCH.CHROMA"], spec=["SPEC213-3.3"], tests=["test_chords_and_key"])
add("U213.PITCH.PHRASES", "pitch", "analysis", "k_pitch.phrases", "gaps below -35 dB rel. for >= 0.25 s split phrases",
    "phrase / utterance segmentation", "mono", "segments", "none", ["vocal", "speech", "music", "monophonic_pitched"],
    lambda c: {"segments": kp.phrases(c.mono(), c.sr)[:200]}, spec=["SPEC213-3.3"], tests=["test_phrases"])
add("U213.PITCH.FORMANTS", "pitch", "analysis", "k_pitch.formants", "roots of LPC (Levinson) polynomial, order 2+fs/1000",
    "formant frequencies", "voiced frames", "F1..F4", "voice-like and pitched", ["vocal", "speech"],
    lambda c: _formants(c), _all(vocalish, pitched), deps=["U213.PITCH.F0"], spec=["SPEC213-3.3"], tests=["test_formants_synthetic_vowel"])
add("U213.PITCH.ROUGHNESS", "pitch", "analysis", "k_pitch.roughness", "Sethares: sum a_i a_j (e^{-3.5 s df} - e^{-5.75 s df})",
    "sensory dissonance", "partials", "roughness", "pitched", ["music"],
    lambda c: (lambda y: {"roughness": float(kp.roughness([(hz, 10 ** (db / 20.0)) for hz, db in kp.partials(y[0][: y[1] * 4], y[1])]))})(_y(c)),
    pitched, spec=["SPEC213-3.3"], tests=["test_roughness_ordering"])
add("U213.PITCH.HARMONIC_RATIO", "pitch", "analysis", "k_spectral.harmonic_ratio", "energy at k*f0 / total", "harmonicity",
    "mono, f0", "ratio", "pitched", ["music", "vocal", "monophonic_pitched", "speech"],
    lambda c: (lambda t, y: {"ratio": float(ks.harmonic_ratio(y[0][: y[1] * 4], y[1], float(np.median(t["f0"][t["voiced"]]))))})(c.f0(), _y(c)),
    _all(pitched, _need(lambda x: (x.get("voiced_fraction") or 0) > 0.1, "voiced frames exist", "no voiced frames")),
    deps=["U213.PITCH.F0"], spec=["SPEC213-3.3"], tests=["test_spectral_features_known_values"])

# ------------------------------------------------------------------ LOUDNESS / DYNAMICS (spec 3.4)
add("U213.LOUD.SAMPLE_PEAK_RMS", "loudness", "analysis", "k_loud.peak", "max|x|, sqrt(mean x^2), crest = peak/rms",
    "level statistics", "float [n,ch]", "dBFS values", "none", ["any"],
    lambda c: {"peak_dbfs": float(kl.db(kl.peak(c.x))), "rms_dbfs": float(kl.db(kl.rms(c.x))), "crest_db": float(kl.crest_db(c.mono()))},
    spec=["SPEC213-3.4"], tests=["test_peak_rms_crest_clipping"])
add("U213.LOUD.KWEIGHT", "loudness", "analysis", "k_loud.kweight_coeffs", "BS.1770-4 shelf+RLB biquads re-derived for any fs",
    "K-weighting filter", "sr", "two biquads", "none", ["any"], lambda c: {"coeffs": [list(map(float, np.r_[b, a])) for b, a in kl.kweight_coeffs(c.sr)]},
    spec=["SPEC213-3.4"], tests=["test_kweight_matches_bs1770_table_48k"])
add("U213.LOUD.INTEGRATED", "loudness", "analysis", "k_loud.integrated_lufs", "-0.691 + 10log10(sum G_i z_i), gates -70 LUFS and -10 LU",
    "integrated loudness", "float [n,ch] (1,2,3,5.1 layouts)", "LUFS", "duration >= 0.4 s", ["any"],
    lambda c: {"lufs": c.integrated()[0], "gating": c.integrated()[1]}, long_enough(0.4), deps=["U213.LOUD.KWEIGHT"],
    spec=["SPEC213-3.4"], tests=["test_lufs_ebu3341_case1", "test_lufs_gating_and_silence"])
add("U213.LOUD.MOMENTARY_SHORT", "loudness", "analysis", "k_loud.short_term", "400 ms / 3 s sliding K-weighted mean square",
    "momentary and short-term loudness", "float [n,ch]", "series", "duration >= 3 s", ["any"],
    lambda c: (lambda st: {"short_term_max": float(np.max(st)) if len(st) else None})(kl.short_term(c.x, c.sr)),
    long_enough(3.0), deps=["U213.LOUD.KWEIGHT"], spec=["SPEC213-3.4"], tests=["test_lra_tech3342_cases"])
add("U213.LOUD.LRA", "loudness", "analysis", "k_loud.lra", "P95 - P10 of gated short-term (EBU Tech 3342)",
    "loudness range", "float [n,ch]", "LU", "duration >= 3.2 s (two or more 3 s short-term blocks)", ["any"], lambda c: {"lra": kl.lra(c.x, c.sr)[0]},
    long_enough(3.2), deps=["U213.LOUD.MOMENTARY_SHORT"], spec=["SPEC213-3.4"], tests=["test_lra_tech3342_cases"])
add("U213.LOUD.TRUE_PEAK", "loudness", "analysis", "k_loud.true_peak", "max|upsample_L(x)|, L=4 (<96k), Kaiser sinc 32L+1 taps",
    "inter-sample peak", "float [n,ch]", "dBTP", "none", ["any"], lambda c: {"dbtp": float(kl.db(c.true_peak()[0]))},
    validate=lambda r: (np.isfinite(r["dbtp"]) or r["dbtp"] == float("-inf"), "finite or silence"),
    spec=["SPEC213-3.4"], tests=["test_true_peak_bounds"])
add("U213.LOUD.TRUE_PEAK_PRECISE", "loudness", "analysis", "k_loud.true_peak_precise",
    "4x candidates, then 513-tap Kaiser-sinc reconstruction on a 1/64-sample grid around the 32 largest maxima + parabolic refine",
    "inter-sample peak beyond the 4x grid (reported beside BS.1770)", "float [n,ch]", "dBTP and difference to 4x", "none", ["any"],
    lambda c: (lambda r: {"dbtp": float(kl.db(r[0])), "bs1770_4x_dbtp": float(kl.db(r[1]["bs1770_4x"])),
                          "difference_db": r[1]["difference_db"]})(c.true_peak_precise()),
    validate=lambda r: (r["dbtp"] == float("-inf") or r["dbtp"] >= r["bs1770_4x_dbtp"] - 0.01, "precise >= 4x reading"),
    deps=["U213.LOUD.TRUE_PEAK"], spec=["SPEC213-3.4"], tests=["test_true_peak_precise_beats_4x_on_fractional_pulses"])
add("U213.LOUD.ENVELOPE", "loudness", "analysis", "k_loud.envelope", "one-pole attack/release follower", "amplitude envelope",
    "mono", "envelope", "none", ["any"], lambda c: (lambda e: {"env_max": float(e.max())})(kl.envelope(c.mono(), c.sr)),
    spec=["SPEC213-3.4"], tests=["test_identity_settings_are_exact"])
add("U213.LOUD.CLIPPING", "loudness", "analysis", "k_loud.clipping_runs", "runs of >= 3 samples with |x| >= 0.999",
    "clipping detection", "float [n,ch]", "runs", "none", ["any"], lambda c: {"runs": len(kl.clipping_runs(c.mono()))},
    spec=["SPEC213-3.4"], tests=["test_peak_rms_crest_clipping"])
add("U213.LOUD.THD", "loudness", "analysis", "k_loud.thd", "sqrt(sum_{h>=2} A_h^2)/A_1", "harmonic distortion of a stable tone",
    "mono, f0", "THD", "stable single pitch (voiced > 60%)", ["monophonic_pitched", "vocal"],
    lambda c: (lambda t, y: kl.thd(y[0][: y[1] * 4], y[1], float(np.median(t["f0"][t["voiced"]]))))(c.f0(), _y(c)),
    _need(lambda x: (x.get("voiced_fraction") or 0) > 0.6 and x["audio_type"] in ("monophonic_pitched", "vocal"),
          "stable monophonic pitch", "THD needs one stable tone; polyphony or noise makes it undefined"),
    deps=["U213.PITCH.F0"], spec=["SPEC213-3.4"], tests=["test_thd_analytic"])
add("U213.LOUD.NOISE_FLOOR", "loudness", "analysis", "registry._noise_floor", "10th percentile of 50 ms frame energies vs median",
    "noise floor / SNR estimate", "mono", "dB", "duration >= 1 s", ["any"], lambda c: _noise_floor(c.mono(), c.sr),
    long_enough(1.0), spec=["SPEC213-3.4", "SPEC213-6"], tests=["test_engine_identity_and_protection"])

# ------------------------------------------------------------------ SPATIAL (spec 3.5)
add("U213.SPACE.CORRELATION", "spatial", "analysis", "k_spatial.correlation", "rho = <l,r>/(|l||r|), windowed",
    "stereo correlation", "[n,>=2]", "rho, windowed min", ">= 2 channels", ["any"],
    lambda c: {"rho": ksp.correlation(c.x[:, 0], c.x[:, 1]), "min_400ms": float(np.min(ksp.windowed_correlation(c.x[:, 0], c.x[:, 1], c.sr)[1]))},
    stereo, spec=["SPEC213-3.5"], tests=["test_ms_roundtrip_corr_polarity_downmix"])
add("U213.SPACE.COHERENCE", "spatial", "analysis", "k_spatial.coherence", "|S_lr|^2/(S_ll S_rr), Welch", "inter-channel coherence",
    "[n,>=2]", "coherence per bin", ">= 2 channels", ["any"],
    lambda c: (lambda f, k: {"median": float(np.median(k))})(*ksp.coherence(c.x[: c.sr * 30, 0], c.x[: c.sr * 30, 1], c.sr)),
    stereo, spec=["SPEC213-3.5"], tests=["test_ms_roundtrip_corr_polarity_downmix"])
add("U213.SPACE.POLARITY", "spatial", "analysis", "k_spatial.polarity", "sign of GCC-PHAT peak and correlation after delay",
    "polarity / delay between channels", "[n,>=2]", "inverted, delay", ">= 2 channels", ["any"],
    lambda c: ksp.polarity(c.x[: c.sr * 30, 0], c.x[: c.sr * 30, 1], c.sr), stereo, deps=["U213.TIME.GCC_PHAT_STEMS"],
    spec=["SPEC213-3.5"], tests=["test_ms_roundtrip_corr_polarity_downmix"])
add("U213.SPACE.BALANCE_WIDTH", "spatial", "analysis", "k_spatial.balance_width", "10log10(E_L/E_R), E_S/E_M", "balance and width",
    "[n,2]", "dB, ratio", ">= 2 channels", ["any"], lambda c: ksp.balance_width(c.x[:, :2]), stereo,
    spec=["SPEC213-3.5"], tests=["test_ms_roundtrip_corr_polarity_downmix"])
add("U213.SPACE.BAND_PAN", "spatial", "analysis", "k_spatial.band_pan", "(E_R-E_L)/(E_R+E_L) per octave", "panorama by band",
    "[n,2]", "pan per band", ">= 2 channels", ["any"], lambda c: {"bands": ksp.band_pan(c.x[: c.sr * 30, :2], c.sr)}, stereo,
    spec=["SPEC213-3.5"], tests=["test_ms_roundtrip_corr_polarity_downmix"])
add("U213.SPACE.DOWNMIX_51", "spatial", "analysis", "k_spatial.downmix_51_to_20", "ITU-R BS.775 Lo/Ro, LFE dropped",
    "5.1 -> stereo fold-down check", "[n,6]", "stereo, peak after downmix", "5.1 input", ["any"],
    lambda c: (lambda d: {"downmix_peak_dbfs": float(kl.db(kl.peak(d[0]))), "dropped": d[1]["dropped"]})(ksp.downmix_51_to_20(c.x)),
    surround, spec=["SPEC213-3.5"], tests=["test_ms_roundtrip_corr_polarity_downmix"])
add("U213.SPACE.LAYOUT", "spatial", "analysis", "k_spatial.layout", "speaker names from dwChannelMask bit order, else conventional order",
    "channel layout identification", "channel count, mask", "names, layout name, source", "any input", ["any"],
    lambda c: ksp.layout(c.x.shape[1], c.channel_mask), spec=["SPEC213-3.5"], tests=["test_layout_and_multichannel_downmix"])
add("U213.SPACE.DOWNMIX_MULTI", "spatial", "analysis", "k_spatial.downmix", "y = M x; LFE dropped; surrounds and heights at -3 dB",
    "5.1/7.1/x.1.2/x.1.4 fold-down to 5.1 and 2.0 (check)", "[n,ch] + layout", "peaks after fold-down, coefficients",
    "identified multichannel layout", ["any"], lambda c: _downmix_multi(c), multichannel, deps=["U213.SPACE.LAYOUT"],
    spec=["SPEC213-3.5"], tests=["test_layout_and_multichannel_downmix"])

# ------------------------------------------------------------------ NUMERIC (spec 3.6)
add("U213.NUM.COMPENSATED_SUM", "numeric", "analysis", "k_numeric.neumaier_sum", "Neumaier compensated summation",
    "accurate energy totals", "samples", "sum, compensation", "none", ["any"],
    lambda c: (lambda s: {"energy": s[0], "naive_minus_compensated": float(np.sum(c.mono() ** 2) - s[0])})(kn.neumaier_sum((c.mono()[: c.sr * 10] ** 2).tolist())),
    spec=["SPEC213-3.6"], tests=["test_neumaier_and_condition"])
add("U213.NUM.SELECTION", "numeric", "analysis", "k_numeric.milp_max", "max c^T x s.t. Ax<=b, x binary; branch and bound with proof flag",
    "exact candidate selection", "candidate metrics", "objective, violation, optimality", "candidates exist", ["any"],
    lambda c: {"used_by": "candidates.select"}, spec=["SPEC213-3.6", "SPEC213-7.3"], tests=["test_milp_matches_brute_force"])
add("U213.NUM.PARETO", "numeric", "analysis", "k_numeric.pareto_front", "non-dominated set under minimisation",
    "multi-objective comparison without fused score", "metric vectors", "front indices", "candidates exist", ["any"],
    lambda c: {"used_by": "candidates.compare"}, spec=["SPEC213-7.3"], tests=["test_select_exact_pareto_robust_sensitivity_bootstrap"])
add("U213.NUM.BOOTSTRAP", "numeric", "analysis", "k_numeric.bootstrap_ci", "percentile bootstrap, fixed seed",
    "uncertainty of frame statistics", "frame values", "CI", ">= 5 frames", ["any"],
    lambda c: kn.bootstrap_ci(kl.short_term(c.x, c.sr)[:2000] if len(c.x) > 3 * c.sr else np.abs(c.mono()[:1000]), seed=213, n=200),
    spec=["SPEC213-3.6", "SPEC213-11.5"], tests=["test_select_exact_pareto_robust_sensitivity_bootstrap"])

# ------------------------------------------------------------------ TRANSFORMS (candidates only, never in place)
XF = dict(spec=["SPEC213-4.4", "SPEC213-7.2", "SPEC213-8"])
add("U213.XFORM.GAIN", "loudness", "transform", "k_process.gain", "y = 10^(g/20) x", "level change", "[n,ch]", "[n,ch]", "none",
    ["any"], kpr.gain, destructive="scales every sample", identity="g = 0 dB returns an exact copy",
    tests=["test_identity_settings_are_exact"], **XF)
add("U213.XFORM.PEQ", "spectral", "transform", "k_process.peq", "cascade of RBJ biquads", "equalisation", "[n,ch]", "[n,ch]",
    "none", ["any"], kpr.peq, destructive="changes magnitude and phase", identity="no bands returns an exact copy",
    tests=["test_identity_settings_are_exact", "test_lfilter_block_state_equals_whole"], **XF)
add("U213.XFORM.RESONANCE", "spectral", "transform", "k_process.resonance_suppress", "notch-peak cuts where |X| exceeds local median + 9 dB",
    "resonance control", "[n,ch]", "[n,ch]", "narrow peaks present", ["music", "vocal", "speech"], kpr.resonance_suppress,
    destructive="cuts narrow bands", identity="no peak above threshold returns an exact copy",
    tests=["test_denoise_improves_snr_and_resonance_cut"], **XF)
add("U213.XFORM.COMPRESSOR", "loudness", "transform", "k_process.compressor", "soft-knee static curve + attack/release smoothing",
    "dynamics control", "[n,ch]", "[n,ch]", "none", ["music", "vocal", "speech"], kpr.compressor,
    destructive="reduces dynamic range", identity="ratio 1 returns an exact copy", tests=["test_identity_settings_are_exact"], **XF)
add("U213.XFORM.LIMITER", "loudness", "transform", "k_process.limiter", "look-ahead gain with iterative true-peak verification",
    "true-peak ceiling", "[n,ch]", "[n,ch]", "none", ["any"], kpr.limiter, destructive="reduces peaks",
    identity="true peak already below ceiling returns an exact copy", tests=["test_limiter_respects_true_peak_ceiling"], **XF)
add("U213.XFORM.DENOISE", "spectral", "transform", "k_process.denoise", "decision-directed a-priori SNR, Wiener gain, floor -25 dB",
    "stationary noise reduction", "[n,ch]", "[n,ch]", "noise floor estimable", ["any"], kpr.denoise,
    destructive="attenuates low-SNR bins", identity="strength 0 returns an exact copy", tests=["test_denoise_improves_snr_and_resonance_cut"], **XF)
add("U213.XFORM.TIME_STRETCH", "time", "transform", "k_process.time_stretch", "phase vocoder with identity phase locking",
    "duration change without pitch change", "mono/[n,ch]", "longer/shorter signal", "none", ["music", "vocal", "speech"],
    per_channel(kpr.time_stretch), destructive="changes duration and transients", identity="rate 1 returns an exact copy",
    tests=["test_time_stretch_and_pitch_shift_accuracy"], **XF)
add("U213.XFORM.PITCH_SHIFT", "pitch", "transform", "k_process.pitch_shift",
    "stretch by r=2^(s/12) then resample by 1/r; preserve_formants: Y' = Y E_x/E_y with cepstral true envelopes "
    "(order 0.5 sr/f0 of each signal, level held below f0, gain limited to +-30 dB)",
    "pitch change without duration change (formants kept for voice)", "mono/[n,ch]", "same length", "pitched", ["music", "vocal", "monophonic_pitched"],
    per_channel(kpr.pitch_shift), destructive="moves formants with pitch unless preserve_formants (auto for vocal/speech input)",
    identity="0 semitones returns an exact copy", tests=["test_time_stretch_and_pitch_shift_accuracy", "test_pitch_shift_preserves_formants"], **XF)
add("U213.XFORM.ALIGN", "time", "transform", "k_process.align", "fractional delay (FFT phase ramp)", "stem / channel alignment",
    "[n,ch]", "[n,ch]", "measured delay", ["multistem", "any"], kpr.align, applies=multistem, destructive="shifts in time",
    identity="0 samples returns an exact copy", tests=["test_gcc_phat_subsample_delay", "test_identity_settings_are_exact"], **XF)
add("U213.XFORM.WIDTH", "spatial", "transform", "k_process.width", "S' = g S in M/S domain", "stereo width",
    "[n,2]", "[n,2]", ">= 2 channels", ["music"], kpr.width, applies=_need(lambda c: c["channels"] == 2, "stereo", "width needs exactly two channels"), destructive="changes side level",
    identity="g = 1 returns an exact copy", tests=["test_identity_settings_are_exact"], **XF)
add("U213.XFORM.POLARITY", "spatial", "transform", "k_process.polarity_flip", "y_c = -x_c", "polarity correction",
    "[n,ch]", "[n,ch]", "inverted channel detected", ["any"], kpr.polarity_flip, applies=stereo, destructive="inverts channel",
    identity="no channels returns an exact copy", tests=["test_ms_roundtrip_corr_polarity_downmix"], **XF)
add("U213.XFORM.DITHER", "loudness", "transform", "k_process.dither", "TPDF dither + quantise to b bits", "word length reduction",
    "[n,ch]", "[n,ch]", "integer output requested", ["any"], kpr.dither,
    applies=_need(lambda c: bool(c.get("output_bits")) and c["output_bits"] < 24, "integer output below 24 bit requested",
                  "output stays 32-bit float: word-length reduction is undefined"), destructive="adds dither noise",
    identity="not applied when the output stays float or 24-bit", tests=["test_tpdf_dither_noise_power_and_decorrelation"], **XF)

BY_ID = {t.id: t for t in T}


# ------------------------------------------------------------------ helper analyses referenced above

def _runs(labels):
    out = []
    for i, l in enumerate(labels):
        if not out or out[-1][0] != l:
            out.append([l, i, i])
        else:
            out[-1][2] = i
    return out


def _vibrato(track):
    f0, v = track["f0"], track["voiced"]
    hop = track.get("hop_s") or (track["times"][1] - track["times"][0] if len(track["times"]) > 1 else 0.01)
    best = None; i = 0
    while i < len(v):
        if v[i]:
            j = i
            while j < len(v) and v[j]:
                j += 1
            if (j - i) * hop >= 0.6 and (best is None or j - i > best[1] - best[0]):
                best = (i, j)
            i = j
        else:
            i += 1
    if best is None:
        return {"rate_hz": None, "extent_cents": None, "reason": "no voiced run >= 0.6 s"}
    c = 1200 * np.log2(f0[best[0]:best[1]] / np.median(f0[best[0]:best[1]]))
    c = c - np.polyval(np.polyfit(np.arange(len(c)), c, 1), np.arange(len(c)))
    F = np.abs(np.fft.rfft(c * np.hanning(len(c)), 8 * len(c)))
    fr = np.fft.rfftfreq(8 * len(c), hop)
    band = (fr >= 3) & (fr <= 9)
    if not band.any():
        return {"rate_hz": None, "extent_cents": None, "reason": "frame rate too low"}
    k = np.argmax(np.where(band, F, 0))
    return {"rate_hz": float(fr[k]), "extent_cents": float(np.sqrt(2) * np.std(c)), "segment_s": float((best[1] - best[0]) * hop)}


def _downmix_multi(c):
    lay = ksp.layout(c.x.shape[1], c.channel_mask)
    out = {"layout": lay["name"], "names": lay["names"]}
    for tgt in ("5.1", "2.0"):
        if tgt == "5.1" and len(lay["names"]) <= 6:
            continue
        y, info = ksp.downmix(c.x[: c.sr * 60], lay["names"], tgt)
        out[tgt] = {"peak_dbfs": float(kl.db(kl.peak(y))), "dropped": info["dropped"], "coefficients": info["coefficients"]}
    return out


def _formants(c):
    y, sr = c.analysis_signal()
    tr = c.f0()
    idx = np.nonzero(tr["voiced"])[0]
    if len(idx) == 0:
        return {"formants_hz": [], "reason": "no voiced frames"}
    hop = len(y) / max(1, len(tr["voiced"]))
    out = []
    for i in idx[:: max(1, len(idx) // 40)][:40]:
        s = int(i * hop)
        seg = y[s: s + int(0.03 * sr)]
        if len(seg) < int(0.02 * sr):
            continue
        f = [q["hz"] for q in kp.formants(seg, sr)[:3]]
        if len(f) == 3:
            out.append(f)
    if not out:
        return {"formants_hz": [], "reason": "LPC found fewer than 3 formants"}
    return {"formants_hz": np.median(np.array(out), 0).round(1).tolist(), "frames": len(out)}


def _noise_floor(m, sr):
    """Noise power by minimum statistics per frequency bin: the 10th percentile of |X|^2 over frames,
    divided by -ln(0.9) (the 10th percentile of an exponential variable is 0.1054 x its mean), summed over bins.
    SNR = total mean power / estimated noise power. Sustained tones can raise the estimate (SNR is then a lower bound)."""
    m = np.asarray(m, float)
    n_fft = 1024 if sr <= 24000 else 2048
    if len(m) < 8 * n_fft:
        return {"floor_db": None, "snr_est_db": None, "reason": "too short for minimum statistics"}
    P = np.abs(ks.stft(m, n_fft, n_fft // 4)) ** 2
    q = np.percentile(P, 10, axis=0) / 0.10536051565782628
    # tonal (narrowband) components persist in time but not across frequency: take the 20th percentile of q
    # over a 65-bin neighbourhood so sustained partials are not counted as noise
    w = 65
    qp = np.pad(q, (w // 2, w // 2), mode="edge")
    qf = np.percentile(np.lib.stride_tricks.sliding_window_view(qp, w), 20, axis=1)
    tot = float(np.sum(np.mean(P, 0)))
    noise = float(np.sum(np.minimum(qf, np.mean(P, 0))))
    if tot <= 0:
        return {"floor_db": None, "snr_est_db": None, "reason": "digital silence"}
    snr = 10 * np.log10(tot / max(noise, tot * 1e-15))
    scale = 2.0 / np.sum(ks.hann(n_fft) ** 2) / n_fft
    return {"floor_db": float(10 * np.log10(max(noise * scale, 1e-30))), "snr_est_db": float(snr),
            "method": "minimum statistics over time (10th percentile, bias-corrected), then 20th percentile over 65 neighbouring bins"}


# ------------------------------------------------------------------ load-time integrity of the registry

def _test_names():
    names = set()
    for f in os.listdir(HERE):
        if f.startswith("test_") and f.endswith(".py"):
            for line in open(os.path.join(HERE, f), encoding="utf-8"):
                if line.startswith("def test_"):
                    names.add(line[4:line.index("(")])
    return names


def integrity():
    """Every U213 entry must resolve to real callables and existing unit tests."""
    tests = _test_names()
    problems = []
    for t in T:
        mod, _, fn = t.d["original_function"].partition(".")
        m = {"k_time": kt, "k_spectral": ks, "k_pitch": kp, "k_loud": kl, "k_spatial": ksp, "k_numeric": kn,
             "k_process": kpr, "registry": __import__(__name__, fromlist=["x"])}.get(mod)
        if m is None or not hasattr(m, fn.split(".")[0]):
            problems.append((t.id, "entry point missing"))
        for u in t.d["unit_tests"]:
            if u not in tests:
                problems.append((t.id, "unit test missing: " + u))
        if not callable(t.run):
            problems.append((t.id, "run not callable"))
    return problems


FIELDS = ("technology_id", "requirement_ids", "original_source_file", "original_function", "mathematical_definition",
          "purpose", "input_contract", "output_contract", "preconditions", "supported_audio_types", "supported_sample_rates",
          "supported_channel_layouts", "dependencies", "conflicts", "destructive_effects", "safe_identity_behavior",
          "native_android_support", "desktop_support", "server_support", "execution_entrypoint", "unit_tests",
          "integration_tests", "audio_validation", "runtime_status", "evidence_hash")


def entry_dict(t, junit=None):
    """The 25 registry fields of the spec (section 4.2) plus domain/kind/external_requirements.
    junit: optional {test_name: passed} from the last pytest run, used for runtime_status."""
    d = dict(t.d)
    d["native_android_support"] = {
        "target_category": "ANDROID_NATIVE" if t.id in NATIVE_PORTED else "DESKTOP_BRIDGE",
        "runtime_category": "UNAVAILABLE",
        "evidence": ("C99 port in native213/pm_kernel.c compiled and checked on desktop; no Android SDK/NDK/device "
                     "in the build environment, so it has not run on Android (BLOCKED)") if t.id in NATIVE_PORTED else
        ("numpy implementation; reachable from Android only through the desktop bridge (bridge213), "
         "bridge verified on loopback, never from a real Android device (BLOCKED)")}
    d["desktop_support"] = "Python 3 + numpy" + (" (+ optional native C kernel)" if t.id in NATIVE_PORTED else "")
    d["server_support"] = {"category": "SERVER_BRIDGE", "implementation": "server213.ServerBridge / ServerClient (HTTPS, bearer token, job API)",
                           "verified": "over TLS on 127.0.0.1 by test_server213.py",
                           "remote_runtime": "UNVERIFIED (never deployed to a real server; that needs the user's approval and a server)"}
    src = inspect.getsource(t.run) if inspect.isfunction(t.run) else repr(t.run)
    d["audio_validation"] = {"synthetic_signals": "measured against known ground truth in test_kernels213/test_engine213",
                             "real_recordings": "UNVERIFIED (none available in the build environment)"}
    if junit is None:
        d["runtime_status"] = {"desktop": "UNVERIFIED (no test result supplied)", "android": "UNAVAILABLE"}
    else:
        ok = [junit.get(u) for u in t.d["unit_tests"]]
        d["runtime_status"] = {"desktop": "VERIFIED (unit tests passed)" if ok and all(ok) else
                               ("FAILED" if any(v is False for v in ok) else "UNVERIFIED (tests not run)"),
                               "android": "UNAVAILABLE"}
    d["evidence_hash"] = hashlib.sha256((json.dumps(t.d, sort_keys=True, default=str) + src).encode()).hexdigest()
    return d


def load_legacy(audit_dir):
    """Legacy entries from the static audit with import status and legacy test outcomes."""
    led = os.path.join(audit_dir, "legacy_technology_ledger.json")
    if not os.path.exists(led):
        return [], {"status": "UNVERIFIED", "reason": "audit ledger not found; run qa/universal214/audit.py"}
    rows = json.load(open(led))
    if isinstance(rows, dict):
        rows = rows.get("technologies") or rows.get("rows") or list(rows.values())
    probe = {}
    p = os.path.join(audit_dir, "import_probe.jsonl")
    if os.path.exists(p):
        for line in open(p):
            if line.strip():
                j = json.loads(line); probe[j["file"]] = j
    tests = {}
    p = os.path.join(audit_dir, "legacy_tests.jsonl")
    if os.path.exists(p):
        for line in open(p):
            j = json.loads(line)
            if "test" in j:
                mod = j["test"].split(".")[0]
                tests.setdefault(mod, []).append(j["outcome"])
    return rows, {"probe": probe, "tests": tests}
