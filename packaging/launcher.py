"""Entry point of the packaged application.

``--cli`` gives the command line instead of the window. Windows cannot print
from a program without a console, so there the bundle also holds
``sonic-ultra-cli.exe``: the same program, started with a console.
"""

import multiprocessing
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.freeze_support()
    named = Path(sys.executable).stem == "sonic-ultra-cli"
    if named or "--cli" in sys.argv[1:2]:
        from sonic_ultra.cli import main

        raise SystemExit(main(sys.argv[1 if named else 2 :]))
    from sonic_ultra.__main__ import main

    raise SystemExit(main())
