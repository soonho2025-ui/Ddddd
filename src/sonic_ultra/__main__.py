"""Starts the desktop application: ``python -m sonic_ultra [file ...]``.

``--self-check FOLDER`` lets the application test itself on this computer.
"""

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
    args = app.arguments()[1:]
    check = args[:1] == ["--self-check"]
    app.setOrganizationName("SONIC ULTRA AI")
    app.setApplicationName("SONIC ULTRA AI" + (" self-check" if check else ""))  # leaves the settings of the user alone
    app.setStyle("Fusion")

    from .ui import theme

    theme.load_fonts()
    app.setFont(theme.font(13))
    app.setStyleSheet(theme.STYLE)
    app.setWindowIcon(theme.app_icon())

    from .ui.window import Window

    w = Window()
    w.show()
    if check:
        from .ui.selfcheck import run

        code = run(w, Path(args[1] if len(args) > 1 else "self-check"))
        w.close()
        return code
    paths = [Path(a) for a in args if not a.startswith("-")]
    if paths:
        w.open_paths(paths)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
