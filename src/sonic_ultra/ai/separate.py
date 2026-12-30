"""Splits a song into drums, bass, other and vocals with Demucs.

The model sees fixed 7.8 s windows with 25 % overlap, joined with triangular
weights. Windows sit on absolute positions, so the result does not depend on
which part of the song is processed first. Stems are used only as a *side
signal* (see ``dsp/stems.py``); the mix itself is never replaced by them.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from ..core.audio import AudioStore
from ..core.errors import ModelUnavailableError
from ..core.job import Progress
from ..dsp.stems import STEMS
from ..io.resample import resample_store
from . import runtime

_log = logging.getLogger(__name__)

MODEL_SR = 44100
OVERLAP = 0.25


class ChunkModel(Protocol):
    sources: tuple[str, ...]
    segment: int
    device: str

    def run(self, x: np.ndarray) -> np.ndarray:
        """``(2, segment)`` to ``(sources, 2, segment)``, float32."""
        ...


class TorchDemucs:
    def __init__(self, name: str = "htdemucs", device: str | None = None, model=None) -> None:
        import torch

        self._torch = torch
        self.device = device or runtime.devices("torch")[0].key
        if model is None:
            from demucs.pretrained import get_model

            try:
                model = get_model(name, repo=runtime.local_repo(name))
            except Exception as e:
                raise ModelUnavailableError(f"cannot load {name}: {e}") from e
        self.model = model.eval()
        self.sources = tuple(model.sources)
        parts = getattr(model, "models", [model])
        self.segment = int(float(getattr(parts[0], "segment", 7.8)) * MODEL_SR)

    def run(self, x):
        from demucs.apply import apply_model

        torch = self._torch
        t = torch.from_numpy(np.ascontiguousarray(x, np.float32))[None]
        try:
            y = apply_model(self.model, t, shifts=0, split=False, device=self.device)
        except RuntimeError as e:
            if self.device == "cpu" or "memory" not in str(e).lower():
                raise
            self.device = "cpu"  # not enough GPU memory: finish on the CPU
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            y = apply_model(self.model, t, shifts=0, split=False, device="cpu")
        return y[0].cpu().numpy()


class OnnxDemucs:
    def __init__(self, name: str = "htdemucs", device: str | None = None) -> None:
        try:
            import onnxruntime as ort
            from demucs_onnx._hub import MODEL_REGISTRY

            info = MODEL_REGISTRY[name]
            path = runtime.onnx_file(name)
            if path is None:
                raise FileNotFoundError(info.filename_fp32)
            self.device = device or runtime.devices("onnx")[0].key
            self._open = lambda *first: ort.InferenceSession(path, providers=[*first, "CPUExecutionProvider"])
            if self.device == "cpu":
                self.session = self._open()
            else:
                try:
                    self.session = self._open(self.device)
                except Exception as e:  # the driver cannot build this network; the CPU always can
                    self._use_cpu(e)
        except Exception as e:
            raise ModelUnavailableError(f"cannot load {name}: {e}") from e
        self.sources = tuple(info.sources)
        self.segment = 343980  # fixed in the exported graph

    def _use_cpu(self, why: Exception) -> None:
        _log.warning("%s failed, separating on the CPU: %s", self.device, why)
        self.device = "cpu"
        self.session = self._open()

    def run(self, x):
        feed = {"mix": x[None].astype(np.float32)}
        try:
            return self.session.run(["stems"], feed)[0][0]
        except Exception as e:
            if self.device == "cpu":
                raise
            self._use_cpu(e)
        return self.session.run(["stems"], feed)[0][0]


@dataclass
class StemQuality:
    """Evidence on whether the separation may be trusted."""

    residual_db: float  # mix minus the sum of all stems, relative to the mix
    presence_db: dict[str, float] = field(default_factory=dict)  # stem level relative to the mix
    leakage: dict[str, float] = field(default_factory=dict)  # highest correlation with another stem, 0..1

    @property
    def usable(self) -> bool:
        # Four fine-tuned networks do not agree exactly: -11 dB was measured on a song
        # whose vocal was separated well (16 dB). A failed separation is near 0 dB.
        return self.residual_db < -9.0

    def has(self, stem: str) -> bool:
        """The stem holds a real part of the song, and not a copy of another one."""
        return self.usable and self.presence_db.get(stem, -99.0) > -28.0 and self.leakage.get(stem, 0.0) < 0.6


class StemSet:
    """Separated stems at the sample rate and channel count of the song."""

    def __init__(self, stores: dict[str, AudioStore], quality: StemQuality, model: str, device: str) -> None:
        self.stores, self.quality, self.model, self.device = stores, quality, model, device

    def read(self, name: str, start: int, stop: int) -> np.ndarray:
        return self.stores[name].read(start, stop)

    def close(self) -> None:
        for s in self.stores.values():
            s.close()


def load_model(card: runtime.ModelCard, device: str | None = None) -> ChunkModel:
    if not runtime.ready(card):
        raise ModelUnavailableError(f"model not ready: {card.key} ({runtime.status(card)})")
    return TorchDemucs(card.name, device) if card.backend == "torch" else OnnxDemucs(card.name, device)


def separate(source: AudioStore, model: ChunkModel, label: str = "", progress: Progress | None = None) -> StemSet:
    progress = progress or Progress()
    if source.frames == 0:
        raise ModelUnavailableError("nothing to separate")
    mix = resample_store(source, MODEL_SR, progress.sub(0, 0.03)) if source.sr != MODEL_SR else source
    mean, std = _level(mix)
    seg = model.segment
    stride = int(seg * (1 - OVERLAP))
    window = np.minimum(np.arange(1, seg + 1), np.arange(seg, 0, -1)).astype(np.float32)
    window /= window.max()
    raw = {s: AudioStore.allocate(mix.frames, mix.channels, MODEL_SR) for s in STEMS}
    rows = {s: [i for i, q in enumerate(model.sources) if _target(q) == s] for s in STEMS}
    acc = np.zeros((len(STEMS), mix.channels, seg), np.float32)  # rolling overlap buffer
    weight = np.zeros(seg, np.float32)
    starts = list(range(0, mix.frames, stride))
    try:
        for i, a in enumerate(starts):
            progress.cancel.check()
            x = mix.read(a, a + seg).astype(np.float32)
            stereo = x if x.shape[0] == 2 else np.repeat(x[:1], 2, axis=0)
            y = model.run((stereo - mean) / std) * std
            if not np.isfinite(y).all():
                raise ModelUnavailableError("the separation model produced invalid samples")
            for j, s in enumerate(STEMS):
                part = y[rows[s]].sum(axis=0)
                if s == "bass":
                    part = part + mean  # the offset removed above; the stems must add up to the song
                acc[j] += (part if mix.channels == 2 else part.mean(axis=0, keepdims=True)) * window
            weight += window
            n = stride if i + 1 < len(starts) else mix.frames - a
            n = min(n, mix.frames - a, seg)
            for j, s in enumerate(STEMS):
                raw[s].data[a : a + n] = (acc[j][:, :n] / weight[:n]).T
            acc = np.concatenate([acc[:, :, stride:], np.zeros((*acc.shape[:2], stride), np.float32)], axis=2)
            weight = np.concatenate([weight[stride:], np.zeros(stride, np.float32)])
            progress.report(0.03 + 0.87 * (i + 1) / len(starts))
        quality = _quality(mix, raw, progress.sub(0.9, 0.93))
        out = {}
        for i, s in enumerate(STEMS):
            if source.sr == MODEL_SR:
                out[s] = raw[s]
                continue
            back = resample_store(raw[s], source.sr, progress.sub(0.93 + 0.0175 * i, 0.93 + 0.0175 * (i + 1)))
            raw[s].close()
            out[s] = back
    except BaseException:
        for s in raw.values():
            s.close()
        raise
    finally:
        if mix is not source:
            mix.close()
    progress.report(1.0)
    return StemSet(out, quality, label, getattr(model, "device", "cpu"))


def _target(name: str) -> str:
    return name if name in STEMS else "other"  # six-stem models add guitar and piano


def _level(mix: AudioStore) -> tuple[float, float]:
    """Mean and standard deviation of the mono sum, as in the reference implementation."""
    n = total = square = 0.0
    for _, b in mix.blocks(1 << 20):
        m = b.mean(axis=0)
        n += m.size
        total += m.sum()
        square += (m * m).sum()
    mean = total / max(n, 1)
    return float(mean), float(np.sqrt(max(square / max(n, 1) - mean**2, 0.0)) + 1e-5)


def _quality(mix: AudioStore, stems: dict[str, AudioStore], progress: Progress) -> StemQuality:
    k = len(STEMS)
    cov = np.zeros((k, k))
    res = ref = 0.0
    for a in range(0, mix.frames, 1 << 20):
        progress.report(a / mix.frames)
        b = min(mix.frames, a + (1 << 20))
        x = np.asarray(mix.data[a:b], np.float64)
        s = np.stack([np.asarray(stems[q].data[a:b], np.float64) for q in STEMS])
        res += ((x - s.sum(axis=0)) ** 2).sum()
        ref += (x**2).sum()
        flat = s.reshape(k, -1)
        cov += flat @ flat.T
    p = np.diag(cov)
    corr = np.abs(cov) / np.sqrt(np.outer(p, p) + 1e-20)
    np.fill_diagonal(corr, 0.0)
    db = lambda v: float(10 * np.log10(max(v, 1e-14) / max(ref, 1e-14)))  # noqa: E731
    return StemQuality(db(res), {s: db(p[i]) for i, s in enumerate(STEMS)}, {s: float(corr[i].max()) for i, s in enumerate(STEMS)})
