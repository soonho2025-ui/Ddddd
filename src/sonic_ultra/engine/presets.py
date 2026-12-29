"""Preset intents.

A preset is not an EQ curve. It states *willingness*: how strongly to repair,
how much to correct, and which direction of character is welcome. The planner
turns that into settings after looking at what the song already has. Asking for
DEEP BASS on a bass-heavy track, for example, tightens it instead of boosting.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Preset:
    key: str
    repair: float = 1.0  # willingness to run restoration modules
    correct: float = 0.7  # share of measured tonal deviation to correct
    generate: float = 0.0  # willingness to synthesise missing treble
    # Desired character in dB (or 0..1); the planner scales each by the room the
    # song leaves for it.
    style: dict[str, float] = field(default_factory=dict)
    target_lufs: float | None = None  # None keeps the original loudness
    max_gr: float = 2.0  # limiter budget
    max_crest_loss: float = 1.0
    max_band_change: float = 4.0


PRESETS: dict[str, Preset] = {
    p.key: p
    for p in (
        Preset("auto", repair=1.0, correct=0.7, generate=0.5, max_gr=1.0),
        Preset("original_plus", repair=0.9, correct=0.35, max_gr=0.5, max_band_change=2.5),
        Preset("lossy_repair", repair=1.0, correct=0.3, generate=0.9, style={"smooth": 1.0}, max_band_change=4.0),
        Preset("studio_master", repair=1.0, correct=0.9, generate=0.3, target_lufs=-12.0, max_gr=3.5, max_crest_loss=3.0,
               style={"glue": 1.0, "punch": 1.0, "attack": 0.7, "width": 0.5, "air": 0.8, "deess": 2.0}),
        Preset("crystal_clear", correct=0.8, generate=0.4,
               style={"air": 1.8, "presence": 1.0, "unmud": 1.2, "attack": 0.7, "deess": 3.0, "smooth": 1.0}),
        Preset("deep_bass", correct=0.5, style={"depth": 2.6, "punch": 2.0, "tighten": 1.5, "harmonics": 0.35, "unmud": 0.8},
               max_gr=2.5, max_band_change=4.5),
        Preset("vocal_focus", correct=0.6, style={"presence": 1.6, "unmask": 1.6, "deess": 4.0, "unmud": 1.0, "vocal_stem": 1.0}),
        Preset("warm_analog", correct=0.5, style={"drive": 3.0, "body": 1.2, "soften": 1.5, "smooth": 1.5}, max_crest_loss=1.5),
        Preset("cinematic", correct=0.5, style={"depth": 1.8, "width": 1.2, "ambience": 1.8, "air": 0.8, "punch": 0.7},
               max_gr=1.5, max_band_change=4.5),
        Preset("audiophile", repair=0.8, correct=0.35, max_gr=0.0, max_crest_loss=0.4, max_band_change=2.5),
        Preset("live_restore", repair=1.0, correct=0.9, generate=0.2,
               style={"smooth": 1.5, "unmud": 1.5, "deess": 2.0, "resonance": 1.0, "glue": 0.6}),
        Preset("night_mode", repair=1.0, correct=0.4, style={"night": 1.0, "smooth": 1.5, "harmonics": 0.3, "deess": 2.0},
               max_gr=3.0, max_crest_loss=9.0, max_band_change=6.0),
    )
}  # fmt: skip
PRESET_ORDER = tuple(PRESETS)
