"""Write a sqlite side index (<bundle>.sqlite) for large v5 bundles so a worker can load
trace records one by one instead of parsing the whole bundle (a 1.1 GB bundle needs more
than the worker's 8 GB memory cap as Python objects).  Records are copied byte for byte;
nothing is changed.  Usage: bundle_index5.py STORE [MIN_GZ_BYTES]"""
import gzip, json, os, sqlite3, sys


def index_bundle(path):
    out = path[:-len(".json.gz")] + ".sqlite"
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        return out, None
    txt = gzip.open(path, "rt").read()
    dec = json.JSONDecoder()
    i = txt.index("{", txt.index('"records"'))
    i += 1
    tmp = out + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    db.execute("create table r (uid text primary key, j text)")
    n, ws = 0, " \t\r\n,"
    batch = []
    while True:
        while txt[i] in ws:
            i += 1
        if txt[i] == "}":
            break
        key, i = dec.raw_decode(txt, i)
        while txt[i] in " \t\r\n:":
            i += 1
        _, j = dec.raw_decode(txt, i)
        batch.append((key, txt[i:j]))
        i, n = j, n + 1
        if len(batch) >= 5000:
            db.executemany("insert into r values (?,?)", batch); batch = []
    db.executemany("insert into r values (?,?)", batch)
    db.commit(); db.close()
    os.replace(tmp, out)
    return out, n


if __name__ == "__main__":
    store = sys.argv[1]
    lim = int(sys.argv[2]) if len(sys.argv) > 2 else 8_000_000
    bd = os.path.join(store, "bundles")
    for f in sorted(os.listdir(bd)):
        p = os.path.join(bd, f)
        if f.endswith(".json.gz") and os.path.getsize(p) >= lim:
            print(f, *index_bundle(p), flush=True)
