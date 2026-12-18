#!/bin/sh
# handoff 7 D-3 (M13): the D-2 runner command (blocks 028-037, #654 included) with CPython 3.11.18, the package's
# minimum version, so the profile hook takes its pre-3.12 branch (no sys.monitoring: sys.setprofile and the patched
# unittest TestResult). 3.11.18 built from the python.org source tarball (SHA-256 as on the release page) into its own
# prefix with env/pip_freeze_py311.txt (pip freeze identical); 107c45e used uv's python-build-standalone 3.11.18.
cd /home/user/work/r5/cli214_m13
xvfb-run -a /home/user/work/py311/cpython-3.11.18/bin/python3.11 -B /home/user/work/r5/dev214b/Precision_Music_214_engine/qa/universal214/tools/cli214/run_documented.py /home/user/work/extracted/Precision_Music_212.0.12 /home/user/work/r5/cli214_m13/out --kinds none --also 51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,654 --rerun-timeout 3600 --discover-timeout 18000 --timeout 3600 --jobs 1 > run.log 2>&1
echo "EXIT $?" >> run.log
echo done > done.txt
