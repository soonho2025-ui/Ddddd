"""Build the tracer-v5 contract store used by the legacy bridge.

Usage: build_store5.py TRACE_OUT STORE_DIR [--max-targets N]

Reads TRACE_OUT/mods/*/calls/*.jsonl (written by pm5trace) and writes
  STORE_DIR/index.json             {"files": {source file: {"bundle", "targets": {"line|qualname": [uid, ...]}}}}
  STORE_DIR/bundles/<h>.json.gz    {"records": {uid: record}} — the target records of one source file and every
                                   producer record they depend on (transitively)
  STORE_DIR/audio_hashes.json      content hashes of arrays passed as audio anywhere in the trace
  STORE_DIR/processes.json         traced processes (argv, cwd, main script) for CLI replay
  STORE_DIR/blobs/                 only the blobs referenced by the kept records (hard links when possible)
Targets per function are ordered: calls whose replay is input-derived first (strong, then weak), then the rest;
distinct argument signatures are preferred.
"""
import functools
import glob
import gzip
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))  # qa/universal214
import replay5 as R5  # noqa: E402

src, dst = sys.argv[1], sys.argv[2]
max_t = 6
if "--max-targets" in sys.argv:
    max_t = int(sys.argv[sys.argv.index("--max-targets") + 1])

class LazyRecs:
    """uid -> call record, read on demand from the trace files (the full trace is several GB of JSON: holding every
    record in memory does not fit). Only offsets and a few fields per record stay resident; an LRU keeps hot records."""

    def __init__(self, cache=8000):
        self.paths, self.where, self.meta = [], {}, {}
        self.get_cached = functools.lru_cache(maxsize=cache)(self._load)

    def _load(self, uid):
        pi, off, ln = self.where[uid]
        with open(self.paths[pi], "rb") as fh:
            fh.seek(off)
            return json.loads(fh.read(ln))

    def __contains__(self, uid):
        return uid in self.where

    # (214) a record over BIG bytes of JSON is read again on each use instead of being kept in the LRU: the 8000
    # largest records are about 3 GB of JSON (many times that once parsed), which does not fit in 15 GB.
    # Only what stays in memory changes; every record read is the same.
    BIG = 100000

    def _fetch(self, uid):
        if self.where[uid][2] > self.BIG:
            return self._load(uid)
        return self.get_cached(uid)

    def __getitem__(self, uid):
        if uid not in self.where:
            raise KeyError(uid)
        return self._fetch(uid)

    def get(self, uid, default=None):
        return self._fetch(uid) if uid in self.where else default

    def __len__(self):
        return len(self.where)

    def keys(self):
        return self.where.keys()


recs, procs, argvs, stdins = LazyRecs(), {}, {}, {}
audio = set()
os.makedirs(dst, exist_ok=True)
_IDX = os.path.join(dst, "_pass1.pkl")
_cached = None
if os.path.exists(_IDX):
    import pickle
    with open(_IDX, "rb") as fh:
        _cached = pickle.load(fh)
    recs.paths, recs.where, recs.meta, procs, argvs, stdins, audio = _cached
for p in ([] if _cached else sorted(glob.glob(os.path.join(src, "mods", "*", "calls", "*.jsonl")))):
    pi = len(recs.paths)
    recs.paths.append(p)
    with open(p, "rb") as fh:
        off = 0
        for line in fh:
            ln = len(line)
            try:
                j = json.loads(line)
            except ValueError:
                off += ln
                continue
            k = j.get("kind")
            if k == "call":
                recs.where[j["uid"]] = (pi, off, ln)
                if j.get("role") == "target":
                    recs.meta[j["uid"]] = (j["file"], j["line"], j["qualname"])
                audio |= R5.collect_audio_shas({j["uid"]: j})
            elif k == "proc":
                procs[j["uid"]] = j
            elif k == "proc_argv":
                argvs[j["uid"]] = j
            elif k == "proc_stdin":
                stdins[j["uid"]] = j["stdin"]
            off += ln
if not _cached:
    import pickle
    with open(_IDX + ".tmp", "wb") as fh:
        pickle.dump((recs.paths, recs.where, recs.meta, procs, argvs, stdins, audio), fh)
    os.replace(_IDX + ".tmp", _IDX)
print("records", len(recs), "processes", len(procs), flush=True)
print("audio hashes", len(audio), flush=True)


class _Ctx:
    def blob(self, sha):
        with open(os.path.join(src, "blobs", sha[:2], sha), "rb") as fh:
            return fh.read()


ctx = _Ctx()
plan_rp = R5.Replay(recs, ctx, audio)
by_func = {}
for uid, key in recs.meta.items():
    by_func.setdefault(key, []).append(uid)


def sig(r):
    out = []
    for n in r.get("argnames", []):
        v = r["args"].get(n) or {}
        out.append((n, v.get("k"), len(v.get("shape") or []), "from" in v))
    return tuple(out)


targets = {}
_TG = os.path.join(dst, "_targets.json")
if os.path.exists(_TG):
    targets = {tuple(k): v for k, v in json.load(open(_TG))}
