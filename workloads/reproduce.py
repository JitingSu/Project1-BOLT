"""Run the original Linux x86-64 binaries with their frozen profiles."""
import argparse,csv,hashlib,json,os,platform,random,statistics,struct,subprocess as sp,tempfile,time
from pathlib import Path
from workloads import workload,APPS
from stats import summary

HOME=Path(__file__).resolve().parent
PLAN=json.loads((HOME/'manifest.json').read_text())
COMMON=['-reorder-blocks=ext-tsp','-reorder-functions=cdsort','-dyno-stats']
ALIGN=['-align-blocks','-block-alignment=16']
OPTIONS={'b16':ALIGN,'plain':ALIGN,'cap8':ALIGN+['-p1-self-loop=cap8'],'skip':ALIGN+['-p1-self-loop=skip'],
         'off':['-align-blocks=false'],'heat256':ALIGN+['-align-blocks-threshold=25600'],
         'min39':ALIGN+['-align-blocks-min-size=39'],'b32':['-align-blocks','-block-alignment=32'],
         'b64':['-align-blocks','-block-alignment=64'],
         'split':ALIGN+['-split-functions','-split-all-cold','-split-strategy=profile2'],
         'cdsplit':ALIGN+['-split-functions','-split-all-cold','-split-strategy=cdsplit']}

def check(x,msg):
    if not x:raise ValueError(msg)

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()

def sections(path):
    data=path.read_bytes()
    check(data[:6]==b'\x7fELF\x02\x01' and struct.unpack_from('<H',data,18)[0]==62,'Expected x86-64 ELF')
    base=struct.unpack_from('<Q',data,40)[0]
    stride,count,index=struct.unpack_from('<HHH',data,58)
    sh=[struct.unpack_from('<IIQQQQ',data,base+i*stride) for i in range(count)]
    def block(s):return data[s[4]:s[4]+s[5]]
    names=block(sh[index])
    result={}
    for item in sh:
        key=names[item[0]:].split(b'\0',1)[0].decode()
        if key.startswith('.text') and item[1]==1:
            result[key]=dict(address=hex(item[3]),bytes=item[5],sha256=hashlib.sha256(block(item)).hexdigest())
    check('.text' in result,'Missing .text')
    return result

def run_case(meta,d,mode,env):
    case=meta['case']
    src=HOME/'cases'/case/'original'
    fd=src.parent/'prof.fdata'
    check(digest(src)==meta['source'] and digest(fd)==meta['profile'],case+' input changed')
    paths={'orig':src}
    for key in meta['text']:
        if key=='orig':continue
        if mode=='smoke' and key not in ('b16','plain','cap8','skip'):continue
        tool=HOME/('patched' if key in ('plain','cap8','skip') else 'baseline')/'llvm-bolt'
        path=d/key
        cmd=[tool,src,'-o',path,f'-data={fd}',*COMMON,*OPTIONS[key]]
        p=sp.run(cmd,stdout=sp.PIPE,stderr=sp.STDOUT,env=env)
        check(p.returncode==0,p.stdout.decode(errors='replace')[-1500:])
        check(sections(path)==meta['text'][key],case+' different .text*: '+key)
        paths[key]=path
    print(case,'text OK',flush=True)
    hits=meta['hits']['cap8'][1]
    check(hits or meta['text']['cap8']==meta['text']['plain'],case+' zero-hit change')
    for phase,expected in meta['outputs'].items():
        if mode=='smoke' and phase!='tiny':continue
        args=workload(case if case in APPS else 'tight',phase,d,1.0 if case in APPS else 0.25)
        for key,exe in paths.items():
            output=sp.check_output([exe,*args],env=env)
            check(hashlib.sha256(output).hexdigest()==expected,f'{case}/{phase} bad stdout: {key}')
        print(case,phase,'output OK',flush=True)
        if mode!='bench' or phase=='tiny':continue
        paths2=dict(paths,aa=paths['plain'])
        seed=24015+int(hashlib.sha256((case+'/'+phase).encode()).hexdigest()[:6],16)
        rng=random.Random(seed)
        order=json.loads((HOME/'orders.json').read_text())[case]
        check(set(order)==set(paths2),'order mismatch')
        schedules=[rng.sample(order,len(order)) for _ in range(2)]
        while len(schedules)<27:
            rng.shuffle(order)
            group=[order[i:]+order[:i] for i in range(min(len(order),27-len(schedules)))]
            rng.shuffle(group);schedules.extend(group)
        rows=[]
        for index,seq in enumerate(schedules,-1):
            row={}
            for k in seq:
                t=time.perf_counter_ns()
                sp.run([paths2[k],*args],env=env,stdout=sp.DEVNULL,check=True)
                row[k]=time.perf_counter_ns()-t
            if index>0:
                rows.append(row)
                print('TIMES',case,phase,index,json.dumps(row),flush=True)
        print('MEDIAN_95',case,phase,'cap8/plain',summary(rows,'cap8','plain',seed),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['smoke','verify','bench'],default='smoke',nargs='?')
    p.add_argument('--case',choices=[m['case'] for m in PLAN['cases']])
    a=p.parse_args()
    check(platform.system()=='Linux' and platform.machine()=='x86_64','Linux amd64 required')
    env=os.environ.copy()
    env['LC_ALL']='C'
    env['LD_LIBRARY_PATH']=str(HOME/'runtime')
    os.sched_setaffinity(0,{min(os.sched_getaffinity(0))})
    for name,key in [('patched','tool'),('baseline','baseline')]:
        check(digest(HOME/name/'llvm-bolt')==PLAN['version'][key],'tool mismatch')
    for m in PLAN['cases']:
        if a.case and a.case!=m['case']:continue
        if not a.case and a.mode=='smoke' and m['case'] not in ('tight','shifted-01','shifted-02','lua'):continue
        with tempfile.TemporaryDirectory() as td:
            run_case(m,Path(td),a.mode,env)
    print('PASS',a.mode)

if __name__=='__main__':main()
