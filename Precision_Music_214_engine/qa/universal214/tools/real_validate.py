"""Validation of U213 technologies on real recordings (no synthetic signals).

Data (downloaded separately; only URLs and SHA-256 are recorded, the audio is not redistributed):
  MAESTRO v3.0.0 (piano audio + aligned MIDI, CC BY-NC-SA 4.0)   storage.googleapis.com/magentadata/datasets/maestro
  Groove MIDI Dataset v1.0.0 (drum audio + MIDI, CC BY 4.0)        storage.googleapis.com/magentadata/datasets/groove
  NSynth test set (single notes with pitch labels, CC BY 4.0)    storage.googleapis.com/download.magenta.tensorflow.org
  librosa example recordings (LibriSpeech excerpts, songs; CC)   raw.githubusercontent.com/librosa/data

usage: python -I tools/real_validate.py DATA_DIR OUT_JSON [--only name,name]
Each evaluation calls the engine's own entry points (FeatureCache / registry lambdas / k_* kernels) and compares
with the dataset labels.  Numbers are reported as measured; no threshold is tuned on these files.
"""
import hashlib
import io
import json
import os
import struct
import sys
import tarfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from universal214 import io213, cache as CA, registry as R, k_pitch as kp, k_process as kpr, k_spectral as ks, k_time as kt  # noqa: E402


def sha(p):
    return io213.sha256_file(p)


# ------------------------------------------------------------------------------------------------ MIDI (SMF 0/1)

def _vlq(b, i):
    v = 0
    while True:
        c = b[i]; i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            return v, i


def read_midi(path):
    """Notes [(onset_s, offset_s, pitch, velocity)] with sustain pedal (CC64 >= 64) extending note offsets,
    tempo map, time signatures."""
    b = open(path, "rb").read()
    assert b[:4] == b"MThd"
    fmt, ntr, div = struct.unpack(">HHH", b[8:14])
    i = 14
    events = []   # (tick, order, kind, data)
    for _ in range(ntr):
        assert b[i:i + 4] == b"MTrk"
        ln = struct.unpack(">I", b[i + 4:i + 8])[0]
        j, end, tick, run = i + 8, i + 8 + ln, 0, None
        while j < end:
            dt, j = _vlq(b, j); tick += dt
            st = b[j]
            if st == 0xFF:
                typ = b[j + 1]; ln2, j = _vlq(b, j + 2); data = b[j:j + ln2]; j += ln2
                if typ == 0x51:
                    events.append((tick, 0, "tempo", int.from_bytes(data, "big")))
                elif typ == 0x58:
                    events.append((tick, 0, "timesig", (data[0], 2 ** data[1])))
                continue
            if st in (0xF0, 0xF7):
                ln2, j = _vlq(b, j + 1); j += ln2
                continue
            if st & 0x80:
                run = st; j += 1
            st = run
            hi = st & 0xF0
            if hi in (0xC0, 0xD0):
                d = (b[j],); j += 1
            else:
                d = (b[j], b[j + 1]); j += 2
            if hi == 0x90 and d[1] > 0:
                events.append((tick, 2, "on", (st & 0x0F, d[0], d[1])))
            elif hi == 0x80 or (hi == 0x90 and d[1] == 0):
                events.append((tick, 1, "off", (st & 0x0F, d[0])))
            elif hi == 0xB0 and d[0] == 64:
                events.append((tick, 1, "pedal", (st & 0x0F, d[1] >= 64)))
        i = end
    events.sort(key=lambda e: (e[0], e[1]))
    # tick -> seconds
    tempo, last_tick, last_s = 500000, 0, 0.0
    out_t = []
    for e in events:
        s = last_s + (e[0] - last_tick) * tempo / (div * 1e6)
        last_tick, last_s = e[0], s
        if e[2] == "tempo":
            tempo = e[3]
        out_t.append((s, e))
    notes, active, pedal, held = [], {}, False, []
    timesig = [(s, e[3]) for s, e in out_t if e[2] == "timesig"]
    tempos = [(s, 6e7 / e[3]) for s, e in out_t if e[2] == "tempo"]
    for s, e in out_t:
        k = e[2]
        if k == "on":
            ch, p, v = e[3]
            if (ch, p) in active:                 # re-strike: close the sounding note
                o, vv = active.pop((ch, p)); notes.append([o, s, p, vv])
            held = [h for h in held if not (h[0] == ch and h[1] == p and not notes.append([h[2], s, p, h[3]]))]
            active[(ch, p)] = (s, v)
        elif k == "off":
            ch, p = e[3]
            if (ch, p) in active:
                o, v = active.pop((ch, p))
                if pedal:
                    held.append((ch, p, o, v))
                else:
                    notes.append([o, s, p, v])
        elif k == "pedal":
            pedal = e[3][1]
            if not pedal:
                for ch, p, o, v in held:
                    notes.append([o, s, p, v])
                held = []
    end = out_t[-1][0] if out_t else 0.0
    for (ch, p), (o, v) in active.items():
        notes.append([o, end, p, v])
    for ch, p, o, v in held:
        notes.append([o, end, p, v])
    notes.sort()
    return {"notes": notes, "timesig": timesig, "tempos": tempos}


