"""Extra loop shapes for development only. Build and profile each separately."""
import os, shlex, subprocess as sp, re
C = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <inttypes.h>
extern uint32_t probe(uint32_t, unsigned);
int main(int argc, char **argv) {
  if (argc!=5) return 2;
  uint32_t x=strtoul(argv[1],0,0);
  unsigned n=strtoul(argv[2],0,0), reps=strtoul(argv[4],0,0);
  if (!n || !reps) return 2;
  uint64_t digest=x;
  for(unsigned i=0;i<reps;i++){
    x=probe(x+i,n);
    digest=(digest^x)*UINT64_C(1099511628211);
  }
  printf("%" PRIu32 " %" PRIu64 "\n",x,digest);
  return 0;
}
'''
ASM = """
.intel_syntax noprefix
.text
.p2align 4
.globl probe
.type probe,@function
probe:
mov edx, edi
xor edx, 0x428a2f98
lea r8d, [rdi+0x21]
lea ecx, [rdi-0x11]
xor eax,eax
{entry}
.Lloop:
mov r9d,edi
rol r9d,7
lea edi,[r9+rax]
rol edx,9
xor edx,eax
mov r10d,r8d
rol r10d,11
rol ecx,5
lea r8d,[r10+rax]
xor ecx,eax
inc eax
cmp esi,eax
jne .Lloop
add r9d,edx
lea edx,[rax+r9]
dec edx
add r10d,ecx
add eax,r10d
dec eax
xor eax,edx
ret
.size probe,.-probe
.section .note.GNU-stack,"",@progbits
"""



def make_source(k,alternate):
    # Three-byte operations shift the start while preserving a single entry edge.
    # Each target is compared only against its own unmodified compiler output.
    s=ASM.format(entry='add edi, 3\n'*k)
    if alternate:
        body="""
mov r9d,edi
imul edi,edi,33
xor edi,ecx
add edx,edi
rol edx,5
xor ecx,edx
add r8d,eax
mov r10d,r8d
"""
        s=s[:s.index('.Lloop:')]+'.Lloop:'+body+s[s.index('inc eax'):]
    return s

def make(d,k,alternate):
    (d/'driver.c').write_text(C)
    (d/'probe.S').write_text(make_source(k,alternate))
    exe=d/'original'
    cc=shlex.split(os.environ.get('CC') or 'clang')
    sp.run([*cc,'-O2','-fno-pie','-no-pie','-fno-unroll-loops','-Wl,--emit-relocs,--no-relax',
            d/'driver.c',d/'probe.S','-o',exe],check=True)
    return exe

def dump(d,label,path,func):
    asm=sp.check_output(['objdump','-d','-w','-M','intel','-j','.text',path],text=True)
    (d/(label+'.asm')).write_text(asm)
    marker='<'+func+'>:'
    if marker not in asm:
        return None
    lines=asm.split(marker,1)[1].split('\n\n')[0].splitlines()
    # Exact interpretation is limited to our single backward jne loops.
    for line in lines:
        m=re.search(r'^\s*([0-9a-f]+):.*\bjne\s+([0-9a-f]+)\s',line)
        if m and int(m[2],16)<int(m[1],16):
            return int(m[2],16)
    return None
