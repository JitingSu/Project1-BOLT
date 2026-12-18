"""Apply the submitted diff in a disposable repository containing the two archived files."""
from pathlib import Path
import hashlib, shutil, subprocess as sp, tempfile, sys
HERE=Path(__file__).resolve().parent
PATCH=HERE.parent/'self-loop.patch'
SOURCE='bolt/lib/Passes/Aligner.cpp'
HEADER='bolt/include/bolt/Passes/Aligner.h'

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def check(condition,what):
    if not condition: raise RuntimeError(what)

def main():
    expected={SOURCE:'deb73a330266ea3cf08b363cb51d9c26b95ba797694adb5d1cbaa809e763fbbe',
              HEADER:'e889962b67da0c0a09d25b651d68b6c087d01a5333db8e1bcd9591362fa7ed0d'}
    check(sha(PATCH)=='2f605247107027c4c323b3cd5c5beaac1a37af9885147d216b8671b6ddf003ac','patch hash')
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        shutil.copytree(HERE/'upstream/bolt',root/'bolt')
        def git(*args):
            return sp.check_output(['git',*args],cwd=root,text=True)
        git('init','-q')
        for name,digest in expected.items():
            check(sha(root/name)==digest,'baseline '+name)
        git('apply','--check','--whitespace=error',PATCH)
        git('apply','--whitespace=error',PATCH)
        for name,digest in expected.items():
            check(sha(root/name)!=digest,'diff skipped '+name)
            print('PASS applied',name,sha(root/name),flush=True)
        if '--cpp' in sys.argv:
            src=(root/SOURCE).read_text()
            functions=src[src.index('static uint64_t getSelfLoopMinimum'):src.index('} // namespace',src.index('static uint64_t getSelfLoopMinimum'))]
            body=src[src.index('void AlignerPass::alignBlocks'):src.index('Error AlignerPass::runOnFunctions')]
            (root/'implementation.inc').write_text(functions+body)
            sp.run(['c++','-std=c++17','-I',root,HERE/'policy.cpp','-o',root/'test'],check=True)
            sp.run([root/'test'],check=True)
        git('apply','--reverse','--check',PATCH)
        git('apply','--reverse',PATCH)
        for name,digest in expected.items():
            check(sha(root/name)==digest,'reverse '+name)
        print('PASS patch round trip',sha(PATCH))

if __name__=='__main__': main()