# ------------------------------------------------------------------------------------------------ matching

def match_notes(ref, est, onset_tol=0.05, pitch_key=lambda p: int(round(p))):
    """Optimal one-to-one matching (onset within tol and same pitch): precision, recall, F."""
    from scipy.optimize import linear_sum_assignment
    if not ref or not est:
        return {"precision": 0.0, "recall": 0.0, "f": 0.0, "n_ref": len(ref), "n_est": len(est), "matched": 0}
    R0 = np.array([[r[0], pitch_key(r[2])] for r in ref]); E0 = np.array([[e[0], pitch_key(e[1])] for e in est])
    ok = (np.abs(R0[:, None, 0] - E0[None, :, 0]) <= onset_tol) & (R0[:, None, 1] == E0[None, :, 1])
    cost = np.where(ok, np.abs(R0[:, None, 0] - E0[None, :, 0]), 1e6)
    ri, ei = linear_sum_assignment(cost)
    m = int(np.sum(ok[ri, ei]))
    p, r = m / len(est), m / len(ref)
    return {"precision": p, "recall": r, "f": 2 * p * r / (p + r) if p + r else 0.0, "n_ref": len(ref), "n_est": len(est), "matched": m}


def mono(x):
    return x.mean(1) if x.ndim == 2 else x


# ------------------------------------------------------------------------------------------------ evaluations

