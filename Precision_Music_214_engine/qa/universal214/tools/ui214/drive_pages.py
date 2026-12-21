"""Run the package's own HTML pages (built by legacy functions on one input) in Chromium with V8 precise coverage.

usage: python3 -I drive_pages.py PAGES_JSONL OUT_DIR [MAX_PAGES]

PAGES_JSONL lines: {"page": path, "via": technology_id, "input_level": ...} (written by legacy_worker._save_pages).
Each page is opened offline (no network) in headless Chromium.  The driver turns on CDP Profiler precise coverage
(call counts) and Debugger (script sources), operates the page's own controls the way a reviewer would (every
visible button, select, checkbox/radio, range, text field and audio element, twice, with dialogs accepted and
downloads discarded) and writes one JSON per page in the natcov format ({"scripts": [{"url", "source",
"functions"}]}).  Pages whose call ran with constants only go to OUT_DIR/js_none (input-independent), pages built
from the input's properties only (sample rate, channel count, length: input level "weak") go to OUT_DIR/js_weak, and
pages built from the input's samples go to OUT_DIR/js.  Nothing in the page or the package is changed; the page's Content-Security-Policy stays in force.
"""
import json
import os
import shutil
import sys
import tempfile
import time

pages_jsonl, out_dir = sys.argv[1], sys.argv[2]
max_pages = int(sys.argv[3]) if len(sys.argv) > 3 else 40
PER_PAGE_S = float(os.environ.get("PM214_PAGE_SECONDS", "15"))
JS_ROOT = os.environ.get("PM214_PAGE_JS_ROOT")



def _chromium():
    """The Chromium to drive: PM214_CHROMIUM, a `chromium` on PATH, the pre-installed /opt/pw-browsers/chromium, or
    (None) the browser Playwright installed itself under PLAYWRIGHT_BROWSERS_PATH (same build, chromium-1243)."""
    for c in (os.environ.get("PM214_CHROMIUM"), shutil.which("chromium"), "/opt/pw-browsers/chromium"):
        if c and os.path.exists(c):
            return c
    return None

def _short_tmp():
    """Chromium binds a Unix socket under TMPDIR (.org.chromium.Chromium.XXXXXX/SingletonSocket), and a socket path
    may hold at most 107 bytes. The legacy run's own TMPDIR (RUN/legacy/tmp) is longer than that under the batch
    folders, and the browser then aborts at launch (SIGABRT) before any page is opened. The browser gets a short
    private temp folder of its own instead, removed when the driver ends. Returns None when TMPDIR is short enough."""
    base = os.environ.get("TMPDIR") or tempfile.gettempdir()
    if len(os.path.join(base, ".org.chromium.Chromium.XXXXXX", "SingletonSocket").encode()) <= 100:
        return None
    for d in ("/tmp", "/var/tmp", "/dev/shm"):
        if os.path.isdir(d) and os.access(d, os.W_OK):
            return tempfile.mkdtemp(prefix="pm214pg-", dir=d)
    return None


SHORT_TMP = _short_tmp()
if SHORT_TMP:
    os.environ["TMPDIR"] = SHORT_TMP


