"""Entry point of the packaged application. ``--cli`` gives the command line instead of the window."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if "--cli" in sys.argv[1:2]:
        from sonic_ultra.cli import main

        raise SystemExit(main(sys.argv[2:]))
    from sonic_ultra.__main__ import main

    raise SystemExit(main())