def eval_maestro(data):
    d = os.path.join(data, "maestro")
    sel = json.load(open(os.path.join(d, "selection.json")))
    rows, files = [], []
    poly_frames = {"tp": 0, "fp": 0, "fn": 0, "tp_chroma": 0, "frames": 0}
    chord = {"segments": 0, "exact": 0, "root": 0, "pcset_jaccard_sum": 0.0, "ref_chords": 0}
    for r in sel:
        wav = os.path.join(d, r["audio_filename_local"]); mid = os.path.join(d, r["midi_filename_local"])
        files.append({"file": r["audio_filename"], "sha256": sha(wav), "midi": r["midi_filename"], "midi_sha256": sha(mid)})
        info = io213.probe(wav)
        x, sr, _ = io213.decode(wav, info)
        x = x[: int(sr * 30)]
        M = read_midi(mid)
        c = CA.FeatureCache(x, sr)
        t0 = time.perf_counter()
        notes, ninfo = c.poly_notes(30)
        y, asr = c.analysis_signal()
        dur = len(y) / asr
        ref = [n for n in M["notes"] if n[0] < dur - 0.05]
        est = [(n["onset_s"], n["midi"]) for n in notes]
        m50 = match_notes(ref, est, 0.05)
        m100 = match_notes(ref, est, 0.10)
        mpc = match_notes(ref, est, 0.05, pitch_key=lambda p: int(round(p)) % 12)
        # frame-level polyphonic pitch (k_pitch.poly_pitch, one 8192-sample window per frame)
        for t in np.arange(0.5, dur - 0.6, 0.5):
            i = int(t * asr)
            v = kp.poly_pitch(y[i:], asr)
            got = {int(round(q["midi"])) for q in v}
            mid_t = t + 0.5 * 8192 / asr
            truth = {int(n[2]) for n in M["notes"] if n[0] <= mid_t - 0.05 and n[1] >= mid_t + 0.05}
            poly_frames["tp"] += len(got & truth); poly_frames["fp"] += len(got - truth); poly_frames["fn"] += len(truth - got)
            poly_frames["tp_chroma"] += len({g % 12 for g in got} & {g % 12 for g in truth})
            poly_frames["frames"] += 1
        # extended chords: the engine's labels from audio vs the same namer applied to the MIDI notes per 0.5 s
        segs = c.chord_segments(0.5, 30)
        refs = kp.chord_segments([{"onset_s": n[0], "offset_s": n[1], "midi": n[2]} for n in M["notes"] if n[0] < dur],
                                 dur, 0.5)
        for g, rg in zip(segs, refs):
            if rg.get("label") in (None, "N"):
                continue
            chord["segments"] += 1
            chord["exact"] += int(g.get("label") == rg.get("label"))
            chord["root"] += int(g.get("root") is not None and g.get("root") == rg.get("root"))
            ep, rp = set(g.get("pitch_classes") or []), set(rg.get("pitch_classes") or [])
            chord["pcset_jaccard_sum"] += len(ep & rp) / max(1, len(ep | rp))
        rows.append({"piece": "%s - %s (%s)" % (r["canonical_composer"], r["canonical_title"], r["year"]),
                     "seconds": round(dur, 2), "ref_notes": len(ref), "est_notes": len(est),
                     "note_f_onset50ms_pitch": round(m50["f"], 4), "precision": round(m50["precision"], 4),
                     "recall": round(m50["recall"], 4), "note_f_onset100ms": round(m100["f"], 4),
                     "note_f_onset50ms_pitch_class": round(mpc["f"], 4), "runtime_s": round(time.perf_counter() - t0, 2)})
    tp, fp, fn = poly_frames["tp"], poly_frames["fp"], poly_frames["fn"]
    pf = {"frames": poly_frames["frames"], "precision": tp / max(1, tp + fp), "recall": tp / max(1, tp + fn)}
    pf["f"] = 2 * pf["precision"] * pf["recall"] / max(1e-12, pf["precision"] + pf["recall"])
    pf["chroma_precision"] = poly_frames["tp_chroma"] / max(1, tp + fp)
    ch = {"segments_with_reference_chord": chord["segments"],
          "label_exact_rate": chord["exact"] / max(1, chord["segments"]),
          "root_rate": chord["root"] / max(1, chord["segments"]),
          "pitch_class_jaccard_mean": chord["pcset_jaccard_sum"] / max(1, chord["segments"]),
          "reference": "k_pitch.chord_segments (the engine's namer, same 0.5 s segments and overlap rule) applied to "
                       "the aligned MIDI notes (sustain pedal applied); segments whose reference is N are skipped"}
    allf = [x["note_f_onset50ms_pitch"] for x in rows]
    return {"dataset": "MAESTRO v3.0.0 test split (first 30 s of each performance; audio vs aligned MIDI)",
            "files": files, "pieces": rows,
            "poly_notes": {"mean_f_onset50ms": float(np.mean(allf)), "min": float(np.min(allf)), "max": float(np.max(allf)),
                           "pieces": len(rows),
                           "synthetic_reference": "0.915 on 16 unseen synthetic pieces (213 report)"},
            "poly_pitch_frames": pf, "chords_ext": ch}


