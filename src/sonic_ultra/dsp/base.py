"""Common contract of all processing modules.

Rules every module follows:

* Input and output are ``(channels, n)`` float64, same length, no delay.
* ``process`` returns the fully processed signal. The pipeline blends it with
  the input: ``x + a * (process(x) - x)``. Strength 0 is therefore an exact
  bypass, and all modules share one meaning of "amount".
* Everything that depends on the whole song (thresholds, noise profile,
  curves) is measured beforehand and stored in the frozen ``ModuleConfig``.
  A module never adapts to the chunk it happens to see, so a ten-second
  preview and the full export produce the same samples.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar

import numpy as np


@dataclass(frozen=True)
class ParamSpec:
    key: str
    default: float
    lo: float
    hi: float
    step: float = 0.1
    unit: str = ""
    kind: str = "float"  # float | bool


@dataclass
class ModuleConfig:
    key: str
    enabled: bool = False
    strength: float = 0.0  # recommended blend 0..1
    safe_max: float = 1.0  # measured limit for this song; strength never exceeds it
    params: dict[str, float] = field(default_factory=dict)
    data: dict[str, Any] = field(default_factory=dict)  # frozen analysis results
    reasons: list[tuple[str, dict]] = field(default_factory=list)  # translation key, values
    disabled_reason: tuple[str, dict] | None = None
    idle: bool = False  # the last full render changed no sample by a 24-bit step

    def param(self, spec_key: str, specs: tuple[ParamSpec, ...]) -> float:
        if spec_key in self.params:
            return self.params[spec_key]
        for s in specs:
            if s.key == spec_key:
                return s.default
        raise KeyError(spec_key)


@dataclass
class ChunkContext:
    sr: int
    start: int  # absolute sample index of the first column
    total: int
    meters: dict[str, float] = field(default_factory=dict)
    stems: Any = None  # StemProvider or None
    core: slice = field(default_factory=lambda: slice(None))  # part that is kept; meters count only this

    def add_meter(self, key: str, value: float) -> None:
        self.meters[key] = self.meters.get(key, 0.0) + float(value)


class DspModule(ABC):
    key: ClassVar[str]
    group: ClassVar[str] = "enhance"  # restore | enhance | master
    specs: ClassVar[tuple[ParamSpec, ...]] = ()

    @abstractmethod
    def process(self, x: np.ndarray, ctx: ChunkContext, cfg: ModuleConfig) -> np.ndarray: ...

    def p(self, cfg: ModuleConfig, key: str) -> float:
        return cfg.param(key, self.specs)

    @classmethod
    def defaults(cls) -> dict[str, float]:
        return {s.key: s.default for s in cls.specs}


def db_to_lin(db):
    return 10.0 ** (np.asarray(db) / 20.0)


def power_db(p, floor: float = 1e-20):
    return 10.0 * np.log10(np.maximum(p, floor))
