"""Function-level evidence for ReaScript Lua run inside REAPER (214). Observation only.

REAPER embeds its own Lua, so the liblua call hook (lua214/luahook.py) cannot see it. Instead, when a program
starts the REAPER binary with a .lua script as the last argument, the argument is swapped for a small wrapper
script that installs a Lua call hook (debug.sethook, 'c') and then runs the ORIGINAL file with dofile(): chunk name,
directory and line numbers of the original script are unchanged, so the package's own scripts still find their
files through debug.getinfo(1,'S').source. Each distinct function of the original script that is entered is
written once to D/calls.tsv as  <id> <linedefined> <lastlinedefined> "REAPER <reaper.GetAppVersion()>", and the
script text to D/src_<id>.txt (the format of luahook, so lua214/map_calls.py maps both)."""
import itertools
import os

_N = itertools.count(1)
WRAP = r'''-- PM214 ReaScript call hook (observation only)
local SRC, OUT, SID = %s, %s, %s
local seen, host = {}, "REAPER " .. tostring(reaper and reaper.GetAppVersion and reaper.GetAppVersion() or "?")
local log = io.open(OUT .. "/calls.tsv", "a")
debug.sethook(function()
  local i = debug.getinfo(2, "S")
  if i and i.source == "@" .. SRC and i.linedefined and i.linedefined > 0 and not seen[i.linedefined] then
    seen[i.linedefined] = true
    log:write(SID, "\t", i.linedefined, "\t", i.lastlinedefined, "\t", host, "\n"); log:flush()
  end
end, "c")
dofile(SRC)
'''


def _q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def wrap(args, out_dir):
    """args of a Popen call: returns args with the script swapped for the wrapper (or args unchanged)."""
    if not args or os.path.basename(os.fspath(args[0])) != "reaper":
        return args
    last = os.fspath(args[-1])
    if not last.endswith(".lua") or not os.path.isfile(last):
        return args
    os.makedirs(out_dir, exist_ok=True)
    sid = "R%d_%d" % (os.getpid(), next(_N))
    src = os.path.abspath(last)
    with open(src, "rb") as fh, open(os.path.join(out_dir, "src_%s.txt" % sid), "wb") as o:
        o.write(fh.read())
    w = os.path.join(out_dir, "wrap_%s.lua" % sid)
    with open(w, "w") as fh:
        fh.write(WRAP % (_q(src), _q(os.path.abspath(out_dir)), _q(sid)))
    with open(os.path.join(out_dir, "reaper_runs.tsv"), "a") as fh:
        fh.write("%s\t%s\t%s\t%s\n" % (sid, src, os.environ.get("PM214_NATCOV_MODULE", ""), os.environ.get("PM214_REAPER_STEP", "")))
    return list(args[:-1]) + [w]
