"""Starts the desktop application: ``python -m sonic_ultra [file ...]``."""

from __future__ import annotations

import logging
import sys
from pathlib import Path


def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as e:
        print(f"The desktop window needs PySide6: pip install PySide6-Essentials\n({e})", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    app = QApplication(sys.argv)
    app.setOrganizationName("SONIC ULTRA AI")
    app.setApplicationName("SONIC ULTRA AI")
    app.setStyle("Fusion")

    from .ui import theme

    theme.load_fonts()
    app.setFont(theme.font(13))
    app.setStyleSheet(theme.STYLE)
    app.setWindowIcon(theme.app_icon())

    from .ui.window import Window

    w = Window()
    w.show()
    paths = [Path(a) for a in app.arguments()[1:] if not a.startswith("-")]
    if paths:
        w.open_paths(paths)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
