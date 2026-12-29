"""Long-file check: analyse, enhance and export a generated recording while watching memory.

    python tools/stress.py [minutes] [preset]

Prints time, peak memory without mapped files and the checks on the finished file.
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import psutil
import soundfile as sf

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

import synth  # noqa: E402

from sonic_ultra.analysis.analyzer import analyze  # noqa: E402
from sonic_ultra.engine.enhancer import EnhanceOptions, enhance  # noqa: E402
from sonic_ultra.io import ExportSpec, export, load  # noqa: E402

SR = 48000


def _own_memory(p: psutil.Process) -> int:
    """Memory of the program itself. Pages of a mapped file do not count: the system can drop them."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("RssAnon"):
                return int(line.split()[1]) * 1024
    except OSError:
        pass
    return p.memory_info().rss


class Memory(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.peak, self.run_flag = 0, True

    def run(self) -> None:
        p = psutil.Process()
        while self.run_flag:
            self.peak = max(self.peak, _own_memory(p))
            time.sleep(0.25)


def main() -> int:
    minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 10
    preset = sys.argv[2] if len(sys.argv) > 2 else "studio_master"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "long.flac"
        parts = [np.clip(synth.song(30.0, SR, seed=i, bpm=90 + 7 * i), -0.32, 0.32) for i in range(4)]
        with sf.SoundFile(src, "w", SR, 2, "PCM_24") as f:
            for i in range(int(minutes * 2)):
                f.write(parts[i % 4] * (0.6 + 0.4 * ((i * 7) % 5) / 4))
        mem = Memory()
        mem.start()
        t0 = time.perf_counter()
        store, info = load(src)
        t1 = time.perf_counter()
        a = analyze(store, info)
        t2 = time.perf_counter()
        r = enhance(store, a, EnhanceOptions(preset=preset))
        t3 = time.perf_counter()
        rep = export(r.output, Path(tmp) / "out", ExportSpec("flac", 24), src, modified=not r.no_action)
        t4 = time.perf_counter()
        mem.run_flag = False
        out = sf.info(rep.path)
        print(f"{minutes:g} min, {store.data.nbytes / 1e9:.2f} GB as float, mapped to disk: {isinstance(store.data, np.memmap)}")
        print(f"load {t1 - t0:.0f} s, analyse {t2 - t1:.0f} s, enhance {t3 - t2:.0f} s, export {t4 - t3:.0f} s")
        print(f"peak memory without mapped files {mem.peak / 1e9:.2f} GB")
        print(f"modules {r.plan.active()}, no_action {r.no_action}")
        failed = r.verification.failed() if r.verification else []
        print(f"checks failed: {[(c.key, round(c.value, 2)) for c in failed]}, frames {out.frames} of {store.frames}, peak {rep.true_peak_dbtp:.2f} dBTP")
        return int(bool(failed) or out.frames != store.frames)


if __name__ == "__main__":
    raise SystemExit(main())
