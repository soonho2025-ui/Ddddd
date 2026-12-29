"""Exception hierarchy.

Every failure the application can explain to the user derives from
:class:`SonicError`. ``code`` is a stable key the UI uses to look up a
translated message; ``str(exc)`` stays available as the technical detail.
"""

from __future__ import annotations


class SonicError(Exception):
    code = "error.generic"


class AudioFormatError(SonicError):
    """The file cannot be read, is empty, or has an unsupported layout."""

    code = "error.format"


class EncodeError(SonicError):
    """Writing the output failed. Partial output is always removed."""

    code = "error.encode"


class ProcessingError(SonicError):
    """A DSP stage produced invalid data or could not run."""

    code = "error.processing"


class ModelUnavailableError(SonicError):
    """An optional AI model or its runtime is not installed."""

    code = "error.model"


class CancelledError(SonicError):
    """The user cancelled the job. Not an error, but unwinds like one."""

    code = "error.cancelled"
