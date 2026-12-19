"""Compare the re-traced modules' test outcomes with the original trace: a re-traced module is used only when every
test it ran has the same outcome as before and the module ran to the end (status RAN)."""
import json, glob, collections, sys
def load(root):
    tests = collections.defaultdict(dict); done = {}
    for p in glob.glob(root + '/outcomes.*.jsonl'):
        for line in open(p):
            j = json.loads(line)
            if 'file_done' in j:
                done[j['mod_dir']] = j
            elif 'outcome' in j:
                tests[j['file']][j['test']] = j['outcome']
    return tests, done
nt, nd = load('/home/user/work/r5/trace5b_out'); ot, od = load('/home/user/work/r5/trace5_out')
use, keep = [], []
for md, j in sorted(nd.items()):
    f = j['file_done']; o = od.get(md, {})
    same = all(ot.get(f, {}).get(k) == v for k, v in nt.get(f, {}).items()) and set(nt.get(f, {})) == set(ot.get(f, {}))
    ok = j['status'] == 'RAN' and same and o.get('file_done') == f
    (use if ok else keep).append(md)
    if not ok:
        print('KEEP OLD', md, f, j['status'], o.get('status'), 'same' if same else 'differs',
              [(k, ot.get(f, {}).get(k), v) for k, v in nt.get(f, {}).items() if ot.get(f, {}).get(k) != v][:3])
print('use new', len(use), 'keep old', len(keep))
json.dump({'use_new': use, 'keep_old': keep}, open(sys.argv[1], 'w'), indent=1)
