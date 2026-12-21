"""Function-level V8 coverage of the original panel204.js inside a real Chromium page.

usage: python3 -I cover_panel204.py PKG_COPY OUT_JSON

The page is produced by the package itself (session204.produce on session204.fixture(root, 13, 16), exactly as
test_session204.Packet.setUpClass does); panel204.py inlines panel204.js into review203/workbench.html.  The driver
opens it offline in Chromium (Playwright), turns on V8 precise coverage (CDP Profiler, call counts), operates the
controls a reviewer uses (three stage notes, device switch, clear taps, reveal, save) and records each panel204.js
function's call count.  Nothing in the package is changed.
"""
import json, os, sys, tempfile, time, re, shutil
from pathlib import Path

def _chromium():
    """PM214_CHROMIUM, a `chromium` on PATH, the pre-installed /opt/pw-browsers/chromium, or (None) the browser
    Playwright installed itself under PLAYWRIGHT_BROWSERS_PATH (same build, chromium-1243)."""
    for c in (os.environ.get("PM214_CHROMIUM"), shutil.which("chromium"), "/opt/pw-browsers/chromium"):
        if c and os.path.exists(c):
            return c
    return None


pkg, out = Path(sys.argv[1]).resolve(), sys.argv[2]
scripts = pkg / "skills" / "precision-production" / "scripts"
sys.path.insert(0, str(scripts))
import session204 as m
from playwright.sync_api import sync_playwright

js = (scripts / "panel204.js").read_text(encoding="utf8")
names = re.findall(r"^function ([A-Za-z_$][\w$]*)", js, re.M)
names += re.findall(r"^const ([A-Za-z_$][\w$]*)=\s*(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", js, re.M)   # arrow functions
rec = {"functions": names, "steps": []}
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    r, f = m.produce(d, m.fixture(d, 13, 16))
    for k, b in f.items():
        t = d / "work" / k
        t.parent.mkdir(parents=True, exist_ok=True)
        t.write_bytes(b)
    page_path = d / "work" / m.PAGE
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path=_chromium(), headless=True,
                                args=["--mute-audio", "--disable-background-networking", "--autoplay-policy=no-user-gesture-required"])
        page = br.new_page(viewport={"width": 1200, "height": 960}, offline=True, accept_downloads=True)
        errors = []
        page.on("pageerror", lambda x: errors.append(str(x)))
        cdp = page.context.new_cdp_session(page)
        cdp.send("Profiler.enable")
        cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": False})
        page.set_default_timeout(4000)
        page.goto(page_path.as_uri())
        page.wait_for_timeout(500)

        def step(what, fn):
            try:
                fn()
                rec["steps"].append([what, "ok"])
            except Exception as e:   # noqa: BLE001
                rec["steps"].append([what, "%s: %s" % (type(e).__name__, str(e)[:160])])
        for i in range(3):
            def one(i=i):
                for t in page.locator("#stagebox textarea, #stagebox input[type=text], #stagebox input:not([type])").all():
                    t.fill("stage %d note" % (i + 1))
                for s in page.locator("#stagebox select").all():
                    s.select_option(index=1)
                page.locator("#nextStage").click()
            step("stage %d" % (i + 1), one)
        step("device switch", lambda: page.locator("#device").select_option(index=1))
        step("clear taps", lambda: page.locator("#clearTaps").click())
        def blind():
            for t in page.locator("#blind textarea, #blind input[type=text], #blind input:not([type])").all():
                t.fill("blind note")
            for s in page.locator("#blind select").all():
                s.select_option(index=1)
        step("blind notes", blind)
        step("reveal", lambda: page.locator("#reveal").click())
        step("clear taps after reveal", lambda: page.locator("#clearTaps").click())
        def cond():
            for t in page.locator("#conditions textarea, #conditions input[type=text], #conditions input:not([type])").all():
                t.fill("condition note")
            for s in page.locator("#conditions select").all():
                s.select_option(index=1)
        step("condition notes", cond)
        def save():
            btn = page.locator("#save")
            if btn.count():
                for sel, val in (("#role", "user"), ("#who", "QA")):
                    if page.locator(sel).count():
                        (page.locator(sel).select_option(val) if sel == "#role" else page.locator(sel).fill(val))
                with page.expect_download(timeout=5000) as ev:
                    btn.click()
                rec["download"] = ev.value.suggested_filename
            else:
                raise RuntimeError("no #save button")
        step("save", save)
        cov = cdp.send("Profiler.takePreciseCoverage")["result"]
        counts = {}
        for s in cov:
            if not s.get("url", "").endswith("workbench.html"):
                continue
            for fn in s["functions"]:
                if fn["functionName"] in names:
                    counts[fn["functionName"]] = counts.get(fn["functionName"], 0) + fn["ranges"][0]["count"]
        rec["counts"] = {n: counts.get(n, 0) for n in names}
        rec["page_errors"] = errors
        br.close()
rec["ran"] = [n for n, c in rec["counts"].items() if c > 0]
rec["not_run"] = [n for n, c in rec["counts"].items() if c == 0]
json.dump(rec, open(out, "w"), indent=1, ensure_ascii=False)
print(json.dumps({k: rec[k] for k in ("counts", "steps", "page_errors")}, ensure_ascii=False)[:1500])
