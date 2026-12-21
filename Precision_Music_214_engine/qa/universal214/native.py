"""ctypes bridge to native213/libpmkernel (optional accelerator; numpy fallback always kept).

Status is recorded honestly: the library is used only when it exists, loads, reports
version 213000 and passed its self-check against the numpy reference in this process.
Set PM214_NATIVE=0 to force the numpy path.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import numpy as np

_LIB = None
_STATE = {"loaded": False, "path": None, "reason": "not attempted", "selfcheck": None}
_P = ctypes.POINTER(ctypes.c_double)


def _candidates():
    here = Path(__file__).resolve()
    root = here.parents[2]
    env = os.environ.get("PM214_NATIVE_LIB")
    if env:
        yield Path(env)
    for name in ("libpmkernel.so", "libpmkernel.dylib", "pmkernel.dll"):
        yield root / "native213" / "build" / name


def _load():
    global _LIB
    if _STATE["reason"] != "not attempted":
        return
    if os.environ.get("PM214_NATIVE") == "0":
        _STATE["reason"] = "disabled by PM214_NATIVE=0"; return
    for p in _candidates():
        if p.exists():
            try:
                lib = ctypes.CDLL(str(p))
                lib.pm_version.restype = ctypes.c_int
                if lib.pm_version() != 213000:
                    _STATE["reason"] = f"version mismatch at {p}"; continue
                lib.pm_biquad.argtypes = [_P, _P, _P, _P, ctypes.c_long, _P]
                lib.pm_envelope.argtypes = [_P, _P, ctypes.c_long, ctypes.c_double, ctypes.c_double]
                lib.pm_release_smooth.argtypes = [_P, _P, ctypes.c_long, ctypes.c_double]
                lib.pm_sumsq.argtypes = [_P, ctypes.c_long]; lib.pm_sumsq.restype = ctypes.c_double
                lib.pm_peak.argtypes = [_P, ctypes.c_long]; lib.pm_peak.restype = ctypes.c_double
                lib.pm_kweight_coeffs.argtypes = [ctypes.c_double, _P, _P, _P, _P]
                lib.pm_lufs_from_blocks.argtypes = [_P, ctypes.c_long]; lib.pm_lufs_from_blocks.restype = ctypes.c_double
                if hasattr(lib, "pm_envelope_from"):
                    lib.pm_envelope_from.argtypes = [_P, _P, ctypes.c_long, ctypes.c_double, ctypes.c_double, ctypes.c_double]
                    lib.pm_envelope_from.restype = ctypes.c_double
                    lib.pm_release_from.argtypes = [_P, _P, ctypes.c_long, ctypes.c_double, ctypes.c_double]
                    lib.pm_release_from.restype = ctypes.c_double
                _LIB = lib
                _STATE.update(loaded=True, path=str(p), reason="loaded")
                _STATE["selfcheck"] = _selfcheck()
                if not _STATE["selfcheck"]["pass"]:
                    _LIB = None; _STATE.update(loaded=False, reason="self-check failed")
                return
            except OSError as e:
                _STATE["reason"] = f"load error: {e}"
    if _STATE["reason"] == "not attempted":
        _STATE["reason"] = "library not built (run: python3 -I -B precision214.py --build-native)"


def _ptr(a):
    return a.ctypes.data_as(_P)


def _raw_biquad(b, a, x, z):
    x = np.ascontiguousarray(x, float); y = np.empty_like(x)
    b = np.ascontiguousarray(b, float); a = np.ascontiguousarray(a, float)
    z = np.ascontiguousarray(np.zeros(2) if z is None else z, float).copy()
    _LIB.pm_biquad(_ptr(b), _ptr(a), _ptr(x), _ptr(y), len(x), _ptr(z))
    return y, z


def _selfcheck():
    from universal214 import k_spectral as ks
    rng = np.random.default_rng(213)
    x = rng.standard_normal(4096)
    b, a = ks.biquad("peak", 1000.0, 48000, 1.0, 6.0)
    y_ref, z_ref = ks.lfilter(b, a, x)
    y, z = _raw_biquad(b, a, x, None)
    err = float(np.max(np.abs(y - y_ref)))
    return {"pass": err < 1e-12, "max_abs_err_vs_numpy": err}


def available():
    _load()
    return _LIB is not None


def state():
    _load()
    return dict(_STATE)


def sos(sections, x, zi=None):
    y = np.asarray(x, float)
    zs = []
    for i, (b, a) in enumerate(sections):
        y, z = _raw_biquad(b, a, y, None if not zi else zi[i])
        zs.append(z)
    return y, zs


def envelope(x, sr, att_ms, rel_ms):
    x = np.ascontiguousarray(np.abs(x), float); e = np.empty_like(x)
    a = np.exp(-1.0 / (sr * att_ms / 1000)); r = np.exp(-1.0 / (sr * rel_ms / 1000))
    _LIB.pm_envelope(_ptr(x), _ptr(e), len(x), a, r)
    return e


def envelope_from(det, a, r, v):
    """pm_envelope with a carried state (streaming); a and r as computed by envelope()."""
    x = np.ascontiguousarray(np.abs(det), float); e = np.empty_like(x)
    if not hasattr(_LIB, "pm_envelope_from"):
        raise RuntimeError("native library predates the streaming kernels: rebuild with --build-native")
    v = _LIB.pm_envelope_from(_ptr(x), _ptr(e), len(x), a, r, v)
    return e, v


def release_from(w, r, v):
    w = np.ascontiguousarray(w, float); g = np.empty_like(w)
    if not hasattr(_LIB, "pm_release_from"):
        raise RuntimeError("native library predates the streaming kernels: rebuild with --build-native")
    v = _LIB.pm_release_from(_ptr(w), _ptr(g), len(w), r, v)
    return g, v


def release_smooth(w, r):
    w = np.ascontiguousarray(w, float); g = np.empty_like(w)
    _LIB.pm_release_smooth(_ptr(w), _ptr(g), len(w), r)
    return g


def kweight_coeffs(sr):
    arrs = [np.zeros(3) for _ in range(4)]
    _LIB.pm_kweight_coeffs(float(sr), *[_ptr(a) for a in arrs])
    return arrs
