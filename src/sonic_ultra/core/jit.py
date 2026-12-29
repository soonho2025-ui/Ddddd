"""Numba wrapper.

Sample-recursive code (envelope followers, limiters, decision-directed noise
estimation) cannot be vectorised with NumPy. Numba compiles it to native code
and releases the GIL, so chunks can run on several cores at once.

On-disk caching needs the ``.py`` source next to the module, which a frozen
PyInstaller build does not have, so caching is switched off there.
"""

from __future__ import annotations

import sys

import numba

_CACHE = not getattr(sys, "frozen", False)


def jit(func):
    return numba.njit(cache=_CACHE, nogil=True, fastmath=False)(func)
