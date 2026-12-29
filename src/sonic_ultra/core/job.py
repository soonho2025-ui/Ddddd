"""Cooperative cancellation and hierarchical progress reporting."""

from __future__ import annotations

import threading
from collections.abc import Callable

from .errors import CancelledError


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise CancelledError("cancelled by user")


ProgressCallback = Callable[[float, str], None]


class Progress:
    """Maps nested stages onto a single monotonic 0..1 range.

    ``stage`` is a translation key such as ``"step.analyze"``. Reporting also
    checks the cancel token, so any loop that reports progress can be stopped.
    """

    def __init__(
        self,
        callback: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
        lo: float = 0.0,
        hi: float = 1.0,
        stage: str = "",
    ) -> None:
        self._callback = callback
        self.cancel = cancel or CancelToken()
        self._lo, self._hi = lo, hi
        self.stage = stage

    def sub(self, lo: float, hi: float, stage: str | None = None) -> Progress:
        span = self._hi - self._lo
        return Progress(
            self._callback,
            self.cancel,
            self._lo + lo * span,
            self._lo + hi * span,
            self.stage if stage is None else stage,
        )

    def report(self, fraction: float) -> None:
        self.cancel.check()
        if self._callback is not None:
            f = min(1.0, max(0.0, fraction))
            self._callback(self._lo + f * (self._hi - self._lo), self.stage)
