# 215 copy fixes (user decision 1: fix original defects only in a copied 215 version, declared)

The original package (Precision_Music_212.0.12, 1,560 files in the original ZIP) is never changed. `tools/pkg215/make_pkg215.py`
copies it, applies the patches below, and rewrites the copy's `package-integrity.json` entry of each patched file to the
patched file's own SHA-256 (user decision 2). `PKG215_CHANGES.json` in the copy lists every changed file with both digests.

| Patch | File | Defect seen | Fix |
| --- | --- | --- | --- |
| 0001 | skills/precision-production/scripts/host190.lua | REAPER 7.86 (the version the package pins) moves a tempo marker that also sets a 4/4 time signature to the next bar start: the second marker set at 1 s reads back at 2 s, so the script's own 'tempo readback' assertion always fails (probe on this machine, 2026-12-20: set 1 s with 4/4 -> 2.000 s; set 1 s with no meter change -> 1.000 s, meter read back -1/-1). | The meter is set on the first marker only; the later tempo marker keeps it, and the readback accepts -1/-1 (unchanged) for it. Tempo values and times are checked as before. |
| 0002 | skills/precision-production/scripts/host190.lua | REAPER 7.86 EnumInstalledFX returns the plug-in file path as the identifier, while TrackFX_GetNamedConfigParm(fx_ident) returns the same path followed by '<' and the VST3 class id (probe on this machine, 2026-12-20, with the package's own PM Focus 212 VST3), so the exact-equality check always reports 'identifier mismatch'. | The loaded identifier is accepted when it equals the enumerated one, or is the enumerated file followed by '<' and its class id. |
