import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))


@pytest.fixture(scope="session")
def song44():
    import synth

    return synth.song(16.0)


@pytest.fixture
def store_of():
    import numpy as np

    from sonic_ultra.core import AudioStore

    def make(x, sr=44100, dtype=np.float32):
        x = np.asarray(x, dtype=dtype)
        return AudioStore(x[:, None] if x.ndim == 1 else x, sr)

    return make
