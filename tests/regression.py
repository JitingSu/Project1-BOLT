"""Feed to python3 on stdin in the supplied image. No internet or host mounts."""
import hashlib
import os
import re
import subprocess as sp
import tempfile
from pathlib import Path
from reproduce import PLAN, HOME, APPS, COMMON, ALIGN, sections, digest, workload

def check(x, reason):
    if not x:
        raise RuntimeError(reason)

def suite(tmp):
    env = dict(os.environ, LC_ALL='C', LD_LIBRARY_PATH=str(HOME / 'runtime'))
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    meta = {m['case']:m for m in PLAN['cases']}
    tool = HOME / 'patched/llvm-bolt'
    check(digest(tool) == PLAN['version']['tool'], 'tool changed')
    print('Tool SHA256', digest(tool))
    def run(name='tight', mode='cap8', align=ALIGN, profile='original', expect_bad=False):
        m = meta[name]
        root = HOME / 'cases' / name
        output = tmp / 'layout'
        output.unlink(missing_ok=True)
        args = [tool, root / 'original', '-o', output, *COMMON, *align, '-p1-self-loop-report']
        if profile is not None:
            fd = root / 'prof.fdata' if profile == 'original' else profile
            args.append('-data='+str(fd))
        if mode:
            args.append('-p1-self-loop='+mode)
        r = sp.run(args, env=env, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, timeout=120)
        if expect_bad:
            check(r.returncode != 0 and 'p1-self-loop' in r.stdout and mode in r.stdout,
                  'invalid option was not rejected as expected')
            return
        check(r.returncode == 0, r.stdout[-1400:])
        args = workload(name if name in APPS else 'tight', 'tiny', tmp)
        actual = sp.check_output([output,*args], env=env, timeout=30)
        check(hashlib.sha256(actual).hexdigest() == m['outputs']['tiny'], 'wrong stdout '+name)
        mins = re.findall(r'P1MIN\t(\d+)', r.stdout)
        check(len(mins)==1, r.stdout[-1200:])
        hits = []
        for line in r.stdout.splitlines():
            if 'P1LOOP\t' in line:
                fn, off, n, size, old, new, action = line.split('P1LOOP\t')[1].split('\t')
                hits.append(dict(function=fn,offset=hex(int(off)),count=int(n),size=int(size),
                                 original=int(old),limit=int(new),action=action))
        return sections(output), int(mins[0]), hits
    for name, m in meta.items():
        for mode in ('cap8','skip'):
            code, threshold, hits = run(name,mode)
            check([threshold,hits] == m['hits'][mode], name+' selection '+mode)
            check(code == m['text'][mode], name+' tracing changed .text*')
            if not hits:
                check(code == m['text']['b16'], name+' zero-hit regression')
        print('PASS trace and tiny',name,'hits',len(hits))
    ref = meta['tight']['text']
    check(ref['cap8']!=ref['plain'], 'missing positive control')
    check(meta['shifted-02']['text']['plain']==meta['shifted-02']['text']['cap8']!=meta['shifted-02']['text']['skip'], '7-byte control')
    for mode in ('off',None):
        code, threshold, hits = run(mode=mode)
        check(code == ref['b16'] and threshold==0 and not hits, 'default/explicit off')
    print('PASS default and explicit off, large and small padding controls')
    for name, align, prof, key in [
        ('disabled',['-align-blocks=false'],'original','off'),
        ('alignment32',['-align-blocks','-block-alignment=32'],'original','b32'),
        ('size39',ALIGN+['-align-blocks-min-size=39'],'original','min39'),
        ('heat256',ALIGN+['-align-blocks-threshold=25600'],'original','heat256'),
        ('no-profile',ALIGN,None,None)]:
        code, threshold, hits = run(align=align,profile=prof)
        plain, _, _ = run(align=align,profile=prof,mode=None)
        check(not hits and code==plain and (not key or code==ref[key]),name)
        if name in ('disabled','alignment32','no-profile'):
            check(threshold==0, name+' guard')
        print('PASS',name,'threshold',threshold)
    run(mode='invalid-p1-mode', expect_bad=True)
    print('PASS invalid option rejected')
    # Change the independent _fini entry count only. Find two consecutive totals
    # on opposite sides of ceil(S/100), then test selection and actual code.
    raw = (HOME/'cases/tight/prof.fdata').read_text()
    token = '0 [unknown] 0 1 _fini 0 0 1\n'
    check(raw.count(token)==1,'unexpected fixture')
    fd = tmp/'boundary.fdata'
    count = 2600000000
    def probe(n):
        fd.write_text(raw.replace(token,token[:-2]+str(n)+'\n'))
        return run(profile=fd)
    lo, hi = 257349218600, 257349218800
    while hi-lo>1:
        mid = (lo+hi)//2
        if probe(mid)[1] <= count:
            lo = mid
        else:
            hi = mid
    for n, expected, selected in [(lo,count,True),(hi,count+1,False)]:
        code, threshold, hits = probe(n)
        plain, _, _ = run(mode=None,profile=fd)
        check(threshold==expected and len(hits)==int(selected), '1% boundary')
        check((code!=plain)==selected, 'boundary emission')
        if selected:
            check(hits[0]['count']==threshold and hits[0]['limit']==8,'inclusive equality')
        print('PASS _fini',n,'threshold',threshold,'selected',selected)
    print('PASS regression')

with tempfile.TemporaryDirectory() as directory:
    suite(Path(directory))