def _tempo_classes(rows):
    out = {}
    for x in rows:
        if not x["bpm_est"]:
            k = "none"
        else:
            r = x["bpm_est"] / x["bpm_label"]
            k = next((n for f, n in ((1, "x1"), (2, "x2"), (0.5, "x0.5"), (1.5, "x3/2"), (2 / 3, "x2/3"), (3, "x3"),
                                     (1 / 3, "x1/3"), (4 / 3, "x4/3"), (0.75, "x3/4")) if abs(r / f - 1) <= 0.04), "other")
        out[k] = out.get(k, 0) + 1
    return out


def eval_groove(data):
    sel = json.load(open(os.path.join(data, "groove_selection.json")))
    rows, files = [], []
    for r in sel:
        wav = os.path.join(data, r["audio_local"])
        files.append({"file": r["audio_filename"], "sha256": sha(wav)})
        x, sr, _ = io213.decode(wav)
        c = CA.FeatureCache(x, sr)
        t = R.BY_ID["U213.TIME.TEMPO"].run(c)
        dm = R.BY_ID["U213.TIME.DOWNBEAT_METER"].run(c)
        bpm = float(r["bpm"]); est = t.get("bpm")
        # meter from the labelled beat grid (quarter notes at the labelled tempo from t=0; Groove audio is rendered
        # from the MIDI, which starts on a bar line) isolates the bar-profile scorer from the beat tracker
        y, ysr = c.analysis_signal()
        gt = np.arange(0.0, len(y) / ysr - 0.1, 60.0 / bpm)
        dm_gt = kt.downbeat(y, ysr, gt)
        ratio = est / bpm if est else None
        acc1 = bool(ratio and abs(ratio - 1) <= 0.04)
        acc2 = bool(ratio and any(abs(ratio / k - 1) <= 0.04 for k in (1, 2, 0.5, 3, 1 / 3)))
        num = int(r["time_signature"].split("-")[0])
        rows.append({"file": os.path.basename(r["audio_local"]), "style": r["style"], "time_signature": r["time_signature"],
                     "bpm_label": bpm, "bpm_est": est, "acc1": acc1, "acc2": acc2, "meter_est": dm.get("meter"),
                     "meter_alternatives": dm.get("alternatives"), "meter_label_numerator": num,
                     "meter_from_labelled_beats": dm_gt.get("meter"), "tempo_strength": t.get("strength"),
                     "tempo_best_guess_bpm": t.get("best_guess_bpm")})
    by_ts = {}
    for x in rows:
        by_ts.setdefault(x["time_signature"], []).append(x)
    meter = {}
    for ts, lst in sorted(by_ts.items()):
        num = int(ts.split("-")[0])
        okf = lambda m: m == num or (num == 6 and m == 3)
        ok = [x for x in lst if okf(x["meter_est"])]
        meter[ts] = {"n": len(lst), "correct": len(ok), "estimates": [x["meter_est"] for x in lst],
                     "correct_from_labelled_beats": sum(okf(x["meter_from_labelled_beats"]) for x in lst),
                     "estimates_from_labelled_beats": [x["meter_from_labelled_beats"] for x in lst],
                     "rule": "meter == numerator" + (" (6/8: 3 accepted = two bars of three eighth-note beats; 2 and 6 "
                                                     "are not candidates of k_time.downbeat)" if num == 6 else "")}
    return {"dataset": "Groove MIDI Dataset v1.0.0 (beats; tempo label = performance tempo, meter = time signature)",
            "files": files, "items": rows,
            "tempo": {"n": len(rows), "acc1_4pct": sum(x["acc1"] for x in rows) / len(rows),
                      "acc2_octave_4pct": sum(x["acc2"] for x in rows) / len(rows),
                      "tempo_range_bpm": [min(x["bpm_label"] for x in rows), max(x["bpm_label"] for x in rows)],
                      "no_tempo_returned": sum(1 for x in rows if not x["bpm_est"]),
                      "error_classes": _tempo_classes(rows)},
            "meter": meter}


