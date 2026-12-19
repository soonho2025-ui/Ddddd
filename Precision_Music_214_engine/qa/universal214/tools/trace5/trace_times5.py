"""Write <store>/trace_times.json: for each traced process (uid prefix mNNN.PID) the wall-clock interval in which it
ran (file birth time .. last write of its call file), read from the trace output folder.  Used only to replay a
test's own time-limited fixtures (e.g. a synthetic trust policy valid for one hour around the test) at the time they
were made.  Usage: trace_times5.py TRACE_OUT STORE"""
import json, os, re, subprocess, sys

out, store = sys.argv[1], sys.argv[2]
res = {}
for mod in sorted(os.listdir(os.path.join(out, "mods"))):
    d = os.path.join(out, "mods", mod, "calls")
    if not os.path.isdir(d):
        continue
    for f in os.listdir(d):
        m = re.match(r"(m\d+\.\d+)\.\d+\.jsonl$", f)
        if not m:
            continue
        p = os.path.join(d, f)
        st = os.stat(p)
        b = subprocess.run(["stat", "-c", "%W", p], capture_output=True, text=True).stdout.strip()
        birth = float(b) if b and b not in ("0", "-") else None
        k = m.group(1)
        lo = birth if birth else st.st_mtime
        old = res.get(k)
        res[k] = [min(lo, old[0]) if old else lo, max(st.st_mtime, old[1]) if old else st.st_mtime]
json.dump(res, open(os.path.join(store, "trace_times.json"), "w"))
print(len(res))
