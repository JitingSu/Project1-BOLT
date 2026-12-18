"""Offline receipt and raw-timing audit of the frozen experiment. No archive code is executed."""
import collections, csv, hashlib, io, json, random, statistics, sys, zipfile
from pathlib import Path
out=Path(__file__).resolve().parent
z=zipfile.ZipFile(sys.argv[1])
def require(x,what):
    if not x: raise ValueError(what)
def j(n):return json.loads(z.read(n))
def rows(n):return list(csv.DictReader(io.StringIO(z.read(n).decode())))
def sha(n):return hashlib.sha256(z.read(n)).hexdigest()
def write(n,data):
    with (out/n).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
require(len(z.namelist())==len(set(z.namelist())) and not z.testzip(),'zip')
plan=j('plan.json');frozen=j('plan/frozen.json')
require(plan['rounds']==25 and plan['warmups']==2 and plan['version']==frozen['version'] and plan['primary']=='cap8 vs plain','plan')
require(sha('plan/self-loop.patch')==plan['version']['patch'],'patch')
require(hashlib.sha256((out.parent/'self-loop.patch').read_bytes()).hexdigest()==plan['version']['patch'],'submitted patch')
require(set(plan['hashes'])=={'run_final.py','fixtures.py','frozen.json','run.py','stats.py','workloads.py'},'known scripts')
for fn,h in plan['hashes'].items():
    if 'plan/'+fn in z.namelist(): require(sha('plan/'+fn)==h,fn)
    file=out.parent/'workloads'/fn
    require(file.exists() or 'plan/'+fn in z.namelist(),fn)
    if file.exists():require(hashlib.sha256(file.read_bytes()).hexdigest()==h,fn)