def _package_js_marks(root):
    """A distinctive slice of each of the package's own .js/.cjs files: a page that holds none of them has no code
    that could be credited to a registry function, so it is not driven."""
    marks = []
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in ("__pycache__", ".git", "node_modules")]
        for f in fs:
            if f.endswith((".js", ".cjs")):
                try:
                    t = open(os.path.join(d, f), encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                t = t.strip()
                if len(t) >= 80:
                    mid = len(t) // 2
                    marks.append(t[mid:mid + 80])
    return marks

from playwright.sync_api import sync_playwright   # noqa: E402

entries, seen = [], set()
for line in open(pages_jsonl):
    try:
        e = json.loads(line)
    except ValueError:
        continue
    key = e.get("sha256") or e.get("page")     # an entry without a content hash is one page of its own
    if key in seen or not os.path.exists(e.get("page", "")):
        continue
    seen.add(key)
    entries.append(e)
if JS_ROOT and os.path.isdir(JS_ROOT):
    marks = _package_js_marks(JS_ROOT)
    keep = []
    for e in entries:
        try:
            html = open(e["page"], encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if any(m in html for m in marks):
            keep.append(e)
    entries = keep
NONE_LEVELS = ("none", "constant_replay", "constant_call")
# pages built from the input's samples first, then from its properties only, then constant ones
entries.sort(key=lambda e: 2 if e.get("input_level") in NONE_LEVELS else 1 if e.get("input_level") == "weak" else 0)
entries = entries[:max_pages]
summary = []


def controls(page):
    sel = ("button:visible, [role=button]:visible, input[type=button]:visible, input[type=submit]:visible, "
           "input[type=checkbox]:visible, input[type=radio]:visible, select:visible, input[type=range]:visible, "
           "textarea:visible, input[type=text]:visible, input[type=number]:visible, input:not([type]):visible, "
           "audio, video")
    try:
        return page.locator(sel).all()[:80]
    except Exception:       # noqa: BLE001
        return []


def operate(page, el, url0, steps):
    try:
        kind = (el.get_attribute("type", timeout=500) or "").lower()
        h = el.element_handle(timeout=500)
        tn = h.get_property("tagName").json_value().lower() if h else ""
    except Exception:       # noqa: BLE001
        steps["refused"] += 1
        return
    try:
        if tn == "select":
            if len(el.locator("option").all()) > 1:
                el.select_option(index=1)
                el.select_option(index=0)
        elif tn in ("audio", "video"):
            return
        elif tn == "textarea" or (tn == "input" and kind in ("", "text", "number")):
            el.fill("2" if kind == "number" else "note")
        elif tn == "input" and kind == "range":
            el.focus()
            for _ in range(3):
                page.keyboard.press("ArrowRight")
        else:
            el.click(timeout=1500)
        steps["ok"] += 1
    except Exception:       # noqa: BLE001
        steps["refused"] += 1
    if page.url != url0:
        steps["navigations"] += 1
        try:
            page.goto(url0)
        except Exception:   # noqa: BLE001
            pass


def drive_all():
    with sync_playwright() as pw:
        br = pw.chromium.launch(executable_path=_chromium(), headless=True,
                                args=["--mute-audio", "--disable-background-networking",
                                      "--autoplay-policy=no-user-gesture-required"])
        for k, e in enumerate(entries):
            level = e.get("input_level")
            sub = "js_none" if level in NONE_LEVELS else "js_weak" if level == "weak" else "js"
            os.makedirs(os.path.join(out_dir, sub), exist_ok=True)
            ctx = br.new_context(viewport={"width": 1280, "height": 960}, offline=True, accept_downloads=True)
            page = ctx.new_page()
            errors, scripts = [], {}
            page.on("pageerror", lambda x: errors.append(str(x)[:200]))
            page.on("dialog", lambda d: d.accept())
            page.on("download", lambda d: d.cancel())
            cdp = ctx.new_cdp_session(page)
            cdp.on("Debugger.scriptParsed", lambda m: scripts.__setitem__(m["scriptId"], m.get("url", "")))
            cdp.send("Debugger.enable")
            cdp.send("Profiler.enable")
            cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": False})
            page.set_default_timeout(3000)
            t0 = time.time()
            steps = {"ok": 0, "refused": 0, "navigations": 0}
            url0 = "file://" + os.path.abspath(e["page"])
            try:
                page.goto(url0, timeout=15000)
                page.wait_for_timeout(600)
                for _round in range(2):
                    for el in controls(page):
                        if time.time() - t0 > PER_PAGE_S:
                            break
                        operate(page, el, url0, steps)
                        page.wait_for_timeout(60)
                page.wait_for_timeout(300)
                cov = cdp.send("Profiler.takePreciseCoverage")["result"]
                out = {"page": e["page"], "via": e.get("via"), "input_level": level, "scripts": []}
                for r in cov:
                    if r["scriptId"] not in scripts:
                        continue
                    try:
                        src = cdp.send("Debugger.getScriptSource", {"scriptId": r["scriptId"]})["scriptSource"]
                    except Exception:   # noqa: BLE001
                        src = None
                    out["scripts"].append({"url": r.get("url"), "source": src, "functions": r["functions"]})
                with open(os.path.join(out_dir, sub, "page_%s_%d.json" % (e.get("via"), k)), "w") as fh:
                    json.dump(out, fh)
                summary.append({"page": os.path.basename(e["page"]), "via": e.get("via"), "level": level, "steps": steps,
                                "scripts": len(out["scripts"]), "errors": errors[:5], "seconds": round(time.time() - t0, 1)})
            except Exception as ex:     # noqa: BLE001
                summary.append({"page": os.path.basename(e["page"]), "via": e.get("via"), "level": level,
                                "error": "%s: %s" % (type(ex).__name__, str(ex)[:200])})
            finally:
                ctx.close()
        br.close()


launch_error = None
try:
    drive_all()
except Exception as ex:     # noqa: BLE001
    # the browser could not start (or the driver failed outside one page): written down, never lost
    launch_error = "%s: %s" % (type(ex).__name__, str(ex)[-600:])
    summary.append({"launch_error": launch_error, "tmpdir": os.environ.get("TMPDIR")})
finally:
    if SHORT_TMP:
        shutil.rmtree(SHORT_TMP, ignore_errors=True)
with open(os.path.join(out_dir, "pages_run.json"), "w") as fh:
    json.dump(summary, fh, indent=1)
print(json.dumps({"pages": len(entries), "ok": sum(1 for s in summary if "error" not in s and "launch_error" not in s),
                  "short_tmp": bool(SHORT_TMP), "launch_error": launch_error}))
sys.exit(1 if launch_error else 0)
