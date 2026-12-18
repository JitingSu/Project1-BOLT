#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export LC_ALL=C
[[ $(uname -sm) = 'Linux x86_64' ]] || { echo 'Use a native Linux x86_64 server.' >&2; exit 1; }
jobs=${JOBS:-8}
CC_BIN=${CC:-clang}
CXX_BIN=${CXX:-clang++}
mkdir -p work/{bin,src,cache}
tools=(python3 "$CC_BIN" sha256sum readelf objdump tar unzip)
if [[ -z ${BOLT_BIN:-} ]]; then tools+=("$CXX_BIN" git cmake ninja); fi
for tool in "${tools[@]}"; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
python3 -c 'import sys; assert sys.version_info >= (3,9), "Python >= 3.9 required"'
# Verify headers, linker, retained relocations and executable filesystem before building LLVM.
"$CC_BIN" --version | tee work/cc.txt
grep -qi clang work/cc.txt || { echo 'Activate the Conda Clang environment.' >&2; exit 1; }
"$CC_BIN" -O2 -fno-pie -no-pie -Wl,--emit-relocs,--no-relax loops.c -o work/probe
work/probe 41 16 0 5
readelf -SW work/probe | grep -F '.rela.text' >/dev/null
if [[ -z ${BOLT_BIN:-} ]]; then
    "$CXX_BIN" --version | tee work/cxx.txt
    printf '#include <vector>\nint main(){std::vector<int> v(1);return v[0];}\n' | "$CXX_BIN" -std=c++17 -x c++ - -o work/probe-cxx
    work/probe-cxx
    if [[ ! -e work/llvm-project/.git ]]; then
        git clone --depth=1 --branch main https://github.com/llvm/llvm-project.git work/llvm-project
    fi
    git -C work/llvm-project rev-parse HEAD | tee work/llvm.sha
    [[ -z "$(git -C work/llvm-project status --porcelain --untracked-files=no)" ]] ||
        { echo 'Tracked changes in LLVM checkout. Preserve a clean baseline first.' >&2; exit 1; }
    cmake -S work/llvm-project/llvm -B work/build -G Ninja \
        -DCMAKE_C_COMPILER="$(command -v "$CC_BIN")" -DCMAKE_CXX_COMPILER="$(command -v "$CXX_BIN")" \
        -DLLVM_ENABLE_PROJECTS=bolt -DLLVM_TARGETS_TO_BUILD=X86 \
        -DCMAKE_BUILD_TYPE=Release -DLLVM_ENABLE_ASSERTIONS=ON \
        -DLLVM_PARALLEL_LINK_JOBS=1 -DBOLT_ENABLE_RUNTIME=ON
    cmake --build work/build --target bolt bolt_rt -j "$jobs"
    BOLT_BIN="$PWD/work/build/bin"
else
    BOLT_BIN=$(cd "$BOLT_BIN" && pwd)
    echo "${LLVM_SHA:-external-build-record-the-SHA}" > work/llvm.sha
fi
"$BOLT_BIN/llvm-bolt" --version > work/version.txt
runtime="${BOLT_RUNTIME:-$BOLT_BIN/../lib/libbolt_rt_instr.a}"
[[ -s "$runtime" ]] || { echo "Missing $runtime. Build bolt_rt or set BOLT_RUNTIME to its absolute path." >&2; exit 1; }
realpath "$runtime" > work/runtimepath
printf '%s\n' "$BOLT_BIN" > work/toolpath
# A cached source archive also works on a server with limited Internet access.
fetch() {
    if [[ ! -f work/cache/$2 ]]; then
        curl -fLsS --retry 3 -o "work/cache/$2.part" "$1"
        mv "work/cache/$2.part" "work/cache/$2"
    fi
    echo "$3  work/cache/$2" | sha256sum --check -
}
fetch https://www.lua.org/ftp/lua-5.4.8.tar.gz lua-5.4.8.tar.gz 4f18ddae154e793e46eeab727c59ef1c0c0c2b744e7b94219710d76f530629ae
fetch https://www.sqlite.org/2025/sqlite-amalgamation-3500400.zip sqlite-amalgamation-3500400.zip 1d3049dd0f830a025a53105fc79fd2ab9431aea99e137809d064d8ee8356b032
tar -C work/src -xzf work/cache/lua-5.4.8.tar.gz
unzip -qo work/cache/sqlite-amalgamation-3500400.zip -d work/src
flags=(-O2 -gline-tables-only -fno-pie -no-pie -Wl,--emit-relocs,--no-relax)
"$CC_BIN" "${flags[@]}" -std=c11 -fno-unroll-loops loops.c -o work/bin/loops
"$CC_BIN" "${flags[@]}" -std=c11 sort.c -o work/bin/sort
db=work/src/sqlite-amalgamation-3500400
"$CC_BIN" "${flags[@]}" -DSQLITE_THREADSAFE=0 "$db/sqlite3.c" "$db/shell.c" -ldl -lm -o work/bin/sqlite
lua_src=()
for f in work/src/lua-5.4.8/src/*.c; do
    [[ ${f##*/} = luac.c ]] || lua_src+=("$f")
done
"$CC_BIN" "${flags[@]}" -std=gnu99 -DLUA_USE_LINUX "${lua_src[@]}" -ldl -lm -o work/bin/lua
for app in work/bin/*; do
    readelf -SW "$app" | grep -F '.rela.text' >/dev/null
done
sha256sum work/bin/* "$BOLT_BIN/llvm-bolt" "$runtime" > work/sha256.txt
echo 'Built all workloads. Run python3 run.py pilot.'
