import sys,json,gzip,collections,glob
inp=sys.argv[1]
new=glob.glob('/home/user/work/r5/batch214d/%s/run_*/legacy_records.jsonl'%inp)[0]
old='/home/claude/ddddd/Precision_Music_214_engine/qa/universal214/evidence/batch214/%s/legacy_records.jsonl.gz'%inp
RAN={"EXECUTED","ANALYSIS_ONLY"}
def load(p,op):
    d={}
    with op(p,'rt') as f:
        for l in f:
            l=l.strip()
            if not l: continue
            r=json.loads(l); k=r.get('technology_id')
            d[k]=r.get('status')
    return d
n=load(new,open); o=load(old,gzip.open)
print(inp,'new n',len(n),'old n',len(o))
print('new',dict(collections.Counter(n.values())))
print('old',dict(collections.Counter(o.values())))
rn={k for k,v in n.items() if v in RAN}; ro={k for k,v in o.items() if v in RAN}
print('RAN new',len(rn),'old',len(ro),'gained',len(rn-ro),'lost',len(ro-rn))
lost=sorted(ro-rn)
print('lost',[(k,o[k],n.get(k)) for k in lost][:60])
json.dump({'input':inp,'lost':[(k,o[k],n.get(k)) for k in lost]},open('/home/user/work/m10gap/lost_%s.json'%inp,'w'))
