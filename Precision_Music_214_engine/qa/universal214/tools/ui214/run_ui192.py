"""Run the original package's qa/ui192.py browser test (unchanged) with Playwright + Chromium.

usage: python3 -I run_ui192.py PKG_COPY OUT_JSON [--bypass-csp]

Without --bypass-csp the original test runs exactly as written.  The listen192 page ships a Content-Security-Policy
(script-src 'unsafe-inline', no 'unsafe-eval'); Playwright evaluates the test's string predicates
(page.wait_for_function("...")) with eval inside the page, which that policy forbids, so the original fails at its
first wait.  With --bypass-csp the only change is Playwright's documented per-page option bypass_csp=True, injected
into browser.new_page(); the page, its scripts and every assertion of the original test are unchanged.
"""
import json, os, sys, tempfile, time, traceback, importlib.util
from pathlib import Path

pkg, out = Path(sys.argv[1]).resolve(), sys.argv[2]
bypass = "--bypass-csp" in sys.argv[3:]
import playwright
from importlib.metadata import version
from playwright.sync_api import Browser
if bypass:
    _orig = Browser.new_page

    def new_page(self, *a, **kw):
        kw["bypass_csp"] = True
        return _orig(self, *a, **kw)
    Browser.new_page = new_page
spec = importlib.util.spec_from_file_location("ui192", pkg / "qa" / "ui192.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
rec = {"playwright": version("playwright"), "bypass_csp": bypass, "test": str(pkg / "qa" / "ui192.py")}
t0 = time.time()
try:
    with tempfile.TemporaryDirectory() as tmp:
        rec["result"] = mod.test(Path(tmp))
    rec["status"] = "PASS"
except BaseException as e:   # noqa: BLE001
    rec["status"] = "FAIL"
    rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:600])
    rec["at"] = traceback.format_exc().strip().splitlines()[-3:]
rec["seconds"] = round(time.time() - t0, 2)
json.dump(rec, open(out, "w"), indent=1, ensure_ascii=False, default=str)
print(rec["status"], rec.get("error", ""))
