"""Writes the application icon in the formats of all three systems."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])

from sonic_ultra.ui.theme import app_icon  # noqa: E402

out = HERE / "icons"
out.mkdir(exist_ok=True)
image = app_icon().pixmap(256, 256).toImage()
for kind in ("png", "ico", "icns"):
    if not image.save(str(out / f"sonic-ultra.{kind}")):
        print(f"this Qt build cannot write .{kind}", file=sys.stderr)
print(*sorted(p.name for p in out.iterdir()))
