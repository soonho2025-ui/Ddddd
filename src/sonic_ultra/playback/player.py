"""Gapless comparison of original, enhanced and difference signal.

Every start, stop, jump and loop turn passes through a 5 ms fade: a wave that is
cut in the middle is heard as a click, and a click could be mistaken for a flaw
of the version that is being judged.

All three share one playhead. Switching is a 20 ms crossfade at the same
musical moment, and the louder version is attenuated by the measured loudness
difference, so nothing wins just because it is louder.

``render_block`` is a plain function of the player state. Tests call it
directly; the sound card callback does nothing else.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np

from ..core.audio import AudioStore

_log = logging.getLogger(__name__)

MODES = ("original", "enhanced", "difference")
FADE_MS = 20.0  # between versions
EDGE_MS = 5.0  # around silence and jumps
BUFFER_S = 0.2  # 35 ms ran dry while a song was being processed on all cores
RING = 1 << 17


@dataclass(frozen=True)
class _State:
    """Replaced as a whole, so the audio thread never sees a half-made change."""

    original: AudioStore | None = None
    enhanced: AudioStore | None = None
    gain_original: float = 1.0
    gain_enhanced: float = 1.0
    delta_gain: float = 1.0  # least-squares match of the original inside the difference
    diff_boost: float = 1.0
    matched: bool = True
    mode: str = "original"
    volume: float = 0.8
    loop: tuple[int, int] | None = None


class Player:
    def __init__(self) -> None:
        self._state = _State()
        self._lock = threading.Lock()
        self._position = 0
        self._jump: int | None = None  # waits until the fade-out is done
        self._weights = np.array([1.0, 0.0, 0.0])
        self._gains = np.ones(3)
        self._level = 0.0  # 0 = silent, 1 = up; every edge goes through it
        self._volume = self._state.volume
        self._playing = False
        self._stream = None
        self._clock: threading.Thread | None = None
        self._stop_clock = threading.Event()
        self._resampler = None
        self._fifo = np.zeros((0, 2), np.float32)
        self._ring = np.zeros((RING, 2), np.float32)
        self._written = 0
        self.device: int | None = None  # None = system default
        self.silent = False  # no usable output device; the playhead still moves
        self.latency = 0.0
        self.underruns = 0  # moments in which the device got nothing to play
        self.on_finished: Callable[[], None] | None = None

    # --- contents ----------------------------------------------------------

    def load(self, original: AudioStore | None) -> None:
        self.stop()
        with self._lock:
            self._state = replace(self._state, original=original, enhanced=None, mode="original", loop=None,
                                  gain_original=1.0, gain_enhanced=1.0, delta_gain=1.0)  # fmt: skip
            self._position, self._jump, self._level = 0, None, 0.0
            self._weights = np.array([1.0, 0.0, 0.0])

    def set_enhanced(self, store: AudioStore | None, gain_original_db=0.0, gain_enhanced_db=0.0, delta_gain=1.0) -> None:
        s = self._state
        if store is not None and s.original is not None and (store.frames, store.sr) != (s.original.frames, s.original.sr):
            raise ValueError("enhanced version does not line up with the original")
        with self._lock:
            mode = s.mode if store is not None else "original"
            self._state = replace(self._state, enhanced=store, mode=mode, gain_original=10 ** (gain_original_db / 20),
                                  gain_enhanced=10 ** (gain_enhanced_db / 20), delta_gain=float(delta_gain))  # fmt: skip
            if store is None:
                self._weights = np.array([1.0, 0.0, 0.0])

    # --- controls ----------------------------------------------------------

    @property
    def can_compare(self) -> bool:
        return self._state.enhanced is not None

    @property
    def gains(self) -> tuple[float, float]:
        """Linear gains of original and enhanced when loudness is matched."""
        return self._state.gain_original, self._state.gain_enhanced

    @property
    def delta_gain(self) -> float:
        return self._state.delta_gain

    @property
    def mode(self) -> str:
        return self._state.mode

    @mode.setter
    def mode(self, value: str) -> None:
        if value not in MODES:
            raise ValueError(value)
        if value != "original" and self._state.enhanced is None:
            return
        self._state = replace(self._state, mode=value)

    @property
    def matched(self) -> bool:
        return self._state.matched

    @matched.setter
    def matched(self, on: bool) -> None:
        self._state = replace(self._state, matched=bool(on))

    @property
    def volume(self) -> float:
        return self._state.volume

    @volume.setter
    def volume(self, v: float) -> None:
        self._state = replace(self._state, volume=float(np.clip(v, 0.0, 1.0)))

    @property
    def difference_boost_db(self) -> float:
        return float(20 * np.log10(self._state.diff_boost))

    @difference_boost_db.setter
    def difference_boost_db(self, db: float) -> None:
        self._state = replace(self._state, diff_boost=10 ** (db / 20))

    @property
    def loop(self) -> tuple[int, int] | None:
        return self._state.loop

    @loop.setter
    def loop(self, span: tuple[int, int] | None) -> None:
        if span is not None:
            total = self.frames
            a, b = max(0, int(span[0])), min(total, int(span[1]))
            span = (a, b) if b - a > 1000 else None
        self._state = replace(self._state, loop=span)

    @property
    def sr(self) -> int:
        o = self._state.original
        return o.sr if o else 44100

    @property
    def frames(self) -> int:
        o = self._state.original
        return o.frames if o else 0

    @property
    def position(self) -> int:
        jump = self._jump
        return self._position if jump is None else jump

    @property
    def audible_position(self) -> int:
        """Playhead minus what is still waiting in the output buffer."""
        if not self._playing:
            return self.position
        return max(0, self.position - int(self.latency * self.sr))

    @property
    def playing(self) -> bool:
        return self._playing

    def seek(self, frame: int) -> None:
        with self._lock:
            target = int(np.clip(frame, 0, max(0, self.frames - 1)))
            if self._level > 0:
                self._jump = target
            else:
                self._position, self._jump = target, None

    # --- signal ------------------------------------------------------------

    def render_block(self, n: int) -> np.ndarray:
        """Next ``n`` stereo frames at the sample rate of the song."""
        out = np.zeros((n, 2), np.float32)
        with self._lock:
            s = self._state
            if s.original is None:
                return out
            edge = max(1, int(EDGE_MS * s.original.sr / 1000))
            done = 0
            while done < n:
                looping = s.loop is not None
                if looping and self._position >= s.loop[1] and self._jump is None:
                    self._jump = s.loop[0]
                leaving = self._jump is not None or not self._playing
                if leaving and self._level <= 0:
                    if self._jump is not None:
                        self._position, self._jump = self._jump, None
                        continue
                    break  # paused
                left = (s.loop[1] if looping and self._position < s.loop[1] else s.original.frames) - self._position
                if left <= 0:
                    self._playing, self._level, self._jump = False, 0.0, None
                    break
                m = min(n - done, left)
                if leaving:
                    m = min(m, max(1, int(np.ceil(self._level * edge))))
                elif looping:  # come down in time for the turn
                    leaving = left <= edge
                    m = m if leaving else min(m, left - edge)
                out[done : done + m] = self._mix(s, self._position, m, -1.0 / edge if leaving else 1.0 / edge)
                self._position += m
                done += m
        if done or self._playing:
            self._remember(out)
        v0, v1 = self._volume, s.volume
        self._volume = v1
        return np.clip(out * np.linspace(v0, v1, n, dtype=np.float32)[:, None], -1.0, 1.0)

    def _mix(self, s: _State, a: int, m: int, slope: float) -> np.ndarray:
        go, ge = (s.gain_original, s.gain_enhanced) if s.matched else (1.0, 1.0)
        target = np.array([s.mode == k for k in MODES], float)
        step = 1000.0 / (FADE_MS * s.original.sr)
        ramp = np.arange(1, m + 1)
        w = self._weights[:, None] + np.clip(target - self._weights, -1, 1)[:, None] * np.minimum(ramp * step, 1.0)
        gains = np.array([go, ge, s.diff_boost])
        # A new gain is reached within the block; from silence it applies at once.
        g = gains[:, None] if self._level <= 0 else self._gains[:, None] + (gains - self._gains)[:, None] * (ramp / m)
        self._gains = gains
        wg = w * g
        x = _stereo(s.original.data[a : a + m])
        y = x * wg[0][:, None]
        if s.enhanced is not None and (w[1:].any()):
            e = _stereo(s.enhanced.data[a : a + m])
            y = y + e * wg[1][:, None] + (e - x * s.delta_gain) * wg[2][:, None]
        self._weights = w[:, -1]
        level = np.clip(self._level + ramp * slope, 0.0, 1.0)
        self._level = float(level[-1]) if level[-1] > 1e-9 else 0.0
        return (y * level[:, None]).astype(np.float32)

    # --- meters ------------------------------------------------------------

    def _remember(self, block: np.ndarray) -> None:
        n = len(block)
        i = self._written % RING
        k = min(n, RING - i)
        self._ring[i : i + k] = block[:k]
        if n > k:
            self._ring[: n - k] = block[k:]
        self._written += n

    def recent(self, n: int) -> np.ndarray:
        """Last ``n`` frames that were played, before the volume control."""
        return self.since(self._written - n)[0]

    def since(self, mark: int) -> tuple[np.ndarray, int]:
        """Frames played after ``mark`` and the new mark."""
        end = self._written
        mark = max(0, mark, end - RING + 8192)
        idx = np.arange(mark, end) % RING
        return self._ring[idx], end

    # --- output ------------------------------------------------------------

    def play(self) -> None:
        if self._state.original is None or self._playing:
            return
        span = self._state.loop
        start, end = span if span else (0, self.frames)
        if self.position >= end - 1:
            self.seek(start)
        self._playing = True
        if self._stream is None and self._clock is None:
            self._open()

    def pause(self) -> None:
        self._playing = False

    def stop(self) -> None:
        self._playing = False
        if self._stream is not None and threading.current_thread() is threading.main_thread():
            until = time.perf_counter() + 0.25
            while self._level > 0 and time.perf_counter() < until:  # let the fade reach the device
                time.sleep(0.002)
        self._close()

    def close(self) -> None:
        self.stop()

    def _open(self) -> None:
        sr = self.sr
        self._resampler = None
        self._fifo = np.zeros((0, 2), np.float32)
        try:
            import sounddevice as sd

            rate = sr
            try:
                sd.check_output_settings(device=self.device, channels=2, dtype="float32", samplerate=sr)
            except sd.PortAudioError:
                import soxr

                rate = int(sd.query_devices(self.device, "output")["default_samplerate"])
                self._resampler = soxr.ResampleStream(sr, rate, 2, dtype="float32", quality="HQ")
            self._stream = sd.OutputStream(samplerate=rate, channels=2, dtype="float32", device=self.device,
                                           latency=BUFFER_S, callback=self._callback)  # fmt: skip
            self._stream.start()
            self.latency = float(self._stream.latency)
            self.silent = False
        except Exception as e:  # no sound library, no device, device busy
            _log.warning("no audio output: %s", e)
            self._stream = None
            self.silent = True
            self.latency = 0.0
            self._stop_clock.clear()
            self._clock = threading.Thread(target=self._run_clock, args=(sr,), daemon=True)
            self._clock.start()

    def _close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as e:
                _log.warning("closing the audio device failed: %s", e)
            self._stream = None
        self._level = 0.0
        if self._clock is not None:
            self._stop_clock.set()
            if threading.current_thread() is not self._clock:
                self._clock.join(timeout=1.0)
            self._clock = None

    def _callback(self, outdata, frames, _time, status) -> None:
        if status.output_underflow:
            self.underruns += 1
        was = self._playing
        try:
            if self._resampler is None:
                outdata[:] = self.render_block(frames)
            else:
                while len(self._fifo) < frames:
                    self._fifo = np.concatenate([self._fifo, self._resampler.resample_chunk(self.render_block(frames))])
                outdata[:] = self._fifo[:frames]
                self._fifo = self._fifo[frames:]
        except Exception:
            _log.exception("playback failed")
            outdata.fill(0)
            self._playing = False
        self._announce_end(was)

    def _run_clock(self, sr: int) -> None:
        """Keeps time when there is no sound card, so everything else still works."""
        block = 1024
        due = time.perf_counter()
        while not self._stop_clock.is_set():
            was = self._playing
            self.render_block(block)
            self._announce_end(was)
            due += block / sr
            delay = due - time.perf_counter()
            if delay > 0:
                self._stop_clock.wait(delay)
            elif delay < -0.5:  # the computer slept; do not race through what was missed
                due = time.perf_counter()

    def _announce_end(self, was: bool) -> None:
        if was and not self._playing and self._position >= self.frames - 1 and self.on_finished:
            self.on_finished()


def _stereo(x: np.ndarray) -> np.ndarray:
    return x if x.shape[1] == 2 else np.repeat(x[:, :1], 2, axis=1)


def output_devices() -> list[tuple[int, str]]:
    try:
        import sounddevice as sd

        return [(i, d["name"]) for i, d in enumerate(sd.query_devices()) if d["max_output_channels"] >= 2]
    except Exception as e:
        _log.warning("cannot list audio devices: %s", e)
        return []