for key, uids in ([] if targets else by_func.items()):
    scored = []
    for u in uids:
        try:
            lv = plan_rp.plan_call(u)
        except Exception:
            lv = None
        scored.append(({"strong": 0, "weak": 1, None: 2}[lv], u))
    scored.sort(key=lambda t: (t[0], int(t[1].rsplit(".", 1)[-1])))
    chosen, sigs = [], set()
    for lv, u in scored:
        s = sig(recs[u])
        if s in sigs and len(chosen) >= 2:
            continue
        sigs.add(s)
        chosen.append(u)
        if len(chosen) >= max_t:
            break
    targets[key] = chosen


if not os.path.exists(_TG):
    with open(_TG + ".tmp", "w") as fh:
        json.dump([[list(k), v] for k, v in targets.items()], fh)
    os.replace(_TG + ".tmp", _TG)
print("targets planned", len(targets), flush=True)


def deps(r):
    out = set()

    def scan(v):
        if isinstance(v, dict):
            if "from" in v:
                out.add(v["from"][0])
            if "written_by" in v:
                out.add(v["written_by"])
            for vv in v.values():
                if isinstance(vv, (dict, list)):
                    scan(vv)
        elif isinstance(v, list):
            for vv in v:
                scan(vv)
    scan(r.get("args")); scan(r.get("free"))
    return out


def closure(uids):
    seen, stack = set(), list(uids)
    while stack:
        u = stack.pop()
        if u in seen or u not in recs:
            continue
        seen.add(u)
        stack.extend(deps(recs[u]) - seen)
    return seen


def blobs_of(v, out):
    if isinstance(v, dict):
        for k in ("sha", "head_sha"):
            if isinstance(v.get(k), str) and len(v[k]) == 64:
                out.add(v[k])
        snap = v.get("snap")
        if isinstance(snap, dict):
            for f in snap.get("files", []):
                if f.get("sha"):
                    out.add(f["sha"])
        for vv in v.values():
            if isinstance(vv, (dict, list)):
                blobs_of(vv, out)
    elif isinstance(v, list):
        for vv in v:
            blobs_of(vv, out)


os.makedirs(os.path.join(dst, "bundles"), exist_ok=True)
files = {}
used_blobs = set()
by_file = {}
for key, uids in targets.items():
    by_file.setdefault(key[0], {})[key] = uids
for f, funcs in sorted(by_file.items()):
    name = hashlib.sha1(f.encode()).hexdigest()[:16] + ".json.gz"
    bp = os.path.join(dst, "bundles", name)
    if os.path.exists(bp):            # written by an earlier, interrupted build (files are renamed into place when complete)
        with gzip.open(bp, "rt") as fh:
            got = json.load(fh)["records"]
        keep = set(got)
        for r in got.values():
            blobs_of(r, used_blobs)
        del got
    else:
        allt = [u for us in funcs.values() for u in us]
        keep = closure(allt)
        bundle = {"records": {u: recs[u] for u in sorted(keep)}}
        for u in keep:
            blobs_of(recs[u], used_blobs)
        with gzip.open(bp + ".tmp", "wt") as fh:
            json.dump(bundle, fh)
        os.replace(bp + ".tmp", bp)
        del bundle
    print("bundle", len(files) + 1, f, len(keep), flush=True)
    files[f] = {"bundle": name, "targets": {"%d|%s" % (k[1], k[2]): v for k, v in funcs.items()},
                "records": len(keep)}
# processes (CLI replay)
plist = []
for uid, p in procs.items():
    a = argvs.get(uid)
    if not a:
        continue
    rec = dict(p, argv=a.get("argv"), main_file=a.get("main_file"), main_path=a.get("main_path"))
    if uid in stdins:
        rec["stdin"] = stdins[uid]
    blobs_of(rec.get("argv"), used_blobs)
    if rec.get("stdin"):
        used_blobs.add(rec["stdin"]["sha"])
    plist.append(rec)
with open(os.path.join(dst, "processes.json"), "w") as fh:
    json.dump(plist, fh)
with open(os.path.join(dst, "audio_hashes.json"), "w") as fh:
    json.dump(sorted(audio), fh)
bd = os.path.join(dst, "blobs")
n = 0
for sha in sorted(used_blobs):
    s = os.path.join(src, "blobs", sha[:2], sha)
    d = os.path.join(bd, sha[:2], sha)
    if os.path.exists(s) and not os.path.exists(d):
        os.makedirs(os.path.dirname(d), exist_ok=True)
        try:
            os.link(s, d)
        except OSError:
            shutil.copyfile(s, d)
        n += 1
with open(os.path.join(dst, "index.json"), "w") as fh:
    json.dump({"files": files, "built": time.strftime("%Y-%m-%dT%H:%M:%S"), "records": len(recs),
               "functions": len(targets), "processes": len(plist), "blobs": len(used_blobs)}, fh)
print("functions", len(targets), "files", len(files), "blobs", len(used_blobs), "linked", n)
