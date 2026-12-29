"""Numba wrapper.

Sample-recursive code (envelope followers, limiters, decision-directed noise
estimation) cannot be vectorised with NumPy. Numba compiles it to native code
and releases the GIL, so chunks can run on several cores at once.

Compiled code is kept on disk, so only the very first start is slow. Numba
looks for the ``.py`` file of a function to decide whether its copy is still
valid. A packaged build carries these files as data; the functions only have to
be told where they are, and the copy goes to the user's cache folder because
the program folder may be read-only.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_BUNDLE = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else None


def _user_cache() -> Path:
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "SONIC ULTRA AI" / "Cache"
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "SONIC ULTRA AI"
    return Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")) / "sonic-ultra-ai"


if _BUNDLE is not None:
    os.environ.setdefault("NUMBA_CACHE_DIR", str(_user_cache() / "numba"))

import numba  # noqa: E402  the folder above must be known first


def jit(func):
    cache = True
    if _BUNDLE is not None:
        source = _BUNDLE / (func.__module__.replace(".", "/") + ".py")
        cache = source.is_file()
        if cache:
            func.__code__ = func.__code__.replace(co_filename=str(source))
    return numba.njit(cache=cache, nogil=True, fastmath=False)(func)