def eval_nsynth(data, max_notes=300):
    tgz = os.path.join(data, "nsynth", "nsynth-test.jsonwav.tar.gz")
    files = [{"file": "nsynth-test.jsonwav.tar.gz", "sha256": sha(tgz)}]
    meta = None
    wavs = {}
    with tarfile.open(tgz, "r:gz") as tf:
        for m in tf:
            if m.name.endswith("examples.json"):
                meta = json.load(tf.extractfile(m))
            elif m.name.endswith(".wav"):
                key = os.path.basename(m.name)[:-4]
                wavs[key] = tf.extractfile(m).read()
    keys = sorted(k for k, v in meta.items() if v["instrument_source_str"] == "acoustic" and 32 <= v["pitch"] <= 83)
    # spread over instrument families and pitches: every k-th note of the sorted list
    step = max(1, len(keys) // max_notes)
    keys = keys[::step][:max_notes]
    rows = []
    for k in keys:
        v = meta[k]
        x, sr = _wav_bytes(wavs[k])
        x = x[: int(sr * 2.0)]
        c = CA.FeatureCache(x[:, None], sr)
        tr = c.f0()
        hop = len(x) / max(1, len(tr["f0"]))
        tt = np.arange(len(tr["f0"])) * hop / sr
        w = (tt >= 0.1) & (tt <= 1.9)
        f0 = tr["f0"][w]; vo = tr["voiced"][w]
        ref = 440.0 * 2 ** ((v["pitch"] - 69) / 12)
        if not np.any(w):
            continue
        cents = 1200 * np.log2(np.maximum(f0[vo], 1e-9) / ref)
        rows.append({"note": k, "family": v["instrument_family_str"], "midi": v["pitch"],
                     "voiced_fraction": float(vo.mean()),
                     "within_50c": float(np.mean(np.abs(cents) <= 50)) if len(cents) else 0.0,
                     "octave_err": float(np.mean(np.abs(np.abs(cents) - 1200) <= 50)) if len(cents) else 0.0,
                     "median_cents": float(np.median(cents)) if len(cents) else None})
    fam = {}
    for x in rows:
        fam.setdefault(x["family"], []).append(x)
    rpa = float(np.mean([x["within_50c"] * x["voiced_fraction"] for x in rows]))
    return {"dataset": "NSynth test, acoustic instruments, MIDI pitch 32..83 (inside the 50..1000 Hz range of k_pitch.yin), first 2 s",
            "files": files, "notes": len(rows),
            "raw_pitch_accuracy_50c": rpa,
            "voiced_frame_accuracy_50c": float(np.mean([x["within_50c"] for x in rows])),
            "voicing_recall": float(np.mean([x["voiced_fraction"] for x in rows])),
            "octave_error_rate": float(np.mean([x["octave_err"] for x in rows])),
            "by_family": {f: {"n": len(l), "within_50c": float(np.mean([x["within_50c"] for x in l]))} for f, l in sorted(fam.items())},
            "items": rows}


def _wav_bytes(b):
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as fh:
        fh.write(b); fh.flush()
        x, sr, _ = io213.decode(fh.name)
    return mono(x), sr


def _lpc_formants(seg, sr, order=None):
    """Independent LPC formant estimate (autocorrelation method, Levinson-Durbin, root angles), not k_pitch.formants."""
    seg = np.asarray(seg, float)
    seg = np.r_[seg[0], seg[1:] - 0.97 * seg[:-1]] * np.hamming(len(seg))
    order = order or int(2 + sr / 1000)
    r = np.correlate(seg, seg, "full")[len(seg) - 1: len(seg) + order]
    if r[0] <= 0:
        return []
    a = np.zeros(order + 1); a[0] = 1.0; e = r[0]
    for i in range(1, order + 1):
        k = -(r[i] + a[1:i] @ r[1:i][::-1]) / e
        a[1:i + 1] = a[1:i + 1] + k * np.r_[a[1:i][::-1], 1.0]
        e *= 1 - k * k
    roots = np.roots(a)
    roots = roots[np.imag(roots) > 0]
    f = np.angle(roots) * sr / (2 * np.pi)
    bw = -np.log(np.abs(roots)) * sr / np.pi
    f = np.sort(f[(f > 200) & (bw < 400)])
    return list(f[:3])


def _formant_track(x, sr):
    """F1/F2 medians over voiced 30 ms frames (YIN voicing of the engine; LPC above)."""
    y = x
    if sr > 11025:
        y = kpr.resample(x, sr, 11025); sr = 11025
    tr = kp.yin(y, sr)
    hop = len(y) / max(1, len(tr["voiced"]))
    F = []
    for i in np.nonzero(tr["voiced"])[0][::2]:
        s = int(i * hop); seg = y[s:s + int(0.03 * sr)]
        if len(seg) < int(0.03 * sr):
            continue
        f = _lpc_formants(seg, sr, 12)
        if len(f) >= 2:
            F.append(f[:2])
    F = np.array(F)
    f0 = float(np.median(tr["f0"][tr["voiced"]])) if np.any(tr["voiced"]) else None
    return (np.median(F, 0) if len(F) else None), f0, len(F)


def eval_formants(data):
    d = os.path.join(data, "librosa")
    items = [("libri1 (LibriSpeech 5703-47212-0000, male)", "5703-47212-0000.hq.ogg"),
             ("libri2 (LibriSpeech 3436-172162-0000, male)", "3436-172162-0000.hq.ogg"),
             ("libri3 (LibriSpeech 198-209-0000, female)", "198-209-0000.hq.ogg"),
             ("fishin (sung vocal with band)", "Karissa_Hobbs_-_Lets_Go_Fishin.hq.ogg")]
    rows, files = [], []
    for name, f in items:
        p = os.path.join(d, f)
        files.append({"file": f, "sha256": sha(p)})
        x, sr, _ = io213.decode(p)
        x = mono(x)[: int(sr * 15)]
        F_in, f0_in, n_in = _formant_track(x, sr)
        for st in (4, -4):
            for pf in (True, False):
                y, _ = kpr.pitch_shift(x, sr, st, preserve_formants=pf)
                F_out, f0_out, n_out = _formant_track(y, sr)
                exp = 2 ** (st / 12)
                rows.append({"item": name, "semitones": st, "preserve_formants": pf,
                             "f0_ratio": (f0_out / f0_in) if (f0_in and f0_out) else None, "f0_ratio_expected": exp,
                             "F1_ratio": float(F_out[0] / F_in[0]) if F_out is not None and F_in is not None else None,
                             "F2_ratio": float(F_out[1] / F_in[1]) if F_out is not None and F_in is not None else None,
                             "frames_in": n_in, "frames_out": n_out})
    def agg(pf):
        rr = [r for r in rows if r["preserve_formants"] == pf and r["F1_ratio"]]
        dev = [abs(1200 * np.log2(r["F1_ratio"])) for r in rr] + [abs(1200 * np.log2(r["F2_ratio"])) for r in rr]
        mov = [1200 * np.log2(r["F1_ratio"]) / (100 * r["semitones"]) for r in rr] + \
              [1200 * np.log2(r["F2_ratio"]) / (100 * r["semitones"]) for r in rr]
        return {"n": len(rr), "median_abs_formant_shift_cents": float(np.median(dev)),
                "median_formant_shift_fraction_of_pitch_shift": float(np.median(mov))}
    return {"dataset": "librosa example recordings (LibriSpeech read speech x3, sung vocal x1), first 15 s",
            "method": "pitch_shift +-4 semitones with and without preserve_formants; F1/F2 by an independent LPC "
                      "estimator on voiced 30 ms frames (median); ratio out/in",
            "files": files, "items": rows, "preserved": agg(True), "not_preserved": agg(False)}


def eval_masking(data):
    """Inter-stem masking (k_spectral.masking_ratio via StemCache.stem_masking) on two real stems: MAESTRO piano and
    Groove drums.  No perceptual ground truth exists for these files; the check is the expected direction: the
    masked fraction of the piano rises with the drum level."""
    ms = json.load(open(os.path.join(data, "maestro", "selection.json")))[0]
    gr = [r for r in json.load(open(os.path.join(data, "groove_selection.json"))) if r["time_signature"] == "4-4"][10]
    pw = os.path.join(data, "maestro", ms["audio_filename_local"]); dw = os.path.join(data, gr["audio_local"])
    xp, srp, _ = io213.decode(pw); xd, srd, _ = io213.decode(dw)
    if srp != srd:
        xd = np.stack([kpr.resample(xd[:, c], srd, srp) for c in range(xd.shape[1])], 1)
    n = int(20 * srp)
    pia = mono(xp)[:n]; dru = mono(xd)[:n]
    if len(dru) < n:
        dru = np.r_[dru, np.zeros(n - len(dru))]
    rows = []
    for g in (-24, -12, -6, 0, 6, 12):
        c = CA.StemCache([pia[:, None], (dru * 10 ** (g / 20))[:, None]], srp)
        r = R.BY_ID["U213.SPEC.MASKING_STEMS"].run(c)
        piano_by_drums = next(p["masked_band_fraction"] for p in r["pairs"] if p["target"] == 0 and p["masker"] == 1)
        drums_by_piano = next(p["masked_band_fraction"] for p in r["pairs"] if p["target"] == 1 and p["masker"] == 0)
        rows.append({"drum_gain_db": g, "piano_masked_by_drums": piano_by_drums, "drums_masked_by_piano": drums_by_piano})
    a = [r["piano_masked_by_drums"] for r in rows]; b = [r["drums_masked_by_piano"] for r in rows]
    return {"dataset": "real stems: MAESTRO piano (%s) + Groove drums (%s), first 20 s" % (ms["canonical_title"], gr["style"]),
            "files": [{"file": ms["audio_filename"], "sha256": sha(pw)}, {"file": gr["audio_filename"], "sha256": sha(dw)}],
            "items": rows, "piano_fraction_non_decreasing_with_drum_level": bool(np.all(np.diff(a) >= -1e-12)),
            "drum_fraction_non_increasing_with_drum_level": bool(np.all(np.diff(b) <= 1e-12)),
            "note": "direction check on real signals; no listening-test ground truth"}


def eval_meter_extra(data):
    """3/4 waltz from the librosa examples (no labelled downbeats; meter from the piece title)."""
    p = os.path.join(data, "librosa", "147793__setuniman__sweet-waltz-0i-22mi.hq.ogg")
    x, sr, _ = io213.decode(p)
    c = CA.FeatureCache(x, sr)
    dm = R.BY_ID["U213.TIME.DOWNBEAT_METER"].run(c)
    t = R.BY_ID["U213.TIME.TEMPO"].run(c)
    return {"file": os.path.basename(p), "sha256": sha(p), "label": "3/4 (waltz)", "meter_est": dm.get("meter"),
            "alternatives": dm.get("alternatives"), "bpm_est": t.get("bpm")}


def main():
    data, out = sys.argv[1], sys.argv[2]
    only = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1].split(","))
    res = json.load(open(out)) if os.path.exists(out) else {}
    for name, fn in (("maestro", eval_maestro), ("groove", eval_groove), ("waltz", eval_meter_extra), ("nsynth", eval_nsynth),
                     ("formants", eval_formants), ("masking", eval_masking)):
        if only and name not in only:
            continue
        t0 = time.perf_counter()
        try:
            res[name] = fn(data)
        except Exception as e:
            import traceback
            res[name] = {"status": "FAILED", "error": "%s: %s" % (type(e).__name__, e), "trace": traceback.format_exc()[-1500:]}
        res[name]["runtime_s"] = round(time.perf_counter() - t0, 1)
        print(name, res[name].get("runtime_s"), flush=True)
        with open(out + ".tmp", "w") as fh:
            json.dump(res, fh, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))
        os.replace(out + ".tmp", out)


if __name__ == "__main__":
    main()
