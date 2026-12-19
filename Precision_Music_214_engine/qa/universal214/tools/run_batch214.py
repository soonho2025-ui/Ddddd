"""15-input batch of the 214 engine with the legacy layer on (per-input statuses of all 6,322 legacy technologies).
Usage: run_batch214.py CORPUS OUT_DIR AUDIT_DIR [name ...]   (one engine run per job, ledgers in OUT_DIR/<name>/)"""
import json
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))   # qa/
from universal214 import engine  # noqa: E402

JOBS = [
    ("mono_pitch", ["mono_melody.wav"], {"pitch_semitones": 2}, []),
    ("speech_denoise", ["speech.wav"], {"target_lufs": -18.0, "denoise": True}, []),
    ("drums_bpm_tone", ["music_drums.wav"], {"target_bpm": 100, "tone": True}, []),
    ("percussion", ["percussion.wav"], {"target_lufs": -14.0}, []),
    ("environmental", ["environmental.wav"], {}, []),
    ("noisy_mp3", ["noisy_music.mp3"], {"target_lufs": -14.0, "denoise": True}, []),
    ("drums_protect", ["music_drums.wav"], {"target_lufs": -14.0}, [[2.0, 3.0]]),
    ("surround51", ["surround51.wav"], {"target_lufs": -18.0}, []),
    ("surround714", ["surround714.wav"], {"target_lufs": -18.0}, []),
    ("hires96", ["hires_96k24.wav"], {"target_lufs": -14.0, "output_bits": 16}, []),
    ("stems", ["stem0.wav", "stem1.wav", "stem2.wav"], {}, []),
    ("nodrums_bpm", ["music_nodrums.wav"], {"target_bpm": 100}, []),
    ("vocal", ["vocal.wav"], {"target_lufs": -16.0}, []),
    ("stereo_music", ["codec_wav_pcm24.wav"], {"target_lufs": -14.0}, []),
    ("long_20min", ["long_20min.wav"], {"target_lufs": -16.0}, []),
]

corpus, out, audit = sys.argv[1:4]
only = set(sys.argv[4:])
summary = []
for name, paths, goal, prot in JOBS:
    if only and name not in only:
        continue
    t = time.time()
    rec = {"name": name, "inputs": paths, "goal": goal, "protect": prot}
    try:
        L = engine.run([os.path.join(corpus, p) for p in paths], os.path.join(out, name), goal=goal, protect=prot,
                       audit_dir=audit, resume=os.environ.get("PM214_BATCH_RESUME") == "1")
        lg = L.get("legacy") or {}
        rec.update(seconds=round(time.time() - t, 1), audio_type=L["context"].get("audio_type"),
                   status_counts=L["audit"]["status_counts"], legacy_status=lg.get("status_counts"),
                   legacy_ran=lg.get("really_ran_on_this_input"), legacy_functions=lg.get("functions"),
                   checks_false=[k for k, v in L["audit"]["checks"].items() if not v], long=bool(L.get("long")))
    except Exception as e:
        rec.update(seconds=round(time.time() - t, 1), crash=repr(e)[:300], trace=traceback.format_exc()[-1500:])
    print(json.dumps(rec), flush=True)
    summary.append(rec)
    with open(os.path.join(out, "batch_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
