"""Summarise evidence/real_audio/real_validation.json into the per-claim table the auditor reads (summary.json).

A claim is MEASURED when it was evaluated on independent, labelled real recordings; the score is reported as
measured, with no pass threshold invented after the fact. A claim with no real recording stays UNVERIFIED."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EV = os.path.join(HERE, "..", "evidence", "real_audio")


def build(rv):
    g, ma, ns, fo, mk, wz = (rv.get(k, {}) for k in ("groove", "maestro", "nsynth", "formants", "masking", "waltz"))
    met = g.get("meter", {})

    def mt(keys):
        n = sum(met[k]["n"] for k in keys if k in met)
        c = sum(met[k]["correct"] for k in keys if k in met)
        cl = sum(met[k].get("correct_from_labelled_beats", 0) for k in keys if k in met)
        return n, c, cl
    n3, c3, l3 = mt(["3-4", "6-8"])
    n4, c4, l4 = mt(["4-4"])
    n5, c5, l5 = mt(["5-4", "5-8"])
    w3 = int(wz.get("meter_est") == 3) if wz else 0
    claims = [
        {"claim": "polyphonic notes (U213.PITCH.POLY_NOTES)", "data": "MAESTRO v3 test, 9 x 30 s",
         "score": {"note_F_onset50ms_pitch_mean": ma.get("poly_notes", {}).get("mean_f_onset50ms"),
                   "min": ma.get("poly_notes", {}).get("min"), "max": ma.get("poly_notes", {}).get("max")}},
        {"claim": "polyphonic frame pitch (U213.PITCH.POLY, k_pitch.poly_pitch)", "data": "MAESTRO v3 test, frames every 0.5 s",
         "score": ma.get("poly_pitch_frames")},
        {"claim": "extended chords (U213.PITCH.CHORDS_EXT)", "data": "MAESTRO v3 test, 0.5 s segments vs MIDI",
         "score": ma.get("chords_ext")},
        {"claim": "monophonic pitch (U213.PITCH.F0, k_pitch.yin)", "data": "NSynth test, 300 acoustic notes",
         "score": {k: ns.get(k) for k in ("raw_pitch_accuracy_50c", "voiced_frame_accuracy_50c", "octave_error_rate")}},
        {"claim": "formant preservation (U213.XFORM.PITCH_SHIFT preserve_formants)", "data": "LibriSpeech x3 + sung vocal, +-4 st",
         "score": {"preserved": fo.get("preserved"), "not_preserved": fo.get("not_preserved")}},
        {"claim": "tempo / metric level (U213.TIME.TEMPO)", "data": "Groove MIDI, 52 recordings", "score": g.get("tempo")},
        {"claim": "meter 3 (incl. 6/8 as 2x3)", "data": "Groove 3/4 x5, 6/8 x5 + waltz x1",
         "score": {"n": n3 + 1, "correct": c3 + w3, "n_with_labelled_beats": n3, "correct_from_labelled_beats": l3}},
        {"claim": "meter 4", "data": "Groove 4/4 x40", "score": {"n": n4, "correct": c4, "n_with_labelled_beats": n4, "correct_from_labelled_beats": l4}},
        {"claim": "meter 5", "data": "Groove 5/4 x1, 5/8 x1", "score": {"n": n5, "correct": c5, "n_with_labelled_beats": n5, "correct_from_labelled_beats": l5}},
        {"claim": "meter 7", "data": None, "score": None,
         "reason": "no labelled real recording in 7 was available (Groove MIDI has none; no other labelled set reachable)"},
        {"claim": "masking between stems (U213.SPEC.MASKING_STEMS)", "data": "MAESTRO piano + Groove drums, 6 levels",
         "score": {k: mk.get(k) for k in ("piano_fraction_non_decreasing_with_drum_level", "drum_fraction_non_increasing_with_drum_level")},
         "note": mk.get("note")},
    ]
    for c in claims:
        c["status"] = "MEASURED" if c.get("score") else "UNVERIFIED"
    return {"source": "real_validation.json", "claims": claims,
            "measured": sum(c["status"] == "MEASURED" for c in claims), "total": len(claims)}


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(EV, "real_validation.json")
    s = build(json.load(open(src)))
    with open(os.path.join(EV, "summary.json"), "w") as fh:
        json.dump(s, fh, indent=1)
    print(s["measured"], "/", s["total"])
