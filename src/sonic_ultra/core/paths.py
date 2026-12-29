"""Folders that belong to the application."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def user_cache_dir() -> Path:
    """Compiled code and downloaded models. Safe to delete; never holds music."""
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "SONIC ULTRA AI" / "Cache"
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "SONIC ULTRA AI"
    return Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")) / "sonic-ultra-ai"
