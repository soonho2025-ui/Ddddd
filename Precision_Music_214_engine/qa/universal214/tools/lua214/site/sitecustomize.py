import os
import sys
if os.environ.get("PM214_LUAHOOK_DIR"):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import luahook
    luahook.install()
    sys.path.pop(0)
