import os
import sys
if os.environ.get("PM214_NATCOV_DIR"):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        import natcov
        natcov.install()
    finally:
        sys.path.pop(0)