require(plan['cases']==list(frozen['cases'])+[f'{f}-{k:02d}' for k in range(3,7) for f in ['shifted','mixmul']],'case matrix')
full=rows('summary.csv')
prim=rows('primary.csv')
require(prim==[r for r in full if r['variant']=='cap8' and r['reference']=='plain'],'primary')
raw=[];report=[];cost=[];proof=[];checks=0;total=0;rw=[]
for c in plan['cases']:
    m=j(c+'/done.json')
    d=c+'/'+m['attempt']+'/'
    for fn,h in m['files'].items(): require(sha(d+fn)==h,c+'/'+fn)
    l=j(d+'layout.json');text=j(d+'text.json');t=j(d+'hits.json');keys=j(d+'order.json')
    require({k:str(v) if v is not None else '' for k,v in l.items()}==next(r for r in rows('layouts.csv') if r['case']==c),c+' layout')
    require(text['plain']==text['b16'] and (text['cap8']==text['plain'])==l['same_b16'] and
            (text['cap8']==text['off'])==l['same_off'] and (text['cap8']==text['skip'])==l['same_skip'],c+' text')
    require(len(t['cap8'][1])==len(t['skip'][1])==l['hits'] and (l['hits'] or l['same_b16']),c+' hits')
    if c in frozen['cases']:
        orig=frozen['cases'][c]
        require(t==orig['hits'] and l['source']==orig['input'] and l['profile']==orig['profile'] and
                all(text[k]==v for k,v in orig['text'].items()),c+' reproducibility')
    else: require(sha(d+'prof.fdata')==l['profile'],c+' profile')
    for name in ('skip','cap8'):
        require(z.read(d+name+'_trace.log').count(b'P1LOOP\t')==l['hits'],c+' trace')
    delta=None
    if l['hits']:
        starts=j(d+'addresses.json')
        delta=starts['plain']-starts['skip']
        require(0<=delta<16 and starts['plain']%16==0 and
                starts['cap8']==(starts['plain'] if delta<=8 else starts['skip']),c+' address')
        for k,addr in starts.items():
            import re
            require(re.search(r'jne\s+'+format(addr,'x')+r'\s',z.read(d+k+'.asm').decode()),c+' jump')
    cr=rows(d+'rewrite.csv')
    rw.extend([dict(case=c,**r) for r in cr])
    require(len(cr)==12 and len(set((r['round'],r['variant']) for r in cr))==12,c+' rewrite')
    ns={(r['round'],r['variant']):int(r['ns']) for r in cr}
    x=[ns[str(i),'plain']/1e6 for i in range(1,7)]
    y=[ns[str(i),'cap8']/1e6 for i in range(1,7)]
    cost.append(dict(case=c,plain_ms=statistics.median(x),cap8_ms=statistics.median(y),
                     cost_increase_pct=statistics.median(100*(b/a-1) for a,b in zip(x,y))))
    phases=['test','shift'] if c in ('multi','lua','sql') else ['test']
    for ph in ['tiny']+phases:
        check=j(d+ph+'.check.json')
        require(check['length']>0 and set(check['outputs'])==set(text) and set(check['outputs'].values())=={check['reference']},c+' stdout')
        checks+=1
        if ph=='tiny':continue
        data=rows(d+ph+'.times.csv')
        require(len(data)==25*len(keys) and len(keys)==len(set(keys)) and set(keys)==set(text)|{'aa'},c+' timing')
        total+=len(data)
        seed=plan['seed']+int(hashlib.sha256((c+'/'+ph).encode()).hexdigest()[:6],16)
        rng=random.Random(seed)
        order=keys.copy()
        for _ in range(2):rng.sample(order,len(order))
        seq=[]
        while len(seq)<25:
            rng.shuffle(order)
            b=[order[i:]+order[:i] for i in range(min(len(order),25-len(seq)))]
            rng.shuffle(b);seq.extend(b)
        runs=[]
        for i in range(1,26):
            trial=[r for r in data if int(r['round'])==i]
            require([r['variant'] for r in trial]==seq[i-1] and [int(r['position']) for r in trial]==list(range(len(keys))),c+' order')
            obs={r['variant']:int(r['wall_ns']) for r in trial}
            require(set(obs)==set(keys) and min(obs.values())>0,c+' times');runs.append(obs)
        group=[r for r in full if r['case']==c and r['phase']==ph]
        require(len(group)==len(keys)+1,c+' pair count')
        # Each reference uses the same seed. Reuse its 10,000 resampled index lists.
        rng=random.Random(seed)
        indices=[rng.choices(range(25),k=25) for _ in range(10000)]
        for r in group:
            a,b=r['variant'],r['reference']
            gains=[100*(1-v[a]/v[b]) for v in runs]
            dist=sorted(statistics.median([gains[k] for k in idx]) for idx in indices)
            require([round(x,4) for x in (statistics.median(gains),dist[249],dist[9749])]==[float(r[k]) for k in ('reduction_pct','lo95','hi95')],str(r))
            require(int(r['wins'])==sum(v>0 for v in gains) and int(r['rounds'])==25 and int(r['bootstrap_seed'])==seed and
                    all(round(statistics.median(v[k] for v in runs)/1e6,5)==float(r[q]) for k,q in [(a,'median_ms'),(b,'ref_ms')]),c+' summary')
            raw.append(dict(**r,same_text=text['plain' if a=='aa' else a]==text[b]))
        lookup={(r['variant'],r['reference']):r for r in group}
        main=lookup['cap8','plain']
        same=l['same_b16']
        verdict='no hit' if not l['hits'] else 'same code' if same else 'faster' if float(main['lo95'])>0 else 'slower' if float(main['hi95'])<0 else 'uncertain'
        report.append(dict(**main,group=l['group'],delta=delta,hits=l['hits'],result=verdict,
            aa=lookup['aa','plain']['reduction_pct'],vs_off=lookup['cap8','off']['reduction_pct'],
            vs_heat256=lookup['cap8','heat256']['reduction_pct'],same_off=l['same_off'],
            same_heat256=text['cap8']==text['heat256'],same_skip=l['same_skip'],
            same_b16=same,bytes_change=l['cap8_bytes']-l['plain_bytes']))
    proof.append(dict(case=c,source=l['source'],profile=l['profile'],text=text,
                 sample=m['attempt'],hits=t,outputs={p:j(d+p+'.check.json')['reference'] for p in ['tiny']+phases}))
require(len(raw)==len(full)==266 and total==6075 and len(report)==23 and checks==43,'coverage')
require(rw==rows('rewrite-times.csv'),'rewrite CSV')
write('verified.csv',report);write('comparisons.csv',raw);write('rewrite.csv',cost)
print('verified',total,len(raw),checks,len(rw),collections.Counter(r['result'] for r in report))
print('changed',[(r['case'],r['same_heat256'],r['same_skip']) for r in report if not r['same_b16']])
print('rewrite median',statistics.median(r['cost_increase_pct'] for r in cost))
print('sha',hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())
require(json.loads((out.parent/'workloads/manifest.json').read_text())==dict(version=plan['version'],cases=proof),'image manifest')
print('PASS audit')
