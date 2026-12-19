# Chromium page-driver rerun (2026-12-18, this environment)

- Browsers: Playwright chromium-1243 / chromium_headless_shell-1243 / ffmpeg-1011, downloaded from cdn.playwright.dev
  after the network allowlist was widened, stored in /home/user/work/pw-browsers.
- Environment setup (no engine or package change): /opt/pw-browsers/{chromium-1243,chromium_headless_shell-1243,
  ffmpeg-1011} are links to those folders, and /opt/pw-browsers/chromium links to chrome-linux64/chrome, the layout the
  107c45e session had (HANDOFF 5절 6) and the path drive_pages.py looks for.
- test_phase3_214.py -k page_driver: 2 passed (pytest_page_driver.log).
- tools/ui214 on a fresh writable copy of the original package (original untouched):
  - run_ui192.py (plain): FAIL with the CSP 'unsafe-eval' EvalError, same as 107c45e ui192_plain.json
  - run_ui192.py --bypass-csp: PASS, same as 107c45e
  - cover_panel204.py: same function counts and same steps (condition notes / save time out) as 107c45e
